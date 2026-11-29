from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKeyMixin


class AIRun(UUIDPrimaryKeyMixin, Base):
    """One provider attempt (success or failure). Usage, latency and cost tracking.

    Privacy: prompts and outputs are deliberately NOT stored here. Feature tables that
    need AI output (e.g. resume_analyses) store it themselves and reference `ai_run_id`.
    On account deletion `user_id` becomes NULL (anonymised usage for cost reporting).
    """

    __tablename__ = "ai_runs"
    __table_args__ = (
        Index("ix_ai_runs_user_id_created_at", "user_id", "created_at"),
        Index("ix_ai_runs_purpose_created_at", "purpose", "created_at"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    purpose: Mapped[str] = mapped_column(String(60), nullable=False)
    provider: Mapped[str] = mapped_column(String(60), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    locality: Mapped[str] = mapped_column(String(10), nullable=False)
    # success | error | invalid_output | rate_limited
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(String(500))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    streamed: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    est_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
