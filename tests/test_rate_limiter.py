import asyncio
import time

from infrastructure.rate_limiter import WindowRateLimiter


def test_waits_once_the_window_is_full():
    async def run():
        limiter = WindowRateLimiter("async+memory://", limit=3, window_seconds=1)
        started = time.monotonic()
        for _ in range(3):
            await limiter.acquire()
        burst = time.monotonic() - started
        await limiter.acquire()
        return burst, time.monotonic() - started

    burst, total = asyncio.run(run())

    assert burst < 0.2 and total >= 0.9
