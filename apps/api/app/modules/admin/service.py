"""Admin console: aggregates and account operations only.

PRIVACY BOUNDARY: this module reads users (account metadata), usage_events, ai_runs (no prompts
or outputs are stored there), background_jobs (status/kind/error, never `result`) and admin
audit rows. It must never read resumes, analyses, kits, chats, answers, evaluations or
recordings. tests/test_admin.py checks this by inspecting which tables the module touches.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, EmailStr
from sqlalchemy import Date, cast, distinct, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.models import AIRun
from app.core.errors import ForbiddenError, NotFoundError
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.auth.models import UserSession
from app.modules.jobs.models import BackgroundJob
from app.modules.plans import config as plans_config
from app.modules.plans import service as quotas
from app.modules.plans.models import QuotaOverride, UsageEvent
from app.modules.users.models import User

STUCK_AFTER = timedelta(minutes=30)

# --------------------------------------------------------------------------- overview


class UserStats(BaseModel):
    total: int
    new: int
    active: int
    suspended: int
    admins: int
    by_plan: dict[str, int]


class PurposeStats(BaseModel):
    purpose: str
    calls: int
    failed: int
    p50_ms: int | None
    p95_ms: int | None
    tokens_in: int
    tokens_out: int
    est_cost_usd: Decimal


class ProviderStats(BaseModel):
    provider: str
    locality: str
    calls: int
    failed: int
    p95_ms: int | None
    est_cost_usd: Decimal


class DailyCost(BaseModel):
    day: date
    provider: str
    calls: int
    est_cost_usd: Decimal


class JobFailure(BaseModel):
    kind: str
    failed: int
    last_error: str | None
    last_failed_at: datetime | None


class JobStats(BaseModel):
    failed: int
    running: int
    queued: int
    stuck: int
    failures_by_kind: list[JobFailure]


class FeatureCount(BaseModel):
    feature: str
    count: int


class Overview(BaseModel):
    days: int
    since: datetime
    users: UserStats
    usage: list[FeatureCount]
    ai_by_purpose: list[PurposeStats]
    ai_by_provider: list[ProviderStats]
    daily_cost: list[DailyCost]
    jobs: JobStats


def _ms(v: Any) -> int | None:
    return None if v is None else int(v)


async def overview(db: AsyncSession, days: int) -> Overview:
    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    total, new, suspended, admins = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(User.created_at >= since),
                func.count().filter(User.is_active.is_(False)),
                func.count().filter(User.role == "admin"),
            ).select_from(User)
        )
    ).one()
    active = await db.scalar(
        select(func.count(distinct(User.id))).where(
            or_(
                User.last_login_at >= since,
                User.id.in_(select(UsageEvent.user_id).where(UsageEvent.created_at >= since)),
            )
        )
    )
    by_plan = {p: 0 for p in plans_config.current().plans}
    for plan, n in (await db.execute(select(User.plan, func.count()).group_by(User.plan))).all():
        by_plan[plan] = by_plan.get(plan, 0) + n

    usage = [
        FeatureCount(feature=f, count=n)
        for f, n in (
            await db.execute(
                select(UsageEvent.feature, func.count())
                .where(UsageEvent.created_at >= since)
                .group_by(UsageEvent.feature)
                .order_by(func.count().desc())
            )
        ).all()
    ]

    p50 = func.percentile_cont(0.5).within_group(AIRun.latency_ms)
    p95 = func.percentile_cont(0.95).within_group(AIRun.latency_ms)
    failed = func.count().filter(AIRun.status != "success")
    by_purpose = [
        PurposeStats(
            purpose=r[0],
            calls=r[1],
            failed=r[2],
            p50_ms=_ms(r[3]),
            p95_ms=_ms(r[4]),
            tokens_in=r[5],
            tokens_out=r[6],
            est_cost_usd=Decimal(r[7]),
        )
        for r in (
            await db.execute(
                select(
                    AIRun.purpose,
                    func.count(),
                    failed,
                    p50,
                    p95,
                    func.coalesce(func.sum(AIRun.tokens_in), 0),
                    func.coalesce(func.sum(AIRun.tokens_out), 0),
                    func.coalesce(func.sum(AIRun.est_cost_usd), 0),
                )
                .where(AIRun.created_at >= since)
                .group_by(AIRun.purpose)
                .order_by(func.count().desc())
            )
        ).all()
    ]
    by_provider = [
        ProviderStats(
            provider=r[0],
            locality=r[1],
            calls=r[2],
            failed=r[3],
            p95_ms=_ms(r[4]),
            est_cost_usd=Decimal(r[5]),
        )
        for r in (
            await db.execute(
                select(
                    AIRun.provider,
                    AIRun.locality,
                    func.count(),
                    failed,
                    p95,
                    func.coalesce(func.sum(AIRun.est_cost_usd), 0),
                )
                .where(AIRun.created_at >= since)
                .group_by(AIRun.provider, AIRun.locality)
                .order_by(func.count().desc())
            )
        ).all()
    ]
    day = cast(func.timezone("UTC", AIRun.created_at), Date)
    daily = [
        DailyCost(day=d, provider=p, calls=c, est_cost_usd=Decimal(cost))
        for d, p, c, cost in (
            await db.execute(
                select(
                    day,
                    AIRun.provider,
                    func.count(),
                    func.coalesce(func.sum(AIRun.est_cost_usd), 0),
                )
                .where(AIRun.created_at >= since)
                .group_by(day, AIRun.provider)
                .order_by(day, AIRun.provider)
            )
        ).all()
    ]

    jf, jr, jq, js = (
        await db.execute(
            select(
                func.count().filter(
                    BackgroundJob.status == "failed", BackgroundJob.updated_at >= since
                ),
                func.count().filter(BackgroundJob.status == "running"),
                func.count().filter(BackgroundJob.status == "queued"),
                func.count().filter(
                    BackgroundJob.status.in_(("queued", "running")),
                    BackgroundJob.updated_at < now - STUCK_AFTER,
                ),
            ).select_from(BackgroundJob)
        )
    ).one()
    failures = []
    for kind, n, last_at in (
        await db.execute(
            select(BackgroundJob.kind, func.count(), func.max(BackgroundJob.updated_at))
            .where(BackgroundJob.status == "failed", BackgroundJob.updated_at >= since)
            .group_by(BackgroundJob.kind)
            .order_by(func.count().desc())
        )
    ).all():
        err = await db.scalar(
            select(BackgroundJob.error)
            .where(BackgroundJob.kind == kind, BackgroundJob.status == "failed")
            .order_by(BackgroundJob.updated_at.desc())
            .limit(1)
        )
        failures.append(JobFailure(kind=kind, failed=n, last_error=err, last_failed_at=last_at))

    return Overview(
        days=days,
        since=since,
        users=UserStats(
            total=total,
            new=new,
            active=active or 0,
            suspended=suspended,
            admins=admins,
            by_plan=by_plan,
        ),
        usage=usage,
        ai_by_purpose=by_purpose,
        ai_by_provider=by_provider,
        daily_cost=daily,
        jobs=JobStats(failed=jf, running=jr, queued=jq, stuck=js, failures_by_kind=failures),
    )


# --------------------------------------------------------------------------- users


class AdminUserOut(BaseModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str
    role: str
    plan: str
    is_active: bool
    email_verified: bool
    created_at: datetime
    last_login_at: datetime | None
    usage_this_period: int
    ai_calls_this_period: int
    est_cost_this_period: Decimal


class UserPage(BaseModel):
    items: list[AdminUserOut]
    total: int


class OverrideOut(BaseModel):
    feature: str
    window: str
    limit: int | None
    reason: str
    expires_at: datetime | None
    created_at: datetime


class AdminUserDetail(AdminUserOut):
    features: list[quotas.FeatureUsage]
    overrides: list[OverrideOut]


async def _rows_to_users(db: AsyncSession, users: list[User]) -> list[AdminUserOut]:
    if not users:
        return []
    start = quotas.period_bounds(datetime.now(UTC))[0]
    ids = [u.id for u in users]
    usage: dict[uuid.UUID, int] = {
        uid: n
        for uid, n in (
            await db.execute(
                select(UsageEvent.user_id, func.count())
                .where(UsageEvent.user_id.in_(ids), UsageEvent.created_at >= start)
                .group_by(UsageEvent.user_id)
            )
        ).all()
    }
    ai: dict[uuid.UUID, tuple[int, Decimal]] = {
        uid: (n, Decimal(cost))
        for uid, n, cost in (
            await db.execute(
                select(AIRun.user_id, func.count(), func.coalesce(func.sum(AIRun.est_cost_usd), 0))
                .where(AIRun.user_id.in_(ids), AIRun.created_at >= start)
                .group_by(AIRun.user_id)
            )
        ).all()
        if uid is not None
    }
    return [
        AdminUserOut(
            id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=u.role,
            plan=u.plan,
            is_active=u.is_active,
            email_verified=u.email_verified_at is not None,
            created_at=u.created_at,
            last_login_at=u.last_login_at,
            usage_this_period=usage.get(u.id, 0),
            ai_calls_this_period=ai.get(u.id, (0, Decimal(0)))[0],
            est_cost_this_period=ai.get(u.id, (0, Decimal(0)))[1],
        )
        for u in users
    ]


async def list_users(
    db: AsyncSession,
    *,
    q: str | None,
    plan: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> UserPage:
    where = []
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(or_(User.email.ilike(pattern), User.display_name.ilike(pattern)))
    if plan:
        where.append(User.plan == plan)
    if status == "active":
        where.append(User.is_active.is_(True))
    elif status == "suspended":
        where.append(User.is_active.is_(False))
    total = await db.scalar(select(func.count()).select_from(User).where(*where))
    users = (
        await db.scalars(
            select(User).where(*where).order_by(User.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()
    return UserPage(items=await _rows_to_users(db, list(users)), total=total or 0)


async def get_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    return user


async def user_detail(db: AsyncSession, user: User) -> AdminUserDetail:
    (base,) = await _rows_to_users(db, [user])
    summary = await quotas.usage_summary(db, user.id)
    overrides = (
        await db.scalars(
            select(QuotaOverride)
            .where(QuotaOverride.user_id == user.id)
            .order_by(QuotaOverride.feature, QuotaOverride.window)
        )
    ).all()
    return AdminUserDetail(
        **base.model_dump(),
        features=summary.features,
        overrides=[
            OverrideOut(
                feature=o.feature,
                window=o.window,
                limit=o.limit,
                reason=o.reason,
                expires_at=o.expires_at,
                created_at=o.created_at,
            )
            for o in overrides
        ],
    )


def _guard_target(actor: User, target: User) -> None:
    if target.id == actor.id:
        raise ForbiddenError("You can't change your own account from the admin console")
    if target.role == "admin":
        raise ForbiddenError("Admin accounts are managed with the CLI (app.cli admin revoke)")


async def set_active(
    db: AsyncSession, *, actor: User, target: User, active: bool, reason: str, ip: str | None
) -> None:
    _guard_target(actor, target)
    if target.is_active == active:
        return
    target.is_active = active
    if not active:  # sign them out everywhere, immediately
        await db.execute(
            update(UserSession)
            .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
    audit.record(
        db,
        "admin.user_reactivated" if active else "admin.user_suspended",
        user_id=actor.id,
        ip=ip,
        target_user_id=str(target.id),
        reason=reason,
    )


async def change_plan(
    db: AsyncSession, *, actor: User, target: User, plan_id: str, reason: str, ip: str | None
) -> None:
    if target.id == actor.id:
        raise ForbiddenError("You can't change your own plan from the admin console")
    await quotas.assign_plan(
        db, actor_id=actor.id, user=target, plan_id=plan_id, reason=reason, ip=ip
    )


# --------------------------------------------------------------------------- audit


class AuditOut(BaseModel):
    id: uuid.UUID
    action: str
    actor_email: str | None
    target_user_id: str | None
    details: dict[str, Any]
    created_at: datetime


async def admin_audit(db: AsyncSession, limit: int) -> list[AuditOut]:
    rows = (
        await db.execute(
            select(AuditLog, User.email)
            .outerjoin(User, User.id == AuditLog.user_id)
            .where(or_(AuditLog.action.like("admin.%"), AuditLog.action.like("cli.%")))
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        AuditOut(
            id=a.id,
            action=a.action,
            actor_email=email,
            target_user_id=a.details.get("target_user_id"),
            details={k: v for k, v in a.details.items() if k != "target_user_id"},
            created_at=a.created_at,
        )
        for a, email in rows
    ]
