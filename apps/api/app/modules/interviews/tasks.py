"""Background task: run one interviewer turn (and, when the interview ends, the evaluation)."""

from __future__ import annotations

import uuid

import structlog
from langgraph.types import Command
from sqlalchemy import select

from app.core.errors import AppError
from app.modules.ai_prefs import service as ai_prefs
from app.modules.goals.models import TargetGoal
from app.modules.interviews import service
from app.modules.interviews.agent import InterviewContext, thread_config, thread_id
from app.modules.interviews.models import InterviewSession
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)


@queue_app.task(name=service.TURN_KIND, queue="ai", retry=False)
async def interview_turn_task(job_id: str, session_id: str, action: str, text: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("The interviewer is thinking")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    sid = uuid.UUID(session_id)
    async with res.db.session_factory() as db:
        session = await db.scalar(
            select(InterviewSession).where(
                InterviewSession.id == sid, InterviewSession.user_id == job.user_id
            )
        )
        if session is None:
            await reporter.fail("Interview not found")
            return
        call_ctx = await ai_prefs.call_context(db, job.user_id, "interviewer", job_id=job.id)
        eval_ctx = await ai_prefs.call_context(db, job.user_id, "answer_evaluation", job_id=job.id)
        goal = await db.scalar(
            select(TargetGoal).where(
                TargetGoal.user_id == job.user_id, TargetGoal.is_active.is_(True)
            )
        )
        initial = {
            "interview_type": session.interview_type,
            "budget": session.question_budget,
            "max_followups": session.max_followups,
            "difficulty": session.start_difficulty,
        }
    ctx = InterviewContext(
        session_factory=res.db.session_factory,
        ai=res.ai,
        user_id=job.user_id,
        session_id=sid,
        call_ctx=call_ctx,
        progress=reporter.progress,
    )
    config = thread_config(sid)
    try:
        if action == "start":
            state = await res.interview_agent.ainvoke(initial, config, context=ctx)
        else:
            state = await res.interview_agent.ainvoke(
                Command(resume={"action": action, "text": text}), config, context=ctx
            )
        async with res.db.session_factory() as db:
            session = await db.get(InterviewSession, sid)
            assert session is not None
            if state.get("outcome") != "wrapped":
                session.status = "active"
                await db.commit()
                await reporter.succeed({"session_id": session_id}, message="Your turn")
                return
            session.status = "evaluating"
            await db.commit()
        await _delete_thread(res, sid)
        await reporter.progress(55, "Evaluating your answers")
        async with res.db.session_factory() as db:
            session = await db.get(InterviewSession, sid)
            assert session is not None
            await service.evaluate_session(
                db,
                res.ai,
                session,
                eval_ctx=eval_ctx,
                summary_ctx=call_ctx,
                level=goal.target_level if goal else None,
                progress=reporter.progress,
            )
            await db.commit()
        await reporter.succeed({"session_id": session_id}, message="Interview report ready")
    except Exception as exc:
        message = exc.detail if isinstance(exc, AppError) else "Unexpected error in the interview"
        if not isinstance(exc, AppError):
            log.exception("interview.turn_failed", session_id=session_id)
        async with res.db.session_factory() as db:
            failed = await db.get(InterviewSession, sid)
            if failed is not None:
                failed.status, failed.error = "failed", message[:500]
                await db.commit()
        await _delete_thread(res, sid)
        await reporter.fail(message)


async def _delete_thread(res: object, sid: uuid.UUID) -> None:
    resources = get_worker_resources()
    try:
        if resources.checkpointer is not None:
            await resources.checkpointer.adelete_thread(thread_id(sid))
    except Exception:
        log.exception("interview.thread_cleanup_failed", session_id=str(sid))
