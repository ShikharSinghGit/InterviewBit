from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.core.deps import DbDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.practice import service
from app.modules.practice.models import Attempt
from app.modules.practice.rubrics import RUBRICS

router = APIRouter(tags=["practice"])


@router.get("/practice/next", response_model=service.PracticeQuestionOut)
async def next_question(
    user: CurrentUser,
    db: DbDep,
    topic_id: uuid.UUID | None = None,
    exclude: uuid.UUID | None = None,
) -> service.PracticeQuestionOut:
    return await service.next_question(db, user.id, topic_id=topic_id, exclude=exclude)


@router.post(
    "/practice/attempts", response_model=service.SubmitOut, status_code=status.HTTP_202_ACCEPTED
)
async def submit_answer(
    body: service.AnswerIn, user: CurrentUser, request: Request, db: DbDep
) -> service.SubmitOut:
    attempt, job = await service.submit(db, request.app.state.settings, user.id, body)
    return service.SubmitOut(attempt=await service.attempt_out(db, attempt), job_id=job.id)


@router.get("/practice/attempts/{attempt_id}", response_model=service.AttemptOut)
async def get_attempt(attempt_id: uuid.UUID, user: CurrentUser, db: DbDep) -> service.AttemptOut:
    return await service.attempt_out(db, await service.get_attempt(db, attempt_id, user.id))


@router.get("/practice/attempts", response_model=list[service.AttemptOut])
async def list_attempts(
    user: CurrentUser, db: DbDep, topic_id: uuid.UUID | None = None, limit: int = 20
) -> list[service.AttemptOut]:
    stmt = select(Attempt).where(Attempt.user_id == user.id)
    if topic_id is not None:
        stmt = stmt.where(Attempt.topic_id == topic_id)
    rows = await db.scalars(stmt.order_by(Attempt.created_at.desc()).limit(max(1, min(limit, 100))))
    return [await service.attempt_out(db, a) for a in rows.all()]


@router.get("/practice/rubrics")
async def rubrics(_: CurrentUser) -> dict[str, object]:
    """Transparency: exactly how answers are scored."""
    return {
        key: {
            "version": r.version,
            "criteria": [
                {"key": c.key, "label": c.label, "weight": c.weight, "guide": c.guide}
                for c in r.criteria
            ],
        }
        for key, r in RUBRICS.items()
    }
