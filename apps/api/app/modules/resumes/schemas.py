from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.modules.jobs.schemas import JobOut
from app.modules.resumes.analysis import InsightsOut, ProfileOut


class ResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    file_type: str
    size_bytes: int
    status: str
    error: str | None
    page_count: int | None
    text_truncated: bool
    latest_job_id: uuid.UUID | None
    latest_analysis_id: uuid.UUID | None = None
    created_at: datetime


class UploadOut(BaseModel):
    resume: ResumeOut
    job: JobOut


class CandidateSkillOut(BaseModel):
    slug: str
    name: str
    category: str
    claim_level: str
    evidence: list[str]
    downgraded: bool
    years_used: float | None


class GoalDefaults(BaseModel):
    target_role: str
    target_level: str
    years_experience: int


class AnalysisOut(BaseModel):
    id: uuid.UUID
    resume_id: uuid.UUID
    created_at: datetime
    provider: str
    model: str
    prompt_version: str
    duration_ms: int
    ai_generated: bool = True  # UI must label this as an AI estimate
    warnings: list[str]
    profile: ProfileOut
    insights: InsightsOut
    skills: list[CandidateSkillOut]
    goal_defaults: GoalDefaults
