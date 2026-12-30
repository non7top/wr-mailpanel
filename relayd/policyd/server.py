import asyncio
import logging

from relayd.common import db
from relayd.common.settings import Settings
from relayd.policyd.decision import DUNNO, decide
from relayd.policyd.protocol import format_reply, parse_request

log = logging.getLogger("policyd")


async def handle(reader, writer, conn, settings: Settings) -> None:
    lines: list[str] = []
    try:
        while True:
            raw = await reader.readline()
            if not raw:
                break
            line = raw.decode(errors="replace").rstrip("\r\n")
            if line:
                lines.append(line)
                continue
            request = parse_request(lines)
            lines = []
            try:
                action = decide(conn, settings, request)
            except Exception:
                log.exception("decision failed")
                action = "451 4.3.5 Policy service error"
            writer.write(format_reply(action))
            await writer.drain()
    finally:
        writer.close()


async def serve(settings: Settings) -> None:
    conn = db.connect(settings.db_path)
    server = await asyncio.start_server(
        lambda r, w: handle(r, w, conn, settings), settings.policy_host, settings.policy_port
    )
    log.info("listening on %s:%s", settings.policy_host, settings.policy_port)
    async with server:
        await server.serve_forever()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(serve(Settings.load()))


__all__ = ["DUNNO", "handle", "main", "serve"]
