import hashlib
import re
import sqlite3
from datetime import datetime, timezone

SYSLOG_TS = re.compile(r"^(?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d+)\s+(?P<time>\d\d:\d\d:\d\d)\s")
ISO_TS = re.compile(r"^(?P<ts>\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)\s")
POSTFIX = re.compile(r"postfix(?:-[\w]+)?/(?P<proc>[\w-]+)(?:\[\d+\])?:\s+(?P<qid>[0-9A-Za-z]{6,}):\s+(?P<rest>.*)$")
FROM = re.compile(r"from=<(?P<sender>[^>]*)>, size=(?P<size>\d+), nrcpt=(?P<nrcpt>\d+)")
DELIVERY = re.compile(
    r"to=<(?P<rcpt>[^>]*)>.*?dsn=(?P<dsn>[\d.]+), status=(?P<status>\w+)(?: \((?P<reply>.*)\))?$"
)
REJECT = re.compile(
    r"^(?:milter-)?reject: (?P<stage>[A-Z-]+) from \S+: (?:\d{3} )?(?P<dsn>\d\.\d+\.\d+) (?P<reply>.*?);"
    r" from=<(?P<sender>[^>]*)> to=<(?P<rcpt>[^>]*)>"
)
NOT_OWNED = re.compile(r"not owned by user (?P<user>[^\s;,]+)")
SASL = re.compile(r"sasl_username=(?P<user>[^,\s]+)")
RSPAMD_ACTION = re.compile(
    r"\(\w+: \w \((?P<action>[^)]+)\): \[(?P<score>-?[\d.]+)/[\d.]+\] \[(?P<symbols>[^\]]*)\]"
)
RSPAMD_QID = re.compile(r"qid: <(?P<qid>\w+)>")
SYMBOLS_MAX = 4000
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def line_time(line: str, fallback: float) -> float:
    iso = ISO_TS.match(line)
    if iso:
        text = re.sub(r"(\.\d{6})\d+", r"\1", iso.group("ts")).replace("Z", "+00:00").replace(" ", "T")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return fallback
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()
    sys_ts = SYSLOG_TS.match(line)
    if sys_ts:
        year = datetime.fromtimestamp(fallback, timezone.utc).year
        stamp = f"{year}-{MONTHS[sys_ts['mon']]:02d}-{int(sys_ts['day']):02d}T{sys_ts['time']}+00:00"
        return datetime.fromisoformat(stamp).timestamp()
    return fallback


class Collector:
    """Turns Postfix and Rspamd log lines into message records (no bodies, no subjects)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def prune(self, now: float, retention_days: int) -> int:
        """Drops finished records older than the retention; unfinished ones stay until they finish."""
        cursor = self.conn.execute("DELETE FROM message_records WHERE finished_at IS NOT NULL AND finished_at < ?",
                                   (now - retention_days * 86400,))
        return cursor.rowcount

    def _ensure(self, qid: str, ts: float) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO message_records (queue_id, received_at) VALUES (?, ?)", (qid, ts)
        )

    def feed(self, line: str, now: float) -> None:
        if "rspamd" in line and "qid:" in line:
            self._rspamd(line, now)
            return
        match = POSTFIX.search(line)
        if match:
            self._postfix(match["proc"], match["qid"], match["rest"], line_time(line, now))

    def _postfix(self, proc: str, qid: str, rest: str, ts: float) -> None:
        if qid == "NOQUEUE":
            if proc == "smtpd" and rest.startswith("reject:"):
                self._noqueue_reject(rest, ts)
            return
        if qid == "warning":
            return
        if proc == "smtpd":
            self._smtpd(qid, rest, ts)
        elif proc == "cleanup" and (rest.startswith("milter-reject:") or rest.startswith("reject:")):
            self._reject(qid, rest, ts)
        elif proc == "cleanup" and rest.startswith("message-id="):
            self._ensure(qid, ts)
            self.conn.execute("UPDATE message_records SET message_id = ? WHERE queue_id = ?",
                              (rest[len("message-id="):].strip("<>"), qid))
        elif proc == "qmgr":
            self._qmgr(qid, rest, ts)
        elif proc == "postsuper" and rest.startswith("removed"):
            self.conn.execute("UPDATE message_records SET status = 'deleted',"
                              " finished_at = coalesce(finished_at, ?) WHERE queue_id = ?", (ts, qid))
        elif proc not in ("cleanup", "bounce", "pickup", "postsuper"):
            self._delivery(qid, rest, ts)

    def _smtpd(self, qid: str, rest: str, ts: float) -> None:
        if rest.startswith("client="):
            self._ensure(qid, ts)
            sasl = SASL.search(rest)
            if sasl:
                self.conn.execute("UPDATE message_records SET login = ? WHERE queue_id = ?",
                                  (sasl["user"].lower(), qid))
        elif rest.startswith("hold:"):
            self._ensure(qid, ts)
            self.conn.execute("UPDATE message_records SET status = 'held' WHERE queue_id = ?", (qid,))
        elif rest.startswith("reject:"):
            self._reject(qid, rest, ts)

    def _reject(self, qid: str, rest: str, ts: float) -> None:
        self._ensure(qid, ts)
        match = REJECT.search(rest)
        domain = match["rcpt"].rsplit("@", 1)[-1].lower() if match else ""
        self.conn.execute(
            "UPDATE message_records SET status = 'rejected', finished_at = coalesce(finished_at, ?),"
            " sender = CASE WHEN ? != '' THEN ? ELSE sender END, last_dsn = ?, last_reply = ?,"
            " recipient_domains = CASE WHEN recipient_domains = '' THEN ? ELSE recipient_domains END,"
            " recipient_count = CASE WHEN recipient_count = 0 AND ? != '' THEN 1 ELSE recipient_count END"
            " WHERE queue_id = ?",
            (ts, match["sender"].lower() if match else "", match["sender"].lower() if match else "",
             match["dsn"] if match else "", (match["reply"] if match else rest)[:300], domain, domain, qid))

    def _noqueue_reject(self, rest: str, ts: float) -> None:
        """Submissions refused before a queue id exists; kept only when they belong to one of our identities."""
        match = REJECT.search(rest)
        if not match:
            return
        sender = match["sender"].lower()
        owner = NOT_OWNED.search(match["reply"])
        login = owner["user"].lower().strip("<>") if owner else sender
        if not self.conn.execute("SELECT 1 FROM identities WHERE login = ?", (login,)).fetchone():
            return
        qid = "NOQ-" + hashlib.sha1(f"{int(ts)}|{rest}".encode()).hexdigest()[:12]
        domain = match["rcpt"].rsplit("@", 1)[-1].lower()
        self.conn.execute(
            "INSERT OR IGNORE INTO message_records (queue_id, login, sender, recipient_count, recipient_domains,"
            " received_at, status, last_dsn, last_reply, finished_at) VALUES (?, ?, ?, 1, ?, ?, 'rejected', ?, ?, ?)",
            (qid, login, sender, domain, ts, match["dsn"], match["reply"][:300], ts))

    def _qmgr(self, qid: str, rest: str, ts: float) -> None:
        if rest.startswith("removed"):
            self.conn.execute("UPDATE message_records SET finished_at = coalesce(finished_at, ?)"
                              " WHERE queue_id = ?", (ts, qid))
            return
        match = FROM.search(rest)
        if match:
            self._ensure(qid, ts)
            sender = match["sender"].lower()
            self.conn.execute(
                "UPDATE message_records SET sender = ?, size = ?, recipient_count = ?,"
                " login = CASE WHEN login = '' THEN ? ELSE login END,"
                " status = CASE WHEN status = 'held' THEN 'queued' ELSE status END"
                " WHERE queue_id = ?",
                (sender, int(match["size"]), int(match["nrcpt"]), sender, qid))
        if "status=expired" in rest:
            self.conn.execute("UPDATE message_records SET status = 'expired',"
                              " finished_at = coalesce(finished_at, ?) WHERE queue_id = ?", (ts, qid))

    def _delivery(self, qid: str, rest: str, ts: float) -> None:
        match = DELIVERY.search(rest)
        if not match:
            return
        self._ensure(qid, ts)
        domain = match["rcpt"].rsplit("@", 1)[-1].lower()
        row = self.conn.execute("SELECT recipient_domains FROM message_records WHERE queue_id = ?",
                                (qid,)).fetchone()
        domains = [d for d in row["recipient_domains"].split(",") if d]
        if domain and domain not in domains:
            domains.append(domain)
        self.conn.execute(
            "UPDATE message_records SET status = ?, last_dsn = ?, last_reply = ?,"
            " attempts = attempts + 1, recipient_domains = ? WHERE queue_id = ?",
            (match["status"], match["dsn"], (match["reply"] or "")[:300], ",".join(domains), qid))

    def _rspamd(self, line: str, now: float) -> None:
        qid = RSPAMD_QID.search(line)
        action = RSPAMD_ACTION.search(line)
        if not qid or not action:
            return
        self._ensure(qid["qid"], now)
        self.conn.execute(
            "UPDATE message_records SET score = ?, action = ?, symbols = ? WHERE queue_id = ?",
            (float(action["score"]), action["action"], action["symbols"][:SYMBOLS_MAX], qid["qid"]))
