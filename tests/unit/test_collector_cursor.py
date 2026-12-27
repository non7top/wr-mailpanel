from relayd.collector.journal import load_cursors, save_state, timestamp_key


def test_timestamp_key_orders_trimmed_fractions_correctly():
    assert timestamp_key("2026-10-22T22:44:12.5Z") > timestamp_key("2026-10-22T22:44:12.123456789Z")
    assert timestamp_key("2026-10-22T22:44:12Z") < timestamp_key("2026-10-22T22:44:12.000000001Z")


def test_cursor_round_trip_and_legacy_unix_time(tmp_path):
    path = str(tmp_path / "collector.state")
    assert load_cursors(path, ["smtp"]) == ({}, "1h")
    save_state(path, '{"smtp": "2026-10-22T22:44:12Z", "gone": "x"}')
    assert load_cursors(path, ["smtp", "antispam"]) == ({"smtp": "2026-10-22T22:44:12Z"}, "1h")
    save_state(path, "1792709052")
    assert load_cursors(path, ["smtp"]) == ({}, "1792709052")
