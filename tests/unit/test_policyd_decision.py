import pytest

from relayd.common import db
from relayd.common.settings import Settings
from relayd.policyd.decision import decide

NOW = 1_000_000.0


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(str(tmp_path / "relay.db"))
    for login in ("a@x.test", "b@x.test"):
        connection.execute(
            "INSERT INTO identities (login, cap_per_hour, queue_limit, created_at, updated_at)"
            " VALUES (?, 3, 5, 0, 0)", (login,))
    return connection


def end(login):
    return {"sasl_username": login, "protocol_state": "END-OF-MESSAGE"}


def rcpt(login):
    return {"sasl_username": login, "protocol_state": "RCPT"}


def test_no_login_or_unknown_login_is_no_opinion(conn):
    s = Settings()
    assert decide(conn, s, {"protocol_state": "END-OF-MESSAGE"}, NOW) == "DUNNO"
    assert decide(conn, s, end("stranger@x.test"), NOW) == "DUNNO"


def test_cap_holds_the_message_over_the_cap_and_alerts_once(conn):
    s = Settings()
    answers = [decide(conn, s, end("a@x.test"), NOW + i) for i in range(5)]
    assert answers == ["DUNNO", "DUNNO", "DUNNO", "HOLD cap", "HOLD hold"]
    assert conn.execute("SELECT count(*) FROM alerts WHERE kind='cap_hold'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM holds WHERE lifted_at IS NULL").fetchone()[0] == 1


def test_other_login_is_unaffected_by_a_hold(conn):
    s = Settings()
    for i in range(4):
        decide(conn, s, end("a@x.test"), NOW + i)
    assert decide(conn, s, end("b@x.test"), NOW + 5) == "DUNNO"


def test_window_rolls_over(conn):
    s = Settings()
    for i in range(3):
        assert decide(conn, s, end("a@x.test"), NOW + i) == "DUNNO"
    later = NOW + s.window_seconds + 10
    assert decide(conn, s, end("a@x.test"), later) == "DUNNO"


def test_suspended_identity_is_held(conn):
    conn.execute("UPDATE identities SET state='suspended' WHERE login='a@x.test'")
    assert decide(conn, Settings(), end("a@x.test"), NOW) == "HOLD hold"


def test_lifting_the_hold_resumes_delivery(conn):
    s = Settings()
    for i in range(4):
        decide(conn, s, end("a@x.test"), NOW + i)
    conn.execute("UPDATE holds SET lifted_at=?, lifted_by='op'", (NOW + 10,))
    conn.execute("DELETE FROM counters")
    assert decide(conn, s, end("a@x.test"), NOW + 11) == "DUNNO"


def test_queue_limit_refuses_with_4xx(conn):
    for i in range(5):
        conn.execute(
            "INSERT INTO message_records (queue_id, login, received_at) VALUES (?, 'a@x.test', 0)",
            (f"Q{i}",))
    answer = decide(conn, Settings(), rcpt("a@x.test"), NOW)
    assert answer.startswith("450 4.7.1")
    assert decide(conn, Settings(), rcpt("b@x.test"), NOW) == "DUNNO"


def test_finished_messages_do_not_count_against_the_queue(conn):
    for i in range(5):
        conn.execute(
            "INSERT INTO message_records (queue_id, login, received_at, finished_at)"
            " VALUES (?, 'a@x.test', 0, 1)", (f"Q{i}",))
    assert decide(conn, Settings(), rcpt("a@x.test"), NOW) == "DUNNO"
