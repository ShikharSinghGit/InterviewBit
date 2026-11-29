"""Fail jobs that a dead worker left behind, and release the rows waiting on them.

Without this, a worker crash mid-job leaves e.g. a kit in "generating" forever, which also
blocks the user from starting a new one. Runs every 10 minutes from the worker.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.interviews.models import InterviewSession
from app.modules.jobs.models import BackgroundJob
from app.modules.jobs.queue import queue_app
from app.modules.kits.models import KitChangeProposal, PrepKit
from app.modules.progress.models import ReadinessReport
from app.modules.resumes.models import Resume
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)
RUNNING_STALE_AFTER = timedelta(minutes=30)  # no progress update for this long
QUEUED_STALE_AFTER = timedelta(hours=3)  # never picked up
MESSAGE = "This job stopped unexpectedly (the worker restarted). Please try again."


async def sweep(db: AsyncSession, now: datetime | None = None) -> list[uuid.UUID]:
    now = now or datetime.now(UTC)
    ids = list(
        (
            await db.scalars(
                select(BackgroundJob.id)
                .where(
                    or_(
                        (BackgroundJob.status == "running")
                        & (BackgroundJob.updated_at < now - RUNNING_STALE_AFTER),
                        (BackgroundJob.status == "queued")
                        & (BackgroundJob.created_at < now - QUEUED_STALE_AFTER),
                    )
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
    )
    if not ids:
        return []
    await db.execute(
        update(BackgroundJob)
        .where(BackgroundJob.id.in_(ids))
        .values(status="failed", error=MESSAGE, finished_at=now)
    )
    await db.execute(
        update(PrepKit)
        .where(PrepKit.generation_job_id.in_(ids), PrepKit.status == "generating")
        .values(status="failed", error=MESSAGE)
    )
    await db.execute(
        update(KitChangeProposal)
        .where(KitChangeProposal.job_id.in_(ids), KitChangeProposal.status == "generating")
        .values(status="failed", error=MESSAGE)
    )
    await db.execute(
        update(Resume)
        .where(Resume.latest_job_id.in_(ids), Resume.status == "processing")
        .values(status="failed", error=MESSAGE)
    )
    await db.execute(
        update(InterviewSession)
        .where(
            InterviewSession.job_id.in_(ids),
            InterviewSession.status.in_(("starting", "evaluating")),
        )
        .values(status="failed", error=MESSAGE)
    )
    await db.execute(
        update(ReadinessReport)
        .where(ReadinessReport.job_id.in_(ids), ReadinessReport.status == "generating")
        .values(status="failed")
    )
    await db.commit()
    log.warning("jobs.swept_stale", count=len(ids), job_ids=[str(i) for i in ids])
    return ids


@queue_app.periodic(cron="*/10 * * * *")
@queue_app.task(name="jobs.sweep_stale", queue="default", queueing_lock="jobs.sweep_stale")
async def sweep_stale_jobs(timestamp: int) -> None:
    res = get_worker_resources()
    async with res.db.session_factory() as db:
        await sweep(db)
