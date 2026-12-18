import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.messages import HumanMessage
from langgraph.types import Command
from opentelemetry import trace
from opentelemetry.trace import SpanKind, Tracer

from app.models import ApprovalDecision, JobStatus, TaskCreate
from app.repository import JobStore


class CompiledGraph(Protocol):
    async def ainvoke(
        self,
        input: dict[str, Any] | Command,
        config: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class StartTask:
    job_id: str
    request: TaskCreate


@dataclass(frozen=True, slots=True)
class ResumeTask:
    job_id: str
    decision: ApprovalDecision


QueueItem = StartTask | ResumeTask


class TaskQueueFullError(RuntimeError):
    pass


def _public_result(result: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "final_answer",
        "analysis",
        "evidence",
        "contributions",
        "routing_history",
        "approval_status",
        "approval_note",
    }
    return {key: value for key, value in result.items() if key in allowed}


class TaskWorker:
    def __init__(
        self,
        graph: CompiledGraph,
        repository: JobStore,
        tracer: Tracer,
        *,
        worker_count: int,
        max_queue_size: int,
    ) -> None:
        self._graph = graph
        self._repository = repository
        self._tracer = tracer
        self._worker_count = worker_count
        self._queue: asyncio.Queue[QueueItem] = asyncio.Queue(maxsize=max_queue_size)
        self._tasks: list[asyncio.Task[None]] = []

    async def start(self) -> None:
        if self._tasks:
            return
        self._tasks = [
            asyncio.create_task(self._run(index), name=f"task-worker-{index}")
            for index in range(self._worker_count)
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def submit(self, item: QueueItem) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull as exc:
            raise TaskQueueFullError("Task queue is full") from exc

    async def _run(self, worker_index: int) -> None:
        while True:
            item = await self._queue.get()
            try:
                await self._execute(item, worker_index)
            finally:
                self._queue.task_done()

    async def _execute(self, item: QueueItem, worker_index: int) -> None:
        with self._tracer.start_as_current_span(
            "task.execute",
            kind=SpanKind.CONSUMER,
            attributes={
                "openinference.span.kind": "CHAIN",
                "job.id": item.job_id,
                "worker.index": worker_index,
                "task.operation": "resume" if isinstance(item, ResumeTask) else "start",
            },
        ) as span:
            try:
                await self._repository.mark_running(item.job_id)
                config = {
                    "configurable": {"thread_id": item.job_id},
                    "metadata": {"job_id": item.job_id},
                }
                if isinstance(item, StartTask):
                    graph_input: dict[str, Any] | Command = {
                        "task": item.request.task,
                        "force_approval": item.request.force_approval,
                        "messages": [HumanMessage(content=item.request.task)],
                        "contributions": [],
                        "routing_history": [],
                    }
                else:
                    graph_input = Command(resume=item.decision.model_dump())

                result = await self._graph.ainvoke(graph_input, config=config)
                interrupts = result.get("__interrupt__", ())
                if interrupts:
                    request = interrupts[0].value
                    await self._repository.mark_waiting(item.job_id, request)
                    span.set_attribute("task.outcome", JobStatus.WAITING_APPROVAL.value)
                    span.set_status(trace.Status(trace.StatusCode.OK))
                    return

                if result.get("approval_status") == "rejected":
                    await self._repository.mark_rejected(
                        item.job_id,
                        result.get("approval_note"),
                    )
                    span.set_attribute("task.outcome", JobStatus.REJECTED.value)
                    span.set_status(trace.Status(trace.StatusCode.OK))
                    return

                await self._repository.mark_done(item.job_id, _public_result(result))
                span.set_attribute("task.outcome", JobStatus.DONE.value)
                span.set_status(trace.Status(trace.StatusCode.OK))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
                await self._repository.mark_failed(item.job_id, str(exc))
