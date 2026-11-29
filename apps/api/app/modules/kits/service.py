"""Kit lifecycle: create (queue generation), persist generated content, approve, read, export."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.modules.audit import service as audit
from app.modules.goals.models import TargetGoal
from app.modules.jobs import service as jobs
from app.modules.jobs.models import BackgroundJob
from app.modules.kits import ops
from app.modules.kits.generation import GeneratedKit, KitContext
from app.modules.kits.models import KitQuestion, KitSkill, KitTopic, KitVersion, PrepKit
from app.modules.kits.schedule import ScheduleOut, build_schedule
from app.modules.resumes.models import CandidateSkill, ResumeAnalysis, Skill
from app.modules.resumes.skills import canonicalise

KIT_GENERATE_KIND = "kit.generate"
DEFAULT_DURATION_DAYS = 28


class GoalRequiredError(AppError):
    status, code, title = 409, "goal_required", "Set your target first"


def _today() -> date:
    return datetime.now(UTC).date()


def kit_title(goal: TargetGoal) -> str:
    role = goal.target_role.strip()
    level = goal.target_level.title()
    prefix = "" if role.lower().startswith(goal.target_level) else f"{level} "
    return f"{prefix}{role} preparation"[:160]


def duration_for(goal: TargetGoal) -> int:
    if goal.interview_date:
        return max(1, min(365, (goal.interview_date - _today()).days))
    return DEFAULT_DURATION_DAYS


async def create(
    db: AsyncSession, *, user_id: uuid.UUID, ip: str | None, settings: Settings
) -> tuple[PrepKit, BackgroundJob]:
    from app.modules.kits.tasks import generate_kit_task  # avoid import cycle

    goal = await db.scalar(
        select(TargetGoal).where(TargetGoal.user_id == user_id, TargetGoal.is_active.is_(True))
    )
    if goal is None:
        raise GoalRequiredError("Set your target role first (Resume → Your target).")
    busy = await db.scalar(
        select(PrepKit.id).where(PrepKit.user_id == user_id, PrepKit.status == "generating")
    )
    await ratelimit.enforce(
        db,
        PrepKit,
        user_id=user_id,
        limit=settings.kit_generations_per_day,
        window=timedelta(days=1),
        what="kit generations",
    )
    if busy:
        raise ConflictError("A preparation kit is already being generated")
    analysis_id = goal.resume_analysis_id or await db.scalar(
        select(ResumeAnalysis.id)
        .where(ResumeAnalysis.user_id == user_id)
        .order_by(ResumeAnalysis.created_at.desc())
        .limit(1)
    )
    kit = PrepKit(
        user_id=user_id,
        goal_id=goal.id,
        resume_analysis_id=analysis_id,
        title=kit_title(goal),
        status="generating",
        duration_days=duration_for(goal),
    )
    db.add(kit)
    audit.record(db, "kit.generation_requested", user_id=user_id, ip=ip)
    await db.commit()
    job = await jobs.enqueue(
        db, user_id=user_id, kind=KIT_GENERATE_KIND, task=generate_kit_task, kit_id=str(kit.id)
    )
    kit.generation_job_id = job.id
    await db.commit()
    await db.refresh(kit)
    return kit, job


async def build_context(db: AsyncSession, kit: PrepKit) -> KitContext:
    goal = await db.get(TargetGoal, kit.goal_id) if kit.goal_id else None
    if goal is None:
        raise GoalRequiredError("The target this kit was created for no longer exists")
    skills: list[tuple[str, str]] = []
    gaps: list[str] = []
    validation: list[str] = []
    if kit.resume_analysis_id:
        analysis = await db.get(ResumeAnalysis, kit.resume_analysis_id)
        if analysis is not None:
            rows = await db.execute(
                select(Skill.name, CandidateSkill.claim_level)
                .join(Skill, Skill.id == CandidateSkill.skill_id)
                .where(CandidateSkill.analysis_id == analysis.id)
            )
            skills = [(n, lvl) for n, lvl in rows.all()]
            gaps = [g["area"] for g in analysis.insights.get("knowledge_gaps", [])]
            validation = [v["skill"] for v in analysis.insights.get("needs_validation", [])]
    return KitContext(
        target_role=goal.target_role,
        target_level=goal.target_level,
        years_experience=goal.years_experience,
        duration_days=kit.duration_days,
        hours_per_week=goal.hours_per_week,
        focus_skills=goal.focus_skills,
        target_companies=goal.target_companies,
        job_description=goal.job_description,
        skills=skills,
        gaps=gaps,
        needs_validation=validation,
    )


async def save_generated(db: AsyncSession, kit: PrepKit, generated: GeneratedKit) -> None:
    """Write the whole generated kit + version 1 in the caller's transaction."""
    slugs = {canonicalise(g.name)[0] for g in generated.skills}
    catalogue = dict(
        (await db.execute(select(Skill.slug, Skill.id).where(Skill.slug.in_(slugs)))).all()
    )
    # No ORM relationships are declared, so insert parents before children explicitly
    # (one flush per level) to satisfy the foreign keys.
    skill_rows, topic_rows, question_rows = [], [], []
    for sp, g in enumerate(generated.skills):
        sk = KitSkill(
            id=uuid.uuid4(),
            user_id=kit.user_id,
            kit_id=kit.id,
            skill_id=catalogue.get(canonicalise(g.name)[0]),
            name=g.name,
            kind=g.kind,
            priority=g.priority,
            position=sp,
            rationale=g.rationale,
            source="ai",
        )
        skill_rows.append(sk)
        for tp, t in enumerate(g.topics):
            topic = KitTopic(
                id=uuid.uuid4(),
                user_id=kit.user_id,
                kit_id=kit.id,
                kit_skill_id=sk.id,
                title=t.title,
                description=t.description,
                priority=t.priority,
                position=tp,
                est_minutes=t.est_minutes,
                content_hash=ops.topic_hash(t.title, t.description),
                source="ai",
            )
            topic_rows.append(topic)
            for qp, q in enumerate(t.questions):
                question_rows.append(
                    KitQuestion(
                        user_id=kit.user_id,
                        kit_id=kit.id,
                        topic_id=topic.id,
                        prompt=q.prompt,
                        qtype=q.qtype,
                        difficulty=q.difficulty,
                        key_points=q.key_points,
                        position=qp,
                        source="ai",
                    )
                )
    for level in (skill_rows, topic_rows, question_rows):
        db.add_all(level)
        await db.flush()
    rows = await ops.load_rows(db, kit.id)
    kit.status, kit.current_version, kit.error = "draft", 1, None
    db.add(
        KitVersion(
            user_id=kit.user_id,
            kit_id=kit.id,
            version_no=1,
            author="ai_generation",
            summary=f"Generated by {generated.model}",
            change_ops=[],
            snapshot=ops.snapshot(kit, rows),
        )
    )
    # A new kit supersedes older ones (their history is kept, read-only).
    await db.execute(
        update(PrepKit)
        .where(
            PrepKit.user_id == kit.user_id,
            PrepKit.id != kit.id,
            PrepKit.status.in_(("draft", "active", "failed")),
        )
        .values(status="archived")
    )


async def get_for_user(db: AsyncSession, kit_id: uuid.UUID, user_id: uuid.UUID) -> PrepKit:
    kit = await db.scalar(select(PrepKit).where(PrepKit.id == kit_id, PrepKit.user_id == user_id))
    if kit is None:
        raise NotFoundError("Preparation kit not found")
    return kit


async def current_for_user(db: AsyncSession, user_id: uuid.UUID) -> PrepKit | None:
    return await db.scalar(
        select(PrepKit)
        .where(PrepKit.user_id == user_id, PrepKit.status != "archived")
        .order_by(PrepKit.created_at.desc())
        .limit(1)
    )


async def approve(
    db: AsyncSession,
    *,
    kit_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
    ip: str | None,
) -> PrepKit:
    kit = await ops.lock_kit(db, kit_id, user_id)
    ops.check_editable(kit, expected_version)
    kit.status, kit.approved_version, kit.approved_at = (
        "active",
        kit.current_version,
        datetime.now(UTC),
    )
    audit.record(
        db, "kit.approved", user_id=user_id, ip=ip, kit_id=str(kit.id), version=kit.current_version
    )
    await db.commit()
    return kit


async def schedule(db: AsyncSession, kit: PrepKit) -> ScheduleOut:
    goal = await db.get(TargetGoal, kit.goal_id) if kit.goal_id else None
    skills, _ = ops.kit_tree(await ops.load_rows(db, kit.id))
    return build_schedule(
        skills,
        today=_today(),
        interview_date=goal.interview_date if goal else None,
        duration_days=kit.duration_days,
        hours_per_week=goal.hours_per_week if goal else None,
    )


async def export_markdown(db: AsyncSession, kit: PrepKit) -> str:
    out = await ops.kit_out(db, kit)
    plan = await schedule(db, kit)
    lines = [f"# {out.title}", ""]
    status = (
        f"Approved (version {out.approved_version})"
        if out.status == "active"
        else f"Draft (version {out.current_version}, not yet approved)"
    )
    lines += [
        f"- Status: {status}",
        f"- Preparation window: {plan.days_available} days "
        f"({plan.start} → {plan.end}), ~{plan.minutes_per_day} min/day",
    ]
    if out.totals:
        lines.append(
            f"- {out.totals.skills} areas · {out.totals.topics} topics · "
            f"{out.totals.questions} questions · ~{round(out.totals.est_minutes / 60)} h"
        )
    lines += [
        "",
        "> Generated with AI assistance and edited by you. Estimates, not guarantees.",
        "",
    ]
    for sk in out.skills:
        flags = f"priority: {sk.priority}" + (", optional" if sk.optional else "")
        lines += [f"## {sk.name} ({flags})", ""]
        if sk.rationale:
            lines += [f"_{sk.rationale}_", ""]
        for t in sk.topics:
            opt = " _(optional)_" if t.optional else ""
            lines.append(f"### {t.title}{opt} · {t.priority} · ~{t.est_minutes} min")
            if t.description:
                lines.append(t.description)
            if t.notes:
                lines += ["", f"**My notes:** {t.notes}"]
            for q in t.questions:
                lines.append(f"- [{q.qtype}, {q.difficulty}] {q.prompt}")
            lines.append("")
    lines += ["## Schedule", ""]
    for day in plan.days:
        items = "; ".join(f"{i.kind}: {i.title} ({i.minutes} min)" for i in day.items)
        lines.append(f"- **{day.date.isoformat()}**: {items}")
    if plan.warnings:
        lines += ["", "**Warnings:**"] + [f"- {w}" for w in plan.warnings]
    lines += ["", "## Completion criteria", ""] + [f"- {c}" for c in plan.completion_criteria]
    return "\n".join(lines) + "\n"
