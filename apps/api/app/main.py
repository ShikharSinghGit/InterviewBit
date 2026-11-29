"""FastAPI application factory.

Run (dev):  uv run fastapi dev app/main.py --port 8000
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.limits import BodySizeLimitMiddleware
from app.core.logging import RequestContextMiddleware, configure_logging
from app.modules.admin.router import router as admin_router
from app.modules.ai_prefs.router import router as ai_prefs_router
from app.modules.auth.router import router as auth_router
from app.modules.goals.router import router as goals_router
from app.modules.interviews.router import router as interviews_router
from app.modules.jobs.queue import queue_app
from app.modules.jobs.router import router as jobs_router
from app.modules.kits.router import router as kits_router
from app.modules.mentor.router import router as mentor_router
from app.modules.plans.router import router as plans_router
from app.modules.practice.router import router as practice_router
from app.modules.progress.router import router as progress_router
from app.modules.resumes.router import router as resumes_router
from app.modules.system.router import router as system_router
from app.modules.visuals.router import router as visuals_router
from app.modules.voice.router import router as voice_router
from app.runtime import Resources, build_resources


def create_app(settings: Settings | None = None, resources: Resources | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = resources is None
        res = resources or build_resources(settings)
        await res.open()
        app.state.settings = settings
        app.state.db = res.db
        app.state.ai = res.ai
        app.state.storage = res.storage
        app.state.resources = res
        # The API process only *defers* jobs; it needs an open connector, not a worker.
        async with queue_app.open_async():
            yield
        if owned:
            await res.aclose()

    app = FastAPI(
        title="InterviewReady API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/api/docs",
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )
    app.add_middleware(RequestContextMiddleware)
    # Uploads are the largest legitimate bodies (resume, mentor image, voice answer); allow a
    # little multipart overhead. Each endpoint still enforces its own, smaller limit.
    largest_upload = max(
        settings.resume_max_bytes,
        settings.mentor_image_max_bytes,
        settings.voice_max_seconds * 16_000 * 2 + 44,  # 16 kHz mono PCM16 WAV
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=largest_upload + 256 * 1024)
    install_error_handlers(app)

    api = APIRouter(prefix="/api/v1")
    api.include_router(system_router)
    api.include_router(auth_router)
    api.include_router(jobs_router)
    api.include_router(resumes_router)
    api.include_router(goals_router)
    api.include_router(kits_router)
    api.include_router(mentor_router)
    api.include_router(ai_prefs_router)
    api.include_router(practice_router)
    api.include_router(interviews_router)
    api.include_router(progress_router)
    api.include_router(voice_router)
    api.include_router(visuals_router)
    api.include_router(plans_router)
    api.include_router(admin_router)
    app.include_router(api)
    return app


app = create_app()
