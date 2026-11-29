from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog


def record(
    db: AsyncSession,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    ip: str | None = None,
    **details: Any,
) -> None:
    """Add an audit row to the current transaction (committed with the business change)."""
    db.add(AuditLog(action=action, user_id=user_id, ip=ip, details=details))
