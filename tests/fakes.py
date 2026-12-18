from typing import Any

from app.models import ApprovalDecision, JobStatus, TaskCreate, TaskRecord
from app.repository import JobConflictError


class InMemoryJobRepository:
    def __init__(self) -> None:
        self.records: dict[str, TaskRecord] = {}

    async def create(self, job_id: str, request: TaskCreate) -> TaskRecord:
        record = TaskRecord.pending(job_id, request)
        self.records[job_id] = record
        return record

    async def get(self, job_id: str) -> TaskRecord | None:
        return self.records.get(job_id)

    async def mark_running(self, job_id: str) -> None:
        record = self.records[job_id]
        self.records[job_id] = record.model_copy(update={"status": JobStatus.RUNNING})

    async def mark_waiting(self, job_id: str, request: dict[str, Any]) -> None:
        record = self.records[job_id]
        self.records[job_id] = record.model_copy(
            update={
                "status": JobStatus.WAITING_APPROVAL,
                "approval_request": request,
            }
        )

    async def mark_done(self, job_id: str, result: dict[str, Any]) -> None:
        record = self.records[job_id]
        self.records[job_id] = record.model_copy(
            update={"status": JobStatus.DONE, "result": result}
        )

    async def mark_rejected(self, job_id: str, note: str | None) -> None:
        record = self.records[job_id]
        self.records[job_id] = record.model_copy(
            update={"status": JobStatus.REJECTED, "approval_note": note}
        )

    async def mark_failed(self, job_id: str, error: str) -> None:
        record = self.records[job_id]
        self.records[job_id] = record.model_copy(
            update={"status": JobStatus.FAILED, "error": error}
        )

    async def submit_approval(
        self,
        job_id: str,
        decision: ApprovalDecision,
    ) -> TaskRecord:
        record = self.records[job_id]
        if record.status is not JobStatus.WAITING_APPROVAL:
            raise JobConflictError("Task is not waiting for approval")
        updated = record.model_copy(
            update={"status": JobStatus.PENDING, "approval_note": decision.note}
        )
        self.records[job_id] = updated
        return updated


class FakeRedis:
    async def ping(self) -> bool:
        return True


class RecordingQueue:
    def __init__(self) -> None:
        self.items: list[Any] = []

    def submit(self, item: Any) -> None:
        self.items.append(item)
