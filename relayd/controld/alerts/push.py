import logging
import socket
import sqlite3
import threading
import time

import httpx

from relayd.common import db
from relayd.common.settings import Settings

log = logging.getLogger("alerts")


def push_pending(conn: sqlite3.Connection, webhook: str, post=httpx.post) -> int:
    """Sends alerts not yet delivered to the webhook; marks each delivered on success."""
    sent = 0
    rows = conn.execute("SELECT * FROM alerts WHERE delivered_at IS NULL AND state = 'open'"
                        " ORDER BY id LIMIT 50").fetchall()
    for row in rows:
        payload = {"id": row["id"], "kind": row["kind"], "login": row["login"],
                   "detail": row["detail"], "created_at": row["created_at"]}
        try:
            post(webhook, json=payload, timeout=10).raise_for_status()
        except (httpx.HTTPError, OSError):
            log.warning("alert %s not delivered", row["id"])
            break
        conn.execute("UPDATE alerts SET delivered_at = ? WHERE id = ?", (db.now(), row["id"]))
        sent += 1
    return sent


def reachable(target: str) -> bool:
    host, _, port = target.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=2):
            return True
    except OSError:
        return False


def watch_policyd(conn: sqlite3.Connection, target: str, check=reachable) -> None:
    """Opens a policyd_down alert while the daemon is unreachable, resolves it when it is back."""
    open_alert = conn.execute("SELECT id FROM alerts WHERE kind = 'policyd_down' AND state != 'resolved'"
                              ).fetchone()
    if check(target):
        if open_alert:
            conn.execute("UPDATE alerts SET state = 'resolved' WHERE kind = 'policyd_down'"
                         " AND state != 'resolved'")
    elif not open_alert:
        conn.execute("INSERT INTO alerts (kind, detail, created_at) VALUES ('policyd_down', ?, ?)",
                     (f"policyd not reachable at {target}; submissions are deferred", db.now()))


def run(settings: Settings, interval: float = 30.0) -> None:
    conn = db.connect(settings.db_path)
    while True:
        try:
            watch_policyd(conn, settings.policyd_check)
            if settings.alert_webhook:
                push_pending(conn, settings.alert_webhook)
        except Exception:
            log.exception("alert loop failed")
        time.sleep(interval)


def start(settings: Settings) -> threading.Thread:
    thread = threading.Thread(target=run, args=(settings,), daemon=True)
    thread.start()
    return thread
