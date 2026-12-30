import httpx

from relayd.collector.journal import (
    follow_containers,
    load_cursors,
    save_state,
    since_param,
    split_lines,
    timestamp_key,
)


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


def frame(stream, data):
    return bytes([stream, 0, 0, 0]) + len(data).to_bytes(4, "big") + data


def test_split_lines_joins_frames_and_reads_across_chunk_boundaries():
    body = frame(1, b"a b") + frame(2, b"err\n") + frame(1, b"c\nd\n")
    chunks = [body[i:i + 3] for i in range(0, len(body), 3)]
    assert list(split_lines(chunks, multiplexed=True)) == ["err", "a bc", "d"]
    assert list(split_lines([b"x\r\ny", b"\n"], multiplexed=False)) == ["x", "y"]


def test_since_param_converts_saved_stamps_to_epoch_seconds():
    assert since_param("2026-10-22T22:44:12.5Z") == "1792709052.500000000"
    assert since_param("1792709052") == "1792709052"
    assert float(since_param("1h")) > 0


def test_follow_containers_requests_only_the_log_endpoint(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, content=frame(1, b"2026-10-22T22:44:12Z hello\n"),
                              headers={"content-type": "application/vnd.docker.multiplexed-stream"})

    source = follow_containers(["smtp"], str(tmp_path / "s"), "http://proxy", httpx.MockTransport(handler))
    state, line = next(source)
    assert line == "2026-10-22T22:44:12Z hello" and "smtp" in state
    assert seen[0] == "/containers/smtp/logs"
