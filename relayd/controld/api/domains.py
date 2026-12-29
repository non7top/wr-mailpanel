import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from relayd.common import audit
from relayd.common.db import now
from relayd.controld.api.deps import Caller, Deps, deps, get_conn, require
from relayd.controld.dnscheck import check_domain
from relayd.controld.mailu import MailuError

router = APIRouter()
FQDN = re.compile(r"^(?=.{4,253}$)([a-z0-9-]+\.)+[a-z]{2,}$")


class DomainIn(BaseModel):
    domain: str


@router.get("/domains")
def list_domains(conn=Depends(get_conn), _: Caller = Depends(require("domains:read"))):
    return [dict(r) for r in conn.execute("SELECT domain, dkim_selector, checked_at FROM sending_domains")]


@router.post("/domains")
def create_domain(body: DomainIn, conn=Depends(get_conn), d: Deps = Depends(deps),
                  who: Caller = Depends(require("domains:write"))):
    domain = body.domain.lower()
    if not FQDN.match(domain):
        raise HTTPException(422, "not a domain name")
    known = conn.execute("SELECT 1 FROM sending_domains WHERE domain = ?", (domain,)).fetchone()
    try:
        created = d.mailu.create_domain(domain)
        if not d.mailu.dkim_record(domain):
            d.mailu.create_dkim(domain)
    except MailuError as error:
        audit.record(conn, who.name, "domain.create", "domain", domain, "failed", {"mailu": error.message})
        raise HTTPException(502, f"mailu: {error.message}")
    if not known:
        conn.execute("INSERT INTO sending_domains (domain) VALUES (?)", (domain,))
    # Only a domain marked here may later be deleted from Mailu.
    if created:
        conn.execute("UPDATE sending_domains SET mailu_ref = 'created' WHERE domain = ?", (domain,))
    changed = created or not known
    if changed:
        audit.record(conn, who.name, "domain.create", "domain", domain)
    return {"changed": changed, "domain": domain}


@router.delete("/domains/{domain}")
def delete_domain(domain: str, conn=Depends(get_conn), d: Deps = Depends(deps),
                  who: Caller = Depends(require("domains:write"))):
    domain = domain.lower()
    if conn.execute("SELECT 1 FROM identities WHERE login LIKE ?", (f"%@{domain}",)).fetchone():
        raise HTTPException(409, "identities still use this domain")
    row = conn.execute("SELECT mailu_ref FROM sending_domains WHERE domain = ?", (domain,)).fetchone()
    if row is None:
        return {"changed": False}
    owned = row["mailu_ref"] == "created"
    try:
        if owned:
            d.mailu.delete_domain(domain)
    except MailuError as error:
        audit.record(conn, who.name, "domain.delete", "domain", domain, "failed", {"mailu": error.message})
        raise HTTPException(502, f"mailu: {error.message}")
    conn.execute("DELETE FROM sending_domains WHERE domain = ?", (domain,))
    audit.record(conn, who.name, "domain.delete", "domain", domain, detail={"mailu_deleted": owned})
    return {"changed": True}


@router.get("/domains/{domain}/dns")
def domain_dns(domain: str, conn=Depends(get_conn), d: Deps = Depends(deps),
               _: Caller = Depends(require("domains:read"))):
    domain = domain.lower()
    row = conn.execute("SELECT dkim_selector FROM sending_domains WHERE domain = ?", (domain,)).fetchone()
    if row is None:
        raise HTTPException(404, "no such sending domain")
    if not d.settings.relay_ip or not d.settings.relay_hostname:
        raise HTTPException(503, "relay_ip and relay_hostname must be configured for DNS checks")
    expected = d.mailu.dkim_record(domain)
    results = check_domain(d.resolver, domain, row["dkim_selector"], expected,
                           d.settings.relay_ip, d.settings.relay_hostname)
    conn.execute("UPDATE sending_domains SET checked_at = ? WHERE domain = ?", (now(), domain))
    return {"domain": domain, "records": results, "ok": all(r["ok"] for r in results)}
