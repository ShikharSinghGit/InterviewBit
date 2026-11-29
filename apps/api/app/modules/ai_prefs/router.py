from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from app.ai.models import AIRun
from app.core.deps import DbDep, client_ip
from app.modules.ai_prefs import service
from app.modules.auth.dependencies import CurrentUser

router = APIRouter(tags=["ai-preferences"])


@router.get("/me/ai-preferences", response_model=service.PreferencesOut)
async def get_preferences(user: CurrentUser, db: DbDep) -> service.PreferencesOut:
    return await service.get(db, user.id)


@router.put("/me/ai-preferences", response_model=service.PreferencesOut)
async def save_preferences(
    body: service.PreferencesIn, user: CurrentUser, request: Request, db: DbDep
) -> service.PreferencesOut:
    return await service.save(db, user.id, body, ip=client_ip(request))


class UsageRow(BaseModel):
    provider: str
    model: str
    locality: str
    calls: int
    failures: int
    tokens_in: int
    tokens_out: int
    est_cost_usd: float
    avg_latency_ms: int | None


class UsageOut(BaseModel):
    days: int
    rows: list[UsageRow]


@router.get("/ai/usage", response_model=UsageOut)
async def ai_usage(user: CurrentUser, db: DbDep, days: int = 30) -> UsageOut:
    """Your own AI usage (from ai_runs): which providers handled your data, tokens, cost."""
    days = max(1, min(days, 365))
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await db.execute(
        select(
            AIRun.provider,
            AIRun.model,
            AIRun.locality,
            func.count(),
            func.count().filter(AIRun.status != "success"),
            func.coalesce(func.sum(AIRun.tokens_in), 0),
            func.coalesce(func.sum(AIRun.tokens_out), 0),
            func.coalesce(func.sum(AIRun.est_cost_usd), Decimal(0)),
            func.avg(AIRun.latency_ms),
        )
        .where(AIRun.user_id == user.id, AIRun.created_at >= since)
        .group_by(AIRun.provider, AIRun.model, AIRun.locality)
        .order_by(func.count().desc())
    )
    return UsageOut(
        days=days,
        rows=[
            UsageRow(
                provider=p,
                model=m,
                locality=loc,
                calls=c,
                failures=f,
                tokens_in=ti,
                tokens_out=to,
                est_cost_usd=float(cost),
                avg_latency_ms=int(lat) if lat is not None else None,
            )
            for p, m, loc, c, f, ti, to, cost, lat in rows.all()
        ],
    )
