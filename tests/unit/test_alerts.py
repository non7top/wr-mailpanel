import httpx

from relayd.common import db
from relayd.controld.alerts.push import push_pending, watch_policyd


def make(tmp_path):
    return db.connect(str(tmp_path / "relay.db"))


def test_push_marks_delivered_and_stops_on_failure(tmp_path):
    conn = make(tmp_path)
    for i in range(3):
        conn.execute("INSERT INTO alerts (kind, login, created_at) VALUES ('cap_hold', ?, 1)", (f"{i}@x.test",))
    calls = []

    def post(url, json, timeout):
        calls.append(json["id"])
        if len(calls) == 2:
            raise httpx.ConnectError("down")
        return httpx.Response(200, request=httpx.Request("POST", url))

    assert push_pending(conn, "http://hook", post) == 1
    assert conn.execute("SELECT count(*) FROM alerts WHERE delivered_at IS NOT NULL").fetchone()[0] == 1
    assert push_pending(conn, "http://hook", lambda url, json, timeout: httpx.Response(
        200, request=httpx.Request("POST", url))) == 2


def test_policyd_down_alert_opens_once_and_resolves(tmp_path):
    conn = make(tmp_path)
    watch_policyd(conn, "policyd:1", check=lambda t: False)
    watch_policyd(conn, "policyd:1", check=lambda t: False)
    assert conn.execute("SELECT count(*) FROM alerts WHERE kind='policyd_down'").fetchone()[0] == 1
    watch_policyd(conn, "policyd:1", check=lambda t: True)
    assert conn.execute("SELECT state FROM alerts WHERE kind='policyd_down'").fetchone()[0] == "resolved"
    watch_policyd(conn, "policyd:1", check=lambda t: False)
    assert conn.execute("SELECT count(*) FROM alerts WHERE kind='policyd_down'").fetchone()[0] == 2
