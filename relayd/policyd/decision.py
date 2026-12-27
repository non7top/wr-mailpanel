import sqlite3
from dataclasses import dataclass

from relayd.common import audit
from relayd.common.db import now
from relayd.common.settings import Settings

DUNNO = "DUNNO"


@dataclass
class Identity:
    login: str
    cap_per_hour: int
    queue_limit: int
    state: str


def get_identity(conn: sqlite3.Connection, login: str) -> Identity | None:
    row = conn.execute(
        "SELECT login, cap_per_hour, queue_limit, state FROM identities WHERE login = ?",
        (login,),
    ).fetchone()
    return Identity(**dict(row)) if row else None


def has_active_hold(conn: sqlite3.Connection, login: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM holds WHERE login = ? AND lifted_at IS NULL LIMIT 1", (login,)
        ).fetchone()
        is not None
    )


def queued_count(conn: sqlite3.Connection, login: str) -> int:
    return conn.execute(
        "SELECT count(*) FROM message_records WHERE login = ? AND finished_at IS NULL", (login,)
    ).fetchone()[0]


def accepted_in_window(conn: sqlite3.Connection, login: str, window: int, at: float) -> int:
    return conn.execute(
        "SELECT count(*) FROM counters WHERE login = ? AND ts > ?", (login, at - window)
    ).fetchone()[0]


def create_cap_hold(conn: sqlite3.Connection, login: str, count: int, cap: int, at: float) -> None:
    conn.execute(
        "INSERT INTO holds (login, source, caller, reason, indicator, indicator_value, created_at)"
        " VALUES (?, 'cap', 'policyd', 'hourly cap reached', 'accepted_per_hour', ?, ?)",
        (login, f"{count}/{cap}", at),
    )
    conn.execute(
        "INSERT INTO alerts (kind, login, detail, created_at) VALUES ('cap_hold', ?, ?, ?)",
        (login, f"{count} messages in the last hour, cap {cap}", at),
    )
    audit.record(conn, "policyd", "hold.create", "identity", login, detail={"source": "cap"})


def decide(conn: sqlite3.Connection, settings: Settings, request: dict[str, str],
           at: float | None = None) -> str:
    at = now() if at is None else at
    login = request.get("sasl_username", "").lower()
    if not login:
        return DUNNO
    identity = get_identity(conn, login)
    if identity is None:
        return DUNNO

    state = request.get("protocol_state", "").upper()
    if state == "RCPT":
        if queued_count(conn, login) >= identity.queue_limit:
            conn.execute(
                "INSERT INTO alerts (kind, login, detail, created_at)"
                " SELECT 'queue_limit', ?, ?, ? WHERE NOT EXISTS"
                " (SELECT 1 FROM alerts WHERE kind = 'queue_limit' AND login = ?"
                "  AND state = 'open')",
                (login, f"queue limit {identity.queue_limit} reached", at, login),
            )
            return "450 4.7.1 Queue limit reached for this sender, retry later"
        return DUNNO

    if state != "END-OF-MESSAGE":
        return DUNNO

    if identity.state == "suspended" or has_active_hold(conn, login):
        return "HOLD hold"
    count = accepted_in_window(conn, login, settings.window_seconds, at)
    if count >= identity.cap_per_hour:
        create_cap_hold(conn, login, count, identity.cap_per_hour, at)
        return "HOLD cap"
    conn.execute("INSERT INTO counters (login, ts) VALUES (?, ?)", (login, at))
    conn.execute("DELETE FROM counters WHERE ts < ?", (at - 2 * settings.window_seconds,))
    return DUNNO
