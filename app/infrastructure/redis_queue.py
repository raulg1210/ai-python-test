"""Cola sobre Redis Streams con un grupo de consumidores."""
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from infrastructure.redis_keys import GROUP, STREAM
from services.ports import Task


class RedisQueue:
    def __init__(self, redis: Redis, idle_ms: int, block_ms: int = 1000):
        self._redis = redis
        self._block_ms = block_ms
        self._idle_ms = idle_ms

    async def read(self, consumer: str) -> Task | None:
        try:
            response = await self._redis.xreadgroup(GROUP, consumer, {STREAM: ">"},
                                                    count=1, block=self._block_ms)
        except ResponseError as error:
            await self._create_group_if_missing(error)
            return await self.read(consumer)
        if not response:
            return None
        [(entry_id, fields)] = response[0][1]
        return Task(entry_id, fields["id"])

    async def claim_stale(self, consumer: str, count: int) -> list[Task]:
        try:
            claimed = await self._redis.xautoclaim(STREAM, GROUP, consumer,
                                                   min_idle_time=self._idle_ms, count=count)
        except ResponseError as error:
            await self._create_group_if_missing(error)
            return []
        tasks = []
        for entry_id, fields in claimed[1]:
            pending = await self._redis.xpending_range(STREAM, GROUP, min=entry_id, max=entry_id, count=1)
            tasks.append(Task(entry_id, fields["id"], pending[0]["times_delivered"]))
        return tasks

    async def touch(self, consumer: str, task: Task) -> None:
        # JUSTID reinicia el tiempo de inactividad sin contar una entrega más.
        await self._redis.xclaim(STREAM, GROUP, consumer, min_idle_time=0,
                                 message_ids=[task.entry_id], justid=True)

    async def ack(self, task: Task) -> None:
        async with self._redis.pipeline(transaction=True) as pipeline:
            pipeline.xack(STREAM, GROUP, task.entry_id)
            pipeline.xdel(STREAM, task.entry_id)
            await pipeline.execute()

    async def depth(self) -> tuple[int, int]:
        # Al confirmar se borra la entrada, así que la longitud es lo que queda por hacer.
        length = await self._redis.xlen(STREAM)
        try:
            pending = (await self._redis.xpending(STREAM, GROUP))["pending"]
        except ResponseError as error:
            await self._create_group_if_missing(error)
            pending = 0
        return length, pending

    async def _create_group_if_missing(self, error: ResponseError) -> None:
        if "NOGROUP" not in str(error):
            raise error
        try:
            await self._redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except ResponseError as exists:
            if "BUSYGROUP" not in str(exists):
                raise
