from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select, update

from app.core.db import Database
from app.core.security import hash_token
from app.modules.audit.models import AuditLog
from app.modules.auth.models import UserSession
from app.modules.users.models import User
from tests.conftest import ClientFactory, register

ME = "/api/v1/auth/me"


async def test_register_sets_secure_cookies_and_returns_profile(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "Alice@Example.com",
            "password": "correct-horse-battery",
            "display_name": " Alice ",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "alice@example.com"  # normalised
    assert body["display_name"] == "Alice"
    assert "password" not in str(body).lower()

    cookies = resp.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("ir_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("ir_csrf="))
    assert "HttpOnly" in session_cookie and "Secure" in session_cookie
    assert "samesite=lax" in session_cookie.lower()
    assert "HttpOnly" not in csrf_cookie and "samesite=strict" in csrf_cookie.lower()

    me = await client.get(ME)
    assert me.status_code == 200 and me.json()["email"] == "alice@example.com"


async def test_session_token_is_stored_hashed(
    client: httpx.AsyncClient, database: Database
) -> None:
    await register(client)
    token = client.cookies.get("ir_session")
    async with database.session_factory() as db:
        stored = await db.scalar(select(UserSession.token_hash))
    assert stored == hash_token(token or "") and stored != token


async def test_me_requires_authentication(client: httpx.AsyncClient) -> None:
    resp = await client.get(ME)
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/problem+json")


async def test_login_success_and_failure(client_factory: ClientFactory) -> None:
    await register(client_factory())
    c = client_factory()
    bad = await c.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"}
    )
    assert bad.status_code == 401
    assert bad.json()["detail"] == "Invalid email or password"
    unknown = await c.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever-123"}
    )
    assert unknown.json()["detail"] == bad.json()["detail"]  # no account enumeration
    ok = await c.post(
        "/api/v1/auth/login",
        json={"email": "ALICE@example.com", "password": "correct-horse-battery"},
    )
    assert ok.status_code == 200
    assert (await c.get(ME)).status_code == 200


async def test_duplicate_registration_conflicts(client_factory: ClientFactory) -> None:
    await register(client_factory())
    resp = await client_factory().post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "another-password-1", "display_name": "A2"},
    )
    assert resp.status_code == 409


async def test_short_password_rejected(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": "short", "display_name": "A"},
    )
    assert resp.status_code == 422


async def test_login_requires_json_content_type(client: httpx.AsyncClient) -> None:
    resp = await client.post("/api/v1/auth/login", data={"email": "a@example.com", "password": "x"})
    assert resp.status_code == 415


async def test_foreign_origin_rejected(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "x"},
        headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403


async def test_mutations_require_csrf_token(client: httpx.AsyncClient) -> None:
    alice = await register(client)
    no_token = await client.post("/api/v1/auth/logout")
    assert no_token.status_code == 403
    wrong = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert wrong.status_code == 403
    ok = await client.post("/api/v1/auth/logout", headers=alice.csrf)
    assert ok.status_code == 204
    assert (await client.get(ME)).status_code == 401


async def test_login_rate_limited_after_repeated_failures(client_factory: ClientFactory) -> None:
    await register(client_factory())
    c = client_factory()
    for _ in range(5):
        r = await c.post(
            "/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"}
        )
        assert r.status_code == 401
    blocked = await c.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "correct-horse-battery"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


async def test_idle_and_absolute_session_expiry(
    client: httpx.AsyncClient, database: Database
) -> None:
    await register(client)
    long_ago = datetime.now(UTC) - timedelta(days=30)
    async with database.session_factory() as db:
        await db.execute(update(UserSession).values(last_seen_at=long_ago))
        await db.commit()
    assert (await client.get(ME)).status_code == 401  # idle timeout

    async with database.session_factory() as db:
        await db.execute(
            update(UserSession).values(
                last_seen_at=datetime.now(UTC), expires_at=datetime.now(UTC) - timedelta(seconds=1)
            )
        )
        await db.commit()
    assert (await client.get(ME)).status_code == 401  # absolute expiry


async def test_logout_all_revokes_every_session(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    laptop = client_factory()
    await laptop.post("/api/v1/auth/login", json={"email": alice.email, "password": alice.password})
    assert (await laptop.get(ME)).status_code == 200
    resp = await alice.client.post("/api/v1/auth/logout-all", headers=alice.csrf)
    assert resp.status_code == 204
    assert (await laptop.get(ME)).status_code == 401
    assert (await alice.client.get(ME)).status_code == 401


async def test_delete_account_removes_user_and_anonymises_audit(
    client: httpx.AsyncClient, database: Database
) -> None:
    alice = await register(client)
    wrong = await client.request(
        "DELETE", "/api/v1/me", json={"password": "nope-nope-nope"}, headers=alice.csrf
    )
    assert wrong.status_code == 401
    ok = await client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert ok.status_code == 204
    async with database.session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 0
        assert await db.scalar(select(func.count()).select_from(UserSession)) == 0
        owned = await db.scalar(select(func.count()).where(AuditLog.user_id.is_not(None)))
        assert owned == 0
        assert (
            await db.scalar(select(func.count()).where(AuditLog.action == "account.deleted")) == 1
        )
