"""Resume business rules. Every query is scoped by user_id (ownership = row filter)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import structlog
from procrastinate.tasks import Task
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.storage import StorageProvider
from app.modules.audit import service as audit
from app.modules.jobs import service as jobs
from app.modules.jobs.models import BackgroundJob
from app.modules.resumes.analysis import (
    PROMPT_VERSION,
    SCHEMA_VERSION,
    AnalysisResult,
    InsightsOut,
    ProfileOut,
)
from app.modules.resumes.files import check_docx_container, detect_type, safe_filename
from app.modules.resumes.models import CandidateSkill, Resume, ResumeAnalysis, Skill
from app.modules.resumes.schemas import AnalysisOut, CandidateSkillOut, GoalDefaults

log = structlog.get_logger(__name__)

RESUME_ANALYZE_KIND = "resume.analyze"
SENIORITY_TO_LEVEL = {
    "junior": "junior",
    "mid": "mid",
    "senior": "senior",
    "staff": "staff",
    "principal": "principal",
    "unknown": "mid",
}


class ResumeLimitError(AppError):
    status, code, title = 409, "resume_limit", "Resume limit reached"


@dataclass
class UploadResult:
    resume: Resume
    job: BackgroundJob


async def upload(
    db: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    filename: str | None,
    data: bytes,
    ip: str | None,
) -> UploadResult:
    from app.modules.resumes.tasks import analyze_resume_task  # avoid import cycle

    if not data:
        raise AppError("The uploaded file is empty")
    name = safe_filename(filename)
    file_type = detect_type(name, data[:1024])
    if file_type == "docx":
        check_docx_container(data)

    await ratelimit.enforce(
        db,
        Resume,
        user_id=user_id,
        limit=settings.resume_uploads_per_day,
        window=timedelta(days=1),
        what="resume uploads",
    )
    count = await db.scalar(select(func.count()).where(Resume.user_id == user_id))
    if (count or 0) >= settings.resumes_per_user_limit:
        raise ResumeLimitError(
            f"You can keep up to {settings.resumes_per_user_limit} resumes. Delete one first."
        )

    digest = hashlib.sha256(data).hexdigest()
    existing = await db.scalar(
        select(Resume.id).where(Resume.user_id == user_id, Resume.sha256 == digest)
    )
    if existing:
        raise ConflictError("You already uploaded this exact file", resume_id=str(existing))

    key = f"resumes/{user_id}/{uuid.uuid4().hex}.{file_type}"
    await storage.put(key, data)
    resume = Resume(
        user_id=user_id,
        original_filename=name,
        file_type=file_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        status="processing",
    )
    db.add(resume)
    audit.record(
        db, "resume.uploaded", user_id=user_id, ip=ip, file_type=file_type, size_bytes=len(data)
    )
    try:
        await db.commit()
    except Exception:
        await storage.delete(key)  # don't leave orphaned files
        raise
    job = await _enqueue_analysis(db, resume, analyze_resume_task)
    return UploadResult(resume=resume, job=job)


async def _enqueue_analysis(
    db: AsyncSession, resume: Resume, task: Task[Any, Any, Any]
) -> BackgroundJob:
    job = await jobs.enqueue(
        db, user_id=resume.user_id, kind=RESUME_ANALYZE_KIND, task=task, resume_id=str(resume.id)
    )
    resume.latest_job_id, resume.status, resume.error = job.id, "processing", None
    await db.commit()
    return job


async def reanalyze(db: AsyncSession, *, user_id: uuid.UUID, resume_id: uuid.UUID) -> UploadResult:
    from app.modules.resumes.tasks import analyze_resume_task

    resume = await get_for_user(db, resume_id, user_id)
    if resume.status == "processing":
        raise ConflictError("This resume is already being analysed")
    job = await _enqueue_analysis(db, resume, analyze_resume_task)
    return UploadResult(resume=resume, job=job)


async def get_for_user(db: AsyncSession, resume_id: uuid.UUID, user_id: uuid.UUID) -> Resume:
    resume = await db.scalar(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    )
    if resume is None:
        raise NotFoundError("Resume not found")
    return resume


async def latest_analysis_ids(
    db: AsyncSession, resume_ids: list[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    if not resume_ids:
        return {}
    rows = await db.execute(
        select(ResumeAnalysis.resume_id, ResumeAnalysis.id)
        .where(ResumeAnalysis.resume_id.in_(resume_ids))
        .ext(distinct_on(ResumeAnalysis.resume_id))
        .order_by(ResumeAnalysis.resume_id, ResumeAnalysis.created_at.desc())
    )
    return {r: a for r, a in rows.all()}


async def list_for_user(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Resume, uuid.UUID | None]]:
    resumes = list(
        (
            await db.scalars(
                select(Resume).where(Resume.user_id == user_id).order_by(Resume.created_at.desc())
            )
        ).all()
    )
    latest = await latest_analysis_ids(db, [r.id for r in resumes])
    return [(r, latest.get(r.id)) for r in resumes]


async def latest_analysis(
    db: AsyncSession, resume_id: uuid.UUID, user_id: uuid.UUID
) -> AnalysisOut:
    await get_for_user(db, resume_id, user_id)
    analysis = await db.scalar(
        select(ResumeAnalysis)
        .where(ResumeAnalysis.resume_id == resume_id, ResumeAnalysis.user_id == user_id)
        .order_by(ResumeAnalysis.created_at.desc())
        .limit(1)
    )
    if analysis is None:
        raise NotFoundError("No analysis for this resume yet")
    return await analysis_out(db, analysis)


async def analysis_out(db: AsyncSession, analysis: ResumeAnalysis) -> AnalysisOut:
    rows = await db.execute(
        select(CandidateSkill, Skill)
        .join(Skill, Skill.id == CandidateSkill.skill_id)
        .where(CandidateSkill.analysis_id == analysis.id)
        .order_by(CandidateSkill.claim_level.desc(), Skill.name)
    )
    skills = [
        CandidateSkillOut(
            slug=s.slug,
            name=s.name,
            category=s.category,
            claim_level=cs.claim_level,
            evidence=cs.evidence,
            downgraded=cs.downgraded,
            years_used=float(cs.years_used) if cs.years_used is not None else None,
        )
        for cs, s in rows.all()
    ]
    profile = ProfileOut.model_validate(analysis.profile)
    return AnalysisOut(
        id=analysis.id,
        resume_id=analysis.resume_id,
        created_at=analysis.created_at,
        provider=analysis.provider,
        model=analysis.model,
        prompt_version=analysis.prompt_version,
        duration_ms=analysis.duration_ms,
        warnings=analysis.warnings,
        profile=profile,
        insights=InsightsOut.model_validate(analysis.insights),
        skills=skills,
        goal_defaults=goal_defaults(profile),
    )


def goal_defaults(profile: ProfileOut) -> GoalDefaults:
    """Deterministic, sensible defaults so the goal questionnaire is pre-filled."""
    role = profile.roles[0].title if profile.roles else "Software Engineer"
    years = profile.total_years_experience
    return GoalDefaults(
        target_role=role[:120],
        target_level=SENIORITY_TO_LEVEL[profile.seniority],
        years_experience=max(0, min(50, round(years))) if years is not None else 0,
    )


async def save_analysis(db: AsyncSession, resume: Resume, result: AnalysisResult) -> ResumeAnalysis:
    """Persist one analysis atomically: analysis row + catalogue upserts + candidate skills."""
    analysis = ResumeAnalysis(
        user_id=resume.user_id,
        resume_id=resume.id,
        profile=result.profile.model_dump(mode="json"),
        insights=result.insights.model_dump(mode="json"),
        warnings=result.warnings,
        schema_version=SCHEMA_VERSION,
        prompt_version=PROMPT_VERSION,
        provider=result.provider,
        model=result.model,
        duration_ms=result.duration_ms,
    )
    db.add(analysis)
    await db.flush()
    if result.skills:
        await db.execute(
            pg_insert(Skill)
            .values(
                [{"slug": s.slug, "name": s.name, "category": s.category} for s in result.skills]
            )
            .on_conflict_do_nothing(index_elements=["slug"])
        )
        ids = dict(
            (
                await db.execute(
                    select(Skill.slug, Skill.id).where(
                        Skill.slug.in_([s.slug for s in result.skills])
                    )
                )
            ).all()
        )
        for s in result.skills:
            db.add(
                CandidateSkill(
                    user_id=resume.user_id,
                    analysis_id=analysis.id,
                    skill_id=ids[s.slug],
                    claim_level=s.claim_level,
                    evidence=s.evidence,
                    downgraded=s.downgraded,
                    years_used=s.years_used,
                )
            )
    resume.status, resume.error = "analyzed", None
    return analysis


async def delete(
    db: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: uuid.UUID,
    resume_id: uuid.UUID,
    ip: str | None,
) -> None:
    resume = await get_for_user(db, resume_id, user_id)
    key = resume.storage_key
    await db.delete(resume)  # cascades: analyses -> candidate_skills
    audit.record(db, "resume.deleted", user_id=user_id, ip=ip)
    await db.commit()
    await storage.delete(key)


async def storage_keys_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    return list(
        (await db.scalars(select(Resume.storage_key).where(Resume.user_id == user_id))).all()
    )
