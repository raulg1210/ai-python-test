"""Trabajadores: sacan tareas de la cola, las procesan y las confirman."""
import asyncio
import contextlib
import logging
import os
import socket
from dataclasses import dataclass

from services.ports import Metrics, Task, TaskQueue
from services.processing import Processor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerSettings:
    concurrency: int
    heartbeat_seconds: float
    reclaim_every_seconds: float = 5
    monitor_every_seconds: float = 2
    # Menor que los 10 s que Docker concede antes de matar el proceso.
    shutdown_timeout_seconds: float = 8


class WorkerPool:
    def __init__(self, queue: TaskQueue, processor: Processor, metrics: Metrics, settings: WorkerSettings,
                 error_pause_seconds: float = 1):
        self._queue = queue
        self._processor = processor
        self._metrics = metrics
        self._settings = settings
        self._error_pause = error_pause_seconds
        self._name = f"{socket.gethostname()}-{os.getpid()}"
        self._tasks: list[asyncio.Task] = []
        self._stopping: asyncio.Event | None = None

    def start(self) -> None:
        self._stopping = asyncio.Event()
        self._tasks = [asyncio.create_task(self._consume(f"{self._name}-{n}"))
                       for n in range(self._settings.concurrency)]
        self._tasks.append(asyncio.create_task(self._reclaim(f"{self._name}-reclaim")))
        self._tasks.append(asyncio.create_task(self._monitor()))

    async def stop(self) -> None:
        """Deja de coger tareas y espera a las que están en marcha. Lo que no termine
        queda sin confirmar y se recupera después."""
        self._stopping.set()
        _, unfinished = await asyncio.wait(self._tasks, timeout=self._settings.shutdown_timeout_seconds)
        for task in unfinished:
            task.cancel()
        await asyncio.gather(*unfinished, return_exceptions=True)

    async def _consume(self, consumer: str) -> None:
        while not self._stopping.is_set():
            try:
                task = await self._queue.read(consumer)
                if task:
                    await self._handle(consumer, task)
            except Exception:
                logger.exception("queue unavailable")
                await self._pause(self._error_pause)

    async def _reclaim(self, consumer: str) -> None:
        while not self._stopping.is_set():
            try:
                stale = await self._queue.claim_stale(consumer, self._settings.concurrency)
                if stale:
                    logger.warning("recovered %d abandoned tasks", len(stale))
                for _ in stale:
                    self._metrics.increment("task_recovered")
                await asyncio.gather(*(self._handle(consumer, task) for task in stale))
            except Exception:
                logger.exception("could not recover abandoned tasks")
            await self._pause(self._settings.reclaim_every_seconds)

    async def _monitor(self) -> None:
        while not self._stopping.is_set():
            try:
                depth, pending = await self._queue.depth()
                self._metrics.gauge("queue_depth", depth)
                self._metrics.gauge("queue_pending", pending)
            except Exception:
                logger.warning("could not read the queue depth")
            await self._pause(self._settings.monitor_every_seconds)

    async def _handle(self, consumer: str, task: Task) -> None:
        heartbeat = asyncio.create_task(self._beat(consumer, task))
        try:
            await self._processor.process(task.request_id, task.delivery)
            await self._queue.ack(task)
        except Exception:
            # Sin confirmar: otro trabajador la recuperará.
            logger.exception("task left pending", extra={"request_id": task.request_id})
        finally:
            heartbeat.cancel()

    async def _beat(self, consumer: str, task: Task) -> None:
        while True:
            await asyncio.sleep(self._settings.heartbeat_seconds)
            try:
                await self._queue.touch(consumer, task)
            except Exception:
                logger.warning("heartbeat failed", extra={"request_id": task.request_id})

    async def _pause(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stopping.wait(), seconds)
