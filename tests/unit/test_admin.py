from relayd.common import db
from relayd.controld import admin


def test_add_update_and_revoke_client(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "relay.db")
    monkeypatch.setenv("RELAY_DB", path)
    admin.main(["add-client", "inventory", "--permissions", "identities:read"])
    admin.main(["add-client", "inventory", "--permissions", "*"])
    conn = db.connect(path)
    assert conn.execute("SELECT permissions FROM api_clients WHERE name='inventory'").fetchone()[0] == "*"
    admin.main(["revoke-client", "inventory"])
    assert conn.execute("SELECT revoked_at FROM api_clients").fetchone()[0] is not None
    admin.main(["add-client", "inventory"])
    assert conn.execute("SELECT revoked_at FROM api_clients").fetchone()[0] is None
