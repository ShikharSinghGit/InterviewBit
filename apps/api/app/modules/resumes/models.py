from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

RESUME_STATUSES = ("uploaded", "processing", "analyzed", "failed")
CLAIM_LEVELS = ("claimed", "demonstrated")  # "validated" is derived from assessments (M6)
SKILL_CATEGORIES = (
    "language",
    "frontend",
    "backend",
    "database",
    "cloud",
    "devops",
    "testing",
    "architecture",
    "ai_ml",
    "mobile",
    "data",
    "security",
    "tool",
    "soft_skill",
    "other",
)


class Resume(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An uploaded resume file + its extracted text. The file itself lives in storage
    (`storage_key`); the row is the source of truth for ownership."""

    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("user_id", "sha256", name="uq_resumes_user_id_sha256"),
        CheckConstraint(f"status IN {RESUME_STATUSES}", name="status_valid"),
        Index("ix_resumes_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)  # pdf | docx
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="uploaded")
    error: Mapped[str | None] = mapped_column(String(500))
    page_count: Mapped[int | None] = mapped_column(Integer)
    text_content: Mapped[str | None] = mapped_column(Text)
    text_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    text_ocr: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    latest_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class ResumeAnalysis(UUIDPrimaryKeyMixin, Base):
    """One AI analysis run over a resume (re-analysis creates a new row; history is kept).

    `profile` / `insights` hold schema-validated AI output (JSONB, versioned by
    `schema_version`). Skills are normalised into `candidate_skills` for querying.
    """

    __tablename__ = "resume_analyses"
    __table_args__ = (Index("ix_resume_analyses_resume_id_created_at", "resume_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    resume_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False
    )
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    insights: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    warnings: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(60), nullable=False)
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Skill(UUIDPrimaryKeyMixin, Base):
    """Global skill catalogue (not user data). Grows as resumes mention new technologies.
    `slug` is the normalised identity ("reactjs", "react.js" -> "react")."""

    __tablename__ = "skills"
    __table_args__ = (CheckConstraint(f"category IN {SKILL_CATEGORIES}", name="category_valid"),)

    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CandidateSkill(UUIDPrimaryKeyMixin, Base):
    """A skill found in one analysis, with how strongly the resume supports it.

    claim_level: `demonstrated` requires at least one evidence quote that the BACKEND verified
    appears in the resume text; otherwise the skill is `claimed`. The LLM cannot mark a skill
    demonstrated on its own.
    """

    __tablename__ = "candidate_skills"
    __table_args__ = (
        UniqueConstraint("analysis_id", "skill_id", name="uq_candidate_skills_analysis_skill"),
        CheckConstraint(f"claim_level IN {CLAIM_LEVELS}", name="claim_level_valid"),
        Index("ix_candidate_skills_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resume_analyses.id", ondelete="CASCADE"), nullable=False
    )
    skill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("skills.id", ondelete="RESTRICT"), nullable=False
    )
    claim_level: Mapped[str] = mapped_column(String(20), nullable=False)
    evidence: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    downgraded: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    years_used: Mapped[float | None] = mapped_column(Numeric(4, 1))
    last_used_year: Mapped[int | None] = mapped_column(Integer)
