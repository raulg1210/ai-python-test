import asyncio

import pytest

from domain.request import Request, Status
from fakes import FakeStore
from services.requests import RequestNotFound, RequestService


def test_creates_a_queued_request_with_a_unique_id():
    store = FakeStore()
    service = RequestService(store)

    first = asyncio.run(service.create("hola"))
    second = asyncio.run(service.create("hola"))

    assert first.status is Status.QUEUED and first.id != second.id
    assert asyncio.run(service.get(first.id)).user_input == "hola"


def test_submitting_twice_enqueues_once():
    store = FakeStore(Request(id="1", user_input="hola"))
    service = RequestService(store)

    asyncio.run(service.submit("1"))
    asyncio.run(service.submit("1"))

    assert store.queue == ["1"]


@pytest.mark.parametrize("status", [Status.SENT, Status.FAILED])
def test_does_not_enqueue_a_finished_request(status):
    store = FakeStore(Request(id="1", user_input="hola", status=status))

    asyncio.run(RequestService(store).submit("1"))

    assert store.queue == []


@pytest.mark.parametrize("action", ["get", "submit"])
def test_unknown_id(action):
    with pytest.raises(RequestNotFound):
        asyncio.run(getattr(RequestService(FakeStore()), action)("nope"))
