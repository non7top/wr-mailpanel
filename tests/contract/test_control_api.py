import json

from relayd.common.settings import Settings
from relayd.controld.controller.queue import QueueError
from relayd.controld.mailu import MailuError

PASSWORD = "correct-horse-battery"


def make_domain(env, domain="x.test"):
    return env.client.post("/api/v1/domains", json={"domain": domain})


def make_identity(env, login="a@x.test", **extra):
    make_domain(env)
    return env.client.post("/api/v1/identities", json={"login": login, "password": PASSWORD, **extra})


def test_create_identity_is_idempotent(env):
    first = make_identity(env)
    assert first.status_code == 200 and first.json()["changed"] is True
    second = make_identity(env)
    assert second.status_code == 200 and second.json()["changed"] is False
    assert len(env.mailu.users) == 1


def test_create_sends_the_display_name_to_mailu_only_when_given(env):
    make_identity(env, display_name="Jane Example")
    make_identity(env, login="b@x.test")
    assert env.mailu.users["a@x.test"]["displayed_name"] == "Jane Example"
    assert "displayed_name" not in env.mailu.users["b@x.test"]


def test_create_with_different_values_conflicts(env):
    make_identity(env)
    other = make_identity(env, cap_per_hour=10)
    assert other.status_code == 409


def test_create_needs_a_registered_domain(env):
    response = env.client.post("/api/v1/identities", json={"login": "a@unknown.test", "password": PASSWORD})
    assert response.status_code == 422


def test_retry_after_partial_failure_resets_password_instead_of_failing(env):
    make_domain(env)
    env.mailu.users["a@x.test"] = {"email": "a@x.test"}
    env.conn.execute("INSERT INTO pending_identities (login) VALUES ('a@x.test')")
    response = env.client.post("/api/v1/identities",
                               json={"login": "a@x.test", "password": PASSWORD, "display_name": "Jane Example"})
    assert response.json()["changed"] is True
    assert env.mailu.users["a@x.test"]["raw_password"] == PASSWORD
    assert env.mailu.users["a@x.test"]["displayed_name"] == "Jane Example"


def test_create_refuses_a_mailbox_it_did_not_make(env):
    make_domain(env)
    env.mailu.users["a@x.test"] = {"email": "a@x.test", "raw_password": "original"}
    response = env.client.post("/api/v1/identities", json={"login": "a@x.test", "password": PASSWORD})
    assert response.status_code == 409
    assert env.mailu.users["a@x.test"]["raw_password"] == "original"
    assert env.client.get("/api/v1/identities/a@x.test").status_code == 404


def test_a_create_interrupted_after_mailu_can_be_retried(env):
    make_domain(env)
    real = env.app.state.deps.mailu.create_user

    def lose_the_reply(*args):
        real(*args)
        raise MailuError(502, "gateway")

    env.app.state.deps.mailu.create_user = lose_the_reply
    body = {"login": "a@x.test", "password": PASSWORD}
    assert env.client.post("/api/v1/identities", json=body).status_code == 502
    env.app.state.deps.mailu.create_user = real
    assert env.client.post("/api/v1/identities", json=body).json()["changed"] is True
    assert env.conn.execute("SELECT count(*) FROM pending_identities").fetchone()[0] == 0


def test_unknown_revoked_and_unprivileged_callers(env):
    assert env.client.get("/api/v1/identities", headers={"x-relay-caller": "nobody"}).status_code == 401
    assert env.client.get("/api/v1/identities", headers={"x-relay-caller": "old"}).status_code == 401
    assert env.client.get("/api/v1/identities", headers={"x-relay-caller": "reader"}).status_code == 200
    denied = env.client.put("/api/v1/identities/a@x.test/hold", headers={"x-relay-caller": "reader"}, json={})
    assert denied.status_code == 403
    refused = env.conn.execute("SELECT caller FROM history WHERE outcome = 'refused'").fetchall()
    assert [r[0] for r in refused].count("reader") == 1


def test_password_change_never_reaches_history_or_responses(env):
    make_identity(env)
    new = "another-long-password"
    response = env.client.put("/api/v1/identities/a@x.test/password", json={"password": new})
    assert response.status_code == 200 and new not in response.text
    assert env.mailu.users["a@x.test"]["raw_password"] == new
    dump = json.dumps([tuple(r) for r in env.conn.execute("SELECT * FROM history")])
    assert new not in dump and PASSWORD not in dump


def test_patch_cap_and_if_match(env):
    make_identity(env)
    etag = env.client.get("/api/v1/identities/a@x.test").json()["etag"]
    stale = env.client.patch("/api/v1/identities/a@x.test", json={"cap_per_hour": 5}, headers={"if-match": '"1"'})
    assert stale.status_code == 412
    ok = env.client.patch("/api/v1/identities/a@x.test", json={"cap_per_hour": 5}, headers={"if-match": etag})
    assert ok.json()["changed"] is True and ok.json()["cap_per_hour"] == 5
    again = env.client.patch("/api/v1/identities/a@x.test", json={"cap_per_hour": 5})
    assert again.json()["changed"] is False


def test_hold_and_lift_release_only_the_named_identity(env):
    make_identity(env)
    make_identity(env, "b@x.test")
    env.queue.add("Q1", "a@x.test")
    env.queue.add("Q2", "b@x.test")
    held = env.client.put("/api/v1/identities/a@x.test/hold",
                          json={"reason": "spam score", "indicator": "score", "indicator_value": "9.1"})
    assert held.json()["changed"] is True
    assert env.queue.entries[0]["queue_name"] == "hold" and env.queue.entries[1]["queue_name"] == "active"
    again = env.client.put("/api/v1/identities/a@x.test/hold", json={})
    assert again.json()["changed"] is False
    missing = env.client.delete("/api/v1/identities/a@x.test/hold")
    assert missing.status_code == 409
    lifted = env.client.delete("/api/v1/identities/a@x.test/hold?disposition=release")
    assert lifted.json() == {"changed": True, "messages": 1}
    assert env.queue.entries[0]["queue_name"] == "active"
    nothing = env.client.delete("/api/v1/identities/a@x.test/hold")
    assert nothing.json()["changed"] is False
    history = env.conn.execute("SELECT detail FROM history WHERE action = 'hold.create'").fetchone()[0]
    assert "spam score" in history and "9.1" in history


def test_lifting_a_hold_with_delete_removes_the_mail_and_resets_the_window(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test", "hold")
    env.conn.execute("INSERT INTO holds (login, source, caller, created_at) VALUES ('a@x.test', 'cap', 'policyd', 1)")
    env.conn.execute("INSERT INTO counters (login, ts) VALUES ('a@x.test', 1)")
    env.client.delete("/api/v1/identities/a@x.test/hold?disposition=delete")
    assert env.queue.entries == []
    assert env.conn.execute("SELECT count(*) FROM counters").fetchone()[0] == 0


def test_delete_identity_requires_a_decision_for_queued_mail(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test")
    assert env.client.delete("/api/v1/identities/a@x.test").status_code == 409
    done = env.client.delete("/api/v1/identities/a@x.test?queued=delete")
    assert done.json()["changed"] is True and "a@x.test" not in env.mailu.users
    assert env.client.delete("/api/v1/identities/a@x.test").json()["changed"] is False


def test_suspend_holds_queued_mail_and_resume_is_recorded(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test")
    assert env.client.post("/api/v1/identities/a@x.test/suspend", json={"reason": "abuse"}).json()["changed"]
    assert env.queue.entries[0]["queue_name"] == "hold"
    assert not env.client.post("/api/v1/identities/a@x.test/suspend", json={}).json()["changed"]
    assert env.client.get("/api/v1/identities/a@x.test/status").json()["state"] == "paused"
    assert env.client.post("/api/v1/identities/a@x.test/resume", json={}).status_code == 409
    resumed = env.client.post("/api/v1/identities/a@x.test/resume?disposition=release", json={})
    assert resumed.json() == {"changed": True, "messages": 1}
    assert env.queue.entries[0]["queue_name"] == "active"
    kinds = [r[0] for r in env.conn.execute("SELECT kind FROM suspensions ORDER BY id")]
    assert kinds == ["suspend", "resume"]


def test_nothing_releases_mail_of_a_suspended_identity(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test")
    env.client.put("/api/v1/identities/a@x.test/hold", json={})
    env.client.post("/api/v1/identities/a@x.test/suspend", json={})
    for method, path in (("DELETE", "/api/v1/identities/a@x.test/hold?disposition=release"),
                         ("POST", "/api/v1/held-messages/Q1/release"),
                         ("DELETE", "/api/v1/identities/a@x.test?queued=release")):
        assert env.client.request(method, path).status_code == 409
    assert env.queue.entries[0]["queue_name"] == "hold"
    assert env.client.delete("/api/v1/identities/a@x.test/hold?disposition=delete").json()["changed"] is True
    assert env.queue.entries == []


def test_resume_leaves_mail_under_an_active_hold(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test")
    env.client.put("/api/v1/identities/a@x.test/hold", json={})
    env.client.post("/api/v1/identities/a@x.test/suspend", json={})
    resumed = env.client.post("/api/v1/identities/a@x.test/resume?disposition=release", json={})
    assert resumed.json() == {"changed": True, "messages": 0}
    assert env.queue.entries[0]["queue_name"] == "hold"


def test_resume_clears_mail_left_held_on_an_active_identity(env):
    make_identity(env)
    env.queue.add("Q1", "a@x.test", "hold")
    assert env.client.post("/api/v1/identities/a@x.test/resume", json={}).json()["changed"] is False
    resumed = env.client.post("/api/v1/identities/a@x.test/resume?disposition=delete", json={})
    assert resumed.json() == {"changed": True, "messages": 1} and env.queue.entries == []


def test_repeating_hold_or_suspend_holds_mail_left_behind_by_a_queue_failure(env):
    make_identity(env)
    for method, path, queue_id in (("PUT", "hold", "Q1"), ("POST", "suspend", "Q2")):
        env.queue.add(queue_id, "a@x.test")
        working = env.queue.hold

        def fail(ids):
            raise QueueError("rpc down")

        env.queue.hold = fail
        assert env.client.request(method, f"/api/v1/identities/a@x.test/{path}", json={}).status_code == 502
        env.queue.hold = working
        assert env.client.request(method, f"/api/v1/identities/a@x.test/{path}", json={}).status_code == 200
        assert env.queue.entries[-1]["queue_name"] == "hold"


def test_status_reports_counts_and_last_error(env):
    make_identity(env)
    env.conn.execute("INSERT INTO message_records (queue_id, login, received_at, status, last_dsn, last_reply)"
                     " VALUES ('Q1', 'a@x.test', 1, 'deferred', '4.7.1', 'try later')")
    status = env.client.get("/api/v1/identities/a@x.test/status").json()
    assert status["queued"] == 1 and status["last_error"]["last_dsn"] == "4.7.1"
    assert status["state"] == "deliver"


def test_domain_create_makes_and_activates_a_dkim_key(env):
    assert make_domain(env).json()["changed"] is True
    assert env.mailu.domains["x.test"] == ["key"]
    assert make_domain(env).json()["changed"] is False
    assert [r for r in env.mailu.requests if r[1] == "/domain/x.test/dkim"] == [("POST", "/domain/x.test/dkim", {})]


def test_dns_check_reports_pass_and_fail(env):
    make_domain(env)
    r = env.resolver
    r.txts["x.test"] = [f"v=spf1 ip4:{env.settings.relay_ip} ~all"]
    r.txts["dkim._domainkey.x.test"] = ["v=DKIM1; k=rsa; p=KEY"]
    r.txts["_dmarc.x.test"] = ["v=DMARC1; p=none"]
    r.as_[env.settings.relay_hostname] = [env.settings.relay_ip]
    result = env.client.get("/api/v1/domains/x.test/dns").json()
    ptr = next(x for x in result["records"] if x["record"].startswith("ptr"))
    assert ptr["ok"] is False and result["ok"] is False
    assert all(x["ok"] for x in result["records"] if not x["record"].startswith("ptr"))
    r.ptrs[env.settings.relay_ip] = [env.settings.relay_hostname]
    assert env.client.get("/api/v1/domains/x.test/dns").json()["ok"] is True


def test_dns_check_requires_relay_ip_and_hostname(env):
    make_domain(env)
    env.app.state.deps.settings = Settings(db_path=env.settings.db_path)
    resp = env.client.get("/api/v1/domains/x.test/dns")
    assert resp.status_code == 503


def test_alerts_ack_and_history_listing(env):
    make_identity(env)
    env.conn.execute("INSERT INTO alerts (kind, login, created_at) VALUES ('cap_hold', 'a@x.test', 1)")
    assert len(env.client.get("/api/v1/alerts?state=open").json()) == 1
    assert env.client.post("/api/v1/alerts/1/ack").json()["changed"] is True
    assert env.client.post("/api/v1/alerts/1/ack").json()["changed"] is False
    assert any(h["action"] == "identity.create" for h in env.client.get("/api/v1/history").json())


def test_overview_lists_every_identity_with_counts(env):
    make_identity(env)
    make_identity(env, "b@x.test")
    env.conn.execute("INSERT INTO counters (login, ts) VALUES ('a@x.test', ?)", (__import__("time").time(),))
    env.conn.execute("INSERT INTO holds (login, source, caller, created_at) VALUES ('b@x.test', 'cap', 'policyd', 1)")
    rows = {r["login"]: r for r in env.client.get("/api/v1/overview").json()}
    assert rows["a@x.test"]["accepted_last_hour"] == 1 and rows["a@x.test"]["paused"] is False
    assert rows["b@x.test"]["paused"] is True and rows["b@x.test"]["hold_source"] == "cap"


def test_panel_page_is_served(env):
    page = env.client.get("/panel/")
    assert page.status_code == 200 and "Mail relay" in page.text


def test_panel_can_reach_the_api_under_its_own_path(env):
    assert env.client.get("/panel/api/v1/overview").status_code == 200


def test_delete_domain_removes_it_from_mailu_and_refuses_while_identities_use_it(env):
    make_identity(env)
    assert env.client.delete("/api/v1/domains/x.test").status_code == 409
    env.client.delete("/api/v1/identities/a@x.test")
    done = env.client.delete("/api/v1/domains/x.test")
    assert done.json()["changed"] is True and "x.test" not in env.mailu.domains
    assert env.client.delete("/api/v1/domains/x.test").json()["changed"] is False


def test_delete_domain_leaves_domains_it_did_not_create(env):
    env.mailu.domains["primary.test"] = []
    assert env.client.delete("/api/v1/domains/primary.test").json() == {"changed": False}
    assert "primary.test" in env.mailu.domains
    make_domain(env, "primary.test")
    assert env.client.delete("/api/v1/domains/primary.test").json() == {"changed": True}
    assert "primary.test" in env.mailu.domains
    assert env.client.get("/api/v1/domains").json() == []


def insert_record(env, qid, received_at, **extra):
    columns = {"queue_id": qid, "login": "a@x.test", "received_at": received_at, **extra}
    env.conn.execute(f"INSERT INTO message_records ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                     tuple(columns.values()))


def test_feed_pages_in_seq_order_and_reports_more(env):
    for number in range(5):
        insert_record(env, f"Q{number}", 100 - number)
    first = env.client.get("/api/v1/messages/feed?limit=2").json()
    assert [i["queue_id"] for i in first["items"]] == ["Q0", "Q1"] and first["more"] is True
    assert first["next_after_seq"] == first["items"][-1]["seq"] == 2
    rest = env.client.get(f"/api/v1/messages/feed?after_seq={first['next_after_seq']}&limit=10").json()
    assert [i["queue_id"] for i in rest["items"]] == ["Q2", "Q3", "Q4"] and rest["more"] is False
    empty = env.client.get(f"/api/v1/messages/feed?after_seq={rest['next_after_seq']}").json()
    assert empty["items"] == [] and empty["next_after_seq"] == rest["next_after_seq"] and empty["more"] is False
    assert empty["reset"] is False and empty["epoch"] == first["epoch"]


def test_feed_returns_a_record_again_after_every_update(env):
    insert_record(env, "Q1", 1)
    cursor = env.client.get("/api/v1/messages/feed").json()["next_after_seq"]
    env.conn.execute("UPDATE message_records SET status = 'sent' WHERE queue_id = 'Q1'")
    env.conn.execute("UPDATE message_records SET score = 2.5 WHERE queue_id = 'Q1'")
    again = env.client.get(f"/api/v1/messages/feed?after_seq={cursor}").json()
    assert [i["status"] for i in again["items"]] == ["sent"] and again["items"][0]["seq"] == cursor + 2


def test_seq_is_not_reused_after_the_newest_record_is_deleted(env):
    insert_record(env, "Q1", 1)
    insert_record(env, "Q2", 2)
    env.conn.execute("DELETE FROM message_records WHERE queue_id = 'Q2'")
    insert_record(env, "Q3", 3)
    assert env.conn.execute("SELECT seq FROM message_records WHERE queue_id = 'Q3'").fetchone()[0] == 3


def test_stats_counts_per_status_and_bucket(env):
    insert_record(env, "Q1", 1_800_000_000, status="sent", score=1.0)
    insert_record(env, "Q2", 1_800_000_100, status="sent", score=3.0)
    insert_record(env, "Q3", 1_800_000_200, status="rejected")
    insert_record(env, "Q4", 1_800_086_400 + 5, status="deferred")
    rows = env.client.get("/api/v1/stats?login=a@x.test&bucket=day").json()
    assert [r["bucket"] for r in rows] == ["2027-01-15T00:00:00Z", "2027-01-16T00:00:00Z"]
    first = rows[0]
    assert (first["accepted"], first["sent"], first["rejected"], first["deferred"]) == (3, 2, 1, 0)
    assert first["avg_score"] == 2.0 and first["max_score"] == 3.0
    hours = env.client.get("/api/v1/stats?bucket=hour&since=1800000000&until=1800000300").json()
    assert len(hours) == 1 and hours[0]["accepted"] == 3


def test_feed_restarts_from_zero_when_the_cursor_is_ahead_or_the_epoch_differs(env):
    for number in range(3):
        insert_record(env, f"Q{number}", number)
    epoch = env.client.get("/api/v1/messages/feed").json()["epoch"]
    ahead = env.client.get("/api/v1/messages/feed?after_seq=99").json()
    assert ahead["reset"] is True and [i["seq"] for i in ahead["items"]] == [1, 2, 3]
    other = env.client.get("/api/v1/messages/feed?after_seq=3&epoch=not-ours").json()
    assert other["reset"] is True and len(other["items"]) == 3
    same = env.client.get(f"/api/v1/messages/feed?after_seq=3&epoch={epoch}").json()
    assert same["reset"] is False and same["items"] == []
