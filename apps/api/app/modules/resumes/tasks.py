"""Background task: extract text (if needed) and run the analysis workflow."""

from __future__ import annotations

import asyncio
import uuid

import structlog
from sqlalchemy import select

from app.ai.types import AICallContext
from app.core.errors import AppError
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.modules.resumes import service
from app.modules.resumes.analysis import analyse_resume
from app.modules.resumes.files import ExtractedText, ExtractionError, LowTextError, extract_text
from app.modules.resumes.models import Resume
from app.modules.resumes.ocr import ocr_pdf
from app.runtime import Resources, get_worker_resources

log = structlog.get_logger(__name__)
EXTRACTION_TIMEOUT_S = 60
OCR_TIMEOUT_S = 15 * 60  # a few pages through a local vision model


@queue_app.task(name=service.RESUME_ANALYZE_KIND, queue="ai", retry=False)
async def analyze_resume_task(job_id: str, resume_id: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Reading your resume")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return

    async with res.db.session_factory() as db:
        # Ownership re-checked inside the worker: the job's owner must own the resume.
        resume = await db.scalar(
            select(Resume).where(Resume.id == uuid.UUID(resume_id), Resume.user_id == job.user_id)
        )
        if resume is None:
            await reporter.fail("Resume not found")
            return
        # Capture before any rollback: rollback expires ORM objects, and touching an expired
        # attribute in async SQLAlchemy would trigger a forbidden implicit (sync) reload.
        resume_pk = resume.id
        try:
            if resume.text_content is None:
                data = await res.storage.get(resume.storage_key)
                settings = res.settings
                try:
                    extracted = await asyncio.wait_for(
                        asyncio.to_thread(
                            extract_text,
                            data,
                            resume.file_type,  # type: ignore[arg-type]
                            max_pages=settings.resume_max_pages,
                            max_chars=settings.resume_max_chars,
                            min_chars=settings.resume_min_chars,
                        ),
                        timeout=EXTRACTION_TIMEOUT_S,
                    )
                except LowTextError:
                    if resume.file_type != "pdf" or not settings.resume_ocr_enabled:
                        raise
                    await reporter.progress(5, "Scanned PDF detected: reading it with local OCR")
                    extracted = await _ocr(res, data, job.user_id, job.id)
                    resume.text_ocr = True
                resume.text_content = extracted.text
                resume.page_count = extracted.page_count
                resume.text_truncated = extracted.truncated
                await db.commit()

            result = await analyse_resume(
                res.ai,
                resume.text_content or "",
                # Always local-only: resume analysis reads the full resume text, so it is not a
                # cloud-eligible purpose even with consent (see ai_prefs.LOCAL_ONLY).
                ctx=AICallContext(user_id=job.user_id, job_id=job.id, sensitivity="personal"),
                truncated=resume.text_truncated,
                ocr=resume.text_ocr,
                progress=reporter.progress,
            )
            await reporter.progress(95, "Saving your analysis")
            analysis = await service.save_analysis(db, resume, result)
            await db.commit()
            await reporter.succeed(
                {"resume_id": resume_id, "analysis_id": str(analysis.id), **result.stats},
                message="Analysis complete",
            )
        except (AppError, TimeoutError) as exc:
            message = exc.detail if isinstance(exc, AppError) else "Reading the file took too long"
            await db.rollback()
            await _mark_failed(resume_pk, message)
            await reporter.fail(message)
        except Exception:
            log.exception("resume.analysis_unexpected_error", resume_id=resume_id)
            await db.rollback()
            await _mark_failed(resume_pk, "Unexpected error during analysis")
            await reporter.fail("Unexpected error during analysis")


async def _ocr(res: Resources, data: bytes, user_id: uuid.UUID, job_id: uuid.UUID) -> ExtractedText:
    settings = res.settings
    text, pages = await asyncio.wait_for(
        ocr_pdf(
            res.ai,
            data,
            ctx=AICallContext(user_id=user_id, job_id=job_id, sensitivity="personal"),
            max_pages=settings.resume_ocr_max_pages,
        ),
        timeout=OCR_TIMEOUT_S,
    )
    if len(text) < settings.resume_min_chars:
        raise ExtractionError(
            "This looks like a scanned PDF and too little text could be read from it, even with "
            "OCR. Please upload a text-based PDF or DOCX."
        )
    return ExtractedText(
        text=text[: settings.resume_max_chars],
        page_count=pages,
        truncated=len(text) > settings.resume_max_chars or pages > settings.resume_ocr_max_pages,
    )


async def _mark_failed(resume_id: uuid.UUID, message: str) -> None:
    resources = get_worker_resources()
    async with resources.db.session_factory() as db:
        resume = await db.get(Resume, resume_id)
        if resume is not None:
            resume.status, resume.error = "failed", message[:500]
            await db.commit()
