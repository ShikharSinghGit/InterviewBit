from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.core.deps import DbDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.interviews import service
from app.modules.interviews.models import InterviewSession

router = APIRouter(tags=["interviews"])


@router.post("/interviews", response_model=service.SessionOut, status_code=status.HTTP_202_ACCEPTED)
async def start_interview(
    body: service.StartIn, user: CurrentUser, request: Request, db: DbDep
) -> service.SessionOut:
    s = await service.start(db, request.app.state.settings, user.id, body)
    return await service.to_out(db, s, with_turns=False)


@router.get("/interviews", response_model=list[service.SessionOut])
async def list_interviews(user: CurrentUser, db: DbDep) -> list[service.SessionOut]:
    rows = await db.scalars(
        select(InterviewSession)
        .where(InterviewSession.user_id == user.id)
        .order_by(InterviewSession.created_at.desc())
        .limit(30)
    )
    return [await service.to_out(db, s, with_turns=False) for s in rows.all()]


@router.get("/interviews/{session_id}", response_model=service.SessionOut)
async def get_interview(session_id: uuid.UUID, user: CurrentUser, db: DbDep) -> service.SessionOut:
    return await service.to_out(
        db, await service.get_for_user(db, session_id, user.id), with_turns=True
    )


@router.post(
    "/interviews/{session_id}/respond",
    response_model=service.SessionOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def respond(
    session_id: uuid.UUID, body: service.RespondIn, user: CurrentUser, db: DbDep
) -> service.SessionOut:
    """answer | clarify | skip | end. The interviewer replies asynchronously (see job_id)."""
    s = await service.respond(db, user.id, session_id, body)
    return await service.to_out(db, s, with_turns=False)
