"""Progress dashboard: load SOURCE records, run the pure formulas (metrics.py), shape the output.

No projection tables: every number is recomputed from attempts/evaluations, mentor activity,
kit versions and mock interviews, so it can't drift and is reproducible (acceptance #8).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules.goals.models import TargetGoal
from app.modules.interviews.models import InterviewSession
from app.modules.kits import ops as kit_ops
from app.modules.kits.models import KitVersion, PrepKit
from app.modules.mentor.models import MentorConversation, MentorMessage
from app.modules.practice.models import Attempt, Evaluation
from app.modules.progress import metrics as m

# --------------------------------------------------------------------------- output models


class TopicRow(BaseModel):
    topic_id: uuid.UUID
    title: str
    skill_id: uuid.UUID
    skill_name: str
    priority: str
    mandatory: bool
    status: str
    reasons: list[str]
    mastery: float | None
    practice_attempts: int
    mock_attempts: int
    last_score: float | None
    last_practiced: datetime | None
    revision_due: date | None
    revision_overdue: bool
    content_changed: bool
    questions_total: int
    questions_attempted: int


class SkillRow(BaseModel):
    skill_id: uuid.UUID
    name: str
    priority: str
    optional: bool
    progress: float
    mastery: float | None
    topics: int
    status_counts: dict[str, int]


class ReadinessOut(BaseModel):
    score: float
    mastery: float
    coverage: float
    mock: float
    debt: float
    confidence: str
    band: float
    evaluations: int
    formula_version: int


class SeriesPoint(BaseModel):
    date: date
    value: float | None
    count: int = 0


class MockRow(BaseModel):
    id: uuid.UUID
    interview_type: str
    status: str
    overall_score: float | None
    created_at: datetime


class NextActionOut(BaseModel):
    kind: str
    title: str
    detail: str
    topic_id: uuid.UUID | None


class DashboardOut(BaseModel):
    kit_id: uuid.UUID
    kit_title: str
    as_of: datetime
    formula_version: int
    overall_progress: float
    readiness: ReadinessOut
    status_counts: dict[str, int]
    questions_total: int
    questions_attempted: int
    evaluations_total: int
    skills: list[SkillRow]
    topics: list[TopicRow]
    strong: list[TopicRow]
    weak: list[TopicRow]
    pending_revisions: list[TopicRow]
    next_actions: list[NextActionOut]
    score_trend: list[SeriesPoint]
    activity: list[SeriesPoint]
    readiness_trend: list[SeriesPoint]
    mock_history: list[MockRow]
    interview_date: date | None
    days_to_interview: int | None
    target_role: str | None
    target_level: str | None
    filters: dict[str, Any]


# --------------------------------------------------------------------------- loading


@dataclass
class Source:
    kit: PrepKit
    topics: list[m.TopicInfo]
    inputs: dict[uuid.UUID, m.TopicInputs]
    mocks: list[InterviewSession]
    goal: TargetGoal | None
    activity_days: dict[date, int]


async def resolve_kit(db: AsyncSession, user_id: uuid.UUID, kit_id: uuid.UUID | None) -> PrepKit:
    stmt = select(PrepKit).where(PrepKit.user_id == user_id)
    stmt = (
        stmt.where(PrepKit.id == kit_id)
        if kit_id
        else stmt.where(PrepKit.status.in_(kit_ops.EDITABLE_STATUSES))
        .order_by(PrepKit.created_at.desc())
        .limit(1)
    )
    kit = await db.scalar(stmt)
    if kit is None:
        raise NotFoundError("No preparation kit found")
    return kit


async def load_source(db: AsyncSession, user_id: uuid.UUID, kit: PrepKit) -> Source:
    rows = await kit_ops.load_rows(db, kit.id)
    topics: list[m.TopicInfo] = []
    for sk in rows.live_skills():
        for t in rows.live_topics(sk.id):
            topics.append(
                m.TopicInfo(
                    id=t.id,
                    title=t.title,
                    skill_id=sk.id,
                    skill_name=sk.name,
                    priority=t.priority,
                    mandatory=not (t.is_optional or sk.is_optional),
                    question_ids=tuple(q.id for q in rows.live_questions(t.id)),
                )
            )
    inputs = {t.id: m.TopicInputs(topic=t) for t in topics}
    topic_ids = list(inputs)

    if topic_ids:
        scored = await db.execute(
            select(
                Attempt.topic_id,
                Attempt.question_id,
                Attempt.context,
                Evaluation.score,
                Evaluation.created_at,
            )
            .join(Evaluation, Evaluation.attempt_id == Attempt.id)
            .where(Attempt.user_id == user_id, Attempt.topic_id.in_(topic_ids))
        )
        for tid, qid, ctx, score, at in scored.all():
            if tid is None:
                continue
            inputs[tid].scored.append(
                m.Scored(topic_id=tid, question_id=qid, context=ctx, score=float(score), at=at)
            )
        mentor = await db.execute(
            select(MentorConversation.topic_id, MentorMessage.created_at)
            .join(MentorMessage, MentorMessage.conversation_id == MentorConversation.id)
            .where(
                MentorConversation.user_id == user_id,
                MentorMessage.role == "user",
                MentorConversation.topic_id.in_(topic_ids),
            )
        )
        for mtid, at in mentor.all():
            if mtid is not None:
                inputs[mtid].mentor_activity.append(at)
    versions = await db.execute(
        select(KitVersion.changed_topic_ids, KitVersion.created_at).where(
            KitVersion.kit_id == kit.id
        )
    )
    for changed, at in versions.all():
        for changed_id in changed:
            key = uuid.UUID(changed_id)
            if key in inputs:
                inputs[key].content_changed.append(at)

    mocks = list(
        (
            await db.scalars(
                select(InterviewSession)
                .where(InterviewSession.user_id == user_id)
                .order_by(InterviewSession.created_at.desc())
                .limit(50)
            )
        ).all()
    )
    goal = await db.scalar(
        select(TargetGoal).where(TargetGoal.user_id == user_id, TargetGoal.is_active.is_(True))
    )
    activity: dict[date, int] = defaultdict(int)
    for (at,) in (
        await db.execute(select(Attempt.created_at).where(Attempt.user_id == user_id))
    ).all():
        activity[at.date()] += 1
    for (at,) in (
        await db.execute(
            select(MentorMessage.created_at).where(
                MentorMessage.user_id == user_id, MentorMessage.role == "user"
            )
        )
    ).all():
        activity[at.date()] += 1
    return Source(
        kit=kit, topics=topics, inputs=inputs, mocks=mocks, goal=goal, activity_days=dict(activity)
    )


# --------------------------------------------------------------------------- compute


def _row(p: m.TopicProgress) -> TopicRow:
    return TopicRow(
        **{k: getattr(p, k) for k in TopicRow.model_fields if k != "reasons"},
        reasons=list(p.reasons),
    )


def _completed_mock_scores(src: Source, as_of: datetime) -> list[float]:
    return [
        float(s.overall_score)
        for s in src.mocks
        if s.status == "completed"
        and s.overall_score is not None
        and (s.ended_at or s.created_at) <= as_of
    ]


def compute(
    src: Source, *, as_of: datetime, skill_id: uuid.UUID | None = None
) -> tuple[list[m.TopicProgress], m.Readiness]:
    topics = [
        m.topic_progress(i, as_of)
        for i in src.inputs.values()
        if skill_id is None or i.topic.skill_id == skill_id
    ]
    evaluations = sum(
        len([s for s in i.scored if s.at <= as_of])
        for i in src.inputs.values()
        if skill_id is None or i.topic.skill_id == skill_id
    )
    return topics, m.readiness(topics, _completed_mock_scores(src, as_of), evaluations)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


async def dashboard(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    kit_id: uuid.UUID | None,
    skill_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    now: datetime | None = None,
) -> DashboardOut:
    as_of = now or datetime.now(UTC)
    kit = await resolve_kit(db, user_id, kit_id)
    src = await load_source(db, user_id, kit)
    topics, ready = compute(src, as_of=as_of, skill_id=skill_id)
    end = date_to or as_of.date()
    start = date_from or end - timedelta(days=29)

    # score trend + activity within the date range (scoped by technology filter)
    per_day: dict[date, list[float]] = defaultdict(list)
    for i in src.inputs.values():
        if skill_id and i.topic.skill_id != skill_id:
            continue
        for s in i.scored:
            if start <= s.at.date() <= end:
                per_day[s.at.date()].append(s.score)
    score_trend = [
        SeriesPoint(
            date=d,
            value=round(sum(v) / len(v), 1) if (v := per_day.get(d)) else None,
            count=len(per_day.get(d, [])),
        )
        for d in _days(start, end)
    ]
    activity = [
        SeriesPoint(
            date=d, value=float(src.activity_days.get(d, 0)), count=src.activity_days.get(d, 0)
        )
        for d in _days(start, end)
    ]
    # readiness trend: recomputed as of the end of each of the last 8 weeks (reproducible)
    readiness_trend = []
    for k in range(7, -1, -1):
        point = datetime.combine(end - timedelta(days=7 * k), datetime.max.time(), tzinfo=UTC)
        point = min(point, as_of)
        _, r = compute(src, as_of=point, skill_id=skill_id)
        readiness_trend.append(SeriesPoint(date=point.date(), value=r.score, count=r.evaluations))

    status_counts = {s: 0 for s in m.STATUS_PROGRESS}
    for t in topics:
        status_counts[t.status] += 1
    skills: list[SkillRow] = []
    by_skill: dict[uuid.UUID, list[m.TopicProgress]] = defaultdict(list)
    for t in topics:
        by_skill[t.skill_id].append(t)
    rows = await kit_ops.load_rows(db, kit.id)
    for sk in rows.live_skills():
        ts = by_skill.get(sk.id)
        if not ts:
            continue
        scored = [t.mastery for t in ts if t.mastery is not None]
        counts = {s: sum(t.status == s for t in ts) for s in m.STATUS_PROGRESS}
        skills.append(
            SkillRow(
                skill_id=sk.id,
                name=sk.name,
                priority=sk.priority,
                optional=sk.is_optional,
                progress=m.overall_progress(ts)
                if any(t.mandatory for t in ts)
                else round(100 * sum(m.STATUS_PROGRESS[t.status] for t in ts) / len(ts), 1),
                mastery=round(sum(scored) / len(scored), 1) if scored else None,
                topics=len(ts),
                status_counts=counts,
            )
        )
    scored_topics = sorted(
        (t for t in topics if t.mastery is not None), key=lambda t: t.mastery or 0
    )
    last_mock = next(
        (s.ended_at or s.created_at for s in src.mocks if s.status == "completed"), None
    )
    days_left = (
        (src.goal.interview_date - as_of.date()).days
        if src.goal and src.goal.interview_date
        else None
    )
    actions = m.next_actions(
        topics, days_to_interview=days_left, last_mock_at=last_mock, as_of=as_of
    )
    return DashboardOut(
        kit_id=kit.id,
        kit_title=kit.title,
        as_of=as_of,
        formula_version=m.FORMULA_VERSION,
        overall_progress=m.overall_progress(topics),
        readiness=ReadinessOut(**ready.__dict__),
        status_counts=status_counts,
        questions_total=sum(t.questions_total for t in topics),
        questions_attempted=sum(t.questions_attempted for t in topics),
        evaluations_total=ready.evaluations,
        skills=skills,
        topics=[_row(t) for t in topics],
        strong=[_row(t) for t in reversed(scored_topics[-3:]) if (t.mastery or 0) >= 60],
        weak=[_row(t) for t in scored_topics[:3] if (t.mastery or 0) < 75],
        pending_revisions=[
            _row(t)
            for t in sorted(
                (
                    t
                    for t in topics
                    if t.revision_due and t.revision_due <= as_of.date() + timedelta(days=1)
                ),
                key=lambda t: t.revision_due or as_of.date(),
            )
        ],
        next_actions=[NextActionOut(**a.__dict__) for a in actions],
        score_trend=score_trend,
        activity=activity,
        readiness_trend=readiness_trend,
        mock_history=[
            MockRow(
                id=s.id,
                interview_type=s.interview_type,
                status=s.status,
                overall_score=float(s.overall_score) if s.overall_score is not None else None,
                created_at=s.created_at,
            )
            for s in src.mocks[:10]
        ],
        interview_date=src.goal.interview_date if src.goal else None,
        days_to_interview=days_left,
        target_role=src.goal.target_role if src.goal else None,
        target_level=src.goal.target_level if src.goal else None,
        filters={
            "kit_id": str(kit.id),
            "skill_id": str(skill_id) if skill_id else None,
            "from": start.isoformat(),
            "to": end.isoformat(),
        },
    )


async def count_user_evaluations(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(Evaluation).where(Evaluation.user_id == user_id)
        )
        or 0
    )
