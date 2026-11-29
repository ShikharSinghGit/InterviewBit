from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.deps import AIDep, DbDep, SettingsDep, StorageDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.mentor import service
from app.modules.mentor.models import MentorConversation
from app.modules.resumes.files import FileTooLargeError

router = APIRouter(tags=["mentor"])


@router.post(
    "/mentor/conversations",
    response_model=service.ConversationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    body: service.ConversationCreate, user: CurrentUser, db: DbDep
) -> service.ConversationOut:
    return await service.to_out(db, await service.create(db, user.id, body), with_messages=False)


@router.get("/mentor/conversations", response_model=list[service.ConversationOut])
async def list_conversations(user: CurrentUser, db: DbDep) -> list[service.ConversationOut]:
    rows = await db.scalars(
        select(MentorConversation)
        .where(MentorConversation.user_id == user.id)
        .order_by(MentorConversation.updated_at.desc())
        .limit(50)
    )
    return [await service.to_out(db, c, with_messages=False) for c in rows.all()]


@router.get("/mentor/conversations/{conversation_id}", response_model=service.ConversationOut)
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbDep
) -> service.ConversationOut:
    conv = await service.get_for_user(db, conversation_id, user.id)
    return await service.to_out(db, conv, with_messages=True)


@router.delete("/mentor/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, db: DbDep, storage: StorageDep
) -> Response:
    conv = await service.get_for_user(db, conversation_id, user.id)
    keys = await service.storage_keys(db, user.id, conv.id)
    await db.delete(conv)
    await db.commit()
    for key in keys:
        await storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mentor/conversations/{conversation_id}/messages", response_class=StreamingResponse)
async def send_message(
    conversation_id: uuid.UUID,
    body: service.MessageIn,
    user: CurrentUser,
    request: Request,
    db: DbDep,
    ai: AIDep,
    settings: SettingsDep,
    storage: StorageDep,
) -> StreamingResponse:
    """Server-Sent Events: `user` (saved message id), `token`* , then `done` or `error`.

    With `image_id`, the reply comes from the local vision model (images never go to cloud).
    """
    await service.get_for_user(db, conversation_id, user.id)  # 404 before streaming
    if body.image_id is not None:
        await service.get_attachment(db, body.image_id, user.id, conversation_id, unsent=True)
    await service.check_limits(db, settings, user.id)  # 429 before streaming
    await db.commit()  # persist the usage-ledger row now (the reply streams on other sessions)
    return StreamingResponse(
        service.stream_reply(
            request.app.state.db.session_factory,
            ai,
            conversation_id=conversation_id,
            user_id=user.id,
            content=body.content,
            image_id=body.image_id,
            storage=storage,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/mentor/conversations/{conversation_id}/attachments",
    response_model=service.AttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    conversation_id: uuid.UUID,
    user: CurrentUser,
    db: DbDep,
    storage: StorageDep,
    settings: SettingsDep,
    file: UploadFile = File(..., description="PNG, JPEG or WebP image, max 8 MB"),
) -> service.AttachmentOut:
    """Upload an image to ask about in the next message. It is re-encoded (metadata stripped,
    downscaled to 1600 px) and only ever read by the local vision model."""
    limit = settings.mentor_image_max_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise FileTooLargeError(f"Maximum image size is {limit // (1024 * 1024)} MB")
    att = await service.add_attachment(
        db, storage, settings, conversation_id=conversation_id, user_id=user.id, data=data
    )
    return service.AttachmentOut.model_validate(att)


@router.get("/mentor/conversations/{conversation_id}/attachments/{attachment_id}")
async def get_attachment(
    conversation_id: uuid.UUID,
    attachment_id: uuid.UUID,
    user: CurrentUser,
    db: DbDep,
    storage: StorageDep,
) -> Response:
    att = await service.get_attachment(db, attachment_id, user.id, conversation_id)
    return Response(
        content=await storage.get(att.storage_key),
        media_type=att.mime,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )
