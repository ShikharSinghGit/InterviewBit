"""Email verification and password reset.

Tokens: 32 random bytes (URL-safe), emailed once, stored only as SHA-256, single-use, short
expiry. A password reset revokes every session. The reset request endpoint answers the same
way whether or not the account exists (no account enumeration) and sends mail in the
background so response time doesn't reveal it either.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.email import EmailSender, OutgoingEmail
from app.core.errors import AppError, RateLimitedError
from app.core.security import hash_password, hash_token, new_token
from app.modules.audit import service as audit
from app.modules.auth.models import AuthToken, LoginAttempt, UserSession
from app.modules.users.models import User

log = structlog.get_logger(__name__)
VERIFY, RESET = "verify_email", "reset_password"


class InvalidTokenError(AppError):
    status, code, title = 400, "invalid_token", "Invalid or expired link"


def _now() -> datetime:
    return datetime.now(UTC)


async def _recent_tokens(db: AsyncSession, user_id: uuid.UUID, purpose: str) -> int:
    n = await db.scalar(
        select(func.count()).where(
            AuthToken.user_id == user_id,
            AuthToken.purpose == purpose,
            AuthToken.created_at >= _now() - timedelta(hours=1),
        )
    )
    return int(n or 0)


async def _issue(db: AsyncSession, user_id: uuid.UUID, purpose: str, ttl: timedelta) -> str:
    # Only the newest link of a kind works: older unused ones are retired.
    await db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user_id,
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
        )
        .values(used_at=_now())
    )
    token = new_token()
    db.add(
        AuthToken(
            user_id=user_id, purpose=purpose, token_hash=hash_token(token), expires_at=_now() + ttl
        )
    )
    return token


async def _consume(db: AsyncSession, token: str, purpose: str) -> User:
    row = await db.scalar(
        select(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(token),
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > _now(),
        )
        .with_for_update()
    )
    user = await db.get(User, row.user_id) if row else None
    if row is None or user is None or not user.is_active:
        raise InvalidTokenError("This link is invalid or has expired. Request a new one.")
    row.used_at = _now()
    return user


def _link(settings: Settings, path: str, token: str) -> str:
    return f"{settings.app_base_url.rstrip('/')}{path}?token={token}"


async def safe_send(sender: EmailSender, message: OutgoingEmail) -> None:
    try:
        await sender.send(message)
    except Exception:
        log.exception("email.send_failed", provider=sender.name, subject=message.subject)


# --------------------------------------------------------------------------- verification


async def prepare_verification(
    db: AsyncSession, settings: Settings, user: User, *, enforce_limit: bool = True
) -> OutgoingEmail | None:
    """Create a verification token (caller commits) and return the email to send."""
    if user.email_verified_at is not None:
        return None
    if enforce_limit and await _recent_tokens(db, user.id, VERIFY) >= (
        settings.verification_emails_per_hour
    ):
        raise RateLimitedError("Too many verification emails. Try again later.", retry_after=3600)
    token = await _issue(db, user.id, VERIFY, timedelta(hours=settings.email_verify_ttl_hours))
    return OutgoingEmail(
        to=user.email,
        subject="Confirm your email for InterviewReady",
        text=(
            f"Hi {user.display_name},\n\n"
            "Confirm your email address by opening this link:\n"
            f"{_link(settings, '/verify-email', token)}\n\n"
            f"The link expires in {settings.email_verify_ttl_hours} hours. "
            "If you didn't create an InterviewReady account, you can ignore this email."
        ),
    )


async def confirm_verification(db: AsyncSession, token: str) -> User:
    user = await _consume(db, token, VERIFY)
    if user.email_verified_at is None:
        user.email_verified_at = _now()
        audit.record(db, "auth.email_verified", user_id=user.id)
    return user


# --------------------------------------------------------------------------- password reset


async def prepare_password_reset(
    db: AsyncSession, settings: Settings, email: str, *, ip: str | None
) -> OutgoingEmail | None:
    """Return the email to send, or None (unknown/suspended account, or over the limit).

    The caller responds identically either way.
    """
    email = email.strip().lower()
    if ip:
        recent_ip = await db.scalar(
            select(func.count()).where(
                LoginAttempt.ip == ip,
                LoginAttempt.kind == "reset",
                LoginAttempt.created_at > _now() - timedelta(minutes=settings.login_window_minutes),
            )
        )
        if (recent_ip or 0) >= settings.register_max_per_ip:
            raise RateLimitedError(
                "Too many requests from this network. Try again later.",
                retry_after=settings.login_window_minutes * 60,
            )
    db.add(LoginAttempt(kind="reset", email_hash=hash_token(email), ip=ip, succeeded=True))
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or user.password_hash is None:
        return None
    if await _recent_tokens(db, user.id, RESET) >= settings.password_resets_per_hour:
        return None  # silently: an attacker shouldn't be able to mail-bomb the owner
    token = await _issue(db, user.id, RESET, timedelta(minutes=settings.password_reset_ttl_minutes))
    audit.record(db, "auth.password_reset_requested", user_id=user.id, ip=ip)
    return OutgoingEmail(
        to=user.email,
        subject="Reset your InterviewReady password",
        text=(
            f"Hi {user.display_name},\n\n"
            "Someone (hopefully you) asked to reset your password. Choose a new one here:\n"
            f"{_link(settings, '/reset-password', token)}\n\n"
            f"The link expires in {settings.password_reset_ttl_minutes} minutes and works once. "
            "If you didn't ask for this, ignore this email: your password stays the same."
        ),
    )


async def reset_password(
    db: AsyncSession, token: str, new_password: str, *, ip: str | None
) -> User:
    user = await _consume(db, token, RESET)
    user.password_hash = hash_password(new_password)
    user.email_verified_at = user.email_verified_at or _now()  # they proved they own it
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    audit.record(db, "auth.password_reset", user_id=user.id, ip=ip)
    return user
