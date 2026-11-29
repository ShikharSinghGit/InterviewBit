from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

TARGET_LEVELS = ("junior", "mid", "senior", "staff", "principal", "lead", "manager")


class TargetGoal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What the candidate is preparing for. Drives kit generation (M3).

    One ACTIVE goal per user (partial unique index); older goals are kept inactive so a kit
    can always reference the goal it was generated from.
    """

    __tablename__ = "target_goals"
    __table_args__ = (
        CheckConstraint(f"target_level IN {TARGET_LEVELS}", name="level_valid"),
        CheckConstraint("years_experience BETWEEN 0 AND 50", name="years_range"),
        CheckConstraint(
            "hours_per_week IS NULL OR hours_per_week BETWEEN 1 AND 80", name="hours_range"
        ),
        Index(
            "uq_target_goals_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    resume_analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resume_analyses.id", ondelete="SET NULL")
    )
    target_role: Mapped[str] = mapped_column(String(120), nullable=False)
    target_level: Mapped[str] = mapped_column(String(20), nullable=False)
    years_experience: Mapped[int] = mapped_column(Integer, nullable=False)
    interview_date: Mapped[date | None] = mapped_column(Date)
    hours_per_week: Mapped[int | None] = mapped_column(Integer)
    target_companies: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    job_description: Mapped[str | None] = mapped_column(Text)
    focus_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
