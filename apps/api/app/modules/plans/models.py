from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKeyMixin


class UsageEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only usage ledger: one row per admitted quota-metered action.

    Quotas count THIS table, not feature tables, because users can delete their own content
    (conversations, resumes…) and must not reset their quota by doing so. Rows go only with
    the account. Provider/model/cost detail lives in ai_runs (same user, purpose, time).
    """

    __tablename__ = "usage_events"
    __table_args__ = (
        Index("ix_usage_events_user_id_feature_created_at", "user_id", "feature", "created_at"),
        Index("ix_usage_events_created_at", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    feature: Mapped[str] = mapped_column(String(40), nullable=False)
    plan: Mapped[str] = mapped_column(String(40), nullable=False)  # plan at the time of use
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class QuotaOverride(UUIDPrimaryKeyMixin, Base):
    """Admin-set limit for one user, feature and window (NULL limit = unlimited).

    Every change is written to audit_logs (who, what, before/after, reason).
    """

    __tablename__ = "quota_overrides"
    __table_args__ = (
        UniqueConstraint("user_id", "feature", "quota_window"),
        CheckConstraint("quota_window IN ('minute', 'hour', 'day', 'month')", name="window_valid"),
        CheckConstraint("quota_limit IS NULL OR quota_limit >= 0", name="limit_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    feature: Mapped[str] = mapped_column(String(40), nullable=False)
    # "window"/"limit" are SQL keywords: the columns are prefixed, attributes are not.
    window: Mapped[str] = mapped_column("quota_window", String(10), nullable=False)
    limit: Mapped[int | None] = mapped_column("quota_limit", Integer)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
