import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from relayd.common import audit
from relayd.common.db import now
from relayd.controld.api.deps import Caller, Deps, deps, get_conn, identity_row, require
from relayd.controld.controller.queue import queue_ids_for

router = APIRouter()


class HoldIn(BaseModel):
    reason: str = ""
    indicator: str = ""
    indicator_value: str = ""


def _active_hold(conn: sqlite3.Connection, login: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM holds WHERE login = ? AND lifted_at IS NULL ORDER BY id LIMIT 1", (login,)
    ).fetchone()


def _hold_json(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("id", "login", "source", "caller", "reason", "indicator",
                                "indicator_value", "created_at")}


def _identity(conn: sqlite3.Connection, login: str) -> sqlite3.Row:
    row = identity_row(conn, login)
    if row is None:
        raise HTTPException(404, "no such identity")
    return row


def _hold_waiting(d: Deps, login: str) -> list[str]:
    held = set(queue_ids_for(d.queue, login, only="hold"))
    waiting = [i for i in queue_ids_for(d.queue, login) if i not in held]
    d.queue.hold(waiting)
    return waiting


def _refuse_if_suspended(row: sqlite3.Row | None) -> None:
    if row is not None and row["state"] == "suspended":
        raise HTTPException(409, "identity is suspended; resume it before releasing mail")


@router.put("/identities/{login}/hold")
def put_hold(login: str, body: HoldIn, conn=Depends(get_conn), d: Deps = Depends(deps),
             who: Caller = Depends(require("holds:write"))):
    row = _identity(conn, login)
    existing = _active_hold(conn, row["login"])
    if existing:
        # An earlier call may have recorded the hold and then failed to hold the queue.
        _hold_waiting(d, row["login"])
        return {"changed": False, "hold": _hold_json(existing)}
    conn.execute(
        "INSERT INTO holds (login, source, caller, reason, indicator, indicator_value, created_at)"
        " VALUES (?, 'caller', ?, ?, ?, ?, ?)",
        (row["login"], who.name, body.reason, body.indicator, body.indicator_value, now()),
    )
    waiting = _hold_waiting(d, row["login"])
    audit.record(conn, who.name, "hold.create", "identity", row["login"],
                 detail={"reason": body.reason, "indicator": body.indicator,
                         "value": body.indicator_value, "held_queued": len(waiting)})
    return {"changed": True, "hold": _hold_json(_active_hold(conn, row["login"]))}


@router.delete("/identities/{login}/hold")
def lift_hold(login: str, disposition: str | None = Query(default=None, pattern="^(release|delete)$"),
              conn=Depends(get_conn), d: Deps = Depends(deps),
              who: Caller = Depends(require("holds:write"))):
    row = _identity(conn, login)
    hold = _active_hold(conn, row["login"])
    if hold is None:
        return {"changed": False}
    held_ids = queue_ids_for(d.queue, row["login"], only="hold")
    if held_ids and disposition is None:
        raise HTTPException(409, f"{len(held_ids)} held messages; pass disposition=release or delete")
    if held_ids and disposition == "release":
        _refuse_if_suspended(row)
    if held_ids:
        (d.queue.release if disposition == "release" else d.queue.delete)(held_ids)
    conn.execute("UPDATE holds SET lifted_at = ?, lifted_by = ?, disposition = ?"
                 " WHERE login = ? AND lifted_at IS NULL",
                 (now(), who.name, disposition, row["login"]))
    conn.execute("DELETE FROM counters WHERE login = ?", (row["login"],))
    audit.record(conn, who.name, "hold.lift", "identity", row["login"],
                 detail={"disposition": disposition, "messages": len(held_ids)})
    return {"changed": True, "messages": len(held_ids)}


def _held_for(d: Deps, login: str) -> list[dict]:
    held = []
    for entry in d.queue.list_queue():
        if entry.get("queue_name") == "hold" and entry.get("sender", "").lower() == login.lower():
            held.append({
                "queue_id": entry["queue_id"],
                "size": entry.get("message_size", 0),
                "arrival_time": entry.get("arrival_time"),
                "recipients": [r.get("address") for r in entry.get("recipients", [])],
            })
    return held


@router.get("/identities/{login}/held-messages")
def held_messages(login: str, conn=Depends(get_conn), d: Deps = Depends(deps),
                  _: Caller = Depends(require("holds:read"))):
    row = _identity(conn, login)
    messages = _held_for(d, row["login"])
    for message in messages:
        record = conn.execute("SELECT score, symbols FROM message_records WHERE queue_id = ?",
                              (message["queue_id"],)).fetchone()
        message["score"] = record["score"] if record else None
        message["symbols"] = record["symbols"] if record else ""
    return messages


def _act_on_held(queue_id: str, action: str, conn, d: Deps, who: Caller) -> dict:
    for entry in d.queue.list_queue():
        if entry["queue_id"] == queue_id and entry.get("queue_name") == "hold":
            if action == "release":
                _refuse_if_suspended(identity_row(conn, entry.get("sender", "")))
            (d.queue.release if action == "release" else d.queue.delete)([queue_id])
            audit.record(conn, who.name, f"held.{action}", "message", queue_id,
                         detail={"login": entry.get("sender", "")})
            return {"changed": True}
    return {"changed": False}


@router.post("/held-messages/{queue_id}/release")
def release_message(queue_id: str, conn=Depends(get_conn), d: Deps = Depends(deps),
                    who: Caller = Depends(require("holds:write"))):
    return _act_on_held(queue_id, "release", conn, d, who)


@router.post("/held-messages/{queue_id}/delete")
def delete_message(queue_id: str, conn=Depends(get_conn), d: Deps = Depends(deps),
                   who: Caller = Depends(require("holds:write"))):
    return _act_on_held(queue_id, "delete", conn, d, who)
