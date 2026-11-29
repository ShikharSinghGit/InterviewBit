"""Persists `RunRecord`s to the `ai_runs` table using its OWN short transaction, so usage is
recorded even when the caller's business transaction later rolls back."""

from __future__ import annotations

from dataclasses import asdict

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.models import AIRun
from app.ai.service import RunRecord, RunRecorder

log = structlog.get_logger(__name__)


def db_run_recorder(session_factory: async_sessionmaker[AsyncSession]) -> RunRecorder:
    async def record(run: RunRecord) -> None:
        try:
            async with session_factory() as db:
                db.add(AIRun(**asdict(run)))
                await db.commit()
        except Exception:  # usage recording must never break the user-facing call
            log.exception("ai.usage_record_failed", purpose=run.purpose)

    return record
