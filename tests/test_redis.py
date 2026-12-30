"""Integración con un Redis real; se omiten si no hay ninguno escuchando."""
import asyncio
import os

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError

from domain.request import Request, Status
from infrastructure.redis_queue import RedisQueue
from infrastructure.redis_store import RedisStore
from services.ports import QueueFull

URL = os.getenv("REDIS_TEST_URL", "redis://127.0.0.1:16379/15")


def run(scenario, idle_ms=50):
    async def main():
        redis = Redis.from_url(URL, decode_responses=True)
        try:
            await redis.flushdb()
        except (RedisError, OSError):
            await redis.aclose()
            pytest.skip("no hay Redis de pruebas")
        try:
            queue = RedisQueue(redis, block_ms=20, idle_ms=idle_ms)
            await scenario(redis, RedisStore(redis, ttl_seconds=60, max_queue_length=2), queue)
        finally:
            await redis.aclose()

    asyncio.run(main())


def test_saves_and_reads_a_request():
    async def scenario(redis, store, queue):
        await store.save(Request(id="1", user_input="hola"))
        await store.save(Request(id="1", user_input="hola", status=Status.FAILED, failure_reason="x"))

        assert await store.get("1") == Request("1", "hola", Status.FAILED, "x")
        assert await store.get("no") is None
        assert 0 < await redis.ttl("request:1") <= 60

    run(scenario)


def test_enqueues_once_and_delivers_to_one_consumer():
    async def scenario(redis, store, queue):
        await store.save(Request(id="1", user_input="hola"))

        assert await store.enqueue_once("1") is True
        assert await store.enqueue_once("1") is False
        assert await store.enqueue_once("no") is False

        task = await queue.read("a")
        assert (task.request_id, task.delivery) == ("1", 1)
        assert await queue.read("b") is None
        assert await queue.depth() == (1, 1)

        await queue.ack(task)
        assert await redis.xlen("requests:stream") == 0

    run(scenario)


def test_rejects_new_work_when_the_queue_is_full():
    async def scenario(redis, store, _):
        for request_id in ("1", "2", "3"):
            await store.save(Request(id=request_id, user_input="hola"))
        await store.enqueue_once("1")
        await store.enqueue_once("2")

        with pytest.raises(QueueFull):
            await store.enqueue_once("3")
        assert await store.enqueue_once("1") is False  # repetir no cuenta como lleno
        assert await redis.xlen("requests:stream") == 2

    run(scenario)


def test_recovers_an_abandoned_task_unless_it_has_a_heartbeat():
    async def scenario(redis, store, queue):
        await store.save(Request(id="1", user_input="hola"))
        await store.enqueue_once("1")
        task = await queue.read("a")

        await asyncio.sleep(0.15)
        await queue.touch("a", task)
        assert await queue.claim_stale("b", 10) == []

        await asyncio.sleep(0.15)
        [recovered] = await queue.claim_stale("b", 10)
        assert (recovered.request_id, recovered.delivery) == ("1", 2)

    run(scenario, idle_ms=100)
