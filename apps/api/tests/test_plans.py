"""M9: plans & quotas (config validation, ledger enforcement, overrides, usage report)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.ai.providers.fake import FakeLLMProvider
from app.core.db import Database
from app.modules.audit.models import AuditLog
from app.modules.plans import service as quotas
from app.modules.plans.config import PlansConfig, load_plans
from app.modules.plans.models import UsageEvent
from app.modules.users.models import User
from tests.conftest import ClientFactory, register, set_limit
from tests.test_mentor import mentor_script, new_conv, send


def test_repo_plans_file_is_valid(plans: PlansConfig) -> None:
    assert plans.default_plan == "free" and {"free", "pro"} <= set(plans.plans)
    for plan in plans.plans.values():
        assert set(plan.quotas) == set(quotas.FEATURES)  # every feature is metered


def test_config_rejects_unknown_feature_and_missing_default(tmp_path: Path) -> None:
    bad = tmp_path / "p.yaml"
    bad.write_text(
        "version: 1\ndefault_plan: free\nplans:\n  free:\n    name: F\n"
        "    quotas:\n      teleport: {day: 1}\n"
    )
    with pytest.raises(ValidationError, match="Unknown quota feature"):
        load_plans(bad)
    bad.write_text("version: 1\ndefault_plan: gold\nplans:\n  free: {name: F}\n")
    with pytest.raises(ValidationError, match="default_plan"):
        load_plans(bad)
    bad.write_text(
        "version: 1\ndefault_plan: free\nplans:\n  free:\n    name: F\n"
        "    quotas:\n      mentor_messages: {fortnight: 3}\n"
    )
    with pytest.raises(ValidationError):
        load_plans(bad)


def test_billing_period_is_calendar_month_utc() -> None:
    start, end = quotas.period_bounds(datetime(2026, 12, 31, 23, 59, tzinfo=UTC))
    assert (start, end) == (datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))


async def test_deleting_content_does_not_reset_the_quota(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, plans: PlansConfig
) -> None:
    fake_llm._script = mentor_script()
    set_limit(plans, "mentor_messages", "day", 2)
    alice = await register(client_factory())
    conv = await new_conv(alice)
    assert (await send(alice, conv["id"], "one"))[0] == 200
    assert (await send(alice, conv["id"], "two"))[0] == 200
    await alice.client.delete(f"/api/v1/mentor/conversations/{conv['id']}", headers=alice.csrf)
    conv2 = await new_conv(alice)
    resp = await alice.client.post(
        f"/api/v1/mentor/conversations/{conv2['id']}/messages",
        json={"content": "three"},
        headers=alice.csrf,
    )
    assert resp.status_code == 429
    body = resp.json()
    assert (
        body["type"].endswith("#quota_exceeded") and "2 mentor messages per day" in body["detail"]
    )
    assert resp.headers.get("retry-after") == "86400"


async def test_month_quota_retry_after_points_to_next_period(
    client_factory: ClientFactory, database: Database, plans: PlansConfig
) -> None:
    set_limit(plans, "mock_interviews", "month", 0)
    alice = await register(client_factory())
    async with database.session_factory() as db:
        with pytest.raises(quotas.QuotaExceededError) as exc:
            await quotas.consume(db, uuid.UUID(alice.user["id"]), "mock_interviews")
    now = datetime.now(UTC)
    assert "resets next month" in str(exc.value.detail)
    assert 0 < exc.value.retry_after <= (quotas.period_bounds(now)[1] - now).total_seconds() + 1


async def test_parallel_requests_cannot_exceed_the_limit(
    client_factory: ClientFactory, database: Database, plans: PlansConfig
) -> None:
    set_limit(plans, "practice_answers", "hour", 3)
    alice = await register(client_factory())
    uid = uuid.UUID(alice.user["id"])

    async def attempt() -> bool:
        async with database.session_factory() as db:
            try:
                await quotas.consume(db, uid, "practice_answers")
                await asyncio.sleep(0.05)  # widen the race window
                await db.commit()
                return True
            except quotas.QuotaExceededError:
                return False

    results = await asyncio.gather(*(attempt() for _ in range(8)))
    assert results.count(True) == 3
    async with database.session_factory() as db:
        n = await db.scalar(
            select(func.count()).select_from(UsageEvent).where(UsageEvent.user_id == uid)
        )
    assert n == 3


async def test_overrides_and_plan_changes_are_applied_and_audited(
    client_factory: ClientFactory, database: Database, plans: PlansConfig
) -> None:
    set_limit(plans, "resume_uploads", "day", 1)
    set_limit(plans, "resume_uploads", "day", 5, plan="pro")
    alice = await register(client_factory())
    uid = uuid.UUID(alice.user["id"])
    async with database.session_factory() as db:
        assert (await quotas.effective_limits(db, uid, "resume_uploads"))["day"] == 1
        user = await db.get(User, uid)
        assert user is not None
        await quotas.assign_plan(db, actor_id=None, user=user, plan_id="pro", reason="beta tester")
        await db.commit()
        assert (await quotas.effective_limits(db, uid, "resume_uploads"))["day"] == 5
        with pytest.raises(quotas.UnknownPlanError):
            await quotas.assign_plan(db, actor_id=None, user=user, plan_id="gold", reason="x")

        await quotas.set_override(
            db,
            actor_id=None,
            user_id=uid,
            feature="resume_uploads",
            window="day",
            limit=None,
            reason="support case 12",
        )
        await quotas.set_override(
            db,
            actor_id=None,
            user_id=uid,
            feature="resume_uploads",
            window="month",
            limit=2,
            reason="expired",
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        await db.commit()
        limits = await quotas.effective_limits(db, uid, "resume_uploads")
        assert limits["day"] is None  # unlimited by override
        assert (
            limits["month"] == plans.plans["pro"].quotas["resume_uploads"]["month"]
        )  # expired one ignored
        await quotas.clear_override(
            db, actor_id=None, user_id=uid, feature="resume_uploads", window="day", reason="done"
        )
        await db.commit()
        assert (await quotas.effective_limits(db, uid, "resume_uploads"))["day"] == 5
        actions = (
            await db.scalars(select(AuditLog.action).where(AuditLog.action.like("admin.%")))
        ).all()
    assert actions.count("admin.plan_changed") == 1
    assert actions.count("admin.quota_override_set") == 2
    assert actions.count("admin.quota_override_cleared") == 1


async def test_unknown_stored_plan_falls_back_to_default(
    client_factory: ClientFactory, database: Database, plans: PlansConfig
) -> None:
    alice = await register(client_factory())
    uid = uuid.UUID(alice.user["id"])
    async with database.session_factory() as db:
        user = await db.get(User, uid)
        assert user is not None
        user.plan = "legacy-plan-removed-from-config"
        await db.commit()
    usage = (await alice.client.get("/api/v1/me/usage")).json()
    assert usage["plan"] == "free"


async def test_usage_report(client_factory: ClientFactory, fake_llm: FakeLLMProvider) -> None:
    fake_llm._script = mentor_script()
    alice = await register(client_factory())
    conv = await new_conv(alice)
    await send(alice, conv["id"], "hello")
    usage = (await alice.client.get("/api/v1/me/usage")).json()
    assert usage["plan"] == "free" and usage["plan_name"] == "Free"
    mentor = next(f for f in usage["features"] if f["feature"] == "mentor_messages")
    by_window = {w["window"]: w for w in mentor["windows"]}
    assert list(by_window) == ["minute", "day", "month"]
    assert by_window["day"]["used"] == 1 and by_window["day"]["limit"] == 300
    assert usage["providers"] == [
        {**usage["providers"][0], "provider": "fake", "locality": "local", "calls": 1, "failed": 0}
    ]
    plans_list = (await alice.client.get("/api/v1/plans")).json()
    assert [p["id"] for p in plans_list] == ["free", "pro"]
    bob = await register(client_factory(), "bob@example.com", name="Bob")
    bob_usage = (await bob.client.get("/api/v1/me/usage")).json()
    assert (
        next(f for f in bob_usage["features"] if f["feature"] == "mentor_messages")["windows"][1][
            "used"
        ]
        == 0
    )
