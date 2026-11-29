"""Pure formula tests with hand-calculated expectations (reproducibility = same in, same out)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.progress import metrics as m

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def topic(priority: str = "medium", *, mandatory: bool = True, title: str = "T") -> m.TopicInfo:
    return m.TopicInfo(
        id=uuid.uuid4(),
        title=title,
        skill_id=uuid.uuid4(),
        skill_name="S",
        priority=priority,
        mandatory=mandatory,
        question_ids=(uuid.uuid4(),),
    )


def scored(
    t: m.TopicInfo,
    score: float,
    days_ago: float = 0,
    context: str = "practice",
    q: uuid.UUID | None = None,
) -> m.Scored:
    return m.Scored(
        topic_id=t.id,
        question_id=q,
        context=context,
        score=score,
        at=NOW - timedelta(days=days_ago),
    )


def progress(
    t: m.TopicInfo, *s: m.Scored, mentor: int = 0, changed: list[datetime] | None = None
) -> m.TopicProgress:
    return m.topic_progress(
        m.TopicInputs(
            topic=t, scored=list(s), mentor_activity=[NOW] * mentor, content_changed=changed or []
        ),
        NOW,
    )


def test_mastery_recency_and_mock_weighting() -> None:
    t = topic()
    # 80 today (w=1) + 40 fourteen days ago (w=0.5): (80 + 20) / 1.5
    assert m.mastery([scored(t, 80), scored(t, 40, 14)], NOW) == pytest.approx(66.7)
    # mock counts double: (2*90 + 60) / 3
    assert m.mastery([scored(t, 90, context="mock"), scored(t, 60)], NOW) == 80.0
    assert m.mastery([], NOW) is None


@pytest.mark.parametrize(
    ("scores", "days"),
    [
        ([50], 1),
        ([70], 3),
        ([80], 7),
        ([80, 80], 14),
        ([60, 80, 80, 80], 30),
        ([80, 50], 1),
    ],
)
def test_revision_intervals(scores: list[float], days: int) -> None:
    assert m.revision_interval_days(scores) == days


def test_status_progression() -> None:
    t = topic()
    assert progress(t).status == "not_started"
    assert progress(t, mentor=1).status == "in_progress"
    assert progress(t, scored(t, 80), scored(t, 80)).status == "in_progress"
    assert progress(t, *(scored(t, 80) for _ in range(3))).status == "practiced"
    assert progress(t, scored(t, 70, context="mock")).status == "assessed"
    done = progress(t, scored(t, 85, context="mock"))
    assert done.status == "completed" and done.revision_due == (NOW + timedelta(days=7)).date()


def test_needs_revision_reasons() -> None:
    t = topic()
    low = progress(t, scored(t, 40))
    assert low.status == "needs_revision" and "below 60" in low.reasons[0]
    overdue = progress(t, scored(t, 80, days_ago=10, context="mock"))
    assert overdue.status == "needs_revision" and overdue.revision_overdue
    changed = progress(t, scored(t, 90, context="mock"), changed=[NOW + timedelta(hours=-0.5)])
    assert changed.status == "completed"  # change happened BEFORE the attempt: fine
    changed_after = progress(
        t, scored(t, 90, days_ago=1, context="mock"), changed=[NOW - timedelta(hours=1)]
    )
    assert changed_after.status == "needs_revision" and changed_after.content_changed


def test_as_of_ignores_future_records() -> None:
    t = topic()
    inputs = m.TopicInputs(topic=t, scored=[scored(t, 90, days_ago=-1)])  # tomorrow
    assert m.topic_progress(inputs, NOW).status == "not_started"


def test_readiness_formula_by_hand() -> None:
    a, b, opt = topic("high"), topic("low"), topic("high", mandatory=False)
    tps = [
        progress(a, scored(a, 80, context="mock")),
        progress(b),
        progress(opt, scored(opt, 10)),
    ]  # optional topics don't count
    r = m.readiness(tps, mock_scores_recent_first=[70], evaluations=2)
    # mastery = (3*.8 + 1*0)/4 = .6 ; coverage = 3/4 ; mock = .70 ; debt = 0
    assert r.mastery == pytest.approx(0.6) and r.coverage == pytest.approx(0.75)
    assert r.mock == pytest.approx(0.7) and r.debt == 0
    assert r.score == pytest.approx(
        100 * (0.35 * 0.6 + 0.25 * 0.75 + 0.30 * 0.7), abs=0.06
    )  # 1-dp rounding
    assert r.confidence == "low" and r.band == 15
    assert m.readiness(tps, [], 20).confidence == "high"
    assert m.overall_progress(tps) == pytest.approx(100 * (3 * 1.0 + 1 * 0) / 4)


def test_readiness_median_of_last_three_mocks_and_debt() -> None:
    a = topic()
    tps = [progress(a, scored(a, 30))]  # needs revision → debt 1.0
    r = m.readiness(tps, mock_scores_recent_first=[50, 90, 10, 100], evaluations=6)
    assert r.mock == pytest.approx(0.5) and r.debt == 1.0  # median(50, 90, 10) = 50


def test_next_actions_order() -> None:
    hi, lo, weak, due = (
        topic("high", title="Hi"),
        topic("low", title="Lo"),
        topic(title="Weak"),
        topic(title="Due"),
    )
    tps = [
        progress(hi),
        progress(lo),
        progress(weak, scored(weak, 40)),
        progress(due, scored(due, 80, days_ago=10, context="mock")),
    ]
    acts = m.next_actions(tps, days_to_interview=5, last_mock_at=None, as_of=NOW)
    assert [a.kind for a in acts] == ["focus", "revise", "practise_weak", "start", "start"]
    assert acts[3].title == "Start Hi"  # high priority before low
    practiced = [
        progress(t, *(scored(t, 80) for _ in range(3))) for t in (topic(), topic(), topic())
    ]
    acts2 = m.next_actions(practiced, days_to_interview=None, last_mock_at=None, as_of=NOW)
    assert acts2[0].kind == "mock"


def test_deterministic() -> None:
    t = topic()
    inp = m.TopicInputs(topic=t, scored=[scored(t, 70), scored(t, 90, 3, "mock")])
    assert m.topic_progress(inp, NOW) == m.topic_progress(inp, NOW)
