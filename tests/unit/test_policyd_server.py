import asyncio

import pytest

from relayd.common import db
from relayd.common.settings import Settings
from relayd.policyd import server
from relayd.policyd.protocol import parse_request


def test_parse_request_ignores_junk_lines():
    assert parse_request(["request=smtpd_access_policy", "junk", "sasl_username=a@x.test"]) == {
        "request": "smtpd_access_policy", "sasl_username": "a@x.test"}


@pytest.mark.asyncio
async def test_roundtrip_over_a_socket(tmp_path):
    conn = db.connect(str(tmp_path / "relay.db"))
    conn.execute("INSERT INTO identities (login, cap_per_hour, queue_limit, created_at, updated_at)"
                 " VALUES ('a@x.test', 1, 5, 0, 0)")
    settings = Settings()
    srv = await asyncio.start_server(
        lambda r, w: server.handle(r, w, conn, settings), "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    request = b"request=smtpd_access_policy\nprotocol_state=END-OF-MESSAGE\n" \
              b"sasl_username=a@x.test\n\n"
    answers = []
    for _ in range(2):
        writer.write(request)
        await writer.drain()
        answers.append(((await reader.readline()).decode().strip(), await reader.readline()))
    writer.close()
    await writer.wait_closed()
    srv.close()
    await srv.wait_closed()
    assert [a[0] for a in answers] == ["action=DUNNO", "action=HOLD cap"]
