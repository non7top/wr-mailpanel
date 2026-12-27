import json
import sqlite3

from relayd.common.db import now

FORBIDDEN = {"password", "token", "secret", "raw_password"}


def scrub(detail: dict | None) -> dict:
    return {k: ("***" if k.lower() in FORBIDDEN else v) for k, v in (detail or {}).items()}


def record(
    conn: sqlite3.Connection,
    caller: str,
    action: str,
    object_type: str = "",
    object_id: str = "",
    outcome: str = "ok",
    detail: dict | None = None,
) -> None:
    conn.execute(
        "INSERT INTO history (ts, caller, action, object_type, object_id, outcome, detail)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (now(), caller, action, object_type, object_id, outcome, json.dumps(scrub(detail))),
    )
