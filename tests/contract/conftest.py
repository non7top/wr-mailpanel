import httpx
import pytest
from fastapi.testclient import TestClient

from relayd.common import db
from relayd.common.settings import Settings
from relayd.controld.api.deps import Deps
from relayd.controld.app import create_app
from relayd.controld.mailu import MailuClient


class FakeMailu:
    """Minimal in-memory stand-in for Mailu's REST API."""

    def __init__(self):
        self.users: dict[str, dict] = {}
        self.domains: dict[str, list] = {}
        self.requests: list[tuple[str, str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        import json
        path = request.url.path.removeprefix("/api/v1")
        body = json.loads(request.content) if request.content else {}
        self.requests.append((request.method, path, body))
        parts = path.strip("/").split("/")
        if parts[0] == "user":
            return self._user(request.method, parts, body)
        if parts[0] == "domain":
            return self._domain(request.method, parts, body)
        return httpx.Response(404, json={"message": "nope"})

    def _user(self, method, parts, body):
        if method == "POST" and len(parts) == 1:
            if body["email"] in self.users:
                return httpx.Response(409, json={"message": "exists"})
            self.users[body["email"]] = dict(body)
            return httpx.Response(200, json={"code": 200})
        email = parts[1]
        if email not in self.users:
            return httpx.Response(404, json={"message": "no user"})
        if method == "GET":
            return httpx.Response(200, json=self.users[email])
        if method == "PATCH":
            self.users[email].update(body)
            return httpx.Response(200, json={"code": 200})
        if method == "DELETE":
            del self.users[email]
            return httpx.Response(200, json={"code": 200})
        return httpx.Response(405, json={})

    def _domain(self, method, parts, body):
        if method == "POST" and len(parts) == 1:
            if body["name"] in self.domains:
                return httpx.Response(409, json={"message": "exists"})
            self.domains[body["name"]] = []
            return httpx.Response(200, json={"code": 200})
        name = parts[1]
        if name not in self.domains:
            return httpx.Response(404, json={"message": "no domain"})
        if method == "DELETE" and len(parts) == 2:
            del self.domains[name]
            return httpx.Response(200, json={"code": 200})
        if len(parts) == 3 and parts[2] == "dkim" and method == "POST":
            self.domains[name] = ["key"]
            return httpx.Response(200, json={"code": 200})
        if method == "GET" and len(parts) == 2:
            info = {"name": name}
            if self.domains[name]:
                info["dns_dkim"] = f'dkim._domainkey.{name}. 600 IN TXT "v=DKIM1; k=rsa; " "p=KEY"'
            return httpx.Response(200, json=info)
        return httpx.Response(200, json={"name": name})


class FakeQueue:
    def __init__(self):
        self.entries: list[dict] = []
        self.calls: list[tuple[str, list[str]]] = []

    def add(self, queue_id, sender, queue_name="active"):
        self.entries.append({"queue_id": queue_id, "sender": sender, "queue_name": queue_name,
                             "message_size": 100, "arrival_time": 1,
                             "recipients": [{"address": "r@example.net"}]})

    def list_queue(self):
        return [dict(e) for e in self.entries]

    def _apply(self, name, ids, queue_name=None):
        self.calls.append((name, list(ids)))
        for entry in list(self.entries):
            if entry["queue_id"] in ids:
                if queue_name:
                    entry["queue_name"] = queue_name
                else:
                    self.entries.remove(entry)

    def hold(self, ids):
        self._apply("hold", ids, "hold")

    def release(self, ids):
        self._apply("release", ids, "active")

    def delete(self, ids):
        self._apply("delete", ids)


class FakeResolver:
    def __init__(self):
        self.txts, self.as_, self.ptrs = {}, {}, {}

    def txt(self, name):
        return self.txts.get(name, [])

    def a(self, name):
        return self.as_.get(name, [])

    def ptr(self, ip):
        return self.ptrs.get(ip, [])


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        db_path=str(tmp_path / "relay.db"),
        relay_ip="192.0.2.10",
        relay_hostname="mail.example.test",
    )
    mailu_fake = FakeMailu()
    queue = FakeQueue()
    resolver = FakeResolver()
    mailu = MailuClient("http://mailu", "token", transport=httpx.MockTransport(mailu_fake))
    app = create_app(Deps(settings=settings, mailu=mailu, queue=queue, resolver=resolver))
    conn = db.connect(settings.db_path)
    conn.execute("INSERT INTO api_clients (name, permissions) VALUES ('inventory', '*')")
    conn.execute("INSERT INTO api_clients (name, permissions) VALUES ('reader', 'identities:read')")
    conn.execute("INSERT INTO api_clients (name, permissions, revoked_at) VALUES ('old', '*', 1)")
    client = TestClient(app, headers={"x-relay-caller": "inventory"})
    return type("Env", (), {"client": client, "conn": conn, "mailu": mailu_fake, "queue": queue,
                            "resolver": resolver, "app": app, "settings": settings})
