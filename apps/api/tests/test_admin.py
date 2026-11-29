"""M9: admin console (CLI-only admin grants, aggregates, account ops, privacy boundary)."""

from __future__ import annotations

import inspect
from typing import Any

import pytest
from sqlalchemy import select

from app import cli
from app.ai.providers.fake import FakeLLMProvider
from app.core.db import Database
from app.modules.admin import service as admin_service
from app.modules.audit.models import AuditLog
from tests.conftest import ClientFactory, LoggedIn, register
from tests.test_mentor import mentor_script, new_conv, send

SECRET = "SECRET-CANDIDATE-CONTENT-4242"


async def make_admin(client_factory: ClientFactory, database: Database) -> LoggedIn:
    root = await register(client_factory(), "root@example.com", name="Root")
    async with database.session_factory() as db:
        await cli.set_admin(db, "Root@Example.com", grant=True, operator="ops")
    # Granting signs the account out everywhere: log in again to pick up the role.
    assert (await root.client.get("/api/v1/auth/me")).status_code == 401
    r = await root.client.post(
        "/api/v1/auth/login", json={"email": root.email, "password": root.password}
    )
    assert r.status_code == 200, r.text
    assert (await root.client.get("/api/v1/auth/me")).json()["role"] == "admin"
    return root


async def test_admin_routes_require_admin(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    for path in ("/overview", "/users", "/audit", "/providers", "/plans"):
        assert (await alice.client.get(f"/api/v1/admin{path}")).status_code == 403
    anon = client_factory()
    assert (await anon.get("/api/v1/admin/overview")).status_code == 401


def test_no_web_endpoint_accepts_a_role(app: Any) -> None:
    """Admin rights can only be granted from the CLI: no request body has a `role` field."""
    schemas = app.openapi()["components"]["schemas"]
    for path_item in app.openapi()["paths"].values():
        for op in path_item.values():
            ref = (
                op.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
                .get("$ref")
            )
            if ref:
                props = schemas[ref.rsplit("/", 1)[-1]].get("properties", {})
                assert "role" not in props and "is_admin" not in props, ref


async def test_cli_grant_and_revoke(client_factory: ClientFactory, database: Database) -> None:
    await register(client_factory())
    async with database.session_factory() as db:
        with pytest.raises(cli.CLIError, match="must register"):
            await cli.set_admin(db, "ghost@example.com", grant=True, operator="ops")
        await cli.set_admin(db, "alice@example.com", grant=True, operator="ops")
        with pytest.raises(cli.CLIError, match="already"):
            await cli.set_admin(db, "alice@example.com", grant=True, operator="ops")
        assert [u.email for u in await cli.list_admins(db)] == ["alice@example.com"]
        await cli.set_admin(db, "alice@example.com", grant=False, operator="ops")
        assert await cli.list_admins(db) == []
        actions = (
            await db.scalars(select(AuditLog.action).where(AuditLog.action.like("cli.%")))
        ).all()
    assert sorted(actions) == ["cli.admin_granted", "cli.admin_revoked"]


def test_cli_asks_for_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert cli.main(["admin", "grant", "x@example.com"]) == 1  # cancelled, nothing run


def test_admin_module_never_touches_private_content() -> None:
    src = inspect.getsource(admin_service)
    for forbidden in ("resumes", "mentor", "kits", "practice", "interviews", "voice", "visuals"):
        assert f"app.modules.{forbidden}" not in src, forbidden


async def test_overview_users_and_account_operations(
    client_factory: ClientFactory, database: Database, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = mentor_script()
    alice = await register(client_factory())
    conv = await new_conv(alice)
    await send(alice, conv["id"], f"My private note {SECRET}")
    root = await make_admin(client_factory, database)

    ov = (await root.client.get("/api/v1/admin/overview?days=7")).json()
    assert ov["users"]["total"] == 2 and ov["users"]["admins"] == 1
    assert ov["users"]["by_plan"]["free"] == 2
    assert {"feature": "mentor_messages", "count": 1} in ov["usage"]
    mentor = next(p for p in ov["ai_by_purpose"] if p["purpose"] == "mentor_chat")
    assert mentor["calls"] == 1 and mentor["p95_ms"] is not None
    assert ov["daily_cost"] and ov["jobs"]["stuck"] == 0

    page = (await root.client.get("/api/v1/admin/users?q=alice")).json()
    assert page["total"] == 1
    a = page["items"][0]
    assert a["email"] == "alice@example.com" and a["usage_this_period"] == 1
    assert a["ai_calls_this_period"] == 1
    uid = a["id"]

    # Plan change + override, both audited with a reason.
    r = await root.client.put(
        f"/api/v1/admin/users/{uid}/plan", headers=root.csrf, json={"plan": "pro", "reason": "beta"}
    )
    assert r.status_code == 200 and r.json()["plan"] == "pro"
    bad = await root.client.put(
        f"/api/v1/admin/users/{uid}/plan", headers=root.csrf, json={"plan": "gold", "reason": "x y"}
    )
    assert bad.status_code == 422
    no_reason = await root.client.put(
        f"/api/v1/admin/users/{uid}/plan", headers=root.csrf, json={"plan": "free", "reason": ""}
    )
    assert no_reason.status_code == 422
    r = await root.client.put(
        f"/api/v1/admin/users/{uid}/overrides",
        headers=root.csrf,
        json={"feature": "mentor_messages", "window": "day", "limit": 0, "reason": "abuse report"},
    )
    detail = r.json()
    assert detail["overrides"][0] == {
        **detail["overrides"][0],
        "feature": "mentor_messages",
        "limit": 0,
    }
    status, _ = await send(alice, conv["id"], "blocked now?")
    assert status == 429
    await root.client.post(
        f"/api/v1/admin/users/{uid}/overrides/clear",
        headers=root.csrf,
        json={"feature": "mentor_messages", "window": "day", "reason": "resolved"},
    )
    assert (await send(alice, conv["id"], "allowed again"))[0] == 200

    # Suspend: signed out immediately, can't log back in; reactivate restores access.
    r = await root.client.post(
        f"/api/v1/admin/users/{uid}/suspend", headers=root.csrf, json={"reason": "fraud check"}
    )
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (await alice.client.get("/api/v1/auth/me")).status_code == 401
    login = await alice.client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": alice.password}
    )
    assert login.status_code == 401
    await root.client.post(
        f"/api/v1/admin/users/{uid}/reactivate", headers=root.csrf, json={"reason": "cleared"}
    )
    login = await alice.client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": alice.password}
    )
    assert login.status_code == 200

    # Admins can't act on themselves or other admins from the web.
    root_id = (await root.client.get("/api/v1/auth/me")).json()["id"]
    for path, body in (
        ("suspend", {"reason": "oops"}),
        ("plan", {"plan": "pro", "reason": "x y z"}),
    ):
        method = root.client.post if path == "suspend" else root.client.put
        assert (
            await method(f"/api/v1/admin/users/{root_id}/{path}", headers=root.csrf, json=body)
        ).status_code == 403

    # Audit trail.
    audit = (await root.client.get("/api/v1/admin/audit")).json()
    actions = [e["action"] for e in audit]
    for expected in (
        "admin.plan_changed",
        "admin.quota_override_set",
        "admin.quota_override_cleared",
        "admin.user_suspended",
        "admin.user_reactivated",
        "cli.admin_granted",
    ):
        assert expected in actions
    suspended = next(e for e in audit if e["action"] == "admin.user_suspended")
    assert suspended["actor_email"] == "root@example.com" and suspended["target_user_id"] == uid
    assert suspended["details"]["reason"] == "fraud check"

    # Privacy: no admin response contains the user's private content.
    for path in ("/overview", "/users", f"/users/{uid}", "/audit", "/providers"):
        body = (await root.client.get(f"/api/v1/admin{path}")).text
        assert SECRET not in body and "private note" not in body, path


def test_production_refuses_dev_settings() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="EMAIL_PROVIDER=console"):
        Settings(env="production", _env_file=None)  # type: ignore[call-arg]
    ok = Settings(
        env="production",
        email_provider="smtp",
        smtp_host="smtp.example.com",
        app_base_url="https://app.example.com",
        allowed_origins=["https://app.example.com"],
        _env_file=None,  # type: ignore[call-arg]
    )
    assert ok.is_production
