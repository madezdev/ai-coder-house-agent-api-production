import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import Runtime, create_app
from app.models import TaskCreate
from app.worker import ResumeTask, StartTask
from tests.fakes import FakeRedis, InMemoryJobRepository, RecordingQueue


@pytest.mark.anyio
async def test_create_and_read_task() -> None:
    repository = InMemoryJobRepository()
    queue = RecordingQueue()
    runtime = Runtime(
        repository=repository,
        worker=queue,
        redis=FakeRedis(),
        settings=Settings(tracing_enabled=False),
    )
    app = create_app(runtime)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.post(
            "/tasks",
            json={"task": "Compará Argentina y Chile para energía renovable."},
        )
        assert response.status_code == 202
        accepted = response.json()
        assert accepted["status"] == "PENDING"
        assert response.headers["location"].endswith(accepted["job_id"])
        assert isinstance(queue.items[0], StartTask)

        status_response = await client.get(f"/tasks/{accepted['job_id']}")
        assert status_response.status_code == 200
        assert status_response.json()["task"].startswith("Compará")


@pytest.mark.anyio
async def test_approval_endpoint_resumes_waiting_task() -> None:
    repository = InMemoryJobRepository()
    queue = RecordingQueue()
    request = TaskCreate(task="Compará Argentina y Chile y publicá el resultado.")
    await repository.create("job-1", request)
    await repository.mark_running("job-1")
    await repository.mark_waiting("job-1", {"question": "Approve?"})
    runtime = Runtime(
        repository=repository,
        worker=queue,
        redis=FakeRedis(),
        settings=Settings(tracing_enabled=False),
    )
    app = create_app(runtime)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.post(
            "/tasks/job-1/approve",
            json={"approved": True, "note": "Reviewed"},
        )

    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"
    assert isinstance(queue.items[0], ResumeTask)


@pytest.mark.anyio
async def test_approval_conflict_returns_409() -> None:
    repository = InMemoryJobRepository()
    queue = RecordingQueue()
    await repository.create(
        "job-2",
        TaskCreate(task="Compará Argentina y Chile para energía renovable."),
    )
    app = create_app(
        Runtime(
            repository=repository,
            worker=queue,
            redis=FakeRedis(),
            settings=Settings(tracing_enabled=False),
        )
    )

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.post(
            "/tasks/job-2/approve",
            json={"approved": True},
        )

    assert response.status_code == 409
