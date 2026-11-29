"""Background task: evaluate one practice attempt."""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select

from app.core.errors import AppError
from app.modules.ai_prefs import service as ai_prefs
from app.modules.goals.models import TargetGoal
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.modules.practice import evaluation, service
from app.modules.practice.models import Attempt
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)


@queue_app.task(name=service.EVALUATE_KIND, queue="ai", retry=False)
async def evaluate_attempt_task(job_id: str, attempt_id: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Evaluating your answer")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    async with res.db.session_factory() as db:
        attempt = await db.scalar(
            select(Attempt).where(
                Attempt.id == uuid.UUID(attempt_id), Attempt.user_id == job.user_id
            )
        )
        if attempt is None:
            await reporter.fail("Attempt not found")
            return
        goal = await db.scalar(
            select(TargetGoal).where(
                TargetGoal.user_id == job.user_id, TargetGoal.is_active.is_(True)
            )
        )
        ctx = await ai_prefs.call_context(db, job.user_id, evaluation.PURPOSE, job_id=job.id)
        try:
            await reporter.progress(20, "Scoring against the rubric")
            result = await evaluation.evaluate(
                res.ai,
                ctx=ctx,
                question=attempt.question_snapshot,
                qtype=attempt.qtype,
                difficulty=attempt.difficulty,
                key_points=attempt.key_points,
                answer=attempt.answer,
                level=goal.target_level if goal else None,
            )
            db.add(service.evaluation_row(job.user_id, attempt.id, result))
            await db.commit()
            await reporter.succeed(
                {"attempt_id": attempt_id, "score": result.score}, message="Feedback ready"
            )
        except AppError as exc:
            await reporter.fail(exc.detail)
        except Exception:
            log.exception("practice.evaluation_failed", attempt_id=attempt_id)
            await reporter.fail("Unexpected error while evaluating")
