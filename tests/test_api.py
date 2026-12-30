import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from api.routes import get_service
from domain.request import Request, Status
from fakes import FakeStore
from main import app
from services.ports import QueueFull
from services.requests import RequestService


@pytest.fixture
def store():
    store = FakeStore(Request(id="done", user_input="x", status=Status.SENT))
    app.dependency_overrides[get_service] = lambda: RequestService(store)
    yield store
    app.dependency_overrides.clear()


client = TestClient(app, raise_server_exceptions=False)


def test_full_contract(store):
    created = client.post("/v1/requests", json={"user_input": "hola"})
    assert created.status_code == 201
    request_id = created.json()["id"]

    processed = client.post(f"/v1/requests/{request_id}/process")
    assert processed.status_code == 202
    assert store.queue == [request_id]

    status = client.get(f"/v1/requests/{request_id}")
    assert (status.status_code, status.json()) == (200, {"id": request_id, "status": "queued"})


def test_processing_a_finished_request_is_harmless(store):
    response = client.post("/v1/requests/done/process")

    assert response.status_code == 200 and response.json()["status"] == "sent"
    assert store.queue == []


@pytest.mark.parametrize("method, url", [("get", "/v1/requests/no"), ("post", "/v1/requests/no/process")])
def test_unknown_id_is_404(store, method, url):
    assert getattr(client, method)(url).status_code == 404


@pytest.mark.parametrize("body", [{}, {"user_input": ""}, {"user_input": "a" * 2001}])
def test_rejects_a_bad_body(store, body):
    assert client.post("/v1/requests", json=body).status_code == 422


def test_redis_down_is_503(store):
    async def broken(request_id):
        raise RedisConnectionError("down")

    store.get = broken

    assert client.get("/v1/requests/done").status_code == 503


def test_full_queue_is_503(store):
    async def full(_):
        raise QueueFull

    store.enqueue_once = full
    created = client.post("/v1/requests", json={"user_input": "hola"}).json()

    assert client.post(f"/v1/requests/{created['id']}/process").status_code == 503
