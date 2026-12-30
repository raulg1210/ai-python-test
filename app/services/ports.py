"""Lo que la lógica necesita del exterior. Los adaptadores viven en infrastructure/."""
from dataclasses import dataclass
from typing import Protocol

from domain.extraction import Notification
from domain.request import Request


class TransientError(Exception):
    """Fallo que puede resolverse solo: 429, 5xx, conexión o tiempo agotado."""


class PermanentError(Exception):
    """Fallo que se repetiría igual: 401, 422."""


class QueueFull(Exception):
    """La cola ha llegado a su tope: es mejor rechazar que aceptar sin límite."""


@dataclass(frozen=True)
class Task:
    entry_id: str
    request_id: str
    delivery: int = 1


class TaskQueue(Protocol):
    async def read(self, consumer: str) -> Task | None:
        """Espera un rato por una tarea nueva."""

    async def claim_stale(self, consumer: str, count: int) -> list[Task]:
        """Se queda con tareas cuyo trabajador dejó de dar señales."""

    async def touch(self, consumer: str, task: Task) -> None:
        """Latido: la tarea sigue en marcha."""

    async def ack(self, task: Task) -> None: ...

    async def depth(self) -> tuple[int, int]:
        """Tareas sin terminar y, de ellas, las que tiene un trabajador."""


class RequestStore(Protocol):
    async def get(self, request_id: str) -> Request | None: ...

    async def save(self, request: Request) -> None: ...

    async def enqueue_once(self, request_id: str) -> bool:
        """Marca y encola en una sola operación; False si ya estaba encolada.
        Lanza QueueFull si no cabe."""


class AIClient(Protocol):
    async def extract(self, system_prompt: str, user_text: str) -> str: ...


class Notifier(Protocol):
    async def send(self, notification: Notification, trace_id: str) -> None: ...


class RateLimiter(Protocol):
    async def acquire(self) -> None:
        """Espera hasta que haya hueco para un envío."""


class Metrics(Protocol):
    def increment(self, name: str, **tags: str) -> None: ...

    def timing(self, name: str, seconds: float) -> None: ...

    def gauge(self, name: str, value: float) -> None: ...
