"""Deterministic study schedule (pure function, no AI, no database).

Derived on demand from the kit + goal, so it is always consistent with the latest kit and
reproducible for the same inputs. Rules:
- Window: today → day before the interview (or kit.duration_days if no date).
- Daily budget = hours_per_week / 7 (default 6 h/week), at least 30 min.
- The final ~20 % of days (≥1 day when the window is ≥ 5 days) is reserved for mock
  interviews and final revision.
- Learning order: mandatory before optional; within that, technology priority (high → low)
  then the kit's own order. Topics can spill across days.
- Every 7th study day is a revision + self-assessment day for that week's topics.
- If mandatory study time doesn't fit, `warnings` explain by how much.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.modules.kits.schemas import SkillOut

DEFAULT_HOURS_PER_WEEK = 6
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

ItemKind = Literal["learn", "revise", "assess", "mock"]


class ScheduleItem(BaseModel):
    kind: ItemKind
    title: str
    minutes: int
    skill: str | None = None
    topic_id: str | None = None
    continued: bool = False


class ScheduleDay(BaseModel):
    date: date
    items: list[ScheduleItem]


class ScheduleOut(BaseModel):
    start: date
    end: date
    days_available: int
    minutes_per_day: int
    study_minutes_needed: int
    mandatory_minutes_needed: int
    study_minutes_available: int
    days: list[ScheduleDay]
    unscheduled_topics: list[str]
    warnings: list[str]
    completion_criteria: list[str]


COMPLETION_CRITERIA = [
    "Every mandatory topic has been studied and practised at least 3 times.",
    "Every mandatory topic has an assessment score of at least 75%.",
    "No mandatory topic is marked 'Needs revision'.",
    "At least 2 full mock interviews completed, with the last one at 70% or higher.",
    "Scores are AI-assisted estimates and do not guarantee interview outcomes.",
]


@dataclass
class _Pending:
    topic: _Topic
    remaining: int
    started: bool = False


@dataclass
class _Topic:
    id: str
    title: str
    skill: str
    minutes: int
    mandatory: bool
    rank: tuple[int, int, int, int]


def _ordered_topics(skills: list[SkillOut]) -> list[_Topic]:
    topics: list[_Topic] = []
    for s_index, sk in enumerate(skills):
        for t in sk.topics:
            mandatory = not (sk.optional or t.optional)
            topics.append(
                _Topic(
                    id=str(t.id),
                    title=t.title,
                    skill=sk.name,
                    minutes=t.est_minutes,
                    mandatory=mandatory,
                    rank=(
                        0 if mandatory else 1,
                        PRIORITY_RANK.get(sk.priority, 1),
                        s_index,
                        t.position,
                    ),
                )
            )
    return sorted(topics, key=lambda t: t.rank)


def build_schedule(
    skills: list[SkillOut],
    *,
    today: date,
    interview_date: date | None,
    duration_days: int,
    hours_per_week: int | None,
) -> ScheduleOut:
    if interview_date and interview_date > today:
        end = interview_date - timedelta(days=1)
    else:
        end = today + timedelta(days=max(1, duration_days) - 1)
    n_days = (end - today).days + 1
    per_day = max(30, round((hours_per_week or DEFAULT_HOURS_PER_WEEK) * 60 / 7))
    reserve = 0 if n_days < 5 else max(1, math.floor(n_days * 0.2))
    study_days = n_days - reserve

    topics = _ordered_topics(skills)
    needed = sum(t.minutes for t in topics)
    mandatory_needed = sum(t.minutes for t in topics if t.mandatory)
    days = [ScheduleDay(date=today + timedelta(days=i), items=[]) for i in range(n_days)]

    queue = [_Pending(t, t.minutes) for t in topics]
    week_topics: list[_Topic] = []
    available = 0
    for d in range(study_days):
        day = days[d]
        if (d + 1) % 7 == 0 and week_topics:
            titles = ", ".join(dict.fromkeys(t.title for t in week_topics))[:300]
            day.items.append(
                ScheduleItem(kind="revise", title=f"Revise: {titles}", minutes=per_day // 2)
            )
            day.items.append(
                ScheduleItem(
                    kind="assess",
                    title="Self-assessment on this week's topics",
                    minutes=per_day - per_day // 2,
                )
            )
            week_topics = []
            continue
        budget = per_day
        available += per_day
        while budget > 0 and queue:
            pending = queue[0]
            topic, remaining, started = pending.topic, pending.remaining, pending.started
            chunk = min(budget, remaining)
            day.items.append(
                ScheduleItem(
                    kind="learn",
                    title=topic.title,
                    minutes=chunk,
                    skill=topic.skill,
                    topic_id=topic.id,
                    continued=started,
                )
            )
            budget -= chunk
            if chunk == remaining:
                queue.pop(0)
                week_topics.append(topic)
            else:
                pending.remaining, pending.started = remaining - chunk, True
    # Reserved final days: mocks alternate with focused revision.
    mock_kinds = ["Technical mock interview"]
    if any(sk.kind == "system_design" for sk in skills):
        mock_kinds.append("System design mock interview")
    if any(sk.kind == "behavioral" for sk in skills):
        mock_kinds.append("Behavioral mock interview")
    for i, d in enumerate(range(study_days, n_days)):
        days[d].items.append(
            ScheduleItem(
                kind="mock", title=mock_kinds[i % len(mock_kinds)], minutes=min(60, per_day)
            )
        )
        if per_day > 60:
            days[d].items.append(
                ScheduleItem(kind="revise", title="Revise weakest topics", minutes=per_day - 60)
            )

    unscheduled = [p.topic.title for p in queue]
    warnings: list[str] = []
    mandatory_left = sum(p.remaining for p in queue if p.topic.mandatory)
    if mandatory_left:
        warnings.append(
            f"Not enough time: about {math.ceil(mandatory_left / 60)} more hours are needed for "
            "mandatory topics. Mark some topics optional, lower estimates, increase hours per "
            "week, or extend the preparation window."
        )
    elif unscheduled:
        warnings.append(f"{len(unscheduled)} optional topic(s) didn't fit and are unscheduled.")
    if reserve == 0:
        warnings.append("Less than 5 days available: no days reserved for mock interviews.")

    return ScheduleOut(
        start=today,
        end=end,
        days_available=n_days,
        minutes_per_day=per_day,
        study_minutes_needed=needed,
        mandatory_minutes_needed=mandatory_needed,
        study_minutes_available=available,
        days=[d for d in days if d.items],
        unscheduled_topics=unscheduled,
        warnings=warnings,
        completion_criteria=COMPLETION_CRITERIA,
    )
