"""Arranque: crea las piezas y las conecta."""
import os
import socket
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from redis.asyncio import BlockingConnectionPool, Redis
from redis.exceptions import RedisError

from api.routes import router
from config import Settings
from infrastructure.logs import setup_logging
from infrastructure.metrics import InfluxMetrics, NullMetrics
from infrastructure.provider_client import ProviderAI, ProviderNotifier
from infrastructure.rate_limiter import WindowRateLimiter
from infrastructure.redis_queue import RedisQueue
from infrastructure.redis_store import RedisStore
from services.ports import QueueFull
from services.processing import ProcessingSettings, Processor
from services.requests import RequestNotFound, RequestService
from services.worker import WorkerPool, WorkerSettings


def build_metrics(settings: Settings) -> InfluxMetrics | NullMetrics:
    if not settings.influx_url:
        return NullMetrics()
    return InfluxMetrics(httpx.AsyncClient(base_url=settings.influx_url), settings.influx_database,
                         instance=f"{socket.gethostname()}-{os.getpid()}",
                         flush_seconds=settings.metrics_flush_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings.from_env()
    setup_logging(settings.log_level)
    # Cada trabajador ocupa una conexión mientras espera tarea; el resto es para la API.
    redis = Redis.from_pool(BlockingConnectionPool.from_url(
        settings.redis_url, max_connections=settings.workers * 2 + 50, decode_responses=True))
    http = httpx.AsyncClient(base_url=settings.provider_url,
                             headers={"X-API-Key": settings.provider_api_key})
    store = RedisStore(redis, settings.request_ttl_seconds, settings.max_queue_length)
    metrics = build_metrics(settings)
    processor = Processor(
        store,
        ProviderAI(http, settings.ai_timeout_seconds),
        ProviderNotifier(http, settings.notify_timeout_seconds),
        WindowRateLimiter(f"async+{settings.redis_url}", settings.rate_limit, settings.rate_window_seconds),
        metrics,
        ProcessingSettings(
            region=settings.region, ai_attempts=settings.ai_attempts,
            notify_attempts=settings.notify_attempts, max_deliveries=settings.max_deliveries,
            backoff_seconds=settings.backoff_seconds),
    )
    pool = WorkerPool(
        RedisQueue(redis, idle_ms=int(settings.abandoned_after_seconds * 1000)),
        processor,
        metrics,
        WorkerSettings(concurrency=settings.workers, heartbeat_seconds=settings.heartbeat_seconds),
    )
    app.state.service = RequestService(store)
    await metrics.start()
    pool.start()
    try:
        yield
    finally:
        await pool.stop()
        await metrics.stop()
        await http.aclose()
        await redis.aclose()


app = FastAPI(title="Notification Service", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(RequestNotFound)
async def not_found(request, error):
    return JSONResponse({"detail": "Request not found"}, status_code=404)


@app.exception_handler(RedisError)
async def storage_down(request, error):
    return JSONResponse({"detail": "Service temporarily unavailable"}, status_code=503)


@app.exception_handler(QueueFull)
async def queue_full(request, error):
    return JSONResponse({"detail": "Too many pending requests"}, status_code=503)
