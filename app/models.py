from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    DONE = "DONE"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


TERMINAL_STATUSES = {JobStatus.DONE, JobStatus.REJECTED, JobStatus.FAILED}


class TaskCreate(BaseModel):
    task: str = Field(min_length=10, max_length=4_000)
    force_approval: bool = False


class ApprovalDecision(BaseModel):
    approved: bool
    note: str | None = Field(default=None, max_length=1_000)


class TaskAccepted(BaseModel):
    job_id: str
    status: JobStatus
    status_url: str


class TaskRecord(BaseModel):
    job_id: str
    task: str
    force_approval: bool = False
    status: JobStatus
    created_at: datetime
    updated_at: datetime
    result: dict[str, Any] | None = None
    error: str | None = None
    approval_request: dict[str, Any] | None = None
    approval_note: str | None = None

    @classmethod
    def pending(cls, job_id: str, request: TaskCreate) -> "TaskRecord":
        now = datetime.now(UTC)
        return cls(
            job_id=job_id,
            task=request.task,
            force_approval=request.force_approval,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
        )


class HealthResponse(BaseModel):
    status: str
    redis: str
    tracing: str
    model_configured: bool
