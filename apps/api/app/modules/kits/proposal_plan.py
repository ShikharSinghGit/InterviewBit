"""AI change proposals: what the model may say, and how the backend turns it into safe ops.

The model sees the kit as a compact listing with HANDLES (S2 = 2nd technology, S2.T3 = its 3rd
topic) and answers with typed actions. The backend:
  1. resolves handles → real ids (unknown handle = validation error fed back to the model),
  2. enforces action-specific rules and drops conflicting/duplicate changes,
  3. (after content expansion) converts each change into kit operations + a human preview.
The model never sees or produces database ids, and cannot write anything by itself.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.modules.kits.ops import KitRows

Action = Literal[
    "add_skill",
    "remove_skill",
    "set_skill_priority",
    "set_skill_optional",
    "add_topics",
    "remove_topic",
    "set_topic_priority",
    "set_topic_optional",
    "set_topic_minutes",
    "add_questions",
    "set_duration",
]
Priority = Literal["high", "medium", "low"]
QType = Literal["conceptual", "coding", "system_design", "behavioral", "practical"]

MAX_CHANGES = 12
MAX_NEW_TOPICS = 5
MAX_NEW_QUESTIONS = 5


class PlannedChange(BaseModel):
    action: Action
    target: str | None = Field(None, description="Handle like S2 or S2.T3 (existing items only)")
    name: str | None = Field(None, description="Name of a NEW technology (add_skill)")
    focus: str | None = Field(None, description="What new topics/questions should cover")
    count: int | None = Field(None, description="How many topics/questions to add (1-5)")
    priority: Priority | None = None
    optional: bool | None = None
    minutes: int | None = None
    days: int | None = None
    qtype: QType | None = None
    reason: str = Field(description="One sentence: why this change serves the request")


class ChangePlanOut(BaseModel):
    understanding: str = Field(description="One sentence restating what the user wants")
    feasible: bool
    message_to_user: str = Field(description="Short note; explain if not feasible or unclear")
    changes: list[PlannedChange]


# --------------------------------------------------------------------------- handles


@dataclass
class Handles:
    skills: dict[str, uuid.UUID] = field(default_factory=dict)
    topics: dict[str, uuid.UUID] = field(default_factory=dict)
    listing: str = ""


def build_handles(rows: KitRows, *, duration_days: int, extra: str = "") -> Handles:
    h = Handles()
    lines = [f"Preparation window: {duration_days} days. {extra}".strip()]
    for si, sk in enumerate(rows.live_skills(), start=1):
        sh = f"S{si}"
        h.skills[sh] = sk.id
        flags = [sk.kind, f"priority {sk.priority}"] + (["optional"] if sk.is_optional else [])
        lines.append(f"{sh} {sk.name} [{', '.join(flags)}]")
        for ti, t in enumerate(rows.live_topics(sk.id), start=1):
            th = f"{sh}.T{ti}"
            h.topics[th] = t.id
            tflags = [t.priority, f"{t.est_minutes} min"] + (["optional"] if t.is_optional else [])
            nq = len(rows.live_questions(t.id))
            lines.append(f"  {th} {t.title} [{', '.join(tflags)}, {nq} questions]")
    h.listing = "\n".join(lines)
    return h


# --------------------------------------------------------------------------- validation


@dataclass
class ResolvedChange:
    action: str
    reason: str
    skill_id: uuid.UUID | None = None
    topic_id: uuid.UUID | None = None
    topic_ids: list[uuid.UUID] = field(default_factory=list)  # add_questions spread
    name: str | None = None
    focus: str | None = None
    count: int = 1
    priority: str | None = None
    optional: bool | None = None
    minutes: int | None = None
    days: int | None = None
    qtype: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if v is not None}
        for key in ("skill_id", "topic_id"):
            if key in d:
                d[key] = str(d[key])
        d["topic_ids"] = [str(t) for t in self.topic_ids]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ResolvedChange:
        d = dict(d)
        for key in ("skill_id", "topic_id"):
            if d.get(key):
                d[key] = uuid.UUID(d[key])
        d["topic_ids"] = [uuid.UUID(t) for t in d.get("topic_ids", [])]
        return cls(**d)


def validate_plan(
    plan: list[PlannedChange], rows: KitRows, handles: Handles
) -> tuple[list[ResolvedChange], list[str]]:
    """Returns (valid changes, errors). Errors are phrased for the model's repair attempt."""
    errors: list[str] = []
    out: list[ResolvedChange] = []
    existing_names = {sk.name.lower() for sk in rows.live_skills()}
    removed_skills: set[uuid.UUID] = set()
    seen: set[tuple[str, str]] = set()

    def skill_of(i: int, c: PlannedChange) -> uuid.UUID | None:
        sid = handles.skills.get((c.target or "").strip())
        if sid is None:
            errors.append(
                f"changes[{i}] ({c.action}): target must be a technology handle like "
                f"S1, got {c.target!r}"
            )
        return sid

    def topic_of(i: int, c: PlannedChange) -> uuid.UUID | None:
        tid = handles.topics.get((c.target or "").strip())
        if tid is None:
            errors.append(
                f"changes[{i}] ({c.action}): target must be a topic handle like "
                f"S1.T2, got {c.target!r}"
            )
        return tid

    for i, c in enumerate(plan[:MAX_CHANGES]):
        key = (c.action, (c.target or c.name or "").strip().lower())
        if key in seen:
            continue  # duplicate change
        seen.add(key)
        reason = c.reason.strip()[:300] or "Requested change"
        match c.action:
            case "add_skill":
                name = (c.name or "").strip()[:80]
                if not name:
                    errors.append(f"changes[{i}] (add_skill): 'name' is required")
                elif name.lower() in existing_names:
                    errors.append(f"changes[{i}] (add_skill): '{name}' is already in the kit")
                else:
                    existing_names.add(name.lower())
                    out.append(
                        ResolvedChange(
                            "add_skill",
                            reason,
                            name=name,
                            focus=c.focus,
                            priority=c.priority or "medium",
                            count=_count(c.count, 4),
                        )
                    )
            case "remove_skill":
                if (sid := skill_of(i, c)) is not None:
                    removed_skills.add(sid)
                    out.append(ResolvedChange("remove_skill", reason, skill_id=sid))
            case "set_skill_priority" | "set_skill_optional":
                field_ok = (
                    c.priority is not None
                    if c.action == "set_skill_priority"
                    else c.optional is not None
                )
                if not field_ok:
                    errors.append(
                        f"changes[{i}] ({c.action}): missing "
                        f"{'priority' if 'priority' in c.action else 'optional'}"
                    )
                elif (sid := skill_of(i, c)) is not None:
                    out.append(
                        ResolvedChange(
                            c.action, reason, skill_id=sid, priority=c.priority, optional=c.optional
                        )
                    )
            case "add_topics":
                if (sid := skill_of(i, c)) is not None:
                    out.append(
                        ResolvedChange(
                            "add_topics",
                            reason,
                            skill_id=sid,
                            focus=c.focus,
                            count=_count(c.count, 2),
                        )
                    )
            case "remove_topic":
                if (tid := topic_of(i, c)) is not None:
                    out.append(ResolvedChange("remove_topic", reason, topic_id=tid))
            case "set_topic_priority" | "set_topic_optional" | "set_topic_minutes":
                missing = {
                    "set_topic_priority": c.priority is None,
                    "set_topic_optional": c.optional is None,
                    "set_topic_minutes": c.minutes is None,
                }[c.action]
                if missing:
                    errors.append(f"changes[{i}] ({c.action}): missing value")
                elif (tid := topic_of(i, c)) is not None:
                    out.append(
                        ResolvedChange(
                            c.action,
                            reason,
                            topic_id=tid,
                            priority=c.priority,
                            optional=c.optional,
                            minutes=max(15, min(240, c.minutes)) if c.minutes else None,
                        )
                    )
            case "add_questions":
                target = (c.target or "").strip()
                count = _count(c.count, 2)
                if target in handles.topics:
                    out.append(
                        ResolvedChange(
                            "add_questions",
                            reason,
                            focus=c.focus,
                            topic_ids=[handles.topics[target]],
                            count=count,
                            qtype=c.qtype,
                        )
                    )
                elif target in handles.skills:  # spread over the technology's topics
                    topics = [t.id for t in rows.live_topics(handles.skills[target])][:count]
                    if topics:
                        out.append(
                            ResolvedChange(
                                "add_questions",
                                reason,
                                focus=c.focus,
                                topic_ids=topics,
                                count=len(topics),
                                qtype=c.qtype,
                                skill_id=handles.skills[target],
                            )
                        )
                else:
                    errors.append(
                        f"changes[{i}] (add_questions): target must be S# or S#.T#, "
                        f"got {c.target!r}"
                    )
            case "set_duration":
                if c.days is None or not 1 <= c.days <= 365:
                    errors.append(f"changes[{i}] (set_duration): 'days' must be 1-365")
                else:
                    out.append(ResolvedChange("set_duration", reason, days=c.days))

    # A removed technology makes other changes to it (or its topics) meaningless.
    def touches_removed(r: ResolvedChange) -> bool:
        if r.action == "remove_skill":
            return False
        if r.skill_id in removed_skills:
            return True
        tids = [r.topic_id] if r.topic_id else r.topic_ids
        return any(rows.topics[t].kit_skill_id in removed_skills for t in tids if t in rows.topics)

    return [r for r in out if not touches_removed(r)], errors


def _count(value: int | None, default: int) -> int:
    return max(1, min(MAX_NEW_TOPICS, value or default))


# --------------------------------------------------------------------------- preview + ops


@dataclass
class Expansion:
    """Content the expand step generated for add_* changes (keyed by change index)."""

    topics: dict[int, list[dict[str, Any]]] = field(default_factory=dict)  # NewTopic dicts
    questions: dict[int, dict[str, list[dict[str, Any]]]] = field(default_factory=dict)


def build_changes(
    resolved: list[ResolvedChange], rows: KitRows, expansion: Expansion, *, interview_date_set: bool
) -> list[dict[str, Any]]:
    """Each proposed change = preview for humans + the exact ops that would be applied."""
    changes: list[dict[str, Any]] = []
    for i, r in enumerate(resolved):
        ops: list[dict[str, Any]] = []
        details: list[str] = []
        impact = {
            "topics_added": 0,
            "topics_removed": 0,
            "questions_added": 0,
            "questions_removed": 0,
            "affected_topic_ids": [],
        }
        kind, title = "update", ""
        sk = rows.skills.get(r.skill_id) if r.skill_id else None
        tp = rows.topics.get(r.topic_id) if r.topic_id else None
        match r.action:
            case "add_skill":
                topics = expansion.topics.get(i, [])
                if not topics:
                    continue
                kind, title = "add", f"Add technology: {r.name}"
                ops.append(
                    {
                        "op": "add_skill",
                        "name": r.name,
                        "priority": r.priority,
                        "rationale": r.reason,
                        "topics": topics,
                    }
                )
                details = [t["title"] for t in topics]
                impact["topics_added"] = len(topics)
                impact["questions_added"] = sum(len(t.get("questions", [])) for t in topics)
            case "remove_skill":
                assert sk is not None
                topics_live = rows.live_topics(sk.id)
                kind, title = "remove", f"Remove technology: {sk.name}"
                ops.append({"op": "remove_skill", "kit_skill_id": str(sk.id)})
                details = [t.title for t in topics_live]
                impact["topics_removed"] = len(topics_live)
                impact["questions_removed"] = sum(
                    len(rows.live_questions(t.id)) for t in topics_live
                )
                impact["affected_topic_ids"] = [str(t.id) for t in topics_live]
            case "set_skill_priority":
                assert sk is not None
                if sk.priority == r.priority:
                    continue
                title = f"{sk.name}: priority {sk.priority} → {r.priority}"
                ops.append(
                    {
                        "op": "update_skill",
                        "kit_skill_id": str(sk.id),
                        "set": {"priority": r.priority},
                    }
                )
            case "set_skill_optional":
                assert sk is not None
                if sk.is_optional == r.optional:
                    continue
                title = f"{sk.name}: {'optional' if r.optional else 'mandatory'}"
                ops.append(
                    {
                        "op": "update_skill",
                        "kit_skill_id": str(sk.id),
                        "set": {"optional": r.optional},
                    }
                )
            case "add_topics":
                assert sk is not None
                topics = expansion.topics.get(i, [])
                if not topics:
                    continue
                kind, title = "add", f"Add {len(topics)} topic(s) to {sk.name}"
                ops += [{"op": "add_topic", "kit_skill_id": str(sk.id), **t} for t in topics]
                details = [t["title"] for t in topics]
                impact["topics_added"] = len(topics)
                impact["questions_added"] = sum(len(t.get("questions", [])) for t in topics)
            case "replace_topics":  # section regeneration (internal action, not offered to the LLM)
                assert sk is not None
                topics = expansion.topics.get(i, [])
                if not topics:
                    continue
                old_topics = rows.live_topics(sk.id)
                title = (
                    f"Replace the {len(old_topics)} topics of {sk.name} with {len(topics)} new ones"
                )
                ops += [{"op": "remove_topic", "topic_id": str(t.id)} for t in old_topics]
                ops += [{"op": "add_topic", "kit_skill_id": str(sk.id), **t} for t in topics]
                details = [f"- {t.title}" for t in old_topics] + [f"+ {t['title']}" for t in topics]
                impact["topics_removed"], impact["topics_added"] = len(old_topics), len(topics)
                impact["questions_removed"] = sum(
                    len(rows.live_questions(t.id)) for t in old_topics
                )
                impact["questions_added"] = sum(len(t.get("questions", [])) for t in topics)
                impact["affected_topic_ids"] = [str(t.id) for t in old_topics]
            case "remove_topic":
                assert tp is not None
                kind, title = "remove", f"Remove topic: {tp.title}"
                ops.append({"op": "remove_topic", "topic_id": str(tp.id)})
                impact["topics_removed"] = 1
                impact["questions_removed"] = len(rows.live_questions(tp.id))
                impact["affected_topic_ids"] = [str(tp.id)]
            case "set_topic_priority" | "set_topic_optional" | "set_topic_minutes":
                assert tp is not None
                key, value, old = {
                    "set_topic_priority": ("priority", r.priority, tp.priority),
                    "set_topic_optional": ("optional", r.optional, tp.is_optional),
                    "set_topic_minutes": ("est_minutes", r.minutes, tp.est_minutes),
                }[r.action]
                if value == old:
                    continue
                label = {"priority": "priority", "optional": "optional", "est_minutes": "minutes"}[
                    key
                ]
                title = f"{tp.title}: {label} {old} → {value}"
                ops.append({"op": "update_topic", "topic_id": str(tp.id), "set": {key: value}})
                impact["affected_topic_ids"] = [str(tp.id)]
            case "add_questions":
                per_topic = expansion.questions.get(i, {})
                total = 0
                for tid, qs in per_topic.items():
                    ops += [{"op": "add_question", "topic_id": tid, **q} for q in qs]
                    details += [q["prompt"] for q in qs]
                    total += len(qs)
                if not total:
                    continue
                kind = "add"
                where = sk.name if sk else rows.topics[uuid.UUID(next(iter(per_topic)))].title
                title = f"Add {total} question(s) to {where}"
                impact["questions_added"] = total
            case "set_duration":
                title = f"Preparation window → {r.days} days"
                ops.append({"op": "set_duration", "days": r.days})
                if interview_date_set:
                    details = [
                        "Note: your target has an interview date; the schedule follows "
                        "that date. Change it under Resume → Your target."
                    ]
        changes.append(
            {
                "index": len(changes),
                "action": r.action,
                "kind": kind,
                "title": title,
                "details": details[:20],
                "reason": r.reason,
                "impact": impact,
                "ops": ops,
            }
        )
    return changes
