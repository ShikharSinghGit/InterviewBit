"""The schedule is a pure function: same inputs → same plan."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.modules.kits.schedule import build_schedule
from app.modules.kits.schemas import SkillOut, TopicOut

TODAY = date(2026, 12, 1)


def topic(title: str, minutes: int, *, optional: bool = False, pos: int = 0) -> TopicOut:
    return TopicOut(
        id=uuid.uuid4(),
        title=title,
        description=None,
        priority="medium",
        optional=optional,
        est_minutes=minutes,
        notes=None,
        source="ai",
        position=pos,
        questions=[],
    )


def skill(
    name: str,
    priority: str,
    topics: list[TopicOut],
    *,
    kind: str = "technical",
    optional: bool = False,
) -> SkillOut:
    return SkillOut(
        id=uuid.uuid4(),
        name=name,
        kind=kind,
        priority=priority,
        optional=optional,
        rationale=None,
        source="ai",
        position=0,
        topics=topics,
    )


def learn_titles(plan: object) -> list[str]:
    return [i.title for d in plan.days for i in d.items if i.kind == "learn"]  # type: ignore[attr-defined]


def test_orders_by_priority_and_keeps_kit_order() -> None:
    skills = [
        skill("Low", "low", [topic("L1", 30)]),
        skill("High", "high", [topic("H1", 30, pos=0), topic("H2", 30, pos=1)]),
        skill("Opt", "high", [topic("O1", 30)], optional=True),
    ]
    plan = build_schedule(
        skills, today=TODAY, interview_date=None, duration_days=28, hours_per_week=7
    )
    assert learn_titles(plan)[:4] == ["H1", "H2", "L1", "O1"]  # mandatory first, then optional
    assert plan.minutes_per_day == 60 and plan.warnings == []


def test_long_topic_spills_across_days_and_mocks_are_reserved() -> None:
    skills = [
        skill("A", "high", [topic("Big", 150)]),
        skill("Behavioral", "medium", [topic("STAR", 30)], kind="behavioral"),
    ]
    plan = build_schedule(
        skills, today=TODAY, interview_date=None, duration_days=10, hours_per_week=7
    )
    big = [i for d in plan.days for i in d.items if i.title == "Big"]
    assert [i.minutes for i in big] == [60, 60, 30] and [i.continued for i in big] == [
        False,
        True,
        True,
    ]
    mocks = [i.title for d in plan.days for i in d.items if i.kind == "mock"]
    assert mocks == ["Technical mock interview", "Behavioral mock interview"]  # 20% of 10 days
    assert plan.days[-1].date == TODAY + timedelta(days=9)


def test_weekly_revision_and_assessment_day() -> None:
    skills = [skill("A", "high", [topic(f"T{i}", 60, pos=i) for i in range(10)])]
    plan = build_schedule(
        skills, today=TODAY, interview_date=None, duration_days=21, hours_per_week=7
    )
    day7 = next(d for d in plan.days if d.date == TODAY + timedelta(days=6))
    assert {i.kind for i in day7.items} == {"revise", "assess"}
    assert "T0" in day7.items[0].title


def test_interview_date_defines_the_window() -> None:
    plan = build_schedule(
        [skill("A", "high", [topic("T", 30)])],
        today=TODAY,
        interview_date=TODAY + timedelta(days=15),
        duration_days=90,
        hours_per_week=None,
    )
    assert plan.end == TODAY + timedelta(days=14) and plan.days_available == 15
    assert plan.minutes_per_day == round(6 * 60 / 7)  # default 6 h/week


def test_warns_when_mandatory_work_does_not_fit() -> None:
    skills = [skill("A", "high", [topic(f"T{i}", 240, pos=i) for i in range(10)])]
    plan = build_schedule(
        skills, today=TODAY, interview_date=None, duration_days=7, hours_per_week=7
    )
    assert plan.unscheduled_topics and "Not enough time" in plan.warnings[0]


def test_optional_overflow_is_a_soft_warning() -> None:
    skills = [
        skill("A", "high", [topic("Core", 60)]),
        skill("B", "low", [topic(f"Extra{i}", 240, optional=True) for i in range(5)]),
    ]
    plan = build_schedule(
        skills, today=TODAY, interview_date=None, duration_days=7, hours_per_week=7
    )
    assert "Core" in learn_titles(plan)
    assert any("optional topic(s) didn't fit" in w for w in plan.warnings)


def test_very_short_window_has_no_mock_days() -> None:
    plan = build_schedule(
        [skill("A", "high", [topic("T", 30)])],
        today=TODAY,
        interview_date=None,
        duration_days=3,
        hours_per_week=7,
    )
    assert not any(i.kind == "mock" for d in plan.days for i in d.items)
    assert any("no days reserved" in w for w in plan.warnings)
