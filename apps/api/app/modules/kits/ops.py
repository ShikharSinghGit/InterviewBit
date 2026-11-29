"""Applying kit operations, snapshots and restore. All writes happen in ONE transaction with
the kit row locked (SELECT ... FOR UPDATE) and an optimistic version check, so two tabs (or a
user and a future AI proposal) can never interleave half-applied changes."""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError
from app.modules.audit import service as audit
from app.modules.goals.models import TargetGoal
from app.modules.kits import schemas as s
from app.modules.kits.models import KitQuestion, KitSkill, KitTopic, KitVersion, PrepKit
from app.modules.resumes.models import Skill
from app.modules.resumes.skills import canonicalise

EDITABLE_STATUSES = frozenset({"draft", "active"})


class InvalidOperationError(AppError):
    status, code, title = 422, "invalid_operation", "Invalid kit operation"


class VersionConflictError(ConflictError):
    code = "version_conflict"


def topic_hash(title: str, description: str | None) -> str:
    """Identity of a topic's *content*. Used to detect when previously studied material changed
    (notes, priority, order and questions deliberately don't count)."""
    norm = " ".join(f"{title}\n{description or ''}".lower().split())
    return hashlib.sha256(norm.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- loading


@dataclass
class KitRows:
    skills: dict[uuid.UUID, KitSkill] = field(default_factory=dict)
    topics: dict[uuid.UUID, KitTopic] = field(default_factory=dict)
    questions: dict[uuid.UUID, KitQuestion] = field(default_factory=dict)

    def live_skills(self) -> list[KitSkill]:
        return sorted(
            (x for x in self.skills.values() if x.deleted_at is None), key=lambda x: x.position
        )

    def live_topics(self, skill_id: uuid.UUID) -> list[KitTopic]:
        return sorted(
            (
                t
                for t in self.topics.values()
                if t.kit_skill_id == skill_id and t.deleted_at is None
            ),
            key=lambda t: t.position,
        )

    def live_questions(self, topic_id: uuid.UUID) -> list[KitQuestion]:
        return sorted(
            (q for q in self.questions.values() if q.topic_id == topic_id and q.deleted_at is None),
            key=lambda q: q.position,
        )


async def load_rows(db: AsyncSession, kit_id: uuid.UUID) -> KitRows:
    rows = KitRows()
    for sk in (await db.scalars(select(KitSkill).where(KitSkill.kit_id == kit_id))).all():
        rows.skills[sk.id] = sk
    for t in (await db.scalars(select(KitTopic).where(KitTopic.kit_id == kit_id))).all():
        rows.topics[t.id] = t
    for q in (await db.scalars(select(KitQuestion).where(KitQuestion.kit_id == kit_id))).all():
        rows.questions[q.id] = q
    return rows


async def lock_kit(db: AsyncSession, kit_id: uuid.UUID, user_id: uuid.UUID) -> PrepKit:
    kit = await db.scalar(
        select(PrepKit).where(PrepKit.id == kit_id, PrepKit.user_id == user_id).with_for_update()
    )
    if kit is None:
        raise NotFoundError("Preparation kit not found")
    return kit


def check_editable(kit: PrepKit, expected_version: int) -> None:
    if kit.status not in EDITABLE_STATUSES:
        raise ConflictError(f"This kit can't be edited while it is {kit.status}")
    if kit.current_version != expected_version:
        raise VersionConflictError(
            "The kit changed since you loaded it. Reload and try again.",
            current_version=kit.current_version,
        )


# --------------------------------------------------------------------------- snapshot / read


def snapshot(kit: PrepKit, rows: KitRows) -> dict[str, Any]:
    return {
        "duration_days": kit.duration_days,
        "skills": [
            {
                "id": str(sk.id),
                "skill_id": str(sk.skill_id) if sk.skill_id else None,
                "name": sk.name,
                "kind": sk.kind,
                "priority": sk.priority,
                "optional": sk.is_optional,
                "rationale": sk.rationale,
                "source": sk.source,
                "topics": [
                    {
                        "id": str(t.id),
                        "title": t.title,
                        "description": t.description,
                        "priority": t.priority,
                        "optional": t.is_optional,
                        "est_minutes": t.est_minutes,
                        "notes": t.notes,
                        "source": t.source,
                        "questions": [
                            {
                                "id": str(q.id),
                                "prompt": q.prompt,
                                "qtype": q.qtype,
                                "difficulty": q.difficulty,
                                "key_points": q.key_points,
                                "source": q.source,
                            }
                            for q in rows.live_questions(t.id)
                        ],
                    }
                    for t in rows.live_topics(sk.id)
                ],
            }
            for sk in rows.live_skills()
        ],
    }


def kit_tree(rows: KitRows) -> tuple[list[s.SkillOut], s.KitTotals]:
    skills_out: list[s.SkillOut] = []
    topics = questions = minutes = mandatory = 0
    for sk in rows.live_skills():
        topic_out = []
        for t in rows.live_topics(sk.id):
            qs = [
                s.QuestionOut(
                    id=q.id,
                    prompt=q.prompt,
                    qtype=q.qtype,
                    difficulty=q.difficulty,
                    key_points=q.key_points,
                    source=q.source,
                    position=q.position,
                )
                for q in rows.live_questions(t.id)
            ]
            topic_out.append(
                s.TopicOut(
                    id=t.id,
                    title=t.title,
                    description=t.description,
                    priority=t.priority,
                    optional=t.is_optional,
                    est_minutes=t.est_minutes,
                    notes=t.notes,
                    source=t.source,
                    position=t.position,
                    questions=qs,
                )
            )
            topics += 1
            questions += len(qs)
            minutes += t.est_minutes
            if not (t.is_optional or sk.is_optional):
                mandatory += t.est_minutes
        skills_out.append(
            s.SkillOut(
                id=sk.id,
                name=sk.name,
                kind=sk.kind,
                priority=sk.priority,
                optional=sk.is_optional,
                rationale=sk.rationale,
                source=sk.source,
                position=sk.position,
                topics=topic_out,
            )
        )
    return skills_out, s.KitTotals(
        skills=len(skills_out),
        topics=topics,
        questions=questions,
        est_minutes=minutes,
        mandatory_minutes=mandatory,
    )


async def kit_out(
    db: AsyncSession, kit: PrepKit, *, changed: list[uuid.UUID] | None = None
) -> s.KitOut:
    # Server-generated columns (updated_at) are expired after a commit; reload explicitly
    # (async SQLAlchemy forbids implicit lazy loads).
    await db.refresh(kit)
    out = s.KitOut.model_validate(kit, from_attributes=True)
    if kit.goal_id:
        goal = await db.get(TargetGoal, kit.goal_id)
        if goal is not None:
            out.target_role, out.target_level = goal.target_role, goal.target_level
            out.interview_date, out.hours_per_week = goal.interview_date, goal.hours_per_week
    if kit.status in EDITABLE_STATUSES:
        out.skills, out.totals = kit_tree(await load_rows(db, kit.id))
    out.changed_topic_ids = changed or []
    return out


# --------------------------------------------------------------------------- apply


def _insert(items: list[Any], item: Any, position: int | None) -> None:
    items.insert(len(items) if position is None else min(position, len(items)), item)


class _Applier:
    def __init__(
        self, db: AsyncSession, kit: PrepKit, rows: KitRows, *, source: str = "user"
    ) -> None:
        self.db, self.kit, self.rows, self.now = db, kit, rows, _now()
        self.source = source  # "user" for manual edits, "ai" for approved AI proposals
        # Ordered working lists (positions are renumbered at the end).
        self.skill_order = rows.live_skills()
        self.topic_order: dict[uuid.UUID, list[KitTopic]] = defaultdict(list)
        self.question_order: dict[uuid.UUID, list[KitQuestion]] = defaultdict(list)
        for sk in self.skill_order:
            self.topic_order[sk.id] = rows.live_topics(sk.id)
            for t in self.topic_order[sk.id]:
                self.question_order[t.id] = rows.live_questions(t.id)

    # creation helpers ------------------------------------------------------
    async def _create_topic(
        self, sk: KitSkill, op: s.AddTopic | s.NewTopic, position: int | None
    ) -> KitTopic:
        k = self.kit
        t = KitTopic(
            id=self._new_id(),
            user_id=k.user_id,
            kit_id=k.id,
            kit_skill_id=sk.id,
            title=op.title,
            description=op.description,
            priority=op.priority,
            position=0,
            is_optional=op.optional,
            est_minutes=op.est_minutes,
            content_hash=topic_hash(op.title, op.description),
            source=self.source,
        )
        self.db.add(t)
        self.rows.topics[t.id] = t
        _insert(self.topic_order[sk.id], t, position)
        self.question_order[t.id] = []
        if op.questions:
            await self.db.flush()  # topic row before its questions (no ORM relationships)
            for nq in op.questions:
                self._create_question(t, nq)
        return t

    def _create_question(self, t: KitTopic, op: s.AddQuestion | s.NewQuestion) -> None:
        k = self.kit
        q = KitQuestion(
            id=self._new_id(),
            user_id=k.user_id,
            kit_id=k.id,
            topic_id=t.id,
            prompt=op.prompt,
            qtype=op.qtype,
            difficulty=op.difficulty,
            key_points=list(op.key_points),
            position=0,
            source=self.source,
        )
        self.db.add(q)
        self.rows.questions[q.id] = q
        self.question_order[t.id].append(q)

    # lookups ---------------------------------------------------------------
    def skill(self, i: int, sid: uuid.UUID) -> KitSkill:
        sk = self.rows.skills.get(sid)
        if sk is None or sk.deleted_at is not None:
            raise InvalidOperationError(f"ops[{i}]: technology not found in this kit")
        return sk

    def topic(self, i: int, tid: uuid.UUID) -> KitTopic:
        t = self.rows.topics.get(tid)
        if t is None or t.deleted_at is not None:
            raise InvalidOperationError(f"ops[{i}]: topic not found in this kit")
        return t

    def question(self, i: int, qid: uuid.UUID) -> KitQuestion:
        q = self.rows.questions.get(qid)
        if q is None or q.deleted_at is not None:
            raise InvalidOperationError(f"ops[{i}]: question not found in this kit")
        return q

    def _ensure_unique_name(self, i: int, name: str, exclude: uuid.UUID | None = None) -> None:
        if any(sk.name.lower() == name.lower() and sk.id != exclude for sk in self.skill_order):
            raise InvalidOperationError(f"ops[{i}]: '{name}' is already in this kit")

    def _new_id(self) -> uuid.UUID:
        return uuid.uuid4()

    # ops -------------------------------------------------------------------
    async def apply(self, i: int, op: s.KitOp) -> None:
        k = self.kit
        match op:
            case s.AddSkill():
                self._ensure_unique_name(i, op.name)
                slug, display = canonicalise(op.name)
                catalogue = await self.db.scalar(select(Skill.id).where(Skill.slug == slug))
                sk = KitSkill(
                    id=self._new_id(),
                    user_id=k.user_id,
                    kit_id=k.id,
                    skill_id=catalogue,
                    name=op.name if not catalogue else display,
                    kind=op.kind,
                    priority=op.priority,
                    position=0,
                    is_optional=op.optional,
                    rationale=op.rationale,
                    source=self.source,
                )
                self.db.add(sk)
                self.rows.skills[sk.id] = sk
                _insert(self.skill_order, sk, op.position)
                self.topic_order[sk.id] = []
                if op.topics:
                    await self.db.flush()  # skill row before its topics
                    for nt in op.topics:
                        await self._create_topic(sk, nt, None)
            case s.UpdateSkill():
                sk = self.skill(i, op.kit_skill_id)
                if op.set.name is not None:
                    self._ensure_unique_name(i, op.set.name, exclude=sk.id)
                    sk.name = op.set.name
                if op.set.priority is not None:
                    sk.priority = op.set.priority
                if op.set.optional is not None:
                    sk.is_optional = op.set.optional
            case s.RemoveSkill():
                sk = self.skill(i, op.kit_skill_id)
                sk.deleted_at = self.now
                self.skill_order.remove(sk)
                for t in self.topic_order.pop(sk.id, []):
                    t.deleted_at = self.now
                    for q in self.question_order.pop(t.id, []):
                        q.deleted_at = self.now
            case s.MoveSkill():
                sk = self.skill(i, op.kit_skill_id)
                self.skill_order.remove(sk)
                _insert(self.skill_order, sk, op.position)
            case s.AddTopic():
                sk = self.skill(i, op.kit_skill_id)
                await self._create_topic(sk, op, op.position)
            case s.UpdateTopic():
                t = self.topic(i, op.topic_id)
                patch = op.set.model_dump(exclude_unset=True)
                for key, value in patch.items():
                    setattr(t, "is_optional" if key == "optional" else key, value)
            case s.RemoveTopic():
                t = self.topic(i, op.topic_id)
                t.deleted_at = self.now
                self.topic_order[t.kit_skill_id].remove(t)
                for q in self.question_order.pop(t.id, []):
                    q.deleted_at = self.now
            case s.MoveTopic():
                t = self.topic(i, op.topic_id)
                target = self.skill(i, op.kit_skill_id) if op.kit_skill_id else None
                self.topic_order[t.kit_skill_id].remove(t)
                if target is not None:
                    t.kit_skill_id = target.id
                _insert(self.topic_order[t.kit_skill_id], t, op.position)
            case s.AddQuestion():
                t = self.topic(i, op.topic_id)
                self._create_question(t, op)
            case s.UpdateQuestion():
                q = self.question(i, op.question_id)
                for key, value in op.set.model_dump(exclude_unset=True).items():
                    setattr(q, key, value)
            case s.RemoveQuestion():
                q = self.question(i, op.question_id)
                q.deleted_at = self.now
                self.question_order[q.topic_id].remove(q)
            case s.SetDuration():
                k.duration_days = op.days

    def finalise_positions(self) -> None:
        for p, sk in enumerate(self.skill_order):
            sk.position = p
            for tp, t in enumerate(self.topic_order[sk.id]):
                t.position = tp
                for qp, q in enumerate(self.question_order[t.id]):
                    q.position = qp


async def _commit_version(
    db: AsyncSession,
    kit: PrepKit,
    rows: KitRows,
    *,
    author: str,
    summary: str,
    ops: list[dict[str, Any]],
    before_hashes: dict[uuid.UUID, str],
    ip: str | None,
) -> list[uuid.UUID]:
    for t in rows.topics.values():
        if t.deleted_at is None:
            t.content_hash = topic_hash(t.title, t.description)
    changed: list[uuid.UUID] = []
    for tid, old_hash in before_hashes.items():
        row = rows.topics.get(tid)
        if row is not None and row.deleted_at is None and row.content_hash != old_hash:
            changed.append(tid)
    kit.current_version += 1
    if kit.status == "active" and author != "ai_generation":
        # Edits the user makes themselves are approved by definition (AI proposals in M3b go
        # through an explicit approval step and never reach this path unapproved).
        kit.approved_version, kit.approved_at = kit.current_version, _now()
    await db.flush()
    db.add(
        KitVersion(
            user_id=kit.user_id,
            kit_id=kit.id,
            version_no=kit.current_version,
            author=author,
            summary=summary[:300],
            change_ops=ops,
            changed_topic_ids=[str(c) for c in changed],
            snapshot=snapshot(kit, rows),
        )
    )
    audit.record(
        db,
        "kit.version_created",
        user_id=kit.user_id,
        ip=ip,
        kit_id=str(kit.id),
        version=kit.current_version,
        author=author,
    )
    return changed


def _summarise(ops: list[s.KitOp]) -> str:
    kinds = [o.op.replace("_", " ") for o in ops]
    return (
        kinds[0] if len(kinds) == 1 else f"{len(kinds)} changes ({', '.join(sorted(set(kinds)))})"
    )


async def apply_ops(
    db: AsyncSession,
    *,
    kit_id: uuid.UUID,
    user_id: uuid.UUID,
    request: s.OpsRequest,
    ip: str | None,
    author: str = "user",
    commit: bool = True,
) -> tuple[PrepKit, list[uuid.UUID]]:
    """author: "user" (manual edit) or "ai_proposal" (AI changes the user approved).
    commit=False lets a caller (proposal approval) commit this together with its own writes."""
    kit = await lock_kit(db, kit_id, user_id)
    check_editable(kit, request.expected_version)
    rows = await load_rows(db, kit.id)
    before = {t.id: t.content_hash for t in rows.topics.values() if t.deleted_at is None}
    applier = _Applier(db, kit, rows, source="ai" if author == "ai_proposal" else "user")
    for i, op in enumerate(request.ops):
        await applier.apply(i, op)
    applier.finalise_positions()
    changed = await _commit_version(
        db,
        kit,
        rows,
        author=author,
        summary=request.summary or _summarise(request.ops),
        ops=[o.model_dump(mode="json") for o in request.ops],
        before_hashes=before,
        ip=ip,
    )
    if commit:
        await db.commit()
    return kit, changed


async def restore_version(
    db: AsyncSession,
    *,
    kit_id: uuid.UUID,
    user_id: uuid.UUID,
    version_no: int,
    expected_version: int,
    ip: str | None,
) -> tuple[PrepKit, list[uuid.UUID]]:
    """Restoring never destroys history: version N's content becomes a NEW version."""
    kit = await lock_kit(db, kit_id, user_id)
    check_editable(kit, expected_version)
    version = await db.scalar(
        select(KitVersion).where(KitVersion.kit_id == kit.id, KitVersion.version_no == version_no)
    )
    if version is None:
        raise NotFoundError("Version not found")
    rows = await load_rows(db, kit.id)
    before = {t.id: t.content_hash for t in rows.topics.values() if t.deleted_at is None}
    now = _now()
    snap = version.snapshot
    keep_s, keep_t, keep_q = set(), set(), set()
    for sp, sd in enumerate(snap["skills"]):
        sid = uuid.UUID(sd["id"])
        keep_s.add(sid)
        sk = rows.skills.get(sid)
        if sk is None:  # defensive: rows are only soft-deleted, so this shouldn't happen
            sk = KitSkill(id=sid, user_id=kit.user_id, kit_id=kit.id)
            db.add(sk)
            rows.skills[sid] = sk
        sk.skill_id = uuid.UUID(sd["skill_id"]) if sd.get("skill_id") else None
        sk.name, sk.kind, sk.priority = sd["name"], sd["kind"], sd["priority"]
        sk.is_optional, sk.rationale, sk.source = sd["optional"], sd.get("rationale"), sd["source"]
        sk.position, sk.deleted_at = sp, None
        for tp, td in enumerate(sd["topics"]):
            tid = uuid.UUID(td["id"])
            keep_t.add(tid)
            t = rows.topics.get(tid)
            if t is None:
                t = KitTopic(id=tid, user_id=kit.user_id, kit_id=kit.id)
                db.add(t)
                rows.topics[tid] = t
            t.kit_skill_id, t.title, t.description = sid, td["title"], td.get("description")
            t.priority, t.is_optional, t.est_minutes = (
                td["priority"],
                td["optional"],
                td["est_minutes"],
            )
            t.notes, t.source, t.position, t.deleted_at = td.get("notes"), td["source"], tp, None
            for qp, qd in enumerate(td["questions"]):
                qid = uuid.UUID(qd["id"])
                keep_q.add(qid)
                q = rows.questions.get(qid)
                if q is None:
                    q = KitQuestion(id=qid, user_id=kit.user_id, kit_id=kit.id)
                    db.add(q)
                    rows.questions[qid] = q
                q.topic_id, q.prompt, q.qtype = tid, qd["prompt"], qd["qtype"]
                q.difficulty, q.key_points, q.source = (
                    qd["difficulty"],
                    qd["key_points"],
                    qd["source"],
                )
                q.position, q.deleted_at = qp, None
    for coll, keep in ((rows.skills, keep_s), (rows.topics, keep_t), (rows.questions, keep_q)):
        for rid, row in coll.items():
            if rid not in keep and row.deleted_at is None:
                row.deleted_at = now
    kit.duration_days = snap["duration_days"]
    changed = await _commit_version(
        db,
        kit,
        rows,
        author="restore",
        summary=f"Restored version {version_no}",
        ops=[{"op": "restore", "version_no": version_no}],
        before_hashes=before,
        ip=ip,
    )
    await db.commit()
    return kit, changed
