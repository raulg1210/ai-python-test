"""Ventana deslizante, compartida entre copias de la app a través de Redis."""
import asyncio
import time

from limits import RateLimitItemPerSecond
from limits.aio.strategies import MovingWindowRateLimiter
from limits.storage import storage_from_string


class WindowRateLimiter:
    def __init__(self, storage_uri: str, limit: int, window_seconds: int, key: str = "notify"):
        options = {"implementation": "redispy"} if "redis" in storage_uri else {}
        self._window = MovingWindowRateLimiter(storage_from_string(storage_uri, **options))
        self._item = RateLimitItemPerSecond(limit, window_seconds)
        self._key = key

    async def acquire(self) -> None:
        while not await self._window.hit(self._item, self._key):
            stats = await self._window.get_window_stats(self._item, self._key)
            await asyncio.sleep(min(max(stats.reset_time - time.time(), 0.05), 1))
