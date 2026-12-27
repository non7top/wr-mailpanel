import json
import sqlite3
from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, Request

from relayd.common import audit, db
from relayd.common.settings import Settings
from relayd.controld.controller.queue import QueueController
from relayd.controld.mailu import MailuClient


@dataclass
class Deps:
    settings: Settings
    mailu: MailuClient
    queue: QueueController
    resolver: object = None
    extra: dict = field(default_factory=dict)


def deps(request: Request) -> Deps:
    return request.app.state.deps


def get_conn(d: Deps = Depends(deps)):
    conn = db.connect(d.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


@dataclass
class Caller:
    name: str
    permissions: set[str]


def caller(request: Request, d: Deps = Depends(deps), conn: sqlite3.Connection = Depends(get_conn)):
    name = request.headers.get(d.settings.caller_header, "").strip()
    if not name:
        raise HTTPException(401, "missing caller")
    row = conn.execute("SELECT permissions, revoked_at FROM api_clients WHERE name = ?", (name,)).fetchone()
    if row is None or row["revoked_at"] is not None:
        audit.record(conn, name or "unknown", "auth", outcome="refused", detail={"why": "unknown or revoked"})
        raise HTTPException(401, "unknown or revoked caller")
    conn.execute("UPDATE api_clients SET last_used_at = ? WHERE name = ?", (db.now(), name))
    permissions = {p for p in row["permissions"].split(",") if p}
    return Caller(name, permissions)


def require(permission: str):
    def check(who: Caller = Depends(caller), conn: sqlite3.Connection = Depends(get_conn)) -> Caller:
        if permission not in who.permissions and "*" not in who.permissions:
            audit.record(conn, who.name, "auth", outcome="refused", detail={"need": permission})
            raise HTTPException(403, f"permission {permission} required")
        return who

    return check


def identity_row(conn: sqlite3.Connection, login: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM identities WHERE login = ?", (login.lower(),)).fetchone()


def identity_json(row: sqlite3.Row) -> dict:
    return {
        "login": row["login"],
        "owner": row["owner"],
        "notes": row["notes"],
        "cap_per_hour": row["cap_per_hour"],
        "queue_limit": row["queue_limit"],
        "state": row["state"],
        "etag": f'"{int(row["updated_at"] * 1000)}"',
    }


def dumps(value) -> str:
    return json.dumps(value, separators=(",", ":"))
