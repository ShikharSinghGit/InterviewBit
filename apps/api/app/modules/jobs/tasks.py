"""procrastinate task definitions. Tasks receive only IDs (never large or private payloads):
the job row and its owner are re-read from the database inside the task."""

from __future__ import annotations

import time
import uuid

import structlog
from pydantic import BaseModel, Field

from app.ai.types import AICallContext, Message
from app.core.errors import AppError
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)


class SystemCheckOutput(BaseModel):
    """Tiny schema proving the structured-output pipeline end to end."""

    greeting: str = Field(max_length=300, description="One friendly sentence to a candidate")
    interview_tip: str = Field(max_length=400, description="One practical interview tip")
    topic: str = Field(max_length=60, description="The technical topic the tip relates to")


SYSTEM_CHECK_KIND = "system.ai_check"


@queue_app.task(name=SYSTEM_CHECK_KIND, queue="ai", retry=False)
async def ai_system_check(job_id: str) -> None:
    resources = get_worker_resources()
    reporter = JobReporter(resources.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Checking AI provider health")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        log.info("jobs.skip_finished_or_missing", job_id=job_id)
        return
    try:
        health = await resources.ai.health()
        await reporter.progress(25, "Generating a structured response (first run loads the model)")
        started = time.perf_counter()
        result = await resources.ai.generate_structured(
            "system_check",
            [
                Message(role="system", content="You are a concise, encouraging interview coach."),
                Message(
                    role="user",
                    content=(
                        "Greet a software engineer who is starting interview preparation, and give "
                        "one practical, specific interview tip."
                    ),
                ),
            ],
            SystemCheckOutput,
            ctx=AICallContext(user_id=job.user_id, job_id=job.id),
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        resp = result.response
        tokens_per_s = (
            round(resp.tokens_out / (resp.latency_ms / 1000), 1)
            if resp.tokens_out and resp.latency_ms
            else None
        )
        await reporter.succeed(
            {
                "output": result.data.model_dump(),
                "provider": resp.provider,
                "model": resp.model,
                "latency_ms": elapsed_ms,
                "tokens_in": resp.tokens_in,
                "tokens_out": resp.tokens_out,
                "tokens_per_second": tokens_per_s,
                "repaired": result.repaired,
                "providers": [h.model_dump() for h in health],
            },
            message="AI system check passed",
        )
    except AppError as exc:
        await reporter.fail(exc.detail)
    except Exception:
        log.exception("jobs.unexpected_error", job_id=job_id)
        await reporter.fail("Unexpected error while running the AI check")
