"""Background task: generate a preparation kit (all-or-nothing)."""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select

from app.ai.types import AICallContext
from app.core.errors import AppError
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.modules.kits import service
from app.modules.kits.generation import Limits, generate_kit
from app.modules.kits.models import PrepKit
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)


@queue_app.task(name=service.KIT_GENERATE_KIND, queue="ai", retry=False)
async def generate_kit_task(job_id: str, kit_id: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Preparing your kit")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    kit_pk = uuid.UUID(kit_id)
    async with res.db.session_factory() as db:
        kit = await db.scalar(
            select(PrepKit).where(PrepKit.id == kit_pk, PrepKit.user_id == job.user_id)
        )
        if kit is None or kit.status != "generating":
            await reporter.fail("Kit not found or not awaiting generation")
            return
        try:
            context = await service.build_context(db, kit)
            settings = res.settings
            generated = await generate_kit(
                res.ai,
                context,
                call_ctx=AICallContext(user_id=job.user_id, job_id=job.id, sensitivity="personal"),
                limits=Limits(
                    max_skills=settings.kit_max_skills,
                    max_topics=settings.kit_max_topics_per_skill,
                    questions_per_topic=settings.kit_questions_per_topic,
                ),
                progress=reporter.progress,
            )
            if not generated.skills:
                raise AppError("The AI didn't produce any usable topics. Please try again.")
            await reporter.progress(95, "Saving your kit")
            await service.save_generated(db, kit, generated)
            await db.commit()
            await reporter.succeed(
                {"kit_id": kit_id, "skills": len(generated.skills)},
                message="Your preparation kit is ready for review",
            )
        except Exception as exc:
            message = (
                exc.detail if isinstance(exc, AppError) else "Unexpected error while generating"
            )
            if not isinstance(exc, AppError):
                log.exception("kit.generation_failed", kit_id=kit_id)
            await db.rollback()
            async with res.db.session_factory() as db2:
                failed = await db2.get(PrepKit, kit_pk)
                if failed is not None:
                    failed.status, failed.error = "failed", message[:500]
                    await db2.commit()
            await reporter.fail(message)
