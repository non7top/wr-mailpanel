import json

from relayd.common import audit, db


def test_schema_created_and_idempotent(tmp_path):
    path = str(tmp_path / "relay.db")
    conn = db.connect(path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"identities", "holds", "counters", "history", "alerts"} <= tables
    conn.close()
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.SCHEMA)


def test_wal_mode(tmp_path):
    conn = db.connect(str(tmp_path / "relay.db"))
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_audit_never_stores_passwords(tmp_path):
    conn = db.connect(str(tmp_path / "relay.db"))
    audit.record(conn, "inventory", "identity.create", "identity", "a@x.test",
                 detail={"password": "hunter2", "cap": 60})
    row = conn.execute("SELECT detail FROM history").fetchone()
    assert "hunter2" not in row[0]
    assert json.loads(row[0]) == {"password": "***", "cap": 60}


def test_seq_migration_backfills_existing_records_in_time_order(tmp_path):
    import sqlite3

    path = str(tmp_path / "relay.db")
    old = sqlite3.connect(path)
    old.executescript("BEGIN;" + db.SCHEMA[0] + "PRAGMA user_version=1;COMMIT;")
    old.executemany("INSERT INTO message_records (queue_id, received_at) VALUES (?, ?)",
                    [("B", 20.0), ("A", 10.0), ("C", 30.0)])
    old.commit()
    old.close()
    conn = db.connect(path)
    assert [tuple(r) for r in conn.execute("SELECT queue_id, seq FROM message_records ORDER BY seq")] == [
        ("A", 1), ("B", 2), ("C", 3)]
    conn.execute("INSERT INTO message_records (queue_id, received_at) VALUES ('D', 40)")
    assert conn.execute("SELECT seq FROM message_records WHERE queue_id = 'D'").fetchone()[0] == 4
