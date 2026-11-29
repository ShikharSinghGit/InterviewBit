"""Preparation kit data model.

Design ("live tables + immutable snapshots", ADR-0001 #5):
- Live rows (kit_skills / kit_topics / kit_questions) hold the CURRENT kit with STABLE ids.
  Deleting = soft delete (`deleted_at`), so ids survive and can be restored.
- Every committed change bumps `prep_kits.current_version` and writes an immutable
  `kit_versions` row (full JSONB snapshot + the operations that produced it).
- Progress (M5/M6) will reference stable topic ids, so edits never reset progress.
"""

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
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

KIT_STATUSES = ("generating", "draft", "active", "failed", "archived")
PRIORITIES = ("high", "medium", "low")
SKILL_KINDS = ("technical", "system_design", "behavioral")
QUESTION_TYPES = ("conceptual", "coding", "system_design", "behavioral", "practical")
DIFFICULTIES = ("easy", "medium", "hard")
SOURCES = ("ai", "user")


class PrepKit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "prep_kits"
    __table_args__ = (
        CheckConstraint(f"status IN {KIT_STATUSES}", name="status_valid"),
        CheckConstraint("duration_days BETWEEN 1 AND 365", name="duration_range"),
        Index("ix_prep_kits_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    goal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("target_goals.id", ondelete="SET NULL")
    )
    resume_analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("resume_analyses.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    approved_version: Mapped[int | None] = mapped_column(Integer)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    generation_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    error: Mapped[str | None] = mapped_column(String(500))


class KitVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable history. Never updated or deleted (except with the whole account)."""

    __tablename__ = "kit_versions"
    __table_args__ = (UniqueConstraint("kit_id", "version_no", name="uq_kit_versions_kit_version"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    author: Mapped[str] = mapped_column(String(30), nullable=False)  # ai_generation|user|restore
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    change_ops: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    changed_topic_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KitSkill(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "kit_skills"
    __table_args__ = (
        CheckConstraint(f"priority IN {PRIORITIES}", name="priority_valid"),
        CheckConstraint(f"kind IN {SKILL_KINDS}", name="kind_valid"),
        Index("ix_kit_skills_kit_id_position", "kit_id", "position"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="CASCADE"), nullable=False
    )
    skill_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("skills.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default="technical")
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_optional: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    rationale: Mapped[str | None] = mapped_column(String(400))
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="ai")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KitTopic(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "kit_topics"
    __table_args__ = (
        CheckConstraint(f"priority IN {PRIORITIES}", name="priority_valid"),
        CheckConstraint("est_minutes BETWEEN 5 AND 600", name="minutes_range"),
        Index("ix_kit_topics_kit_skill_id_position", "kit_skill_id", "position"),
        Index("ix_kit_topics_kit_id", "kit_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="CASCADE"), nullable=False
    )
    kit_skill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_skills.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_optional: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    est_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="ai")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KitQuestion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "kit_questions"
    __table_args__ = (
        CheckConstraint(f"qtype IN {QUESTION_TYPES}", name="qtype_valid"),
        CheckConstraint(f"difficulty IN {DIFFICULTIES}", name="difficulty_valid"),
        Index("ix_kit_questions_topic_id_position", "topic_id", "position"),
        Index("ix_kit_questions_kit_id", "kit_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="CASCADE"), nullable=False
    )
    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_topics.id", ondelete="CASCADE"), nullable=False
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    qtype: Mapped[str] = mapped_column(String(20), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(10), nullable=False)
    key_points: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="ai")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


PROPOSAL_STATUSES = ("generating", "ready", "applied", "rejected", "stale", "failed", "no_changes")
PROPOSAL_MODES = ("request", "regenerate_skill", "more_questions")


class KitChangeProposal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An AI-proposed set of kit changes awaiting the user's decision.

    The LangGraph thread id == proposal id. Its checkpoint (working state) is deleted once the
    proposal reaches a terminal state; this row is the durable record.
    """

    __tablename__ = "kit_change_proposals"
    __table_args__ = (
        CheckConstraint(f"status IN {PROPOSAL_STATUSES}", name="status_valid"),
        CheckConstraint(f"mode IN {PROPOSAL_MODES}", name="mode_valid"),
        Index("ix_kit_change_proposals_kit_id_created_at", "kit_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="CASCADE"), nullable=False
    )
    base_version: Mapped[int] = mapped_column(Integer, nullable=False)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    request: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    understanding: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    applied_indexes: Mapped[list[int]] = mapped_column(JSONB, nullable=False, server_default="[]")
    applied_version: Mapped[int | None] = mapped_column(Integer)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    error: Mapped[str | None] = mapped_column(String(500))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
