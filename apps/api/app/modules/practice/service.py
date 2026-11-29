"""Practice mode: pick the next question, submit an answer, read evaluations."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.modules.jobs import service as jobs
from app.modules.jobs.models import BackgroundJob
from app.modules.kits import ops as kit_ops
from app.modules.kits.models import KitQuestion, KitSkill, KitTopic, PrepKit
from app.modules.practice.evaluation import PROMPT_VERSION, EvaluationResult
from app.modules.practice.models import Attempt, Evaluation

EVALUATE_KIND = "practice.evaluate"
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

# --------------------------------------------------------------------------- contracts


class PracticeQuestionOut(BaseModel):
    question_id: uuid.UUID
    topic_id: uuid.UUID
    topic_title: str
    skill_name: str
    prompt: str
    qtype: str
    difficulty: str
    attempts: int


class AnswerIn(BaseModel):
    question_id: uuid.UUID
    answer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)
    ]
    answer_seconds: int | None = Field(default=None, ge=0, le=6 * 3600)


class CriterionOut(BaseModel):
    key: str
    label: str
    weight: int
    score: int
    justification: str


class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    rubric_key: str
    rubric_version: str
    criteria: list[CriterionOut]
    score: float
    strengths: list[str]
    missing_concepts: list[str]
    improved_answer: str | None
    next_step: str | None
    flags: list[str]
    source: str
    is_validated: bool
    model: str | None
    created_at: datetime


class AttemptOut(BaseModel):
    id: uuid.UUID
    topic_id: uuid.UUID | None
    question_id: uuid.UUID | None
    context: str
    qtype: str
    difficulty: str
    question: str
    answer: str
    answer_seconds: int | None
    created_at: datetime
    evaluation: EvaluationOut | None


class SubmitOut(BaseModel):
    attempt: AttemptOut
    job_id: uuid.UUID


# --------------------------------------------------------------------------- read helpers


async def current_kit(db: AsyncSession, user_id: uuid.UUID) -> PrepKit:
    kit = await db.scalar(
        select(PrepKit)
        .where(PrepKit.user_id == user_id, PrepKit.status.in_(kit_ops.EDITABLE_STATUSES))
        .order_by(PrepKit.created_at.desc())
        .limit(1)
    )
    if kit is None:
        raise NotFoundError("Create your preparation kit first (Prep kit page)")
    return kit


async def attempt_out(db: AsyncSession, attempt: Attempt) -> AttemptOut:
    ev = await db.scalar(
        select(Evaluation)
        .where(Evaluation.attempt_id == attempt.id)
        .order_by(Evaluation.created_at.desc())
        .limit(1)
    )
    return AttemptOut(
        id=attempt.id,
        topic_id=attempt.topic_id,
        question_id=attempt.question_id,
        context=attempt.context,
        qtype=attempt.qtype,
        difficulty=attempt.difficulty,
        question=attempt.question_snapshot,
        answer=attempt.answer,
        answer_seconds=attempt.answer_seconds,
        created_at=attempt.created_at,
        evaluation=EvaluationOut.model_validate(ev) if ev else None,
    )


async def get_attempt(db: AsyncSession, attempt_id: uuid.UUID, user_id: uuid.UUID) -> Attempt:
    a = await db.scalar(select(Attempt).where(Attempt.id == attempt_id, Attempt.user_id == user_id))
    if a is None:
        raise NotFoundError("Attempt not found")
    return a


# --------------------------------------------------------------------------- next question


async def next_question(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    topic_id: uuid.UUID | None,
    exclude: uuid.UUID | None = None,
) -> PracticeQuestionOut:
    """Least-practised question first: within a topic if given, otherwise across the kit
    favouring mandatory, high-priority technologies/topics."""
    kit = await current_kit(db, user_id)
    attempts_sq = (
        select(
            Attempt.question_id, func.count().label("n"), func.max(Attempt.created_at).label("last")
        )
        .where(Attempt.user_id == user_id)
        .group_by(Attempt.question_id)
        .subquery()
    )
    stmt = (
        select(KitQuestion, KitTopic, KitSkill, func.coalesce(attempts_sq.c.n, 0))
        .join(KitTopic, KitTopic.id == KitQuestion.topic_id)
        .join(KitSkill, KitSkill.id == KitTopic.kit_skill_id)
        .outerjoin(attempts_sq, attempts_sq.c.question_id == KitQuestion.id)
        .where(
            KitQuestion.kit_id == kit.id,
            KitQuestion.deleted_at.is_(None),
            KitTopic.deleted_at.is_(None),
            KitSkill.deleted_at.is_(None),
        )
    )
    if topic_id is not None:
        stmt = stmt.where(KitTopic.id == topic_id)
    if exclude is not None:
        stmt = stmt.where(KitQuestion.id != exclude)
    rows = (await db.execute(stmt)).all()
    if not rows:
        raise NotFoundError("No questions available for this selection. Add some in your kit.")

    def rank(row: Any) -> tuple[Any, ...]:
        q, t, sk, n = row
        optional = int(sk.is_optional or t.is_optional)
        return (
            n,
            optional,
            PRIORITY_RANK.get(sk.priority, 1),
            PRIORITY_RANK.get(t.priority, 1),
            sk.position,
            t.position,
            q.position,
        )

    q, t, sk, n = min(rows, key=rank)
    return PracticeQuestionOut(
        question_id=q.id,
        topic_id=t.id,
        topic_title=t.title,
        skill_name=sk.name,
        prompt=q.prompt,
        qtype=q.qtype,
        difficulty=q.difficulty,
        attempts=int(n),
    )


# --------------------------------------------------------------------------- submit


async def submit(
    db: AsyncSession, settings: Settings, user_id: uuid.UUID, body: AnswerIn
) -> tuple[Attempt, BackgroundJob]:
    from app.modules.practice.tasks import evaluate_attempt_task  # avoid import cycle

    await ratelimit.enforce(
        db,
        Attempt,
        user_id=user_id,
        limit=settings.practice_attempts_per_hour,
        window=timedelta(hours=1),
        what="practice answers",
    )
    row = (
        await db.execute(
            select(KitQuestion, KitTopic)
            .join(KitTopic, KitTopic.id == KitQuestion.topic_id)
            .where(
                KitQuestion.id == body.question_id,
                KitQuestion.user_id == user_id,
                KitQuestion.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise NotFoundError("Question not found")
    q, t = row
    attempt = Attempt(
        user_id=user_id,
        kit_id=q.kit_id,
        topic_id=t.id,
        question_id=q.id,
        context="practice",
        qtype=q.qtype,
        difficulty=q.difficulty,
        question_snapshot=q.prompt,
        key_points=q.key_points,
        answer=body.answer,
        answer_seconds=body.answer_seconds,
    )
    db.add(attempt)
    await db.commit()
    job = await jobs.enqueue(
        db,
        user_id=user_id,
        kind=EVALUATE_KIND,
        task=evaluate_attempt_task,
        attempt_id=str(attempt.id),
    )
    return attempt, job


def evaluation_row(user_id: uuid.UUID, attempt_id: uuid.UUID, r: EvaluationResult) -> Evaluation:
    return Evaluation(
        user_id=user_id,
        attempt_id=attempt_id,
        rubric_key=r.rubric.key,
        rubric_version=r.rubric.version,
        criteria=r.criteria,
        score=Decimal(str(r.score)),
        strengths=r.strengths,
        missing_concepts=r.missing_concepts,
        improved_answer=r.improved_answer,
        next_step=r.next_step,
        flags=r.flags,
        source=r.source,
        provider=r.provider,
        model=r.model,
        prompt_version=PROMPT_VERSION,
    )
