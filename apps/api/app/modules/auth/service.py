"""Authentication business rules: registration, login, sessions, rate limiting."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError, ConflictError, RateLimitedError
from app.core.security import (
    hash_password,
    hash_token,
    new_token,
    password_needs_rehash,
    tokens_match,
    verify_password,
)
from app.modules.audit import service as audit
from app.modules.auth.models import LoginAttempt, UserSession
from app.modules.users.models import User


@dataclass(frozen=True)
class IssuedSession:
    session_token: str
    csrf_token: str
    expires_at: datetime


@dataclass(frozen=True)
class RequestMeta:
    ip: str | None
    user_agent: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def normalise_email(email: str) -> str:
    return email.strip().lower()


class AuthService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # ---------------------------------------------------------------- registration
    async def register(
        self, *, email: str, password: str, display_name: str, meta: RequestMeta
    ) -> tuple[User, IssuedSession]:
        email = normalise_email(email)
        await self._enforce_register_limit(meta.ip)
        # Committed separately so duplicate-email attempts still count toward the limit.
        self.db.add(
            LoginAttempt(kind="register", email_hash=hash_token(email), ip=meta.ip, succeeded=True)
        )
        await self.db.commit()
        user = User(email=email, password_hash=hash_password(password), display_name=display_name)
        self.db.add(user)
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            # Trade-off: this reveals that the email is registered (enumeration). Proper fix
            # needs email verification ("someone tried to sign up with your address"), which
            # needs an email provider. Rate limiting bounds the risk meanwhile.
            raise ConflictError("An account with this email already exists") from exc
        issued = await self._create_session(user, meta)
        audit.record(self.db, "auth.register", user_id=user.id, ip=meta.ip)
        await self.db.commit()
        return user, issued

    # ---------------------------------------------------------------- login
    async def login(
        self, *, email: str, password: str, meta: RequestMeta
    ) -> tuple[User, IssuedSession]:
        email = normalise_email(email)
        email_hash = hash_token(email)
        await self._enforce_login_limit(email_hash, meta.ip)

        user = await self.db.scalar(select(User).where(User.email == email))
        # verify_password runs a dummy hash when user is None (timing equalisation).
        ok = verify_password(user.password_hash if user else None, password)
        if not ok or user is None or not user.is_active:
            self.db.add(
                LoginAttempt(kind="login", email_hash=email_hash, ip=meta.ip, succeeded=False)
            )
            audit.record(
                self.db, "auth.login_failed", user_id=user.id if user else None, ip=meta.ip
            )
            await self.db.commit()
            raise AuthenticationError("Invalid email or password")

        if user.password_hash and password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        user.last_login_at = _now()
        self.db.add(LoginAttempt(kind="login", email_hash=email_hash, ip=meta.ip, succeeded=True))
        issued = await self._create_session(user, meta)
        audit.record(self.db, "auth.login", user_id=user.id, ip=meta.ip)
        await self.db.commit()
        return user, issued

    # ---------------------------------------------------------------- sessions
    async def resolve_session(self, token: str) -> tuple[User, UserSession] | None:
        row = (
            await self.db.execute(
                select(UserSession, User)
                .join(User, User.id == UserSession.user_id)
                .where(
                    UserSession.token_hash == hash_token(token), UserSession.revoked_at.is_(None)
                )
            )
        ).first()
        if row is None:
            return None
        session, user = row
        now = _now()
        idle_deadline = session.last_seen_at + timedelta(
            minutes=self.settings.session_idle_ttl_minutes
        )
        if session.expires_at <= now or idle_deadline <= now or not user.is_active:
            return None
        if (
            now - session.last_seen_at
        ).total_seconds() > self.settings.session_touch_interval_seconds:
            session.last_seen_at = now
            await self.db.commit()
        return user, session

    @staticmethod
    def csrf_valid(session: UserSession, presented_token: str | None) -> bool:
        return bool(presented_token) and tokens_match(
            hash_token(presented_token or ""), session.csrf_token_hash
        )

    async def logout(self, session: UserSession, *, ip: str | None) -> None:
        session.revoked_at = _now()
        audit.record(self.db, "auth.logout", user_id=session.user_id, ip=ip)
        await self.db.commit()

    async def logout_all(self, user_id: uuid.UUID, *, ip: str | None) -> None:
        await self.db.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        audit.record(self.db, "auth.logout_all", user_id=user_id, ip=ip)
        await self.db.commit()

    async def delete_account(self, user: User, password: str, *, ip: str | None) -> None:
        """Hard delete. FK cascades remove all user-owned rows; audit rows are anonymised."""
        if not verify_password(user.password_hash, password):
            raise AuthenticationError("Password is incorrect")
        user_id = user.id
        await self.db.execute(delete(User).where(User.id == user_id))
        audit.record(self.db, "account.deleted", user_id=None, ip=ip, former_user=str(user_id))
        await self.db.commit()

    # ---------------------------------------------------------------- internals
    async def _create_session(self, user: User, meta: RequestMeta) -> IssuedSession:
        token, csrf = new_token(), new_token()
        expires_at = _now() + timedelta(hours=self.settings.session_absolute_ttl_hours)
        self.db.add(
            UserSession(
                user_id=user.id,
                token_hash=hash_token(token),
                csrf_token_hash=hash_token(csrf),
                expires_at=expires_at,
                ip=meta.ip,
                user_agent=(meta.user_agent or "")[:400] or None,
            )
        )
        await self.db.flush()
        return IssuedSession(session_token=token, csrf_token=csrf, expires_at=expires_at)

    async def _enforce_login_limit(self, email_hash: str, ip: str | None) -> None:
        window_start = _now() - timedelta(minutes=self.settings.login_window_minutes)
        retry_after = self.settings.login_window_minutes * 60

        last_success = await self.db.scalar(
            select(func.max(LoginAttempt.created_at)).where(
                LoginAttempt.email_hash == email_hash,
                LoginAttempt.kind == "login",
                LoginAttempt.succeeded.is_(True),
            )
        )
        since = max(window_start, last_success) if last_success else window_start
        email_failures = await self.db.scalar(
            select(func.count()).where(
                LoginAttempt.email_hash == email_hash,
                LoginAttempt.kind == "login",
                LoginAttempt.succeeded.is_(False),
                LoginAttempt.created_at > since,
            )
        )
        if (email_failures or 0) >= self.settings.login_max_failures_per_email:
            raise RateLimitedError(
                "Too many failed attempts. Try again later.", retry_after=retry_after
            )
        if ip:
            ip_failures = await self.db.scalar(
                select(func.count()).where(
                    LoginAttempt.ip == ip,
                    LoginAttempt.kind == "login",
                    LoginAttempt.succeeded.is_(False),
                    LoginAttempt.created_at > window_start,
                )
            )
            if (ip_failures or 0) >= self.settings.login_max_failures_per_ip:
                raise RateLimitedError(
                    "Too many failed attempts. Try again later.", retry_after=retry_after
                )

    async def _enforce_register_limit(self, ip: str | None) -> None:
        if not ip:
            return
        window_start = _now() - timedelta(minutes=self.settings.login_window_minutes)
        count = await self.db.scalar(
            select(func.count()).where(
                LoginAttempt.ip == ip,
                LoginAttempt.kind == "register",
                LoginAttempt.created_at > window_start,
            )
        )
        if (count or 0) >= self.settings.register_max_per_ip:
            raise RateLimitedError(
                "Too many sign-ups from this network. Try again later.",
                retry_after=self.settings.login_window_minutes * 60,
            )
