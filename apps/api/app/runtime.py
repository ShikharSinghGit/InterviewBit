"""Process-wide resources shared by the API process and the worker process.

Both processes call `build_resources(settings)`; tests pass their own fakes. This is the
composition root: the one place where concrete implementations (Ollama, Postgres) are
chosen and wired together.
"""

from __future__ import annotations

from dataclasses import dataclass

# Register EVERY ORM model in this process. The worker never imports the HTTP routers, so
# without this, SQLAlchemy can't resolve foreign keys (e.g. background_jobs.user_id -> users).
import app.models  # noqa: F401
from app.ai.config import load_ai_config
from app.ai.registry import build_registry
from app.ai.service import AIService
from app.ai.usage import db_run_recorder
from app.core.config import Settings
from app.core.db import Database
from app.core.storage import LocalStorage, StorageProvider


@dataclass
class Resources:
    settings: Settings
    db: Database
    ai: AIService
    storage: StorageProvider

    async def aclose(self) -> None:
        await self.ai.aclose()
        await self.db.dispose()


def build_resources(
    settings: Settings, *, ai: AIService | None = None, storage: StorageProvider | None = None
) -> Resources:
    db = Database(settings.database_url, echo=settings.db_echo)
    if ai is None:
        config = load_ai_config(settings.ai_config_path)
        ai = AIService(config, build_registry(config), recorder=db_run_recorder(db.session_factory))
    return Resources(
        settings=settings, db=db, ai=ai, storage=storage or LocalStorage(settings.storage_dir)
    )


_worker_resources: Resources | None = None


def set_worker_resources(resources: Resources | None) -> None:
    global _worker_resources
    _worker_resources = resources


def get_worker_resources() -> Resources:
    if _worker_resources is None:
        raise RuntimeError("Worker resources not initialised (start via `python -m app.worker`)")
    return _worker_resources
