from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.deps import DbDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs import service
from app.modules.jobs.models import TERMINAL_STATUSES
from app.modules.jobs.schemas import JobOut

router = APIRouter(tags=["jobs"])

SSE_POLL_SECONDS = 1.0
SSE_HEARTBEAT_SECONDS = 15.0
SSE_MAX_SECONDS = 15 * 60


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, user: CurrentUser, db: DbDep) -> JobOut:
    return JobOut.model_validate(await service.get_for_user(db, job_id, user.id))


@router.get("/jobs/{job_id}/events", response_class=StreamingResponse)
async def job_events(
    job_id: uuid.UUID, user: CurrentUser, request: Request, db: DbDep
) -> StreamingResponse:
    """Server-Sent Events stream of job state.

    Implementation: polls the job row once per second and emits an event when it changes.
    Simple and robust; Postgres LISTEN/NOTIFY can replace polling later if needed.
    """
    await service.get_for_user(db, job_id, user.id)  # 404 before opening the stream
    session_factory = request.app.state.db.session_factory
    user_id = user.id

    async def events() -> AsyncIterator[str]:
        last_payload = ""
        started = last_sent = time.monotonic()
        while time.monotonic() - started < SSE_MAX_SECONDS:
            if await request.is_disconnected():
                return
            async with session_factory() as poll_db:
                job = await service.get_for_user(poll_db, job_id, user_id)
                payload = JobOut.model_validate(job).model_dump_json()
            if payload != last_payload:
                yield f"event: job\ndata: {payload}\n\n"
                last_payload, last_sent = payload, time.monotonic()
                if job.status in TERMINAL_STATUSES:
                    return
            elif time.monotonic() - last_sent > SSE_HEARTBEAT_SECONDS:
                yield ": keep-alive\n\n"
                last_sent = time.monotonic()
            await asyncio.sleep(SSE_POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
