from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import DbDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.plans import service

router = APIRouter(tags=["plans"])


@router.get("/plans", response_model=list[service.PlanOut])
async def list_plans(_: CurrentUser) -> list[service.PlanOut]:
    return service.list_plans()


@router.get("/me/usage", response_model=service.PlanUsageOut)
async def my_usage(user: CurrentUser, db: DbDep) -> service.PlanUsageOut:
    """Your plan, quota usage in this billing period, and AI calls per provider."""
    return await service.usage_summary(db, user.id)
