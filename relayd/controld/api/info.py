import socket

from fastapi import APIRouter, Depends, HTTPException, Query

from relayd.common import audit
from relayd.common.db import now
from relayd.controld.api.deps import Caller, Deps, deps, get_conn, identity_row, require

router = APIRouter()


@router.get("/identities/{login}/status")
def status(login: str, conn=Depends(get_conn), d: Deps = Depends(deps),
           _: Caller = Depends(require("identities:read"))):
    row = identity_row(conn, login)
    if row is None:
        raise HTTPException(404, "no such identity")
    at = now()
    login = row["login"]
    scalar = lambda sql, *args: conn.execute(sql, args).fetchone()[0]  # noqa: E731
    hold = conn.execute("SELECT id, source, reason, created_at FROM holds"
                        " WHERE login = ? AND lifted_at IS NULL", (login,)).fetchone()
    last_error = conn.execute(
        "SELECT queue_id, last_dsn, last_reply FROM message_records WHERE login = ?"
        " AND last_reply != '' AND status IN ('deferred', 'bounced') ORDER BY received_at DESC LIMIT 1",
        (login,)).fetchone()
    oldest = scalar("SELECT min(received_at) FROM message_records WHERE login = ? AND finished_at IS NULL", login)
    return {
        "login": login,
        "state": "paused" if (row["state"] == "suspended" or hold) else "deliver",
        "suspended": row["state"] == "suspended",
        "hold": dict(hold) if hold else None,
        "accepted_last_hour": scalar("SELECT count(*) FROM counters WHERE login = ? AND ts > ?", login, at - 3600),
        "cap_per_hour": row["cap_per_hour"],
        "received_last_day": scalar("SELECT count(*) FROM message_records WHERE login = ? AND received_at > ?", login, at - 86400),
        "queued": scalar("SELECT count(*) FROM message_records WHERE login = ? AND finished_at IS NULL", login),
        "queue_limit": row["queue_limit"],
        "oldest_queued_age_seconds": int(at - oldest) if oldest else None,
        "last_error": dict(last_error) if last_error else None,
    }


@router.get("/overview")
def overview(conn=Depends(get_conn), _: Caller = Depends(require("identities:read"))):
    at = now()
    rows = conn.execute("""
        SELECT i.login, i.cap_per_hour, i.queue_limit, i.state, i.owner,
          (SELECT count(*) FROM counters c WHERE c.login = i.login AND c.ts > ?) AS accepted_last_hour,
          (SELECT count(*) FROM message_records m WHERE m.login = i.login AND m.finished_at IS NULL) AS queued,
          (SELECT count(*) FROM message_records m WHERE m.login = i.login AND m.received_at > ?) AS received_last_day,
          (SELECT source FROM holds h WHERE h.login = i.login AND h.lifted_at IS NULL LIMIT 1) AS hold_source,
          (SELECT last_reply FROM message_records m WHERE m.login = i.login AND m.last_reply != ''
             AND m.status IN ('deferred', 'bounced') ORDER BY m.received_at DESC LIMIT 1) AS last_error
        FROM identities i ORDER BY i.login""", (at - 3600, at - 86400)).fetchall()
    return [{**dict(r), "paused": r["state"] == "suspended" or r["hold_source"] is not None} for r in rows]


@router.get("/messages")
def messages(login: str | None = None, since: float | None = None, status: str | None = None,
             limit: int = Query(default=100, le=1000), conn=Depends(get_conn),
             _: Caller = Depends(require("messages:read"))):
    clauses, args = [], []
    for column, value, op in (("login", login and login.lower(), "="), ("received_at", since, ">="),
                              ("status", status, "=")):
        if value is not None:
            clauses.append(f"{column} {op} ?")
            args.append(value)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(f"SELECT * FROM message_records {where} ORDER BY received_at DESC LIMIT ?",
                        (*args, limit))
    return [dict(r) for r in rows]


@router.get("/messages/feed")
def messages_feed(after_seq: int = Query(default=0, ge=0), epoch: str | None = None,
                  limit: int = Query(default=1000, ge=1, le=1000), conn=Depends(get_conn),
                  _: Caller = Depends(require("messages:read"))):
    """Change feed. A cursor ahead of the counter, or an epoch that is not ours, means the database was
    replaced or restored: the feed restarts from seq 0 and says so in `reset`."""
    current, our_epoch = conn.execute("SELECT value, epoch FROM message_seq").fetchone()
    reset = after_seq > current or (epoch is not None and epoch != our_epoch)
    start = 0 if reset else after_seq
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM message_records WHERE seq > ? ORDER BY seq LIMIT ?", (start, limit + 1))]
    items = rows[:limit]
    return {"items": items, "next_after_seq": items[-1]["seq"] if items else start, "more": len(rows) > limit,
            "epoch": our_epoch, "reset": reset}


STAT_STATUSES = ("sent", "deferred", "bounced", "rejected", "expired", "deleted", "queued", "held")


@router.get("/stats")
def stats(login: str | None = None, since: float | None = None, until: float | None = None,
          bucket: str = Query(default="day", pattern="^(hour|day)$"), conn=Depends(get_conn),
          _: Caller = Depends(require("messages:read"))):
    clauses, args = [], []
    for column, value, op in (("login", login and login.lower(), "="), ("received_at", since, ">="),
                              ("received_at", until, "<")):
        if value is not None:
            clauses.append(f"{column} {op} ?")
            args.append(value)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    stamp = "%Y-%m-%dT%H:00:00Z" if bucket == "hour" else "%Y-%m-%dT00:00:00Z"
    columns = ", ".join(f"sum(status = '{status}') AS {status}" for status in STAT_STATUSES)
    rows = conn.execute(
        f"SELECT strftime('{stamp}', received_at, 'unixepoch') AS bucket, count(*) AS accepted, {columns},"
        f" avg(score) AS avg_score, max(score) AS max_score FROM message_records {where}"
        " GROUP BY bucket ORDER BY bucket", args)
    return [dict(r) for r in rows]


@router.get("/alerts")
def alerts(state: str | None = None, conn=Depends(get_conn), _: Caller = Depends(require("alerts:read"))):
    sql = "SELECT * FROM alerts" + (" WHERE state = ?" if state else "") + " ORDER BY id DESC LIMIT 200"
    return [dict(r) for r in conn.execute(sql, (state,) if state else ())]


@router.post("/alerts/{alert_id}/ack")
def ack(alert_id: int, conn=Depends(get_conn), who: Caller = Depends(require("alerts:write"))):
    cursor = conn.execute("UPDATE alerts SET state = 'acknowledged' WHERE id = ? AND state = 'open'", (alert_id,))
    if cursor.rowcount:
        audit.record(conn, who.name, "alert.ack", "alert", str(alert_id))
    return {"changed": bool(cursor.rowcount)}


@router.get("/history")
def history(object: str | None = None, since: float | None = None,
            limit: int = Query(default=200, le=2000), conn=Depends(get_conn),
            _: Caller = Depends(require("history:read"))):
    clauses, args = [], []
    if object:
        clauses.append("object_id = ?")
        args.append(object.lower())
    if since is not None:
        clauses.append("ts >= ?")
        args.append(since)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(f"SELECT * FROM history {where} ORDER BY id DESC LIMIT ?", (*args, limit))
    return [dict(r) for r in rows]


def _reachable(target: str) -> bool:
    host, _, port = target.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=2):
            return True
    except OSError:
        return False


@router.get("/health")
def health(conn=Depends(get_conn), d: Deps = Depends(deps)):
    conn.execute("SELECT 1")
    policyd_up = _reachable(d.settings.policyd_check)
    return {"controld": True, "policyd": policyd_up}
