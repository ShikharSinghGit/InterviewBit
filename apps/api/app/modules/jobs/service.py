"""Job lifecycle: enqueue (API side) and progress reporting (worker side)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from procrastinate.tasks import Task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError, NotFoundError
from app.modules.jobs.models import TERMINAL_STATUSES, BackgroundJob

log = structlog.get_logger(__name__)


class QueueUnavailableError(AppError):
    status, code, title = 503, "queue_unavailable", "Background queue unavailable"


async def enqueue(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: str,
    task: Task[Any, Any, Any],
    **task_kwargs: Any,
) -> BackgroundJob:
    """Create the user-facing job row, then defer the procrastinate task.

    Trade-off: our row (SQLAlchemy/asyncpg) and procrastinate's row (psycopg) are written on
    different connections, so they are not one atomic transaction. We commit ours FIRST: if
    deferring fails, we mark it failed; if the process dies in between, the row stays
    "queued" without a task (visible, harmless, can be swept). The reverse order could run
    a task whose job row doesn't exist. A transactional outbox would remove this gap; not
    worth the complexity yet.
    """
    job = BackgroundJob(user_id=user_id, kind=kind, status="queued", progress=0, message="Queued")
    db.add(job)
    await db.commit()
    try:
        job.queue_job_id = await task.defer_async(job_id=str(job.id), **task_kwargs)
    except Exception as exc:
        log.exception("jobs.defer_failed", job_id=str(job.id), kind=kind)
        job.status, job.error, job.finished_at = "failed", "Could not queue job", _now()
        await db.commit()
        raise QueueUnavailableError("Could not queue the job. Is the database reachable?") from exc
    await db.commit()
    return job


async def get_for_user(db: AsyncSession, job_id: uuid.UUID, user_id: uuid.UUID) -> BackgroundJob:
    """Ownership-scoped lookup. Another user's job is indistinguishable from a missing one."""
    job = await db.scalar(
        select(BackgroundJob).where(BackgroundJob.id == job_id, BackgroundJob.user_id == user_id)
    )
    if job is None:
        raise NotFoundError("Job not found")
    return job


class JobReporter:
    """Used inside tasks to report progress. Each update is its own short transaction so
    the UI (SSE stream) sees progress while the task is still running."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], job_id: uuid.UUID):
        self.session_factory = session_factory
        self.job_id = job_id

    async def start(self, message: str = "Running") -> BackgroundJob | None:
        """Returns None if the job is missing or already finished (idempotent re-delivery)."""
        async with self.session_factory() as db:
            job = await db.get(BackgroundJob, self.job_id, with_for_update=True)
            if job is None or job.status in TERMINAL_STATUSES:
                return None
            job.status, job.message, job.started_at = "running", message, _now()
            await db.commit()
            return job

    async def progress(self, percent: int, message: str) -> None:
        await self._update(progress=max(0, min(100, percent)), message=message[:300])

    async def succeed(self, result: dict[str, Any], message: str = "Done") -> None:
        await self._update(
            status="succeeded", progress=100, message=message, result=result, finished_at=_now()
        )

    async def fail(self, error: str) -> None:
        await self._update(
            status="failed", message="Failed", error=error[:1000], finished_at=_now()
        )

    async def _update(self, **values: Any) -> None:
        async with self.session_factory() as db:
            job = await db.get(BackgroundJob, self.job_id)
            if job is None:
                return
            for key, value in values.items():
                setattr(job, key, value)
            await db.commit()


def _now() -> datetime:
    return datetime.now(UTC)
