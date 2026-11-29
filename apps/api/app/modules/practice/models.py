"""Practice data: the raw, append-only history that progress (M6) will be computed from."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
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
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKeyMixin


class Attempt(UUIDPrimaryKeyMixin, Base):
    """One answer to one question. Keeps a snapshot of the question so history stays readable
    even if the kit question is later edited or deleted."""

    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint("context IN ('practice', 'mock')", name="context_valid"),
        Index("ix_attempts_user_id_topic_id_created_at", "user_id", "topic_id", "created_at"),
        Index("ix_attempts_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="SET NULL")
    )
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_topics.id", ondelete="SET NULL")
    )
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_questions.id", ondelete="SET NULL")
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL")
    )
    context: Mapped[str] = mapped_column(String(10), nullable=False)
    qtype: Mapped[str] = mapped_column(String(20), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(10), nullable=False)
    question_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    key_points: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    answer_seconds: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Evaluation(UUIDPrimaryKeyMixin, Base):
    """AI evaluation of an attempt. `score` is computed by the backend from criterion points."""

    __tablename__ = "evaluations"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("source IN ('ai', 'human', 'auto')", name="source_valid"),
        Index("ix_evaluations_attempt_id", "attempt_id"),
        Index("ix_evaluations_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False
    )
    rubric_key: Mapped[str] = mapped_column(String(30), nullable=False)
    rubric_version: Mapped[str] = mapped_column(String(10), nullable=False)
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False)
    strengths: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    missing_concepts: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    improved_answer: Mapped[str | None] = mapped_column(Text)
    next_step: Mapped[str | None] = mapped_column(Text)
    flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="ai")
    is_validated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    provider: Mapped[str | None] = mapped_column(String(60))
    model: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
