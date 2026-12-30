import asyncio
import json

import httpx
import pytest

from domain.extraction import Notification
from infrastructure.provider_client import ProviderAI, ProviderNotifier
from services.ports import PermanentError, TransientError

NOTIFICATION = Notification(to="a@b.com", message="hola", type="email")
CHAT = {"choices": [{"message": {"role": "assistant", "content": "texto"}}]}


def call(handler, operation):
    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://provider") as client:
            return await operation(client)

    return asyncio.run(run())


def extract(client):
    return ProviderAI(client, timeout=5).extract("sistema", "usuario")


def send(client):
    return ProviderNotifier(client, timeout=2).send(NOTIFICATION, trace_id="abc")


def test_asks_the_ai_with_system_and_user_messages():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json=CHAT)

    assert call(handler, extract) == "texto"
    assert seen == [("/v1/ai/extract", {"messages": [
        {"role": "system", "content": "sistema"}, {"role": "user", "content": "usuario"}]})]


def test_sends_the_notification_with_its_trace_id():
    seen = []

    def handler(request):
        seen.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"status": "delivered", "provider_id": "p-1"})

    call(handler, send)

    assert seen == [("http://provider/v1/notify?trace_id=abc",
                     {"to": "a@b.com", "message": "hola", "type": "email"})]


@pytest.mark.parametrize("operation", [extract, send])
@pytest.mark.parametrize("status, error", [
    (429, TransientError), (500, TransientError), (503, TransientError),
    (401, PermanentError), (422, PermanentError),
])
def test_classifies_http_errors(operation, status, error):
    with pytest.raises(error, match=f"http_{status}"):
        call(lambda request: httpx.Response(status), operation)


@pytest.mark.parametrize("failure, reason", [
    (httpx.ReadTimeout("slow"), "timeout"), (httpx.ConnectError("no"), "connection")])
def test_network_failures_are_transient(failure, reason):
    def handler(request):
        raise failure

    with pytest.raises(TransientError, match=reason):
        call(handler, send)


@pytest.mark.parametrize("body", [b"<html>", b"{}", b'{"choices": []}'])
def test_a_malformed_ai_answer_is_transient(body):
    with pytest.raises(TransientError, match="bad_response"):
        call(lambda request: httpx.Response(200, content=body), extract)
