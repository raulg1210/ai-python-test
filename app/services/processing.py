"""Flujo de una petición: preguntar a la IA, validar y enviar."""
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from domain.extraction import InvalidAIResponse, Notification, parse_ai_response
from domain.phones import prepare_text_for_ai
from domain.request import Request
from services.ports import (AIClient, Metrics, Notifier, PermanentError, RateLimiter,
                            RequestStore, TransientError)
from services.prompt import SYSTEM_PROMPT

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class ProcessingSettings:
    region: str
    ai_attempts: int
    notify_attempts: int
    max_deliveries: int
    backoff_seconds: float


class Processor:
    def __init__(self, store: RequestStore, ai: AIClient, notifier: Notifier,
                 limiter: RateLimiter, metrics: Metrics, settings: ProcessingSettings):
        self._store = store
        self._ai = ai
        self._notifier = notifier
        self._limiter = limiter
        self._metrics = metrics
        self._settings = settings

    async def process(self, request_id: str, delivery: int = 1) -> None:
        """Al volver, la tarea se puede confirmar. Un error inesperado se propaga
        para que quede pendiente y se recupere."""
        request = await self._store.get(request_id)
        if request is None or request.finished:
            return
        if delivery >= self._settings.max_deliveries:
            await self._fail(request, "max_deliveries")
            return

        request.start()
        await self._store.save(request)
        try:
            notification = await self._retry("ai", self._settings.ai_attempts,
                                             lambda: self._extract(request))
            await self._retry("notify", self._settings.notify_attempts,
                              lambda: self._send(notification, request.id))
        except InvalidAIResponse as error:
            await self._fail(request, error.reason)
        except (TransientError, PermanentError) as error:
            await self._fail(request, str(error))
        else:
            request.mark_sent()
            await self._store.save(request)
            self._metrics.increment("request_finished", status="sent")
            logger.info("request sent", extra={"request_id": request.id})

    async def _extract(self, request: Request) -> Notification:
        text = prepare_text_for_ai(request.user_input, self._settings.region)
        started = time.monotonic()
        self._metrics.increment("ai_call")
        content = await self._ai.extract(SYSTEM_PROMPT, text)
        self._metrics.timing("ai", time.monotonic() - started)
        try:
            return parse_ai_response(content, request.user_input, self._settings.region)
        except InvalidAIResponse as error:
            self._metrics.increment("ai_rejected", reason=error.reason)
            raise

    async def _send(self, notification: Notification, request_id: str) -> None:
        # Cada intento pide hueco: el proveedor también cuenta los reintentos.
        started = time.monotonic()
        await self._limiter.acquire()
        self._metrics.timing("rate_limit_wait", time.monotonic() - started)
        started = time.monotonic()
        await self._notifier.send(notification, trace_id=request_id)
        self._metrics.timing("notify", time.monotonic() - started)

    async def _retry(self, target: str, attempts: int, operation: Callable[[], Awaitable[T]]) -> T:
        retrying = AsyncRetrying(
            stop=stop_after_attempt(attempts),
            wait=wait_exponential_jitter(initial=self._settings.backoff_seconds,
                                         jitter=self._settings.backoff_seconds),
            retry=retry_if_exception_type((TransientError, InvalidAIResponse)),
            before_sleep=lambda _: self._metrics.increment("retry", target=target),
            reraise=True,
        )
        return await retrying(operation)

    async def _fail(self, request: Request, reason: str) -> None:
        request.mark_failed(reason)
        await self._store.save(request)
        self._metrics.increment("request_finished", status="failed", reason=reason)
        logger.warning("request failed: %s", reason, extra={"request_id": request.id})
