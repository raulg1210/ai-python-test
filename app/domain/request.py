"""Una petición y los cambios de estado permitidos."""
from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    SENT = "sent"
    FAILED = "failed"


class InvalidTransition(Exception):
    pass


@dataclass
class Request:
    id: str
    user_input: str
    status: Status = Status.QUEUED
    failure_reason: str | None = None

    @property
    def finished(self) -> bool:
        return self.status in (Status.SENT, Status.FAILED)

    def start(self) -> None:
        # Desde PROCESSING también: es una tarea recuperada de un trabajador caído.
        self._move(Status.PROCESSING, allowed=(Status.QUEUED, Status.PROCESSING))

    def mark_sent(self) -> None:
        self._move(Status.SENT, allowed=(Status.PROCESSING,))

    def mark_failed(self, reason: str) -> None:
        self._move(Status.FAILED, allowed=(Status.QUEUED, Status.PROCESSING))
        self.failure_reason = reason

    def _move(self, target: Status, allowed: tuple[Status, ...]) -> None:
        if self.status not in allowed:
            raise InvalidTransition(f"{self.status.value} -> {target.value}")
        self.status = target
