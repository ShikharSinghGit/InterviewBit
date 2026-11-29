"""DB-backed per-user rate limits: count the user's own recent rows of a table.

No extra infrastructure (no Redis); limits hold across processes and restarts. Counting uses
existing indexed (user_id, created_at) columns.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimitedError


def _human(window: timedelta) -> str:
    secs = int(window.total_seconds())
    return {60: "minute", 3600: "hour", 86400: "day"}.get(secs, f"{secs // 60} minutes")


async def enforce(
    db: AsyncSession,
    model: Any,
    *,
    user_id: uuid.UUID,
    limit: int,
    window: timedelta,
    what: str,
    where: tuple[Any, ...] = (),
) -> None:
    since = datetime.now(UTC) - window
    count = await db.scalar(
        select(func.count())
        .select_from(model)
        .where(model.user_id == user_id, model.created_at >= since, *where)
    )
    if (count or 0) >= limit:
        raise RateLimitedError(
            f"You've reached the limit of {limit} {what} per {_human(window)}. "
            "Please try again later.",
            retry_after=int(window.total_seconds()),
        )
