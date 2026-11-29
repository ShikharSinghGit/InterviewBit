"""M9: email verification and password reset (single-use hashed tokens, no enumeration)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.db import Database
from app.core.email import MemoryEmailSender
from app.modules.auth.models import AuthToken
from tests.conftest import ClientFactory, register

LINK = re.compile(r"https?://\S+?/(verify-email|reset-password)\?token=([\w-]+)")


def last_token(mailbox: MemoryEmailSender, kind: str) -> str:
    for msg in reversed(mailbox.sent):
        m = LINK.search(msg.text)
        if m and m.group(1) == kind:
            return m.group(2)
    raise AssertionError(f"no {kind} email")


async def test_register_sends_verification_and_link_verifies(
    client_factory: ClientFactory, mailbox: MemoryEmailSender, database: Database
) -> None:
    alice = await register(client_factory())
    assert alice.user["email_verified_at"] is None and alice.user["plan"] == "free"
    assert len(mailbox.sent) == 1 and mailbox.sent[0].to == "alice@example.com"
    assert "http://localhost:3100/verify-email?token=" in mailbox.sent[0].text
    token = last_token(mailbox, "verify-email")

    async with database.session_factory() as db:
        stored = (await db.scalars(select(AuthToken.token_hash))).all()
    assert token not in stored and len(stored[0]) == 64  # only the hash is stored

    other_device = client_factory()  # links work without being signed in
    r = await other_device.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200 and r.json()["email_verified_at"]
    again = await other_device.post("/api/v1/auth/verify-email", json={"token": token})
    assert again.status_code == 400  # single use
    me = (await alice.client.get("/api/v1/auth/me")).json()
    assert me["email_verified_at"]
    r = await alice.client.post("/api/v1/auth/verify-email/resend", headers=alice.csrf)
    assert r.status_code == 202 and len(mailbox.sent) == 1  # already verified: nothing sent


async def test_resend_is_rate_limited_and_retires_old_links(
    client_factory: ClientFactory, mailbox: MemoryEmailSender
) -> None:
    alice = await register(client_factory())
    first = last_token(mailbox, "verify-email")
    # 3 links per hour, including the one sent at sign-up.
    codes = [
        (
            await alice.client.post("/api/v1/auth/verify-email/resend", headers=alice.csrf)
        ).status_code
        for _ in range(3)
    ]
    assert codes == [202, 202, 429]
    newest = last_token(mailbox, "verify-email")
    assert newest != first
    old = await alice.client.post("/api/v1/auth/verify-email", json={"token": first})
    assert old.status_code == 400  # only the newest link works
    ok = await alice.client.post("/api/v1/auth/verify-email", json={"token": newest})
    assert ok.status_code == 200


async def test_password_reset_flow(
    client_factory: ClientFactory, mailbox: MemoryEmailSender
) -> None:
    alice = await register(client_factory())
    mailbox.sent.clear()
    anon = client_factory()

    unknown = await anon.post("/api/v1/auth/password-reset", json={"email": "nobody@example.com"})
    known = await anon.post("/api/v1/auth/password-reset", json={"email": "ALICE@example.com"})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()  # no account enumeration
    assert [m.to for m in mailbox.sent] == ["alice@example.com"]
    token = last_token(mailbox, "reset-password")

    weak = await anon.post(
        "/api/v1/auth/password-reset/confirm", json={"token": token, "password": "short"}
    )
    assert weak.status_code == 422
    r = await anon.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "password": "a-brand-new-password"},
    )
    assert r.status_code == 204
    assert (await alice.client.get("/api/v1/auth/me")).status_code == 401  # signed out everywhere
    reuse = await anon.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "password": "another-password-1"},
    )
    assert reuse.status_code == 400
    old = await anon.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": alice.password}
    )
    assert old.status_code == 401
    new = await anon.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": "a-brand-new-password"}
    )
    assert new.status_code == 200 and new.json()["email_verified_at"]  # proved ownership


async def test_reset_links_expire_and_requests_are_capped(
    client_factory: ClientFactory, mailbox: MemoryEmailSender, database: Database
) -> None:
    await register(client_factory())
    mailbox.sent.clear()
    anon = client_factory()
    await anon.post("/api/v1/auth/password-reset", json={"email": "alice@example.com"})
    token = last_token(mailbox, "reset-password")
    async with database.session_factory() as db:
        await db.execute(
            update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db.commit()
    expired = await anon.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "password": "a-brand-new-password"},
    )
    assert expired.status_code == 400

    for _ in range(5):
        r = await anon.post("/api/v1/auth/password-reset", json={"email": "alice@example.com"})
        assert r.status_code == 202  # same answer even when capped
    assert len(mailbox.sent) == 3  # per-account cap (3/hour) stops mail-bombing
