from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.ai.imagegen import ImageGenerationDisabledError
from app.core.deps import DbDep, SettingsDep, StorageDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs import service as jobs
from app.modules.jobs.schemas import JobOut
from app.modules.visuals import service
from app.modules.visuals.models import GeneratedImage

router = APIRouter(tags=["visuals"])


@router.get("/visuals/status", response_model=service.StatusOut)
async def visuals_status(_: CurrentUser, request: Request) -> service.StatusOut:
    gen = request.app.state.resources.image_generator()
    if gen is None:
        return service.StatusOut(
            enabled=False,
            provider=None,
            model=None,
            ready=False,
            detail="Image generation is off (set IMAGE_PROVIDER=comfyui to enable).",
        )
    ok, detail = await gen.health()
    return service.StatusOut(
        enabled=True, provider=gen.name, model=gen.model, ready=ok, detail=detail
    )


@router.post(
    "/kit/topics/{topic_id}/illustrations",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_illustration(
    topic_id: uuid.UUID, user: CurrentUser, request: Request, db: DbDep, settings: SettingsDep
) -> JobOut:
    """Queue an illustration for a topic. Prompt is built server-side from the topic name."""
    from app.modules.visuals.tasks import illustration_task

    if request.app.state.resources.image_generator() is None:
        raise ImageGenerationDisabledError("Image generation is not enabled on this server")
    await service.get_topic(db, user.id, topic_id)
    await service.check_limit(db, settings, user.id)
    job = await jobs.enqueue(
        db,
        user_id=user.id,
        kind=service.IMAGE_KIND,
        task=illustration_task,
        topic_id=str(topic_id),
    )
    return JobOut.model_validate(job)


@router.get("/kit/topics/{topic_id}/illustrations", response_model=list[service.ImageOut])
async def list_illustrations(
    topic_id: uuid.UUID, user: CurrentUser, db: DbDep
) -> list[service.ImageOut]:
    await service.get_topic(db, user.id, topic_id)
    rows = await db.scalars(
        select(GeneratedImage)
        .where(GeneratedImage.user_id == user.id, GeneratedImage.topic_id == topic_id)
        .order_by(GeneratedImage.created_at.desc())
        .limit(10)
    )
    return [service.ImageOut.model_validate(r) for r in rows.all()]


@router.get("/visuals/{image_id}")
async def get_image(
    image_id: uuid.UUID, user: CurrentUser, db: DbDep, storage: StorageDep
) -> Response:
    img = await service.get_image(db, user.id, image_id)
    return Response(
        content=await storage.get(img.storage_key),
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/visuals/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_image(
    image_id: uuid.UUID, user: CurrentUser, db: DbDep, storage: StorageDep
) -> Response:
    img = await service.get_image(db, user.id, image_id)
    key = img.storage_key
    await db.delete(img)
    await db.commit()
    await storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
