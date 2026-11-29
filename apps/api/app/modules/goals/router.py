from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.deps import DbDep, client_ip
from app.modules.auth.dependencies import CurrentUser
from app.modules.goals import service
from app.modules.goals.schemas import GoalIn, GoalOut

router = APIRouter(tags=["goals"])


@router.get("/goals/active", response_model=GoalOut | None)
async def get_active_goal(user: CurrentUser, db: DbDep) -> GoalOut | None:
    goal = await service.get_active(db, user.id)
    return GoalOut.model_validate(goal) if goal else None


@router.put("/goals/active", response_model=GoalOut)
async def save_active_goal(body: GoalIn, user: CurrentUser, request: Request, db: DbDep) -> GoalOut:
    return GoalOut.model_validate(
        await service.save_active(db, user.id, body, ip=client_ip(request))
    )
