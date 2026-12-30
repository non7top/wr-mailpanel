import re
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from relayd.common import audit
from relayd.common.db import now
from relayd.controld.api.deps import (
    Caller,
    Deps,
    deps,
    get_conn,
    identity_json,
    identity_row,
    require,
)
from relayd.controld.controller.queue import queue_ids_for
from relayd.controld.mailu import MailuError

router = APIRouter()
EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


class IdentityIn(BaseModel):
    login: str
    password: str = Field(min_length=12)
    cap_per_hour: int = Field(default=60, ge=1)
    queue_limit: int = Field(default=1000, ge=1)
    owner: str = ""
    notes: str = ""
    display_name: str = Field(default="", max_length=160)


class IdentityPatch(BaseModel):
    cap_per_hour: int | None = Field(default=None, ge=1)
    queue_limit: int | None = Field(default=None, ge=1)
    owner: str | None = None
    notes: str | None = None


class PasswordIn(BaseModel):
    password: str = Field(min_length=12)


class SuspendIn(BaseModel):
    reason: str = ""


def _get_or_404(conn: sqlite3.Connection, login: str) -> sqlite3.Row:
    row = identity_row(conn, login)
    if row is None:
        raise HTTPException(404, "no such identity")
    return row


def _create_mailbox(conn: sqlite3.Connection, d: Deps, login: str, body: IdentityIn) -> None:
    """Never takes over a mailbox unless an earlier, unfinished create of ours may have made it."""
    ours = conn.execute("SELECT 1 FROM pending_identities WHERE login = ?", (login,)).fetchone()
    if d.mailu.get_user(login) is not None:
        if not ours:
            raise HTTPException(409, "a mailbox with this address already exists and is not managed here")
        d.mailu.set_password(login, body.password, body.display_name)
        return
    conn.execute("INSERT OR IGNORE INTO pending_identities (login) VALUES (?)", (login,))
    try:
        created = d.mailu.create_user(login, body.password, body.owner, body.display_name)
    except MailuError as error:
        if error.status < 500:
            conn.execute("DELETE FROM pending_identities WHERE login = ?", (login,))
        raise
    if not created:
        conn.execute("DELETE FROM pending_identities WHERE login = ?", (login,))
        raise HTTPException(409, "a mailbox with this address already exists and is not managed here")


@router.get("/identities")
def list_identities(conn=Depends(get_conn), _: Caller = Depends(require("identities:read"))):
    return [identity_json(r) for r in conn.execute("SELECT * FROM identities ORDER BY login")]


@router.get("/identities/{login}")
def read_identity(login: str, conn=Depends(get_conn), _: Caller = Depends(require("identities:read"))):
    return identity_json(_get_or_404(conn, login))


@router.post("/identities")
def create_identity(
    body: IdentityIn,
    conn=Depends(get_conn),
    d: Deps = Depends(deps),
    who: Caller = Depends(require("identities:write")),
):
    login = body.login.lower()
    if not EMAIL.match(login):
        raise HTTPException(422, "login must be an email address")
    existing = identity_row(conn, login)
    wanted = (body.cap_per_hour, body.queue_limit, body.owner, body.notes)
    if existing:
        current = (existing["cap_per_hour"], existing["queue_limit"], existing["owner"], existing["notes"])
        if current == wanted:
            return {"changed": False, **identity_json(existing)}
        raise HTTPException(409, {"error": "exists_different", "current": identity_json(existing)})
    domain = login.split("@", 1)[1]
    if conn.execute("SELECT 1 FROM sending_domains WHERE domain = ?", (domain,)).fetchone() is None:
        raise HTTPException(422, f"domain {domain} is not a registered sending domain")
    try:
        _create_mailbox(conn, d, login, body)
    except MailuError as error:
        audit.record(conn, who.name, "identity.create", "identity", login, "failed", {"mailu": error.message})
        raise HTTPException(502, f"mailu: {error.message}")
    at = now()
    conn.execute(
        "INSERT INTO identities (login, owner, notes, cap_per_hour, queue_limit, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (login, body.owner, body.notes, body.cap_per_hour, body.queue_limit, at, at),
    )
    conn.execute("DELETE FROM pending_identities WHERE login = ?", (login,))
    audit.record(conn, who.name, "identity.create", "identity", login,
                 detail={"cap_per_hour": body.cap_per_hour, "queue_limit": body.queue_limit})
    return {"changed": True, **identity_json(identity_row(conn, login))}


@router.patch("/identities/{login}")
def patch_identity(
    login: str,
    body: IdentityPatch,
    if_match: str | None = Header(default=None),
    conn=Depends(get_conn),
    who: Caller = Depends(require("identities:write")),
):
    row = _get_or_404(conn, login)
    if if_match and if_match != identity_json(row)["etag"]:
        raise HTTPException(412, "identity changed since it was read")
    changes = body.model_dump(exclude_none=True)
    changed = {k: v for k, v in changes.items() if row[k] != v}
    if changed:
        sets = ", ".join(f"{k} = ?" for k in changed)
        conn.execute(f"UPDATE identities SET {sets}, updated_at = ? WHERE login = ?",
                     (*changed.values(), now(), row["login"]))
        audit.record(conn, who.name, "identity.update", "identity", row["login"], detail=changed)
    return {"changed": bool(changed), **identity_json(identity_row(conn, login))}


@router.put("/identities/{login}/password")
def set_password(
    login: str,
    body: PasswordIn,
    conn=Depends(get_conn),
    d: Deps = Depends(deps),
    who: Caller = Depends(require("identities:write")),
):
    row = _get_or_404(conn, login)
    try:
        d.mailu.set_password(row["login"], body.password)
    except MailuError as error:
        audit.record(conn, who.name, "identity.password", "identity", row["login"], "failed")
        raise HTTPException(502, f"mailu: {error.message}")
    audit.record(conn, who.name, "identity.password", "identity", row["login"])
    return {"changed": True}


@router.delete("/identities/{login}")
def delete_identity(
    login: str,
    queued: str | None = Query(default=None, pattern="^(release|delete)$"),
    conn=Depends(get_conn),
    d: Deps = Depends(deps),
    who: Caller = Depends(require("identities:write")),
):
    row = identity_row(conn, login)
    if row is None:
        return {"changed": False}
    ids = queue_ids_for(d.queue, row["login"])
    if ids and queued is None:
        raise HTTPException(409, f"{len(ids)} messages are queued; pass queued=release or queued=delete")
    if ids and queued == "release" and row["state"] == "suspended":
        raise HTTPException(409, "identity is suspended; resume it or pass queued=delete")
    if ids:
        (d.queue.release if queued == "release" else d.queue.delete)(ids)
    try:
        d.mailu.delete_user(row["login"])
    except MailuError as error:
        audit.record(conn, who.name, "identity.delete", "identity", row["login"], "failed")
        raise HTTPException(502, f"mailu: {error.message}")
    conn.execute("DELETE FROM holds WHERE login = ?", (row["login"],))
    conn.execute("DELETE FROM identities WHERE login = ?", (row["login"],))
    audit.record(conn, who.name, "identity.delete", "identity", row["login"], detail={"queued": queued})
    return {"changed": True}


@router.post("/identities/{login}/suspend")
def suspend(login: str, body: SuspendIn, conn=Depends(get_conn), d: Deps = Depends(deps),
            who: Caller = Depends(require("identities:write"))):
    row = _get_or_404(conn, login)
    if row["state"] == "suspended":
        d.queue.hold(queue_ids_for(d.queue, row["login"]))
        return {"changed": False}
    conn.execute("UPDATE identities SET state = 'suspended', updated_at = ? WHERE login = ?", (now(), row["login"]))
    conn.execute("INSERT INTO suspensions (login, kind, actor, reason, created_at) VALUES (?, 'suspend', ?, ?, ?)",
                 (row["login"], who.name, body.reason, now()))
    d.queue.hold(queue_ids_for(d.queue, row["login"]))
    audit.record(conn, who.name, "identity.suspend", "identity", row["login"], detail={"reason": body.reason})
    return {"changed": True}


@router.post("/identities/{login}/resume")
def resume(login: str, body: SuspendIn,
           disposition: str | None = Query(default=None, pattern="^(release|delete)$"),
           conn=Depends(get_conn), d: Deps = Depends(deps),
           who: Caller = Depends(require("identities:write"))):
    row = _get_or_404(conn, login)
    suspended = row["state"] == "suspended"
    held = queue_ids_for(d.queue, row["login"], only="hold")
    # Mail under an active hold is decided when that hold is lifted.
    if conn.execute("SELECT 1 FROM holds WHERE login = ? AND lifted_at IS NULL", (row["login"],)).fetchone():
        held = []
    if suspended and held and disposition is None:
        raise HTTPException(409, f"{len(held)} held messages; pass disposition=release or delete")
    if disposition is None:
        held = []
    if not suspended and not held:
        return {"changed": False}
    if held:
        (d.queue.release if disposition == "release" else d.queue.delete)(held)
    if suspended:
        conn.execute("UPDATE identities SET state = 'active', updated_at = ? WHERE login = ?", (now(), row["login"]))
        conn.execute("INSERT INTO suspensions (login, kind, actor, reason, created_at) VALUES (?, 'resume', ?, ?, ?)",
                     (row["login"], who.name, body.reason, now()))
    audit.record(conn, who.name, "identity.resume", "identity", row["login"],
                 detail={"reason": body.reason, "disposition": disposition, "messages": len(held)})
    return {"changed": True, "messages": len(held)}
