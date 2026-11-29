from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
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

INTERVIEW_TYPES = ("technical", "coding", "system_design", "behavioral")
SESSION_STATUSES = ("starting", "active", "evaluating", "completed", "failed")


class InterviewSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A mock interview. The LangGraph thread id == session id (deleted once finished)."""

    __tablename__ = "interview_sessions"
    __table_args__ = (
        CheckConstraint(f"interview_type IN {INTERVIEW_TYPES}", name="type_valid"),
        CheckConstraint(f"status IN {SESSION_STATUSES}", name="status_valid"),
        CheckConstraint("question_budget BETWEEN 1 AND 10", name="budget_range"),
        CheckConstraint("max_followups BETWEEN 0 AND 3", name="followups_range"),
        Index("ix_interview_sessions_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prep_kits.id", ondelete="SET NULL")
    )
    interview_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    question_budget: Mapped[int] = mapped_column(Integer, nullable=False)
    max_followups: Mapped[int] = mapped_column(Integer, nullable=False)
    start_difficulty: Mapped[str] = mapped_column(String(10), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    overall_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    error: Mapped[str | None] = mapped_column(String(500))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Voice mode (M7). Audio is NEVER stored unless the user explicitly consented for this
    # session; otherwise it is transcribed in memory and discarded.
    voice_mode: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    record_audio: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    recording_consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SessionTurn(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "session_turns"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_session_turns_session_seq"),
        CheckConstraint("role IN ('interviewer', 'candidate')", name="role_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)
    # question | followup | clarify_reply | closing | answer | clarification | skip
    kind: Mapped[str] = mapped_column(String(15), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    question_index: Mapped[int] = mapped_column(Integer, nullable=False)
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_topics.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VoiceClip(UUIDPrimaryKeyMixin, Base):
    """A stored recording of a spoken answer (only with explicit per-session consent)."""

    __tablename__ = "voice_clips"
    __table_args__ = (Index("ix_voice_clips_session_id_created_at", "session_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    duration_s: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    transcript: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
