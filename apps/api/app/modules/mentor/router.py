from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.deps import AIDep, DbDep, SettingsDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.mentor import service
from app.modules.mentor.models import MentorConversation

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
async def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    conv = await service.get_for_user(db, conversation_id, user.id)
    await db.delete(conv)
    await db.commit()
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
) -> StreamingResponse:
    """Server-Sent Events: `user` (saved message id), `token`* , then `done` or `error`."""
    await service.get_for_user(db, conversation_id, user.id)  # 404 before streaming
    await service.check_limits(db, settings, user.id)  # 429 before streaming
    return StreamingResponse(
        service.stream_reply(
            request.app.state.db.session_factory,
            ai,
            conversation_id=conversation_id,
            user_id=user.id,
            content=body.content,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
