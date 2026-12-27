import json
import subprocess
from typing import Protocol


class QueueController(Protocol):
    def list_queue(self) -> list[dict]: ...
    def hold(self, queue_ids: list[str]) -> None: ...
    def release(self, queue_ids: list[str]) -> None: ...
    def delete(self, queue_ids: list[str]) -> None: ...


class PostfixQueue:
    """Runs Postfix queue commands through a configurable prefix (for example a
    fixed-command wrapper into the smtp container)."""

    def __init__(self, exec_prefix: list[str]):
        self._prefix = exec_prefix

    def _run(self, argv: list[str], stdin: str | None = None) -> str:
        done = subprocess.run(
            self._prefix + argv, input=stdin, capture_output=True, text=True, timeout=60, check=True
        )
        return done.stdout

    def list_queue(self) -> list[dict]:
        out = self._run(["postqueue", "-j"])
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def _postsuper(self, flag: str, queue_ids: list[str]) -> None:
        if queue_ids:
            self._run(["postsuper", flag, "-"], stdin="\n".join(queue_ids) + "\n")

    def hold(self, queue_ids: list[str]) -> None:
        self._postsuper("-h", queue_ids)

    def release(self, queue_ids: list[str]) -> None:
        # postsuper -H puts the mail in the deferred queue; without a nudge it waits for the next retry.
        self._postsuper("-H", queue_ids)
        for queue_id in queue_ids:
            self._run(["postqueue", "-i", queue_id])

    def delete(self, queue_ids: list[str]) -> None:
        self._postsuper("-d", queue_ids)


def queue_ids_for(queue: QueueController, login: str, only: str | None = None) -> list[str]:
    ids = []
    for entry in queue.list_queue():
        if entry.get("sender", "").lower() != login.lower():
            continue
        if only and entry.get("queue_name") != only:
            continue
        ids.append(entry["queue_id"])
    return ids
