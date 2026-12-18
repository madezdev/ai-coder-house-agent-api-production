import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.graph import build_graph
from app.models import (
    ApprovalDecision,
    HealthResponse,
    TaskAccepted,
    TaskCreate,
    TaskRecord,
)
from app.observability import Observability, configure_observability
from app.repository import (
    JobConflictError,
    JobNotFoundError,
    JobStore,
    RedisJobRepository,
)
from app.worker import ResumeTask, StartTask, TaskQueueFullError, TaskWorker


class Queue(Protocol):
    def submit(self, item: StartTask | ResumeTask) -> None: ...


class RedisHealth(Protocol):
    async def ping(self) -> bool: ...


@dataclass(slots=True)
class Runtime:
    repository: JobStore
    worker: Queue
    redis: RedisHealth
    settings: Settings


@asynccontextmanager
async def production_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    observability: Observability = configure_observability(settings)
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    await redis_client.ping()

    async with AsyncRedisSaver.from_conn_string(settings.redis_url) as checkpointer:
        await checkpointer.asetup()
        repository = RedisJobRepository(redis_client, settings.job_ttl_seconds)
        graph = build_graph(checkpointer, settings)
        worker = TaskWorker(
            graph,
            repository,
            observability.tracer,
            worker_count=settings.worker_count,
            max_queue_size=settings.max_queue_size,
        )
        await worker.start()
        app.state.runtime = Runtime(repository, worker, redis_client, settings)
        try:
            yield
        finally:
            await worker.stop()
            await redis_client.aclose()
            await asyncio.to_thread(observability.shutdown)


def create_app(runtime: Runtime | None = None) -> FastAPI:
    if runtime is None:
        lifespan = production_lifespan
    else:

        @asynccontextmanager
        async def provided_lifespan(app: FastAPI) -> AsyncIterator[None]:
            app.state.runtime = runtime
            yield

        lifespan = provided_lifespan

    app = FastAPI(
        title="Multi-Agent Production API",
        version="1.0.0",
        description=(
            "Asynchronous task API with Redis persistence, LangGraph checkpoints, "
            "Phoenix tracing and human approval."
        ),
        lifespan=lifespan,
    )

    def get_runtime(request: Request) -> Runtime:
        return request.app.state.runtime

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {"service": "multi-agent-production-api", "docs": "/docs"}

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        current = get_runtime(request)
        try:
            redis_ok = bool(await current.redis.ping())
        except Exception:
            redis_ok = False
        return HealthResponse(
            status="ok" if redis_ok else "degraded",
            redis="connected" if redis_ok else "unavailable",
            tracing="enabled" if current.settings.tracing_enabled else "disabled",
            model_configured=current.settings.openai_api_key is not None,
        )

    @app.post(
        "/tasks",
        response_model=TaskAccepted,
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def create_task(
        payload: TaskCreate,
        request: Request,
        response: Response,
    ) -> TaskAccepted:
        current = get_runtime(request)
        job_id = str(uuid4())
        record = await current.repository.create(job_id, payload)
        try:
            current.worker.submit(StartTask(job_id, payload))
        except TaskQueueFullError as exc:
            await current.repository.mark_failed(job_id, str(exc))
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

        status_url = str(request.url_for("get_task", job_id=job_id))
        response.headers["Location"] = status_url
        return TaskAccepted(job_id=job_id, status=record.status, status_url=status_url)

    @app.get("/tasks/{job_id}", response_model=TaskRecord, name="get_task")
    async def get_task(job_id: str, request: Request) -> TaskRecord:
        record = await get_runtime(request).repository.get(job_id)
        if record is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
        return record

    @app.post(
        "/tasks/{job_id}/approve",
        response_model=TaskAccepted,
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def approve_task(
        job_id: str,
        decision: ApprovalDecision,
        request: Request,
    ) -> TaskAccepted:
        current = get_runtime(request)
        try:
            record = await current.repository.submit_approval(job_id, decision)
            current.worker.submit(ResumeTask(job_id, decision))
        except JobNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found") from exc
        except JobConflictError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except TaskQueueFullError as exc:
            await current.repository.mark_failed(job_id, str(exc))
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

        status_url = str(request.url_for("get_task", job_id=job_id))
        return TaskAccepted(job_id=job_id, status=record.status, status_url=status_url)

    return app


app = create_app()
