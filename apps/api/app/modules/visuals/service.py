"""Optional AI illustrations for kit topics (ComfyUI/SDXL). Off unless IMAGE_PROVIDER is set.

Technical diagrams are NOT generated here: the mentor writes Mermaid (accurate, editable,
instant). This is for decorative, concept-level art only. The prompt is built server-side from
the topic/skill names (no free-form prompt box), which keeps the content on-topic and limits
misuse of a generative model.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.modules.jobs.models import BackgroundJob
from app.modules.kits.models import KitSkill, KitTopic
from app.modules.visuals.models import GeneratedImage

IMAGE_KIND = "visuals.illustration"
WIDTH, HEIGHT = 1024, 768  # SDXL-native-ish aspect, ~1 MP
NEGATIVE = (
    "text, letters, words, numbers, watermark, logo, signature, photo, photorealistic, "
    "human face, person, nsfw, gore, violence, low quality, blurry"
)


class StatusOut(BaseModel):
    enabled: bool
    provider: str | None
    model: str | None
    ready: bool
    detail: str


class ImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    topic_id: uuid.UUID | None
    width: int
    height: int
    provider: str
    model: str
    created_at: datetime


def _clean(text: str, limit: int) -> str:
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] not in "CS")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def build_prompt(topic_title: str, skill_name: str | None) -> str:
    subject = _clean(topic_title, 120)
    area = f" in the area of {_clean(skill_name, 60)}" if skill_name else ""
    return (
        f"A clean, minimalist flat vector illustration representing the software engineering "
        f"concept '{subject}'{area}. Abstract shapes and simple icons, soft modern colour "
        "palette, white background, no text."
    )


async def get_topic(db: AsyncSession, user_id: uuid.UUID, topic_id: uuid.UUID) -> KitTopic:
    topic = await db.scalar(
        select(KitTopic).where(
            KitTopic.id == topic_id, KitTopic.user_id == user_id, KitTopic.deleted_at.is_(None)
        )
    )
    if topic is None:
        raise NotFoundError("Topic not found")
    return topic


async def prompt_for_topic(db: AsyncSession, topic: KitTopic) -> str:
    skill = await db.get(KitSkill, topic.kit_skill_id)
    return build_prompt(topic.title, skill.name if skill else None)


async def check_limit(db: AsyncSession, settings: Settings, user_id: uuid.UUID) -> None:
    await ratelimit.enforce(
        db,
        BackgroundJob,
        user_id=user_id,
        limit=settings.image_generations_per_day,
        window=timedelta(days=1),
        what="illustrations",
        where=(BackgroundJob.kind == IMAGE_KIND,),
    )


async def get_image(db: AsyncSession, user_id: uuid.UUID, image_id: uuid.UUID) -> GeneratedImage:
    img = await db.scalar(
        select(GeneratedImage).where(
            GeneratedImage.id == image_id, GeneratedImage.user_id == user_id
        )
    )
    if img is None:
        raise NotFoundError("Image not found")
    return img


async def storage_keys(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    q = select(GeneratedImage.storage_key).where(GeneratedImage.user_id == user_id)
    return list((await db.scalars(q)).all())
