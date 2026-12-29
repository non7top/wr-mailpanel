import json

import httpx
import pytest

from relayd.controld.controller.queue import QueueError, RemotePostfixQueue


def client(handler, **kwargs):
    return RemotePostfixQueue("http://rpc", transport=httpx.MockTransport(handler), **kwargs)


def test_list_and_actions_use_the_rpc_contract_in_batches():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers.get("authorization"),
                     json.loads(request.content) if request.content else None))
        return httpx.Response(200, json=[] if request.method == "GET" else {"changed": True, "count": 1})

    queue = client(handler, token="secret")
    assert queue.list_queue() == []
    queue.release([f"Q{n}" for n in range(101)])
    queue.hold([])
    assert seen[0] == ("GET", "/v1/queue", "Bearer secret", None)
    assert [(path, len(body["queue_ids"])) for _, path, _, body in seen[1:]] == [
        ("/v1/queue/release", 100), ("/v1/queue/release", 1)]


@pytest.mark.parametrize("response", [httpx.Response(502, json={"detail": "x"}), httpx.Response(200, text="junk")])
def test_failures_raise_instead_of_looking_like_an_empty_queue(response):
    with pytest.raises(QueueError):
        client(lambda request: response).list_queue()
