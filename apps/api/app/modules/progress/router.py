from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.core.deps import DbDep
from app.core.errors import NotFoundError
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs import service as jobs
from app.modules.progress import reports, service
from app.modules.progress.metrics import FORMULA_VERSION
from app.modules.progress.models import ReadinessReport

router = APIRouter(tags=["progress"])


@router.get("/progress/dashboard", response_model=service.DashboardOut)
async def dashboard(
    user: CurrentUser,
    db: DbDep,
    kit_id: uuid.UUID | None = None,
    skill_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> service.DashboardOut:
    """All values are computed from stored attempts/evaluations (formula_version in response)."""
    return await service.dashboard(
        db, user.id, kit_id=kit_id, skill_id=skill_id, date_from=date_from, date_to=date_to
    )


class ReportOut(BaseModel):
    id: uuid.UUID
    status: str
    verdict: str
    verdict_text: str
    formula_version: int
    metrics: dict[str, Any]
    narrative: dict[str, Any]
    job_id: uuid.UUID | None
    error: str | None
    created_at: datetime


def _out(r: ReadinessReport) -> ReportOut:
    return ReportOut(
        id=r.id,
        status=r.status,
        verdict=r.verdict,
        verdict_text=reports.VERDICT_TEXT.get(r.verdict, r.verdict),
        formula_version=r.formula_version,
        metrics=r.metrics,
        narrative=r.narrative,
        job_id=r.job_id,
        error=r.error,
        created_at=r.created_at,
    )


@router.post(
    "/progress/readiness-reports", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED
)
async def create_report(user: CurrentUser, db: DbDep, kit_id: uuid.UUID | None = None) -> ReportOut:
    from app.modules.progress.tasks import REPORT_KIND, readiness_report_task

    kit = await service.resolve_kit(db, user.id, kit_id)
    report = ReadinessReport(
        user_id=user.id,
        kit_id=kit.id,
        status="generating",
        formula_version=FORMULA_VERSION,
        verdict="pending",
        metrics={},
    )
    db.add(report)
    await db.commit()
    job = await jobs.enqueue(
        db, user_id=user.id, kind=REPORT_KIND, task=readiness_report_task, report_id=str(report.id)
    )
    report.job_id = job.id
    await db.commit()
    await db.refresh(report)
    return _out(report)


@router.get("/progress/readiness-reports", response_model=list[ReportOut])
async def list_reports(user: CurrentUser, db: DbDep) -> list[ReportOut]:
    rows = await db.scalars(
        select(ReadinessReport)
        .where(ReadinessReport.user_id == user.id)
        .order_by(ReadinessReport.created_at.desc())
        .limit(20)
    )
    return [_out(r) for r in rows.all()]


@router.get("/progress/readiness-reports/{report_id}", response_model=ReportOut)
async def get_report(report_id: uuid.UUID, user: CurrentUser, db: DbDep) -> ReportOut:
    r = await db.scalar(
        select(ReadinessReport).where(
            ReadinessReport.id == report_id, ReadinessReport.user_id == user.id
        )
    )
    if r is None:
        raise NotFoundError("Report not found")
    return _out(r)


@router.get("/progress/report.md")
async def export_report(user: CurrentUser, db: DbDep, kit_id: uuid.UUID | None = None) -> Response:
    d = await service.dashboard(
        db, user.id, kit_id=kit_id, skill_id=None, date_from=None, date_to=None
    )
    latest = await db.scalar(
        select(ReadinessReport)
        .where(
            ReadinessReport.user_id == user.id,
            ReadinessReport.kit_id == d.kit_id,
            ReadinessReport.status == "ready",
        )
        .order_by(ReadinessReport.created_at.desc())
        .limit(1)
    )
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", d.kit_title).strip("-")[:60] or "readiness"
    return Response(
        content=reports.markdown(d, latest.narrative if latest else None),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}-readiness.md"',
            "Cache-Control": "private, no-store",
        },
    )
