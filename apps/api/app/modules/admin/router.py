"""Admin console API. Every route requires role=admin; every change is audit-logged.

Admins are created ONLY with the CLI (`python -m app.cli admin grant <email>`): there is no
endpoint that changes `role`, and admin accounts can't be modified from here.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.deps import DbDep, client_ip
from app.core.errors import ForbiddenError
from app.modules.admin import service
from app.modules.auth.dependencies import CurrentUser
from app.modules.plans import service as quotas
from app.modules.plans.features import FEATURES
from app.modules.users.models import User


async def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise ForbiddenError("Admin access required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]

router = APIRouter(prefix="/admin", tags=["admin"])


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


class PlanIn(ReasonIn):
    plan: str


class OverrideIn(ReasonIn):
    feature: str
    window: Literal["minute", "hour", "day", "month"]
    limit: int | None = Field(default=None, ge=0)  # None = unlimited
    expires_at: datetime | None = None


class OverrideClearIn(ReasonIn):
    feature: str
    window: Literal["minute", "hour", "day", "month"]


class ProviderHealthOut(BaseModel):
    provider: str
    ok: bool
    detail: str | None = None


@router.get("/overview", response_model=service.Overview)
async def overview(_: AdminUser, db: DbDep, days: int = Query(7, ge=1, le=90)) -> service.Overview:
    return await service.overview(db, days)


@router.get("/providers", response_model=list[ProviderHealthOut])
async def providers(_: AdminUser, request: Request) -> list[ProviderHealthOut]:
    out = [
        ProviderHealthOut(provider=h.provider, ok=h.ok, detail=h.detail)
        for h in await request.app.state.resources.ai.health()
    ]
    gen = request.app.state.resources.image_generator()
    if gen is not None:
        ok, detail = await gen.health()
        out.append(ProviderHealthOut(provider=f"image:{gen.name}", ok=ok, detail=detail))
    return out


@router.get("/users", response_model=service.UserPage)
async def users(
    _: AdminUser,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    plan: str | None = None,
    status_: Annotated[Literal["active", "suspended"] | None, Query(alias="status")] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> service.UserPage:
    return await service.list_users(db, q=q, plan=plan, status=status_, limit=limit, offset=offset)


@router.get("/users/{user_id}", response_model=service.AdminUserDetail)
async def user_detail(user_id: uuid.UUID, _: AdminUser, db: DbDep) -> service.AdminUserDetail:
    return await service.user_detail(db, await service.get_user(db, user_id))


@router.put("/users/{user_id}/plan", response_model=service.AdminUserDetail)
async def change_plan(
    user_id: uuid.UUID, body: PlanIn, admin: AdminUser, db: DbDep, request: Request
) -> service.AdminUserDetail:
    target = await service.get_user(db, user_id)
    await service.change_plan(
        db,
        actor=admin,
        target=target,
        plan_id=body.plan,
        reason=body.reason,
        ip=client_ip(request),
    )
    await db.commit()
    return await service.user_detail(db, target)


@router.post("/users/{user_id}/suspend", response_model=service.AdminUserDetail)
async def suspend(
    user_id: uuid.UUID, body: ReasonIn, admin: AdminUser, db: DbDep, request: Request
) -> service.AdminUserDetail:
    target = await service.get_user(db, user_id)
    await service.set_active(
        db, actor=admin, target=target, active=False, reason=body.reason, ip=client_ip(request)
    )
    await db.commit()
    return await service.user_detail(db, target)


@router.post("/users/{user_id}/reactivate", response_model=service.AdminUserDetail)
async def reactivate(
    user_id: uuid.UUID, body: ReasonIn, admin: AdminUser, db: DbDep, request: Request
) -> service.AdminUserDetail:
    target = await service.get_user(db, user_id)
    await service.set_active(
        db, actor=admin, target=target, active=True, reason=body.reason, ip=client_ip(request)
    )
    await db.commit()
    return await service.user_detail(db, target)


@router.put("/users/{user_id}/overrides", response_model=service.AdminUserDetail)
async def set_override(
    user_id: uuid.UUID, body: OverrideIn, admin: AdminUser, db: DbDep, request: Request
) -> service.AdminUserDetail:
    target = await service.get_user(db, user_id)
    if body.feature not in FEATURES:
        raise ForbiddenError(f"Unknown feature {body.feature!r}")
    await quotas.set_override(
        db,
        actor_id=admin.id,
        user_id=target.id,
        feature=body.feature,
        window=body.window,
        limit=body.limit,
        reason=body.reason,
        expires_at=body.expires_at,
        ip=client_ip(request),
    )
    await db.commit()
    return await service.user_detail(db, target)


@router.post("/users/{user_id}/overrides/clear", response_model=service.AdminUserDetail)
async def clear_override(
    user_id: uuid.UUID, body: OverrideClearIn, admin: AdminUser, db: DbDep, request: Request
) -> service.AdminUserDetail:
    target = await service.get_user(db, user_id)
    await quotas.clear_override(
        db,
        actor_id=admin.id,
        user_id=target.id,
        feature=body.feature,
        window=body.window,
        reason=body.reason,
        ip=client_ip(request),
    )
    await db.commit()
    return await service.user_detail(db, target)


@router.get("/audit", response_model=list[service.AuditOut])
async def audit_log(
    _: AdminUser, db: DbDep, limit: int = Query(100, ge=1, le=500)
) -> list[service.AuditOut]:
    return await service.admin_audit(db, limit)


@router.get("/plans", response_model=list[quotas.PlanOut])
async def plans(_: AdminUser) -> list[quotas.PlanOut]:
    return quotas.list_plans()
