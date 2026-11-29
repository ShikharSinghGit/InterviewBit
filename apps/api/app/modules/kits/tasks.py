"""Background task: generate a preparation kit (all-or-nothing)."""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select

from app.core.errors import AppError
from app.modules.ai_prefs import service as ai_prefs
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
            call_ctx = await ai_prefs.call_context(db, job.user_id, "kit_generation", job_id=job.id)
            settings = res.settings
            generated = await generate_kit(
                res.ai,
                context,
                call_ctx=call_ctx,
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


@queue_app.task(name="kit.propose", queue="ai", retry=False)
async def propose_task(job_id: str, proposal_id: str) -> None:
    """Run the kit-change agent until it pauses for the user's approval (or finishes)."""
    from app.modules.kits.agent import AgentContext, thread_config
    from app.modules.kits.models import KitChangeProposal
    from app.modules.kits.proposals import _delete_thread

    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Thinking about your request")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    pid = uuid.UUID(proposal_id)
    async with res.db.session_factory() as db:
        proposal = await db.scalar(
            select(KitChangeProposal).where(
                KitChangeProposal.id == pid, KitChangeProposal.user_id == job.user_id
            )
        )
        if proposal is None or proposal.status != "generating":
            await reporter.fail("Proposal not found or already processed")
            return
        agent_ctx = await ai_prefs.call_context(db, job.user_id, "kit_modification", job_id=job.id)
        initial = {
            "proposal_id": proposal_id,
            "mode": proposal.mode,
            "request": proposal.request,
            "scope": proposal.scope,
            "attempts": 0,
        }
        kit_id = proposal.kit_id
    context = AgentContext(
        session_factory=res.db.session_factory,
        ai=res.ai,
        user_id=job.user_id,
        kit_id=kit_id,
        job_id=job.id,
        progress=reporter.progress,
        call_ctx=agent_ctx,
    )
    try:
        state = await res.kit_agent.ainvoke(initial, thread_config(pid), context=context)
    except Exception as exc:
        message = exc.detail if isinstance(exc, AppError) else "Unexpected error while thinking"
        if not isinstance(exc, AppError):
            log.exception("kit.proposal_failed", proposal_id=proposal_id)
        async with res.db.session_factory() as db:
            failed = await db.get(KitChangeProposal, pid)
            if failed is not None:
                failed.status, failed.error = "failed", message[:500]
                await db.commit()
        await _delete_thread(res, pid)
        await reporter.fail(message)
        return
    if state.get("outcome") != "ready":  # finished without needing approval
        await _delete_thread(res, pid)
    await reporter.succeed(
        {"proposal_id": proposal_id, "status": state.get("outcome")},
        message="Proposal ready for your review"
        if state.get("outcome") == "ready"
        else "No changes proposed",
    )
