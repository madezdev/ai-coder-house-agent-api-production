import json
from datetime import UTC, datetime
from typing import Any, Protocol

from redis.asyncio import Redis
from redis.exceptions import WatchError

from app.models import ApprovalDecision, JobStatus, TaskCreate, TaskRecord


class JobNotFoundError(LookupError):
    pass


class JobConflictError(RuntimeError):
    pass


class JobStore(Protocol):
    async def create(self, job_id: str, request: TaskCreate) -> TaskRecord: ...

    async def get(self, job_id: str) -> TaskRecord | None: ...

    async def mark_running(self, job_id: str) -> None: ...

    async def mark_waiting(self, job_id: str, request: dict[str, Any]) -> None: ...

    async def mark_done(self, job_id: str, result: dict[str, Any]) -> None: ...

    async def mark_rejected(self, job_id: str, note: str | None) -> None: ...

    async def mark_failed(self, job_id: str, error: str) -> None: ...

    async def submit_approval(
        self,
        job_id: str,
        decision: ApprovalDecision,
    ) -> TaskRecord: ...


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _serialize(record: TaskRecord) -> dict[str, str]:
    return {
        "job_id": record.job_id,
        "task": record.task,
        "force_approval": "1" if record.force_approval else "0",
        "status": record.status.value,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "result": json.dumps(record.result, ensure_ascii=False) if record.result else "",
        "error": record.error or "",
        "approval_request": (
            json.dumps(record.approval_request, ensure_ascii=False)
            if record.approval_request
            else ""
        ),
        "approval_note": record.approval_note or "",
    }


def _deserialize(values: dict[str, str]) -> TaskRecord:
    return TaskRecord(
        job_id=values["job_id"],
        task=values["task"],
        force_approval=values.get("force_approval") == "1",
        status=JobStatus(values["status"]),
        created_at=values["created_at"],
        updated_at=values["updated_at"],
        result=json.loads(values["result"]) if values.get("result") else None,
        error=values.get("error") or None,
        approval_request=(
            json.loads(values["approval_request"]) if values.get("approval_request") else None
        ),
        approval_note=values.get("approval_note") or None,
    )


class RedisJobRepository:
    def __init__(self, client: Redis, ttl_seconds: int) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _key(job_id: str) -> str:
        return f"jobs:{job_id}"

    async def create(self, job_id: str, request: TaskCreate) -> TaskRecord:
        record = TaskRecord.pending(job_id, request)
        key = self._key(job_id)
        async with self._client.pipeline(transaction=True) as pipe:
            pipe.hset(key, mapping=_serialize(record))
            pipe.expire(key, self._ttl_seconds)
            await pipe.execute()
        return record

    async def get(self, job_id: str) -> TaskRecord | None:
        values = await self._client.hgetall(self._key(job_id))
        return _deserialize(values) if values else None

    async def _transition(
        self,
        job_id: str,
        expected: set[JobStatus],
        status: JobStatus,
        **updates: str,
    ) -> None:
        key = self._key(job_id)
        for _ in range(3):
            async with self._client.pipeline(transaction=True) as pipe:
                try:
                    await pipe.watch(key)
                    current = await pipe.hget(key, "status")
                    if current is None:
                        raise JobNotFoundError(job_id)
                    if JobStatus(current) not in expected:
                        raise JobConflictError(
                            f"Job {job_id} cannot transition from {current} to {status.value}"
                        )
                    mapping = {
                        "status": status.value,
                        "updated_at": _utc_now(),
                        **updates,
                    }
                    pipe.multi()
                    pipe.hset(key, mapping=mapping)
                    pipe.expire(key, self._ttl_seconds)
                    await pipe.execute()
                    return
                except WatchError:
                    continue
        raise JobConflictError(f"Job {job_id} changed concurrently")

    async def mark_running(self, job_id: str) -> None:
        await self._transition(
            job_id,
            {JobStatus.PENDING},
            JobStatus.RUNNING,
            error="",
        )

    async def mark_waiting(self, job_id: str, request: dict[str, Any]) -> None:
        await self._transition(
            job_id,
            {JobStatus.RUNNING},
            JobStatus.WAITING_APPROVAL,
            approval_request=json.dumps(request, ensure_ascii=False),
        )

    async def mark_done(self, job_id: str, result: dict[str, Any]) -> None:
        await self._transition(
            job_id,
            {JobStatus.RUNNING},
            JobStatus.DONE,
            result=json.dumps(result, ensure_ascii=False),
            error="",
        )

    async def mark_rejected(self, job_id: str, note: str | None) -> None:
        await self._transition(
            job_id,
            {JobStatus.RUNNING},
            JobStatus.REJECTED,
            approval_note=note or "",
        )

    async def mark_failed(self, job_id: str, error: str) -> None:
        record = await self.get(job_id)
        if record is None:
            raise JobNotFoundError(job_id)
        if record.status in {JobStatus.DONE, JobStatus.REJECTED, JobStatus.FAILED}:
            return
        await self._transition(
            job_id,
            {record.status},
            JobStatus.FAILED,
            error=error[:2_000],
        )

    async def submit_approval(
        self,
        job_id: str,
        decision: ApprovalDecision,
    ) -> TaskRecord:
        await self._transition(
            job_id,
            {JobStatus.WAITING_APPROVAL},
            JobStatus.PENDING,
            approval_note=decision.note or "",
        )
        record = await self.get(job_id)
        if record is None:
            raise JobNotFoundError(job_id)
        return record
