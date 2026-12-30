"""Parámetros del servicio; todos se pueden cambiar con variables de entorno."""
import os
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Settings:
    redis_url: str = "redis://redis:6379/0"
    provider_url: str = "http://localhost:3001"
    provider_api_key: str = "test-dev-2026"
    region: str = "ES"
    workers: int = 20
    ai_attempts: int = 3
    notify_attempts: int = 3
    max_deliveries: int = 3
    backoff_seconds: float = 0.5
    ai_timeout_seconds: float = 5
    notify_timeout_seconds: float = 2
    # El proveedor admite 50 cada 10 s; se deja margen por el desfase entre relojes.
    rate_limit: int = 48
    rate_window_seconds: int = 10
    heartbeat_seconds: float = 5
    abandoned_after_seconds: float = 20
    request_ttl_seconds: int = 86_400
    max_queue_length: int = 100_000
    log_level: str = "INFO"
    # Vacío desactiva las métricas.
    influx_url: str = "http://influxdb:8086"
    influx_database: str = "notifications"
    metrics_flush_seconds: float = 2

    def __post_init__(self):
        if self.heartbeat_seconds >= self.abandoned_after_seconds:
            raise ValueError("heartbeat_seconds debe ser menor que abandoned_after_seconds: "
                             "si no, una tarea en marcha se daría por abandonada y se enviaría dos veces")

    @classmethod
    def from_env(cls) -> "Settings":
        """Cada campo se lee de la variable con su nombre en mayúsculas."""
        return cls(**{f.name: f.type(os.environ[f.name.upper()])
                      for f in fields(cls) if f.name.upper() in os.environ})
