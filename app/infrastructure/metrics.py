"""Métricas a InfluxDB por lotes. Si InfluxDB falla se pierden métricas, nunca notificaciones."""
import asyncio
import logging
import time
from collections import deque

import httpx

logger = logging.getLogger(__name__)


class NullMetrics:
    def increment(self, name: str, **tags: str) -> None:
        pass

    def timing(self, name: str, seconds: float) -> None:
        pass

    def gauge(self, name: str, value: float) -> None:
        pass

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass


class InfluxMetrics:
    def __init__(self, client: httpx.AsyncClient, database: str, instance: str,
                 flush_seconds: float = 2, max_buffer: int = 10_000):
        self._client = client
        self._database = database
        self._instance = instance
        self._flush_seconds = flush_seconds
        self._buffer: deque[str] = deque(maxlen=max_buffer)
        self._last_timestamp = 0
        self._task: asyncio.Task | None = None
        self._database_ready = False

    def increment(self, name: str, **tags: str) -> None:
        self._add(name, 1, tags)

    def timing(self, name: str, seconds: float) -> None:
        self._add(name, seconds, {})

    def gauge(self, name: str, value: float) -> None:
        self._add(name, value, {})

    async def start(self) -> None:
        await self._create_database()
        self._task = asyncio.create_task(self._flush_periodically())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.flush()
        await self._client.aclose()

    async def flush(self) -> None:
        if not self._buffer:
            return
        lines = "\n".join(self._buffer)
        self._buffer.clear()
        if not self._database_ready:
            await self._create_database()
        await self._post("/write", params={"db": self._database}, content=lines)

    def _add(self, name: str, value: float, tags: dict[str, str]) -> None:
        # Dos puntos con las mismas etiquetas y hora se pisan: la hora ha de ser única.
        self._last_timestamp = max(time.time_ns(), self._last_timestamp + 1)
        labels = "".join(f",{key}={_escape(value_)}"
                         for key, value_ in sorted({**tags, "instance": self._instance}.items()))
        self._buffer.append(f"{name}{labels} value={value} {self._last_timestamp}")

    async def _flush_periodically(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            await self.flush()

    async def _create_database(self) -> None:
        self._database_ready = await self._post(
            "/query", params={"q": f'CREATE DATABASE "{self._database}"'})

    async def _post(self, url: str, **kwargs) -> bool:
        try:
            response = await self._client.post(url, timeout=2, **kwargs)
            response.raise_for_status()
            return True
        except httpx.HTTPError as error:
            logger.warning("metrics not sent: %s", type(error).__name__)
            return False


def _escape(value: str) -> str:
    return str(value).replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")
