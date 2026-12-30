from redis.asyncio import Redis

from domain.request import Request, Status
from infrastructure.redis_keys import STREAM, request_key
from services.ports import QueueFull

# Marcar y encolar en un solo paso: ni se pierde la tarea ni se encola dos veces.
_ENQUEUE_ONCE = """
if redis.call('EXISTS', KEYS[1]) == 0 then return 0 end
if redis.call('HEXISTS', KEYS[1], 'enqueued') == 1 then return 0 end
if redis.call('XLEN', KEYS[2]) >= tonumber(ARGV[2]) then return -1 end
redis.call('HSET', KEYS[1], 'enqueued', '1')
redis.call('XADD', KEYS[2], '*', 'id', ARGV[1])
return 1
"""


class RedisStore:
    def __init__(self, redis: Redis, ttl_seconds: int, max_queue_length: int):
        self._redis = redis
        self._ttl = ttl_seconds
        self._max_queue_length = max_queue_length
        self._enqueue = redis.register_script(_ENQUEUE_ONCE)

    async def get(self, request_id: str) -> Request | None:
        data = await self._redis.hgetall(request_key(request_id))
        if not data:
            return None
        return Request(request_id, data["user_input"], Status(data["status"]),
                       data.get("failure_reason") or None)

    async def save(self, request: Request) -> None:
        key = request_key(request.id)
        async with self._redis.pipeline(transaction=True) as pipeline:
            pipeline.hset(key, mapping={"user_input": request.user_input, "status": request.status.value,
                                        "failure_reason": request.failure_reason or ""})
            pipeline.expire(key, self._ttl)
            await pipeline.execute()

    async def enqueue_once(self, request_id: str) -> bool:
        outcome = await self._enqueue(keys=[request_key(request_id), STREAM],
                                      args=[request_id, self._max_queue_length])
        if outcome == -1:
            raise QueueFull
        return outcome == 1
