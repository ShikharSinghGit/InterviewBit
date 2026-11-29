"""Shared FastAPI dependencies (the dependency-injection seams of the app).

Process-wide singletons (Database, Settings, AIService, procrastinate App) are created in
the app lifespan and stored on `app.state`; dependencies hand them to routes. Tests can
build the app with fakes (see `app.main.create_app`) without monkey-patching imports.
"""

from __future__ import annotations

import ipaddress
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CSRFError, UnsupportedMediaTypeError
from app.core.storage import StorageProvider

if TYPE_CHECKING:
    from app.ai.service import AIService

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.session_factory() as session:
        yield session


def get_ai(request: Request) -> AIService:
    ai: AIService = request.app.state.ai
    return ai


def get_storage(request: Request) -> StorageProvider:
    storage: StorageProvider = request.app.state.storage
    return storage


SettingsDep = Annotated[Settings, Depends(get_settings)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]
DbDep = Annotated[AsyncSession, Depends(get_db)]
AIDep = Annotated["AIService", Depends(get_ai)]


def client_ip(request: Request) -> str | None:
    """Real client IP. X-Forwarded-For is honoured only when the direct peer is a trusted
    proxy (in dev: the Next.js server on localhost), otherwise it could be spoofed to dodge
    rate limits. We take the right-most address that is not itself a trusted proxy."""
    settings: Settings = request.app.state.settings
    peer = request.client.host if request.client else None
    trusted = set(settings.trusted_proxies)
    if peer in trusted:
        forwarded = request.headers.get("x-forwarded-for", "")
        for candidate in reversed([p.strip() for p in forwarded.split(",") if p.strip()]):
            if candidate not in trusted:
                peer = candidate
                break
    try:
        return str(ipaddress.ip_address(peer)) if peer else None
    except ValueError:
        return None


def verify_origin(request: Request) -> None:
    """Defense in depth against CSRF: reject state-changing requests from foreign origins.
    Requests without an Origin header (curl, server-to-server, tests) are allowed; browsers
    always send Origin on cross-site POSTs."""
    if request.method in SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    settings: Settings = request.app.state.settings
    if origin and origin not in settings.allowed_origins:
        raise CSRFError("Origin not allowed")


def require_json(request: Request) -> None:
    """Pre-session endpoints (login/register) have no CSRF token yet. Requiring a JSON
    content type blocks classic cross-site HTML form posts: a cross-site `application/json`
    request triggers a CORS preflight, which we never approve."""
    content_type = request.headers.get("content-type", "")
    if not content_type.split(";")[0].strip().lower() == "application/json":
        raise UnsupportedMediaTypeError("Content-Type must be application/json")
