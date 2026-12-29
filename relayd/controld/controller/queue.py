from typing import Protocol

import httpx

# postfix-queue-rpc runs one postqueue per released message, so a request must stay short.
BATCH = 100


class QueueError(RuntimeError):
    pass


class QueueController(Protocol):
    def list_queue(self) -> list[dict]: ...
    def hold(self, queue_ids: list[str]) -> None: ...
    def release(self, queue_ids: list[str]) -> None: ...
    def delete(self, queue_ids: list[str]) -> None: ...


class RemotePostfixQueue:
    """Client of postfix-queue-rpc, over TCP (http://) or a Unix socket (unix:///path)."""

    def __init__(self, url: str, token: str = "", transport: httpx.BaseTransport | None = None):
        if url.startswith("unix://"):
            transport = transport or httpx.HTTPTransport(uds=url.removeprefix("unix://"))
            url = "http://postfix-queue-rpc"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = httpx.Client(base_url=url, headers=headers, timeout=90, transport=transport)

    def _call(self, method: str, path: str, **kwargs):
        try:
            response = self._http.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise QueueError(f"postfix-queue-rpc: {error}") from error

    def list_queue(self) -> list[dict]:
        return self._call("GET", "/v1/queue")

    def _apply(self, action: str, queue_ids: list[str]) -> None:
        for start in range(0, len(queue_ids), BATCH):
            self._call("POST", f"/v1/queue/{action}", json={"queue_ids": queue_ids[start:start + BATCH]})

    def hold(self, queue_ids: list[str]) -> None:
        self._apply("hold", queue_ids)

    def release(self, queue_ids: list[str]) -> None:
        self._apply("release", queue_ids)

    def delete(self, queue_ids: list[str]) -> None:
        self._apply("delete", queue_ids)


def queue_ids_for(queue: QueueController, login: str, only: str | None = None) -> list[str]:
    ids = []
    for entry in queue.list_queue():
        if entry.get("sender", "").lower() != login.lower():
            continue
        if only and entry.get("queue_name") != only:
            continue
        ids.append(entry["queue_id"])
    return ids
