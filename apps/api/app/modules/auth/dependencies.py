"""`CurrentUser` dependency: authenticates the session cookie and enforces CSRF.

Every route that touches private data depends on this. For unsafe methods
(POST/PUT/PATCH/DELETE) it also requires the `X-CSRF-Token` header to match the
CSRF token bound to the session (synchronizer-token pattern; the browser gets the token
from a readable `ir_csrf` cookie: "double-submit").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.core.deps import SAFE_METHODS, DbDep, SettingsDep, verify_origin
from app.core.errors import AuthenticationError, CSRFError
from app.modules.auth.models import UserSession
from app.modules.auth.service import AuthService
from app.modules.users.models import User


@dataclass
class AuthContext:
    user: User
    session: UserSession


async def get_auth_context(request: Request, db: DbDep, settings: SettingsDep) -> AuthContext:
    verify_origin(request)
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise AuthenticationError()
    service = AuthService(db, settings)
    resolved = await service.resolve_session(token)
    if resolved is None:
        raise AuthenticationError("Session expired or invalid")
    user, session = resolved
    if request.method not in SAFE_METHODS:
        if not service.csrf_valid(session, request.headers.get(settings.csrf_header_name)):
            raise CSRFError()
    return AuthContext(user=user, session=session)


AuthDep = Annotated[AuthContext, Depends(get_auth_context)]


async def get_current_user(ctx: AuthDep) -> User:
    return ctx.user


CurrentUser = Annotated[User, Depends(get_current_user)]
