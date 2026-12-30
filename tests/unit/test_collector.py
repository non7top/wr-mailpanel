import pytest

from relayd.collector.records import Collector, line_time
from relayd.common import db

QID = "2608250A849"
LINES = [
    f"Mar  8 10:32:13 mx1 postfix/smtpd[901500]: {QID}: client=unknown[10.0.0.5], sasl_method=PLAIN, sasl_username=site@example.test",
    f"Mar  8 10:32:14 mx1 postfix/cleanup[901506]: {QID}: message-id=<20260308073214.{QID}@mx1.example.test>",
    f"Mar  8 10:32:14 mx1 postfix/qmgr[89463]: {QID}: from=<site@example.test>, size=1017, nrcpt=2 (queue active)",
    f"Mar  8 10:32:15 mx1 postfix/smtp[901509]: {QID}: to=<a@recipient.example>, relay=mx1.recipient.example[198.51.100.10]:25, delay=1, delays=0.03/0.16/0.48/0.34, dsn=2.0.0, status=sent (250 OK id=1vz8cZ-0002GN-1O)",
    f"Mar  8 10:32:17 mx1 postfix/smtp[901508]: {QID}: to=<b@provider.test>, relay=mx.provider.test[198.51.100.20]:25, delay=3.4, dsn=4.7.1, status=deferred (try later)",
    f"Mar  8 10:32:18 mx1 postfix/qmgr[89463]: {QID}: removed",
]


@pytest.fixture
def conn(tmp_path):
    return db.connect(str(tmp_path / "relay.db"))


def run(conn, lines, now=1_800_000_000.0):
    collector = Collector(conn)
    for line in lines:
        collector.feed(line, now)


def record(conn, qid=QID):
    return conn.execute("SELECT * FROM message_records WHERE queue_id = ?", (qid,)).fetchone()


def test_full_delivery_builds_one_record(conn):
    run(conn, LINES)
    r = record(conn)
    assert r["login"] == "site@example.test" and r["sender"] == "site@example.test"
    assert r["size"] == 1017 and r["recipient_count"] == 2
    assert r["message_id"].startswith("20260308073214")
    assert r["recipient_domains"] == "recipient.example,provider.test"
    assert r["attempts"] == 2 and r["status"] == "deferred" and r["last_dsn"] == "4.7.1"
    assert r["finished_at"] is not None


def test_unfinished_message_counts_toward_the_queue(conn):
    run(conn, LINES[:3])
    assert record(conn)["finished_at"] is None


def test_held_message_stays_unfinished_until_released_then_delivered(conn):
    qid = "AAAA11112222"
    run(conn, [
        f"Oct 22 10:00:00 mx postfix/smtpd[1]: {qid}: client=unknown[10.0.0.5], sasl_method=PLAIN, sasl_username=a@x.test",
        f"Oct 22 10:00:00 mx postfix/smtpd[1]: {qid}: hold: END-OF-MESSAGE from unknown[10.0.0.5]: cap; from=<a@x.test> to=<r@example.net> proto=ESMTP",
    ])
    assert record(conn, qid)["status"] == "held" and record(conn, qid)["finished_at"] is None
    run(conn, [f"Oct 22 10:30:00 mx postfix/qmgr[2]: {qid}: from=<a@x.test>, size=500, nrcpt=1 (queue active)"])
    assert record(conn, qid)["status"] == "queued"


def test_postsuper_delete_closes_the_record(conn):
    qid = "BBBB11112222"
    run(conn, [f"Oct 22 10:00:00 mx postfix/qmgr[2]: {qid}: from=<a@x.test>, size=5, nrcpt=1 (queue active)",
               f"Oct 22 10:05:00 mx postfix/postsuper[9]: {qid}: removed"])
    r = record(conn, qid)
    assert r["status"] == "deleted" and r["finished_at"] is not None


def test_expired_message(conn):
    qid = "CCCC11112222"
    run(conn, [f"Oct 22 10:00:00 mx postfix/qmgr[2]: {qid}: from=<a@x.test>, size=5, nrcpt=1 (queue active)",
               f"Oct 27 10:00:00 mx postfix/qmgr[2]: {qid}: from=<a@x.test>, status=expired, returned to sender"])
    assert record(conn, qid)["status"] == "expired"


def test_bounce_notifications_and_noqueue_are_not_attributed_to_a_login(conn):
    run(conn, ["Oct 22 10:00:00 mx postfix/qmgr[2]: DDDD11112222: from=<>, size=900, nrcpt=1 (queue active)",
               "Oct 22 10:00:00 mx postfix/smtpd[1]: NOQUEUE: reject: RCPT from unknown[1.2.3.4]: 554 5.7.1"])
    assert record(conn, "DDDD11112222")["login"] == ""
    assert conn.execute("SELECT count(*) FROM message_records").fetchone()[0] == 1


def test_rspamd_score_joins_by_queue_id(conn):
    line = ("2026-10-22 10:00:00 #1(normal) rspamd_task_write_log: (default: F (no action): "
            "[3.40/15.00] [BAYES_HAM(-1.5){0.9;},MIME_GOOD(-0.1){text/plain;}], len: 900, time: 5ms, "
            "mid: <x@y>, qid: <EEEE11112222>, ip: 10.0.0.5, from: <a@x.test>")
    run(conn, [line])
    r = record(conn, "EEEE11112222")
    assert r["score"] == 3.4 and r["action"] == "no action" and "BAYES_HAM" in r["symbols"]


def test_timestamps_syslog_and_iso():
    fallback = 1_800_000_000.0
    assert line_time("Mar  8 10:32:13 mx1 postfix/qmgr[1]: x", fallback) > 0
    iso = line_time("2026-10-22T10:00:00.123+00:00 mx postfix/qmgr[1]: x", fallback)
    assert iso == pytest.approx(1792663200.123, abs=1)
    assert line_time("no timestamp here", fallback) == fallback


def test_message_rejected_by_the_scanner_does_not_stay_in_the_queue_count(conn):
    qid = "FFFF11112222"
    run(conn, [
        f"Oct 22 10:00:00 mx postfix/smtpd[1]: {qid}: client=unknown[10.0.0.5], sasl_method=PLAIN, sasl_username=a@x.test",
        f"Oct 22 10:00:01 mx postfix/cleanup[3]: {qid}: milter-reject: END-OF-MESSAGE from unknown[10.0.0.5]: 5.7.1 From header does not match login; from=<a@x.test> to=<r@example.net> proto=ESMTP",
    ])
    r = record(conn, qid)
    assert r["status"] == "rejected" and r["finished_at"] is not None


def test_delivery_through_a_named_transport_is_recorded(conn):
    qid = "CCCC11112222"
    run(conn, [
        f"Oct 22 22:44:10 mail postfix/smtpd[656]: {qid}: client=mailu-front-1.mailu_default[192.0.2.20], sasl_method=XCLIENT, sasl_username=a@x.test",
        f"Oct 22 22:44:11 mail postfix/qmgr[353]: {qid}: from=<a@x.test>, size=766, nrcpt=1 (queue active)",
        f"Oct 22 22:44:12 mail postfix-polite/smtp[662]: {qid}: to=<r@provider.test>, relay=mx.provider.test[198.51.100.20]:25, delay=2.5, dsn=2.0.0, status=sent (250 2.0.0 Ok)",
        f"Oct 22 22:44:12 mail postfix/qmgr[353]: {qid}: removed",
    ])
    r = record(conn, qid)
    assert r["status"] == "sent" and r["last_dsn"] == "2.0.0" and r["recipient_domains"] == "provider.test"


def test_noqueue_reject_of_one_of_our_logins_is_recorded_once(conn):
    conn.execute("INSERT INTO identities (login, created_at, updated_at) VALUES ('a@x.test', 0, 0)")
    line = ("Oct 22 10:00:00 mx postfix/smtpd[1]: NOQUEUE: reject: RCPT from unknown[1.2.3.4]: 553 5.7.1 "
            "<other@y.test>: Sender address rejected: not owned by user a@x.test; from=<other@y.test> "
            "to=<r@example.net> proto=ESMTP helo=<h>")
    run(conn, [line, line])
    rows = conn.execute("SELECT * FROM message_records").fetchall()
    assert len(rows) == 1 and rows[0]["queue_id"].startswith("NOQ-")
    assert rows[0]["login"] == "a@x.test" and rows[0]["sender"] == "other@y.test"
    assert rows[0]["status"] == "rejected" and rows[0]["last_dsn"] == "5.7.1" and rows[0]["finished_at"] is not None
    assert "not owned by user" in rows[0]["last_reply"] and rows[0]["recipient_domains"] == "example.net"


def test_noqueue_reject_of_unrelated_inbound_junk_is_not_recorded(conn):
    run(conn, [("Oct 22 10:00:00 mx postfix/smtpd[1]: NOQUEUE: reject: RCPT from unknown[1.2.3.4]: 554 5.7.1 "
               "<u@ours.test>: Relay access denied; from=<spam@junk.test> to=<u@ours.test> proto=ESMTP helo=<h>")])
    assert conn.execute("SELECT count(*) FROM message_records").fetchone()[0] == 0


def test_noqueue_reject_by_envelope_sender_equal_to_a_login(conn):
    conn.execute("INSERT INTO identities (login, created_at, updated_at) VALUES ('a@x.test', 0, 0)")
    run(conn, [("Oct 22 10:00:00 mx postfix/smtpd[1]: NOQUEUE: reject: RCPT from unknown[1.2.3.4]: 450 4.7.1 "
               "<r@example.net>: Recipient address rejected: slow down; from=<a@x.test> to=<r@example.net> proto=ESMTP")])
    assert conn.execute("SELECT login, last_dsn FROM message_records").fetchone()[:] == ("a@x.test", "4.7.1")


def test_scanner_reject_keeps_reply_and_sender(conn):
    qid = "DDDD11112222"
    run(conn, [
        f"Oct 22 10:00:00 mx postfix/smtpd[1]: {qid}: client=unknown[10.0.0.5], sasl_method=PLAIN, sasl_username=a@x.test",
        (f"Oct 22 10:00:01 mx postfix/cleanup[3]: {qid}: milter-reject: END-OF-MESSAGE from unknown[10.0.0.5]: "
        "5.7.1 From header does not match login; from=<a@x.test> to=<r@example.net> proto=ESMTP"),
    ])
    r = record(conn, qid)
    assert (r["status"], r["last_dsn"], r["sender"]) == ("rejected", "5.7.1", "a@x.test")
    assert r["last_reply"] == "From header does not match login"


def test_end_of_message_reject_with_a_queue_id_is_recorded(conn):
    qid = "EEEE11112222"
    run(conn, [
        f"Oct 22 10:00:00 mx postfix/smtpd[1]: {qid}: client=unknown[10.0.0.5], sasl_method=PLAIN, sasl_username=a@x.test",
        (f"Oct 22 10:00:01 mx postfix/smtpd[1]: {qid}: reject: END-OF-MESSAGE from unknown[10.0.0.5]: 451 4.3.0 "
        "policy service down; from=<a@x.test> to=<r@example.net> proto=ESMTP helo=<h>"),
    ])
    r = record(conn, qid)
    assert (r["status"], r["last_dsn"], r["last_reply"]) == ("rejected", "4.3.0", "policy service down")


def test_symbols_are_kept_past_500_characters(conn):
    qid = "FFFF11112222"
    symbols = ",".join(f"SYM_{n}(0.10){{}}" for n in range(80))
    assert len(symbols) > 500
    run(conn, [f"2026-10-22 10:00:00 rspamd: (default: F (no action): [1.00/15.00] [{symbols}]) qid: <{qid}>"])
    assert record(conn, qid)["symbols"] == symbols


def test_prune_drops_only_old_finished_records(conn):
    for qid, finished in (("OLD1", 10.0), ("NEW1", 1_800_000_000.0), ("OPEN", None)):
        conn.execute("INSERT INTO message_records (queue_id, received_at, finished_at) VALUES (?, 5, ?)", (qid, finished))
    assert Collector(conn).prune(1_800_000_100.0, 90) == 1
    assert {r[0] for r in conn.execute("SELECT queue_id FROM message_records")} == {"NEW1", "OPEN"}


def test_docker_timestamp_with_nanoseconds_is_the_line_time():
    stamp = "2026-10-22T22:44:12.123456789Z Oct 22 22:44:12 mail postfix/qmgr[353]: X: removed"
    assert line_time(stamp, 0.0) == pytest.approx(1792709052.123456, abs=1e-3)
