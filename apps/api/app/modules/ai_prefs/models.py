from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class UserAIPreferences(Base):
    """Per-user AI privacy settings. Absence of a row == defaults == local-only."""

    __tablename__ = "user_ai_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    cloud_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    cloud_purposes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    prefer_cloud: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    consent_version: Mapped[str | None] = mapped_column(String(20))
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
