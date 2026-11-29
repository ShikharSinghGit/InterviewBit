"""Progress & readiness formulas — PURE functions over plain data (no DB, no AI, no clock).

Everything the dashboard shows is computed from source records by these functions, so the same
inputs always give the same outputs (reproducible), and `as_of` lets us recompute any past date
(used for the readiness trend). Bump FORMULA_VERSION whenever a rule or constant changes.
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

FORMULA_VERSION = 1

HALF_LIFE_DAYS = 14
MOCK_WEIGHT = 2.0  # mock-interview answers count double (they are the assessment mode)
PRACTICED_MIN_ATTEMPTS = 3
REVISION_THRESHOLD = 60.0
COMPLETED_THRESHOLD = 75.0
PRIORITY_WEIGHT = {"high": 3, "medium": 2, "low": 1}
STATUS_PROGRESS = {
    "not_started": 0.0,
    "in_progress": 0.25,
    "practiced": 0.5,
    "needs_revision": 0.5,
    "assessed": 0.75,
    "completed": 1.0,
}
READINESS_WEIGHTS = {"mastery": 0.35, "coverage": 0.25, "mock": 0.30, "debt": -0.10}

Status = Literal[
    "not_started", "in_progress", "practiced", "assessed", "needs_revision", "completed"
]

# --------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class Scored:
    """One evaluated answer (from attempts + evaluations)."""

    topic_id: uuid.UUID
    question_id: uuid.UUID | None
    context: str  # practice | mock
    score: float  # 0-100
    at: datetime


@dataclass(frozen=True)
class TopicInfo:
    id: uuid.UUID
    title: str
    skill_id: uuid.UUID
    skill_name: str
    priority: str
    mandatory: bool
    question_ids: tuple[uuid.UUID, ...] = ()


@dataclass
class TopicInputs:
    topic: TopicInfo
    scored: list[Scored] = field(default_factory=list)
    mentor_activity: list[datetime] = field(default_factory=list)
    content_changed: list[datetime] = field(default_factory=list)  # kit versions changing it


# --------------------------------------------------------------------------- per topic


@dataclass(frozen=True)
class TopicProgress:
    topic_id: uuid.UUID
    title: str
    skill_id: uuid.UUID
    skill_name: str
    priority: str
    mandatory: bool
    status: Status
    reasons: tuple[str, ...]
    mastery: float | None  # 0-100, None when never scored
    practice_attempts: int
    mock_attempts: int
    last_score: float | None
    last_practiced: datetime | None
    revision_due: date | None
    revision_overdue: bool
    content_changed: bool
    questions_total: int
    questions_attempted: int


def mastery(scored: list[Scored], as_of: datetime) -> float | None:
    """Recency-weighted mean score: weight = context weight * 0.5 ** (age_days / 14)."""
    if not scored:
        return None
    num = den = 0.0
    for s in scored:
        age = max(0.0, (as_of - s.at).total_seconds() / 86400)
        w = (MOCK_WEIGHT if s.context == "mock" else 1.0) * 0.5 ** (age / HALF_LIFE_DAYS)
        num += w * s.score
        den += w
    return round(num / den, 1)


def revision_interval_days(scores_oldest_first: list[float]) -> int:
    """Spaced repetition: weak → 1 day, ok → 3 days, good streak → 7 / 14 / 30 days."""
    last = scores_oldest_first[-1]
    if last < REVISION_THRESHOLD:
        return 1
    if last < COMPLETED_THRESHOLD:
        return 3
    streak = 0
    for s in reversed(scores_oldest_first):
        if s < COMPLETED_THRESHOLD:
            break
        streak += 1
    return {1: 7, 2: 14}.get(streak, 30)


def topic_progress(inp: TopicInputs, as_of: datetime) -> TopicProgress:
    t = inp.topic
    scored = sorted((s for s in inp.scored if s.at <= as_of), key=lambda s: s.at)
    mentor = [m for m in inp.mentor_activity if m <= as_of]
    practice = [s for s in scored if s.context == "practice"]
    mock = [s for s in scored if s.context == "mock"]
    m = mastery(scored, as_of)
    last = scored[-1] if scored else None
    due: date | None = None
    overdue = False
    if last is not None:
        due = (last.at + timedelta(days=revision_interval_days([s.score for s in scored]))).date()
        overdue = due < as_of.date()
    changed = last is not None and any(last.at < c <= as_of for c in inp.content_changed)
    attempted = {s.question_id for s in scored if s.question_id}

    reasons: list[str] = []
    status: Status
    if not scored:
        status = "in_progress" if mentor else "not_started"
    else:
        if m is not None and m < REVISION_THRESHOLD:
            reasons.append(f"mastery {m:.0f}% is below {REVISION_THRESHOLD:.0f}%")
        if overdue:
            reasons.append(f"revision was due on {due}")
        if changed:
            reasons.append("topic content changed after you last practised it")
        if reasons:
            status = "needs_revision"
        elif mock and m is not None and m >= COMPLETED_THRESHOLD:
            status = "completed"
        elif mock:
            status = "assessed"
        elif len(practice) >= PRACTICED_MIN_ATTEMPTS:
            status = "practiced"
        else:
            status = "in_progress"
    return TopicProgress(
        topic_id=t.id,
        title=t.title,
        skill_id=t.skill_id,
        skill_name=t.skill_name,
        priority=t.priority,
        mandatory=t.mandatory,
        status=status,
        reasons=tuple(reasons),
        mastery=m,
        practice_attempts=len(practice),
        mock_attempts=len(mock),
        last_score=last.score if last else None,
        last_practiced=last.at if last else None,
        revision_due=due,
        revision_overdue=overdue,
        content_changed=changed,
        questions_total=len(t.question_ids),
        questions_attempted=len(attempted & set(t.question_ids)),
    )


# --------------------------------------------------------------------------- aggregates


@dataclass(frozen=True)
class Readiness:
    score: float  # 0-100
    mastery: float  # components 0-1
    coverage: float
    mock: float
    debt: float
    confidence: Literal["low", "medium", "high"]
    band: float  # ± points
    evaluations: int
    formula_version: int = FORMULA_VERSION


def _weighted(topics: list[TopicProgress], value: dict[uuid.UUID, float]) -> float:
    mandatory = [t for t in topics if t.mandatory]
    total = sum(PRIORITY_WEIGHT.get(t.priority, 2) for t in mandatory)
    if not total:
        return 0.0
    return (
        sum(PRIORITY_WEIGHT.get(t.priority, 2) * value.get(t.topic_id, 0.0) for t in mandatory)
        / total
    )


def overall_progress(topics: list[TopicProgress]) -> float:
    """Priority-weighted status progress over mandatory topics, 0-100."""
    return round(
        100 * _weighted(topics, {t.topic_id: STATUS_PROGRESS[t.status] for t in topics}), 1
    )


def readiness(
    topics: list[TopicProgress], mock_scores_recent_first: list[float], evaluations: int
) -> Readiness:
    mastery_c = _weighted(topics, {t.topic_id: (t.mastery or 0.0) / 100 for t in topics})
    coverage = _weighted(topics, {t.topic_id: 1.0 for t in topics if t.mock_attempts > 0})
    mock = (
        statistics.median(mock_scores_recent_first[:3]) / 100 if mock_scores_recent_first else 0.0
    )
    mandatory = [t for t in topics if t.mandatory]
    debt = (
        (sum(t.status == "needs_revision" for t in mandatory) / len(mandatory))
        if mandatory
        else 0.0
    )
    w = READINESS_WEIGHTS
    raw = w["mastery"] * mastery_c + w["coverage"] * coverage + w["mock"] * mock + w["debt"] * debt
    confidence: Literal["low", "medium", "high"] = (
        "low" if evaluations < 5 else "medium" if evaluations < 20 else "high"
    )
    return Readiness(
        score=round(max(0.0, min(100.0, 100 * raw)), 1),
        mastery=round(mastery_c, 3),
        coverage=round(coverage, 3),
        mock=round(mock, 3),
        debt=round(debt, 3),
        confidence=confidence,
        band={"low": 15.0, "medium": 10.0, "high": 5.0}[confidence],
        evaluations=evaluations,
    )


@dataclass(frozen=True)
class NextAction:
    kind: Literal["revise", "review_changed", "practise_weak", "start", "mock", "focus"]
    title: str
    detail: str
    topic_id: uuid.UUID | None = None


def next_actions(
    topics: list[TopicProgress],
    *,
    days_to_interview: int | None,
    last_mock_at: datetime | None,
    as_of: datetime,
    limit: int = 5,
) -> list[NextAction]:
    """Deterministic recommendations, most urgent first."""
    out: list[NextAction] = []
    if days_to_interview is not None and 0 <= days_to_interview <= 7:
        out.append(
            NextAction(
                "focus",
                f"Interview in {days_to_interview} days",
                "Prioritise revising weak topics and a full mock interview.",
            )
        )
    for t in sorted(
        (t for t in topics if t.revision_overdue), key=lambda t: t.revision_due or as_of.date()
    ):
        out.append(
            NextAction(
                "revise", f"Revise {t.title}", f"Revision was due on {t.revision_due}.", t.topic_id
            )
        )
    for t in (t for t in topics if t.content_changed):
        out.append(
            NextAction(
                "review_changed",
                f"Review changed topic: {t.title}",
                "The topic changed after you practised it. Practise it again "
                "or regenerate its plan with AI.",
                t.topic_id,
            )
        )
    for t in sorted(
        (
            t
            for t in topics
            if t.mastery is not None
            and t.mastery < REVISION_THRESHOLD
            and not t.revision_overdue
            and not t.content_changed
        ),
        key=lambda t: t.mastery or 0,
    ):
        out.append(
            NextAction(
                "practise_weak", f"Practise {t.title}", f"Mastery is {t.mastery:.0f}%.", t.topic_id
            )
        )
    rank = {"high": 0, "medium": 1, "low": 2}
    for t in sorted(
        (t for t in topics if t.status == "not_started" and t.mandatory),
        key=lambda t: rank.get(t.priority, 1),
    ):
        out.append(
            NextAction(
                "start",
                f"Start {t.title}",
                f"{t.priority.title()}-priority topic in {t.skill_name}.",
                t.topic_id,
            )
        )
    practiced = sum(t.status in ("practiced", "assessed", "completed") for t in topics)
    if practiced >= 3 and (last_mock_at is None or as_of - last_mock_at > timedelta(days=7)):
        out.insert(
            1 if out and out[0].kind == "focus" else 0,
            NextAction(
                "mock",
                "Take a mock interview",
                "You've practised several topics; test them under interview conditions.",
            ),
        )
    return out[:limit]
