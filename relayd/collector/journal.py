import calendar
import json
import logging
import os
import queue
import subprocess
import threading
import time
from datetime import UTC, datetime

import httpx

from relayd.collector.records import Collector
from relayd.common import db
from relayd.common.settings import Settings

log = logging.getLogger("collector")


def follow_journal(matches: list[str], cursor_path: str):
    """Yields (cursor, message) from the journal, resuming after the saved cursor."""
    argv = ["journalctl", "-o", "json", "--follow", "--no-pager"]
    if os.path.exists(cursor_path):
        with open(cursor_path) as handle:
            cursor = handle.read().strip()
        # A state file left by the container-log mode holds JSON, which journalctl rejects.
        if cursor and not cursor.startswith("{"):
            argv.append(f"--after-cursor={cursor}")
    else:
        argv += ["--since", "-1h"]
    argv += matches
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as proc:
        for raw in proc.stdout:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            message = entry.get("MESSAGE")
            if isinstance(message, str):
                # Container output carries no date of its own; take the journal's.
                micros = entry.get("__REALTIME_TIMESTAMP")
                if micros:
                    stamp = datetime.fromtimestamp(int(micros) / 1e6, UTC).isoformat()
                    message = f"{stamp} {message}"
                yield entry.get("__CURSOR", ""), message


def timestamp_key(stamp: str) -> int:
    """Nanoseconds since the epoch of a docker RFC3339Nano stamp, which trims trailing zeros, so text order is unreliable."""
    whole, _, fraction = stamp.rstrip("Z").partition(".")
    seconds = calendar.timegm(time.strptime(whole, "%Y-%m-%dT%H:%M:%S"))
    return seconds * 1_000_000_000 + int((fraction + "000000000")[:9])


def load_cursors(state_path: str, containers: list[str]) -> tuple[dict[str, str], str]:
    """Per-container resume stamps, plus a fallback `since` for containers without one."""
    if not os.path.exists(state_path):
        return {}, "1h"
    with open(state_path) as handle:
        saved = handle.read().strip()
    try:
        cursors = json.loads(saved)
        if isinstance(cursors, dict):
            return {name: stamp for name, stamp in cursors.items() if name in containers}, "1h"
    except ValueError:
        pass
    return {}, saved or "1h"


def since_param(value: str) -> str:
    """The Engine API takes epoch seconds, not the RFC3339 stamps we save."""
    try:
        float(value)
        return value
    except ValueError:
        pass
    try:
        key = timestamp_key(value)
    except ValueError:
        return f"{time.time() - 3600:.0f}"
    return f"{key // 1_000_000_000}.{key % 1_000_000_000:09d}"


def split_lines(chunks, multiplexed: bool):
    """Lines of a log response; without a TTY each frame has an 8 byte header (stream, 0, 0, 0, size)."""
    raw = b""
    partial: dict[int, bytes] = {}
    for chunk in chunks:
        raw += chunk
        while raw:
            if multiplexed:
                size = int.from_bytes(raw[4:8], "big")
                if len(raw) < 8 or len(raw) < 8 + size:
                    break
                stream, data, raw = raw[0], raw[8:8 + size], raw[8 + size:]
            else:
                stream, data, raw = 1, raw, b""
            *lines, partial[stream] = (partial.get(stream, b"") + data).split(b"\n")
            for line in lines:
                yield line.decode(errors="replace").rstrip("\r")


def follow_containers(containers: list[str], state_path: str, url: str,
                      transport: httpx.BaseTransport | None = None):
    """Yields (state, line) from the Engine API's log stream, resuming after each container's last processed line."""
    done, fallback = load_cursors(state_path, containers)
    enqueued = dict(done)
    lines: queue.Queue = queue.Queue(maxsize=10000)
    client = httpx.Client(base_url=url, transport=transport, timeout=httpx.Timeout(30, read=None))

    def pump(name: str) -> None:
        while True:
            params = {"follow": 1, "stdout": 1, "stderr": 1, "timestamps": 1,
                      "since": since_param(enqueued.get(name, fallback))}
            try:
                with client.stream("GET", f"/containers/{name}/logs", params=params) as response:
                    response.raise_for_status()
                    multiplexed = "raw-stream" not in response.headers.get("content-type", "")
                    for raw in split_lines(response.iter_bytes(), multiplexed):
                        stamp, _, line = raw.partition(" ")
                        try:
                            key = timestamp_key(stamp)
                        except ValueError:
                            continue
                        if name in enqueued and key <= timestamp_key(enqueued[name]):
                            continue
                        enqueued[name] = stamp
                        lines.put((name, stamp, line))
                log.warning("log stream of %s ended, retrying", name)
            except httpx.HTTPError as error:
                log.warning("cannot read the log of %s: %s", name, error)
            time.sleep(5)

    for name in containers:
        threading.Thread(target=pump, args=(name,), daemon=True).start()
    while True:
        name, stamp, line = lines.get()
        done[name] = stamp
        yield json.dumps(done, sort_keys=True), f"{stamp} {line}"


def save_state(state_path: str, state: str) -> None:
    temporary = state_path + ".tmp"
    with open(temporary, "w") as handle:
        handle.write(state)
    os.replace(temporary, state_path)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = Settings.load()
    conn = db.connect(settings.db_path)
    collector = Collector(conn)
    state_path = os.environ.get("COLLECTOR_STATE", "/data/collector.state")
    containers = os.environ.get("COLLECTOR_CONTAINERS", "").split()
    if containers:
        url = os.environ.get("DOCKER_LOGS_URL", "")
        if not url:
            raise RuntimeError("DOCKER_LOGS_URL must point at the log proxy when COLLECTOR_CONTAINERS is set")
        source = follow_containers(containers, state_path, url)
    else:
        source = follow_journal(os.environ.get("JOURNAL_MATCH", "").split(), state_path)
    pruned_at = 0.0
    for state, message in source:
        at = time.time()
        collector.feed(message, at)
        if state:
            save_state(state_path, state)
        if at - pruned_at > 86400:
            collector.prune(at, settings.message_retention_days)
            pruned_at = at
