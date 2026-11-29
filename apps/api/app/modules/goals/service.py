"""Target goal: one active per user. Saving creates a NEW row and deactivates the old one,
so a preparation kit (M3) can always point at the exact goal it was generated from."""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules.audit import service as audit
from app.modules.goals.models import TargetGoal
from app.modules.goals.schemas import GoalIn
from app.modules.resumes.models import ResumeAnalysis


async def get_active(db: AsyncSession, user_id: uuid.UUID) -> TargetGoal | None:
    return await db.scalar(
        select(TargetGoal).where(TargetGoal.user_id == user_id, TargetGoal.is_active.is_(True))
    )


async def save_active(
    db: AsyncSession, user_id: uuid.UUID, body: GoalIn, *, ip: str | None
) -> TargetGoal:
    if body.resume_analysis_id is not None:
        owned = await db.scalar(
            select(ResumeAnalysis.id).where(
                ResumeAnalysis.id == body.resume_analysis_id, ResumeAnalysis.user_id == user_id
            )
        )
        if owned is None:
            raise NotFoundError("Resume analysis not found")
    await db.execute(
        update(TargetGoal)
        .where(TargetGoal.user_id == user_id, TargetGoal.is_active.is_(True))
        .values(is_active=False)
    )
    goal = TargetGoal(user_id=user_id, is_active=True, **body.model_dump())
    db.add(goal)
    audit.record(db, "goal.saved", user_id=user_id, ip=ip)
    await db.commit()
    await db.refresh(goal)
    return goal
