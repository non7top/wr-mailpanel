import sqlite3
import time

SCHEMA = [
    """
    CREATE TABLE identities (
        login TEXT PRIMARY KEY,
        owner TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        cap_per_hour INTEGER NOT NULL DEFAULT 60,
        queue_limit INTEGER NOT NULL DEFAULT 1000,
        state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'suspended')),
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE holds (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        login TEXT NOT NULL REFERENCES identities(login),
        source TEXT NOT NULL,
        caller TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        indicator TEXT NOT NULL DEFAULT '',
        indicator_value TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        lifted_at REAL,
        lifted_by TEXT,
        disposition TEXT
    );
    CREATE INDEX holds_active ON holds(login) WHERE lifted_at IS NULL;
    CREATE TABLE suspensions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        login TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('suspend', 'resume')),
        actor TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE TABLE held_messages (
        queue_id TEXT PRIMARY KEY,
        login TEXT NOT NULL,
        reason TEXT NOT NULL,
        score REAL,
        symbols TEXT NOT NULL DEFAULT '',
        recipients TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        held_at REAL NOT NULL
    );
    CREATE TABLE message_records (
        queue_id TEXT PRIMARY KEY,
        message_id TEXT NOT NULL DEFAULT '',
        login TEXT NOT NULL DEFAULT '',
        sender TEXT NOT NULL DEFAULT '',
        recipient_count INTEGER NOT NULL DEFAULT 0,
        recipient_domains TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        score REAL,
        action TEXT NOT NULL DEFAULT '',
        symbols TEXT NOT NULL DEFAULT '',
        received_at REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        last_dsn TEXT NOT NULL DEFAULT '',
        last_reply TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        finished_at REAL
    );
    CREATE INDEX message_records_login ON message_records(login, received_at);
    CREATE TABLE counters (
        login TEXT NOT NULL,
        ts REAL NOT NULL
    );
    CREATE INDEX counters_login ON counters(login, ts);
    CREATE TABLE sending_domains (
        domain TEXT PRIMARY KEY,
        dkim_selector TEXT NOT NULL DEFAULT 'dkim',
        mailu_ref TEXT NOT NULL DEFAULT '',
        dns_status TEXT NOT NULL DEFAULT '',
        checked_at REAL
    );
    CREATE TABLE alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        login TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'acknowledged', 'resolved')),
        detail TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        delivered_at REAL
    );
    CREATE TABLE api_clients (
        name TEXT PRIMARY KEY,
        permissions TEXT NOT NULL DEFAULT '',
        revoked_at REAL,
        last_used_at REAL
    );
    CREATE TABLE history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        caller TEXT NOT NULL,
        action TEXT NOT NULL,
        object_type TEXT NOT NULL DEFAULT '',
        object_id TEXT NOT NULL DEFAULT '',
        outcome TEXT NOT NULL DEFAULT 'ok',
        detail TEXT NOT NULL DEFAULT ''
    );
    """,
    """
    ALTER TABLE message_records ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE message_seq (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        value INTEGER NOT NULL,
        epoch TEXT NOT NULL
    );
    INSERT INTO message_seq (id, value, epoch) VALUES (1, 0, lower(hex(randomblob(8))));
    UPDATE message_records SET seq = (
        SELECT count(*) FROM message_records o
        WHERE o.received_at < message_records.received_at
           OR (o.received_at = message_records.received_at AND o.queue_id <= message_records.queue_id));
    UPDATE message_seq SET value = (SELECT coalesce(max(seq), 0) FROM message_records);
    CREATE UNIQUE INDEX message_records_seq ON message_records(seq);
    CREATE TRIGGER message_records_seq_insert AFTER INSERT ON message_records
    BEGIN
        UPDATE message_seq SET value = value + 1;
        UPDATE message_records SET seq = (SELECT value FROM message_seq) WHERE queue_id = NEW.queue_id;
    END;
    CREATE TRIGGER message_records_seq_update AFTER UPDATE ON message_records
    WHEN NEW.seq = OLD.seq
    BEGIN
        UPDATE message_seq SET value = value + 1;
        UPDATE message_records SET seq = (SELECT value FROM message_seq) WHERE queue_id = NEW.queue_id;
    END;
    """,
    """
    CREATE TABLE pending_identities (login TEXT PRIMARY KEY);
    """,
]


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(SCHEMA, start=1):
        if number <= version:
            continue
        conn.executescript("BEGIN;" + script + f"PRAGMA user_version={number};COMMIT;")


def now() -> float:
    return time.time()
