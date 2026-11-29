"""Plan quotas: resolve a user's limits, admit (and record) metered actions, report usage.

Enforcement happens here, on the server, by counting the append-only usage ledger. Nothing the
client sends influences the limit or the count. A per-(user, feature) transaction-scoped
advisory lock serialises the count+insert, so parallel requests can't slip past a limit.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.models import AIRun
from app.core.errors import AppError, NotFoundError, RateLimitedError
from app.modules.audit import service as audit
from app.modules.plans import config as plans_config
from app.modules.plans.config import WINDOWS, Window
from app.modules.plans.features import FEATURES
from app.modules.plans.models import QuotaOverride, UsageEvent
from app.modules.users.models import User

ROLLING: dict[str, timedelta] = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
}


class QuotaExceededError(RateLimitedError):
    status, code, title = 429, "quota_exceeded", "Plan limit reached"


class UnknownPlanError(AppError):
    status, code, title = 422, "unknown_plan", "Unknown plan"


def period_bounds(now: datetime) -> tuple[datetime, datetime]:
    """Billing period = calendar month in UTC."""
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def window_start(window: str, now: datetime) -> datetime:
    return period_bounds(now)[0] if window == "month" else now - ROLLING[window]


def _retry_after(window: str, now: datetime) -> int:
    if window == "month":
        return max(1, int((period_bounds(now)[1] - now).total_seconds()))
    return int(ROLLING[window].total_seconds())


def _human(window: str, limit: int, label: str) -> str:
    per = "this month" if window == "month" else f"per {window}"
    return f"You've reached your plan's limit of {limit} {label} {per}."


async def _plan_of(db: AsyncSession, user_id: uuid.UUID) -> str:
    stored = await db.scalar(select(User.plan).where(User.id == user_id))
    return plans_config.current().plan(stored or "")[0]


async def effective_limits(
    db: AsyncSession, user_id: uuid.UUID, feature: str, *, plan_id: str | None = None
) -> dict[str, int | None]:
    """Plan limits, with any active admin overrides applied (None = unlimited)."""
    plan_id = plan_id or await _plan_of(db, user_id)
    limits: dict[str, int | None] = {
        w: v for w, v in plans_config.current().plans[plan_id].quotas.get(feature, {}).items()
    }
    now = datetime.now(UTC)
    rows = await db.scalars(
        select(QuotaOverride).where(
            QuotaOverride.user_id == user_id,
            QuotaOverride.feature == feature,
            or_(QuotaOverride.expires_at.is_(None), QuotaOverride.expires_at > now),
        )
    )
    for o in rows.all():
        limits[o.window] = o.limit
    return {w: limits[w] for w in WINDOWS if w in limits}


async def _count(db: AsyncSession, user_id: uuid.UUID, feature: str, since: datetime) -> int:
    n = await db.scalar(
        select(func.count())
        .select_from(UsageEvent)
        .where(
            UsageEvent.user_id == user_id,
            UsageEvent.feature == feature,
            UsageEvent.created_at >= since,
        )
    )
    return int(n or 0)


async def consume(db: AsyncSession, user_id: uuid.UUID, feature: str) -> None:
    """Admit one metered action or raise 429. Records it in the ledger (same transaction).

    Call BEFORE doing the work; the caller's commit persists the ledger row (a rollback, e.g.
    because the action then failed validation, un-counts it).
    """
    if feature not in FEATURES:
        raise ValueError(f"Unknown quota feature {feature!r}")
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"quota:{user_id}:{feature}", 0)))
    )
    plan_id = await _plan_of(db, user_id)
    now = datetime.now(UTC)
    for window, limit in (await effective_limits(db, user_id, feature, plan_id=plan_id)).items():
        if limit is None:
            continue
        if await _count(db, user_id, feature, window_start(window, now)) >= limit:
            raise QuotaExceededError(
                _human(window, limit, FEATURES[feature])
                + (" Please try again later." if window != "month" else " It resets next month."),
                retry_after=_retry_after(window, now),
            )
    db.add(UsageEvent(user_id=user_id, feature=feature, plan=plan_id))
    await db.flush()


# --------------------------------------------------------------------------- reporting


class WindowUsage(BaseModel):
    window: Window
    limit: int | None
    used: int


class FeatureUsage(BaseModel):
    feature: str
    label: str
    windows: list[WindowUsage]


class ProviderUsage(BaseModel):
    provider: str
    locality: str
    calls: int
    failed: int
    tokens_in: int
    tokens_out: int
    est_cost_usd: Decimal


class PlanUsageOut(BaseModel):
    plan: str
    plan_name: str
    period_start: datetime
    period_end: datetime
    features: list[FeatureUsage]
    providers: list[ProviderUsage]


class PlanOut(BaseModel):
    id: str
    name: str
    description: str
    quotas: dict[str, dict[str, int]]


def list_plans() -> list[PlanOut]:
    cfg = plans_config.current()
    return [
        PlanOut(
            id=pid,
            name=p.name,
            description=p.description,
            quotas={f: dict(lim) for f, lim in p.quotas.items()},
        )
        for pid, p in cfg.plans.items()
    ]


async def provider_usage(
    db: AsyncSession, user_id: uuid.UUID, since: datetime
) -> list[ProviderUsage]:
    rows = await db.execute(
        select(
            AIRun.provider,
            AIRun.locality,
            func.count(),
            func.count().filter(AIRun.status != "success"),
            func.coalesce(func.sum(AIRun.tokens_in), 0),
            func.coalesce(func.sum(AIRun.tokens_out), 0),
            func.coalesce(func.sum(AIRun.est_cost_usd), 0),
        )
        .where(AIRun.user_id == user_id, AIRun.created_at >= since)
        .group_by(AIRun.provider, AIRun.locality)
        .order_by(func.count().desc())
    )
    return [
        ProviderUsage(
            provider=p,
            locality=loc,
            calls=c,
            failed=f,
            tokens_in=ti,
            tokens_out=to,
            est_cost_usd=Decimal(cost),
        )
        for p, loc, c, f, ti, to, cost in rows.all()
    ]


async def usage_summary(db: AsyncSession, user_id: uuid.UUID) -> PlanUsageOut:
    plan_id = await _plan_of(db, user_id)
    plan = plans_config.current().plans[plan_id]
    now = datetime.now(UTC)
    start, end = period_bounds(now)
    features = []
    for feature, label in FEATURES.items():
        limits = await effective_limits(db, user_id, feature, plan_id=plan_id)
        limits.setdefault("month", None)  # always report this period's usage
        windows = [
            WindowUsage(
                window=w,
                limit=lim,
                used=await _count(db, user_id, feature, window_start(w, now)),
            )
            for w, lim in sorted(limits.items(), key=lambda kv: WINDOWS.index(kv[0]))
        ]
        features.append(FeatureUsage(feature=feature, label=label, windows=windows))
    return PlanUsageOut(
        plan=plan_id,
        plan_name=plan.name,
        period_start=start,
        period_end=end,
        features=features,
        providers=await provider_usage(db, user_id, start),
    )


# --------------------------------------------------------------------------- admin primitives


async def assign_plan(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    user: User,
    plan_id: str,
    reason: str,
    ip: str | None = None,
) -> None:
    if plan_id not in plans_config.current().plans:
        raise UnknownPlanError(f"No plan named {plan_id!r} in config/plans.yaml")
    before = user.plan
    user.plan = plan_id
    audit.record(
        db,
        "admin.plan_changed",
        user_id=actor_id,
        ip=ip,
        target_user_id=str(user.id),
        before=before,
        after=plan_id,
        reason=reason,
    )


async def set_override(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    user_id: uuid.UUID,
    feature: str,
    window: str,
    limit: int | None,
    reason: str,
    expires_at: datetime | None = None,
    ip: str | None = None,
) -> QuotaOverride:
    if feature not in FEATURES:
        raise NotFoundError(f"Unknown feature {feature!r}")
    row = await db.scalar(
        select(QuotaOverride).where(
            QuotaOverride.user_id == user_id,
            QuotaOverride.feature == feature,
            QuotaOverride.window == window,
        )
    )
    before = None if row is None else {"limit": row.limit, "expires_at": str(row.expires_at)}
    if row is None:
        row = QuotaOverride(
            user_id=user_id, feature=feature, window=window, limit=limit, reason=reason
        )
        db.add(row)
    row.limit, row.reason, row.expires_at, row.created_by = limit, reason, expires_at, actor_id
    audit.record(
        db,
        "admin.quota_override_set",
        user_id=actor_id,
        ip=ip,
        target_user_id=str(user_id),
        feature=feature,
        window=window,
        before=before,
        after={"limit": limit, "expires_at": str(expires_at) if expires_at else None},
        reason=reason,
    )
    await db.flush()
    return row


async def clear_override(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    user_id: uuid.UUID,
    feature: str,
    window: str,
    reason: str,
    ip: str | None = None,
) -> None:
    row = await db.scalar(
        select(QuotaOverride).where(
            QuotaOverride.user_id == user_id,
            QuotaOverride.feature == feature,
            QuotaOverride.window == window,
        )
    )
    if row is None:
        raise NotFoundError("No such override")
    audit.record(
        db,
        "admin.quota_override_cleared",
        user_id=actor_id,
        ip=ip,
        target_user_id=str(user_id),
        feature=feature,
        window=window,
        before={"limit": row.limit},
        reason=reason,
    )
    await db.delete(row)
