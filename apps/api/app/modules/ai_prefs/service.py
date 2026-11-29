"""AI privacy preferences + the ONE place that decides whether a call may use cloud providers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.types import AICallContext
from app.core.errors import AppError
from app.modules.ai_prefs.models import UserAIPreferences
from app.modules.audit import service as audit
from app.modules.users.models import User

CONSENT_VERSION = "2026-11-29"
# Purposes a user may opt into for cloud processing. Resume analysis is deliberately absent:
# it processes the full resume text, so it always stays on the local model.
CloudPurpose = Literal[
    "mentor_chat",
    "kit_generation",
    "kit_modification",
    "answer_evaluation",
    "interviewer",
    "readiness_report",
]
CLOUD_ELIGIBLE: tuple[str, ...] = (
    "mentor_chat",
    "kit_generation",
    "kit_modification",
    "answer_evaluation",
    "interviewer",
    "readiness_report",
)
LOCAL_ONLY: tuple[str, ...] = ("resume_extraction", "vision")


class PreferencesOut(BaseModel):
    cloud_enabled: bool
    cloud_purposes: list[str]
    prefer_cloud: bool
    consented_at: datetime | None
    consent_version: str | None
    current_consent_version: str = CONSENT_VERSION
    eligible_purposes: list[str] = Field(default_factory=lambda: list(CLOUD_ELIGIBLE))
    local_only_purposes: list[str] = Field(default_factory=lambda: list(LOCAL_ONLY))


class PreferencesIn(BaseModel):
    cloud_enabled: bool
    cloud_purposes: list[CloudPurpose] = Field(default_factory=list, max_length=10)
    prefer_cloud: bool = False
    consent: bool = Field(False, description="Must be true to enable cloud processing")


def _out(p: UserAIPreferences | None) -> PreferencesOut:
    if p is None:
        return PreferencesOut(
            cloud_enabled=False,
            cloud_purposes=[],
            prefer_cloud=False,
            consented_at=None,
            consent_version=None,
        )
    return PreferencesOut(
        cloud_enabled=p.cloud_enabled,
        cloud_purposes=p.cloud_purposes,
        prefer_cloud=p.prefer_cloud,
        consented_at=p.consented_at,
        consent_version=p.consent_version,
    )


async def get(db: AsyncSession, user_id: uuid.UUID) -> PreferencesOut:
    return _out(await db.get(UserAIPreferences, user_id))


async def save(
    db: AsyncSession, user_id: uuid.UUID, body: PreferencesIn, *, ip: str | None
) -> PreferencesOut:
    if body.cloud_enabled and not body.consent:
        raise AppError("Explicit consent is required to enable cloud AI processing")
    prefs = await db.get(UserAIPreferences, user_id)
    if prefs is None:
        prefs = UserAIPreferences(user_id=user_id)
        db.add(prefs)
    was_enabled = prefs.cloud_enabled
    prefs.cloud_enabled = body.cloud_enabled
    prefs.cloud_purposes = sorted(set(body.cloud_purposes)) if body.cloud_enabled else []
    prefs.prefer_cloud = body.prefer_cloud and body.cloud_enabled
    if body.cloud_enabled and (not was_enabled or prefs.consent_version != CONSENT_VERSION):
        prefs.consented_at, prefs.consent_version = datetime.now(UTC), CONSENT_VERSION
    if not body.cloud_enabled:
        prefs.consented_at = prefs.consent_version = None
    action = (
        "ai.cloud_consent_granted"
        if body.cloud_enabled and not was_enabled
        else (
            "ai.cloud_consent_revoked"
            if was_enabled and not body.cloud_enabled
            else "ai.preferences_updated"
        )
    )
    audit.record(db, action, user_id=user_id, ip=ip, purposes=prefs.cloud_purposes)
    await db.commit()
    await db.refresh(prefs)
    return _out(prefs)


async def call_context(
    db: AsyncSession, user_id: uuid.UUID, purpose: str, *, job_id: uuid.UUID | None = None
) -> AICallContext:
    """Build the AICallContext for `purpose`: cloud allowed only with consent + opt-in for that
    purpose (never for local-only purposes); always carries the user's redaction terms."""
    prefs = await db.get(UserAIPreferences, user_id)
    user = await db.get(User, user_id)
    terms: tuple[str, ...] = ()
    if user is not None:
        terms = (
            user.email,
            user.email.split("@")[0],
            user.display_name,
            *user.display_name.split(),
        )
    allow = bool(
        prefs
        and prefs.cloud_enabled
        and prefs.consented_at
        and purpose in prefs.cloud_purposes
        and purpose in CLOUD_ELIGIBLE
    )
    return AICallContext(
        user_id=user_id,
        job_id=job_id,
        sensitivity="personal",
        allow_cloud=allow,
        prefer_cloud=bool(allow and prefs and prefs.prefer_cloud),
        redact_terms=terms,
    )
