from typing import Any

import pytest
from opentelemetry import trace

from app.models import JobStatus, TaskCreate
from app.worker import StartTask, TaskWorker
from tests.fakes import InMemoryJobRepository


class FailingGraph:
    async def ainvoke(
        self,
        input: dict[str, Any],
        config: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        raise RuntimeError("model unavailable")


@pytest.mark.anyio
async def test_worker_marks_background_failure() -> None:
    repository = InMemoryJobRepository()
    request = TaskCreate(task="Compará Argentina y Chile para energía renovable.")
    await repository.create("failed-job", request)
    worker = TaskWorker(
        FailingGraph(),
        repository,
        trace.get_tracer("test"),
        worker_count=1,
        max_queue_size=10,
    )

    await worker._execute(StartTask("failed-job", request), worker_index=0)

    record = await repository.get("failed-job")
    assert record is not None
    assert record.status is JobStatus.FAILED
    assert record.error == "model unavailable"
