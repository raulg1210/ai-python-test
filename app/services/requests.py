from uuid import uuid4

from domain.request import Request
from services.ports import RequestStore


class RequestNotFound(Exception):
    pass


class RequestService:
    def __init__(self, store: RequestStore):
        self._store = store

    async def create(self, user_input: str) -> Request:
        request = Request(id=uuid4().hex, user_input=user_input)
        await self._store.save(request)
        return request

    async def get(self, request_id: str) -> Request:
        request = await self._store.get(request_id)
        if request is None:
            raise RequestNotFound(request_id)
        return request

    async def submit(self, request_id: str) -> Request:
        request = await self.get(request_id)
        if not request.finished:
            await self._store.enqueue_once(request_id)
        return request
