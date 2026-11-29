"""Mock interview lifecycle: start, respond (answer/clarify/skip/end), evaluate, report."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

import structlog
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.ai.types import AICallContext, Message
from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.modules.interviews.agent import TYPE_TO_QTYPE, thread_id
from app.modules.interviews.models import InterviewSession, SessionTurn, VoiceClip
from app.modules.jobs import service as jobs
from app.modules.jobs.models import TERMINAL_STATUSES, BackgroundJob
from app.modules.kits import ops as kit_ops
from app.modules.kits.models import KitQuestion, PrepKit
from app.modules.practice import evaluation as practice_eval
from app.modules.practice import service as practice_service
from app.modules.practice.models import Attempt
from app.runtime import Resources

log = structlog.get_logger(__name__)
TURN_KIND = "interview.turn"

# --------------------------------------------------------------------------- contracts


class StartIn(BaseModel):
    interview_type: Literal["technical", "coding", "system_design", "behavioral"] = "technical"
    questions: int = Field(default=4, ge=1, le=8)
    max_followups: int = Field(default=1, ge=0, le=2)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    voice_mode: bool = False
    record_audio: bool = False
    recording_consent: bool = Field(False, description="Required to store audio recordings")

    @model_validator(mode="after")
    def _recording_needs_consent(self) -> StartIn:
        if self.record_audio and not (self.recording_consent and self.voice_mode):
            raise ValueError("Recording requires voice mode and explicit consent")
        return self


class RespondIn(BaseModel):
    action: Literal["answer", "clarify", "skip", "end"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12_000)] = ""

    @model_validator(mode="after")
    def _needs_text(self) -> RespondIn:
        if self.action in ("answer", "clarify") and not self.text:
            raise ValueError("text is required for answer/clarify")
        return self


class TurnOut(BaseModel):
    seq: int
    role: str
    kind: str
    content: str
    question_index: int
    created_at: datetime


class ClipOut(BaseModel):
    id: uuid.UUID
    duration_s: float
    transcript: str
    created_at: datetime


class SessionOut(BaseModel):
    id: uuid.UUID
    interview_type: str
    status: str
    question_budget: int
    max_followups: int
    start_difficulty: str
    job_id: uuid.UUID | None
    waiting_for_candidate: bool
    overall_score: float | None
    report: dict[str, Any]
    error: str | None
    created_at: datetime
    ended_at: datetime | None
    voice_mode: bool = False
    record_audio: bool = False
    turns: list[TurnOut] = Field(default_factory=list)
    clips: list[ClipOut] = Field(default_factory=list)


class SessionSummaryOut(BaseModel):
    summary: str = Field(description="3-4 sentences of honest, constructive feedback")
    strengths: list[str]
    improvements: list[str]
    recommendation: str = Field(description="What to practise next")


# --------------------------------------------------------------------------- read


async def get_for_user(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> InterviewSession:
    s = await db.scalar(
        select(InterviewSession).where(
            InterviewSession.id == session_id, InterviewSession.user_id == user_id
        )
    )
    if s is None:
        raise NotFoundError("Interview not found")
    return s


async def _job_busy(db: AsyncSession, job_id: uuid.UUID | None) -> bool:
    if job_id is None:
        return False
    job = await db.get(BackgroundJob, job_id)
    return job is not None and job.status not in TERMINAL_STATUSES


async def to_out(db: AsyncSession, s: InterviewSession, *, with_turns: bool) -> SessionOut:
    await db.refresh(s)
    turns: list[TurnOut] = []
    if with_turns:
        rows = await db.scalars(
            select(SessionTurn).where(SessionTurn.session_id == s.id).order_by(SessionTurn.seq)
        )
        turns = [
            TurnOut(
                seq=t.seq,
                role=t.role,
                kind=t.kind,
                content=t.content,
                question_index=t.question_index,
                created_at=t.created_at,
            )
            for t in rows.all()
        ]
    clips: list[ClipOut] = []
    if with_turns and s.record_audio:
        crow = await db.scalars(
            select(VoiceClip).where(VoiceClip.session_id == s.id).order_by(VoiceClip.created_at)
        )
        clips = [
            ClipOut(
                id=c.id,
                duration_s=float(c.duration_s),
                transcript=c.transcript,
                created_at=c.created_at,
            )
            for c in crow.all()
        ]
    waiting = s.status == "active" and not await _job_busy(db, s.job_id)
    return SessionOut(
        id=s.id,
        interview_type=s.interview_type,
        status=s.status,
        question_budget=s.question_budget,
        max_followups=s.max_followups,
        start_difficulty=s.start_difficulty,
        job_id=s.job_id,
        waiting_for_candidate=waiting,
        overall_score=float(s.overall_score) if s.overall_score is not None else None,
        report=s.report,
        error=s.error,
        created_at=s.created_at,
        ended_at=s.ended_at,
        voice_mode=s.voice_mode,
        record_audio=s.record_audio,
        turns=turns,
        clips=clips,
    )


# --------------------------------------------------------------------------- commands


async def start(
    db: AsyncSession, settings: Settings, user_id: uuid.UUID, body: StartIn
) -> InterviewSession:
    from app.modules.interviews.tasks import interview_turn_task

    await ratelimit.enforce(
        db,
        InterviewSession,
        user_id=user_id,
        limit=settings.interviews_per_day,
        window=timedelta(days=1),
        what="mock interviews",
    )
    busy = await db.scalar(
        select(InterviewSession.id).where(
            InterviewSession.user_id == user_id,
            InterviewSession.status.in_(("starting", "evaluating")),
        )
    )
    if busy:
        raise ConflictError("Another interview is starting or being evaluated. Please wait.")
    kit = await db.scalar(
        select(PrepKit)
        .where(PrepKit.user_id == user_id, PrepKit.status.in_(kit_ops.EDITABLE_STATUSES))
        .order_by(PrepKit.created_at.desc())
        .limit(1)
    )
    session = InterviewSession(
        user_id=user_id,
        kit_id=kit.id if kit else None,
        interview_type=body.interview_type,
        status="starting",
        question_budget=body.questions,
        max_followups=body.max_followups,
        start_difficulty=body.difficulty,
        voice_mode=body.voice_mode,
        record_audio=body.record_audio,
        recording_consented_at=datetime.now(UTC) if body.record_audio else None,
    )
    db.add(session)
    await db.commit()
    job = await jobs.enqueue(
        db,
        user_id=user_id,
        kind=TURN_KIND,
        task=interview_turn_task,
        session_id=str(session.id),
        action="start",
        text="",
    )
    session.job_id = job.id
    await db.commit()
    return session


async def respond(
    db: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID, body: RespondIn
) -> InterviewSession:
    from app.modules.interviews.tasks import interview_turn_task

    s = await get_for_user(db, session_id, user_id)
    if s.status != "active":
        raise ConflictError(f"This interview is {s.status}")
    if await _job_busy(db, s.job_id):
        raise ConflictError("The interviewer is still responding. Please wait.")
    job = await jobs.enqueue(
        db,
        user_id=user_id,
        kind=TURN_KIND,
        task=interview_turn_task,
        session_id=str(s.id),
        action=body.action,
        text=body.text,
    )
    s.job_id = job.id
    await db.commit()
    return s


# --------------------------------------------------------------------------- evaluation


async def evaluate_session(
    db: AsyncSession,
    ai: AIService,
    s: InterviewSession,
    *,
    eval_ctx: AICallContext,
    summary_ctx: AICallContext,
    level: str | None,
    progress: Any,
) -> None:
    """After the interview: one Attempt + rubric Evaluation per question, then a summary."""
    turns = list(
        (
            await db.scalars(
                select(SessionTurn).where(SessionTurn.session_id == s.id).order_by(SessionTurn.seq)
            )
        ).all()
    )
    indexes = sorted({t.question_index for t in turns if t.kind == "question"})
    qtype = TYPE_TO_QTYPE[s.interview_type]
    report_rows: list[dict[str, Any]] = []
    for n, idx in enumerate(indexes):
        await progress(55 + int(35 * n / max(1, len(indexes))), f"Scoring question {n + 1}")
        group = [t for t in turns if t.question_index == idx]
        question = next(t for t in group if t.kind == "question")
        followups = [t.content for t in group if t.kind == "followup"]
        answers = [t.content for t in group if t.kind == "answer"]
        snapshot = question.content + "".join(f"\n\nFollow-up: {f}" for f in followups)
        answer = "\n\n".join(answers) if answers else "(skipped)"
        kq = None
        if question.topic_id:
            kq = await db.scalar(
                select(KitQuestion).where(
                    KitQuestion.topic_id == question.topic_id,
                    KitQuestion.prompt == question.content,
                )
            )
        attempt = Attempt(
            user_id=s.user_id,
            kit_id=s.kit_id,
            topic_id=question.topic_id,
            question_id=kq.id if kq else None,
            session_id=s.id,
            context="mock",
            qtype=kq.qtype if kq else qtype,
            difficulty=kq.difficulty if kq else s.start_difficulty,
            question_snapshot=snapshot,
            key_points=kq.key_points if kq else [],
            answer=answer,
        )
        db.add(attempt)
        await db.flush()
        result = await practice_eval.evaluate(
            ai,
            ctx=eval_ctx,
            question=snapshot,
            qtype=attempt.qtype,
            difficulty=attempt.difficulty,
            key_points=attempt.key_points,
            answer=answer,
            level=level,
        )
        db.add(practice_service.evaluation_row(s.user_id, attempt.id, result))
        report_rows.append(
            {
                "index": idx,
                "question": question.content[:500],
                "attempt_id": str(attempt.id),
                "score": result.score,
                "missing_concepts": result.missing_concepts[:3],
                "skipped": not answers,
            }
        )
    overall = (
        round(sum(r["score"] for r in report_rows) / len(report_rows), 1) if report_rows else 0.0
    )
    await progress(92, "Writing your interview summary")
    summary: dict[str, Any] = {}
    if report_rows:
        digest = "\n".join(
            f"Q{r['index'] + 1} ({r['score']}/100): {r['question'][:160]} | "
            f"missing: {', '.join(r['missing_concepts']) or '-'}"
            for r in report_rows
        )
        res = await ai.generate_structured(
            "interviewer",
            [
                Message(
                    role="system",
                    content="You are an interview coach writing post-interview "
                    "feedback. Be honest, specific and encouraging. These scores are AI "
                    "estimates; do not promise interview outcomes.",
                ),
                Message(
                    role="user",
                    content=f"{s.interview_type} mock interview, overall {overall}/100.\n{digest}",
                ),
            ],
            SessionSummaryOut,
            ctx=summary_ctx,
        )
        summary = {
            "summary": res.data.summary.strip()[:2000],
            "strengths": [x.strip()[:300] for x in res.data.strengths][:5],
            "improvements": [x.strip()[:300] for x in res.data.improvements][:5],
            "recommendation": res.data.recommendation.strip()[:600],
        }
    s.report = {"questions": report_rows, **summary, "ai_estimate": True}
    s.overall_score = Decimal(str(overall))
    s.status, s.ended_at = "completed", datetime.now(UTC)


async def purge_user_threads(db: AsyncSession, resources: Resources, user_id: uuid.UUID) -> None:
    ids = (
        await db.scalars(
            select(InterviewSession.id).where(
                InterviewSession.user_id == user_id,
                InterviewSession.status.in_(("starting", "active")),
            )
        )
    ).all()
    for sid in ids:
        try:
            if resources.checkpointer is not None:
                await resources.checkpointer.adelete_thread(thread_id(sid))
        except Exception:
            log.exception("interview.thread_cleanup_failed", session_id=str(sid))


def transcript_markdown(s: InterviewSession, turns: list[SessionTurn]) -> str:
    lines = [
        f"# {s.interview_type.replace('_', ' ').title()} mock interview transcript",
        "",
        f"_{s.created_at:%Y-%m-%d %H:%M} UTC · status: {s.status}_",
        "",
    ]
    for t in turns:
        who = "Interviewer" if t.role == "interviewer" else "You"
        label = {
            "followup": " (follow-up)",
            "clarification": " (clarification)",
            "clarify_reply": " (clarification)",
            "skip": " (skipped)",
        }.get(t.kind, "")
        lines.append(f"**{who}{label}:** {t.content}")
        lines.append("")
    if s.overall_score is not None:
        lines += [f"**Overall score:** {float(s.overall_score):.0f}/100 (AI estimate)", ""]
    return "\n".join(lines)


async def voice_storage_keys_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    return list(
        (await db.scalars(select(VoiceClip.storage_key).where(VoiceClip.user_id == user_id))).all()
    )
