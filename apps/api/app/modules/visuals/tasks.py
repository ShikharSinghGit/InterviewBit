"""Background task: generate a topic illustration with the configured image provider."""

from __future__ import annotations

import uuid

import structlog

from app.core.errors import AppError
from app.modules.jobs.queue import queue_app
from app.modules.jobs.service import JobReporter
from app.modules.visuals import service
from app.modules.visuals.models import GeneratedImage
from app.runtime import get_worker_resources

log = structlog.get_logger(__name__)


@queue_app.task(name=service.IMAGE_KIND, queue="ai", retry=False)
async def illustration_task(job_id: str, topic_id: str) -> None:
    res = get_worker_resources()
    reporter = JobReporter(res.db.session_factory, uuid.UUID(job_id))
    try:
        job = await reporter.start("Preparing the image model")
    except Exception:
        log.exception("jobs.start_failed", job_id=job_id)
        await reporter.fail("The worker could not start this job")
        raise
    if job is None:
        return
    generator = res.image_generator()
    if generator is None:
        await reporter.fail("Image generation is not enabled on this server")
        return
    key: str | None = None
    try:
        async with res.db.session_factory() as db:
            topic = await service.get_topic(db, job.user_id, uuid.UUID(topic_id))
            prompt = await service.prompt_for_topic(db, topic)
        # 16 GB machines can't hold the LLM and SDXL at once: evict local LLMs first.
        freed = await res.ai.free_local_memory()
        log.info("visuals.freed_llm_memory", models=freed)
        await reporter.progress(20, "Drawing your illustration (this can take a minute or two)")
        image = await generator.generate(
            prompt, negative=service.NEGATIVE, width=service.WIDTH, height=service.HEIGHT
        )
        key = f"visuals/{job.user_id}/{uuid.uuid4().hex}.png"
        await res.storage.put(key, image.data)
        async with res.db.session_factory() as db:
            row = GeneratedImage(
                user_id=job.user_id,
                topic_id=uuid.UUID(topic_id),
                job_id=job.id,
                prompt=prompt,
                storage_key=key,
                width=image.width,
                height=image.height,
                seed=image.seed,
                provider=generator.name,
                model=generator.model,
            )
            db.add(row)
            await db.commit()
            image_id = str(row.id)
        await reporter.succeed(
            {"image_id": image_id, "topic_id": topic_id, "latency_ms": image.latency_ms},
            message="Illustration ready",
        )
    except AppError as exc:
        if key:
            await res.storage.delete(key)
        await reporter.fail(exc.detail)
    except Exception:
        log.exception("visuals.unexpected_error", job_id=job_id)
        if key:
            await res.storage.delete(key)
        await reporter.fail("Unexpected error while generating the image")
