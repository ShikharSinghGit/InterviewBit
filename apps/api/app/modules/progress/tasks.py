"""Background task: freeze readiness metrics and write the AI narrative."""

from __future__ import annotations

import uuid

import structlog

from app.core.errors import AppError
from app.modules.ai_prefs import service as ai_prefs
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.modules.progress import reports, service
from app.modules.progress.models import ReadinessReport
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)
REPORT_KIND = "progress.readiness_report"


@queue_app.task(name=REPORT_KIND, queue="ai", retry=False)
async def readiness_report_task(job_id: str, report_id: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Analysing your progress")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    async with res.db.session_factory() as db:
        report = await db.get(ReadinessReport, uuid.UUID(report_id))
        if report is None or report.user_id != job.user_id:
            await reporter.fail("Report not found")
            return
        try:
            d = await service.dashboard(
                db, job.user_id, kit_id=report.kit_id, skill_id=None, date_from=None, date_to=None
            )
            report.verdict = reports.verdict(d)
            report.metrics = reports.metrics_snapshot(d)
            await reporter.progress(40, "Writing your readiness summary")
            ctx = await ai_prefs.call_context(db, job.user_id, reports.PURPOSE, job_id=job.id)
            report.narrative = await reports.write_narrative(res.ai, d, report.verdict, ctx)
            report.status = "ready"
            await db.commit()
            await reporter.succeed({"report_id": report_id}, message="Readiness report ready")
        except Exception as exc:
            message = exc.detail if isinstance(exc, AppError) else "Unexpected error"
            if not isinstance(exc, AppError):
                log.exception("progress.report_failed", report_id=report_id)
            await db.rollback()
            failed = await db.get(ReadinessReport, uuid.UUID(report_id))
            if failed is not None:
                failed.status, failed.error = "failed", message[:500]
                await db.commit()
            await reporter.fail(message)
