"""Pure tests for the deterministic half of the kit-change agent."""

from __future__ import annotations

import uuid

from app.modules.kits.models import KitQuestion, KitSkill, KitTopic
from app.modules.kits.ops import KitRows
from app.modules.kits.proposal_plan import (
    Expansion,
    PlannedChange,
    build_changes,
    build_handles,
    validate_plan,
)


def make_rows() -> KitRows:
    rows = KitRows()
    for si, (name, prio) in enumerate([("React", "high"), ("FastAPI", "medium")]):
        sk = KitSkill(
            id=uuid.uuid4(),
            name=name,
            kind="technical",
            priority=prio,
            position=si,
            is_optional=False,
            deleted_at=None,
        )
        rows.skills[sk.id] = sk
        for ti in range(2):
            t = KitTopic(
                id=uuid.uuid4(),
                kit_skill_id=sk.id,
                title=f"{name} topic {ti + 1}",
                description=None,
                priority="medium",
                position=ti,
                is_optional=False,
                est_minutes=60,
                deleted_at=None,
            )
            rows.topics[t.id] = t
            q = KitQuestion(
                id=uuid.uuid4(), topic_id=t.id, prompt="Q?", position=0, deleted_at=None
            )
            rows.questions[q.id] = q
    return rows


def change(action: str, reason: str = "because", **kw: object) -> PlannedChange:
    return PlannedChange.model_validate({"action": action, "reason": reason, **kw})


def test_handles_listing_hides_ids() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    assert set(h.skills) == {"S1", "S2"} and set(h.topics) == {"S1.T1", "S1.T2", "S2.T1", "S2.T2"}
    assert "S1 React [technical, priority high]" in h.listing
    assert all(str(i) not in h.listing for i in rows.skills)  # no database ids in the prompt


def test_unknown_handles_and_missing_fields_become_repair_errors() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    resolved, errors = validate_plan(
        [
            change("remove_topic", target="S9.T1"),
            change("set_skill_priority", target="S1"),  # missing priority
            change("add_skill", name="react"),  # already in kit (case-insensitive)
            change("set_duration", days=0),
        ],
        rows,
        h,
    )
    assert resolved == [] and len(errors) == 4
    assert "S9.T1" in errors[0] and "already in the kit" in errors[2]


def test_counts_are_capped_and_duplicates_dropped() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    resolved, errors = validate_plan(
        [
            change("add_topics", target="S1", focus="advanced", count=50),
            change("add_topics", target="S1", focus="again", count=2),
        ],
        rows,
        h,
    )
    assert errors == [] and len(resolved) == 1 and resolved[0].count == 5


def test_questions_on_a_technology_spread_over_its_topics() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    (r,), _ = validate_plan(
        [change("add_questions", target="S2", count=2, qtype="coding")], rows, h
    )
    assert r.topic_ids == [h.topics["S2.T1"], h.topics["S2.T2"]] and r.qtype == "coding"


def test_changes_to_a_removed_technology_are_dropped() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    resolved, _ = validate_plan(
        [
            change("remove_skill", target="S1"),
            change("set_topic_priority", target="S1.T1", priority="high"),
            change("add_topics", target="S1", count=1),
            change("set_skill_priority", target="S2", priority="high"),
        ],
        rows,
        h,
    )
    assert [r.action for r in resolved] == ["remove_skill", "set_skill_priority"]


def test_previews_carry_impact_ops_and_skip_noops() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    resolved, _ = validate_plan(
        [
            change("remove_skill", target="S1"),
            change("set_skill_priority", target="S2", priority="medium"),  # already medium: no-op
            change("add_skill", name="AWS", priority="high"),
            change("set_duration", days=15),
        ],
        rows,
        h,
    )
    expansion = Expansion(
        topics={
            2: [
                {
                    "title": "IAM",
                    "description": "d",
                    "priority": "high",
                    "est_minutes": 45,
                    "questions": [],
                }
            ]
        }
    )
    changes = build_changes(resolved, rows, expansion, interview_date_set=True)
    assert [c["title"] for c in changes] == [
        "Remove technology: React",
        "Add technology: AWS",
        "Preparation window → 15 days",
    ]
    assert [c["index"] for c in changes] == [0, 1, 2]
    removal = changes[0]
    assert removal["impact"]["topics_removed"] == 2 and removal["impact"]["questions_removed"] == 2
    assert removal["ops"] == [{"op": "remove_skill", "kit_skill_id": str(h.skills["S1"])}]
    assert changes[1]["ops"][0]["topics"][0]["title"] == "IAM"
    assert "interview date" in changes[2]["details"][0]


def test_add_without_generated_content_is_dropped() -> None:
    rows = make_rows()
    h = build_handles(rows, duration_days=28)
    resolved, _ = validate_plan([change("add_skill", name="Go")], rows, h)
    assert build_changes(resolved, rows, Expansion(), interview_date_set=False) == []
