"""Process-wide resources shared by the API process and the worker process.

Both processes call `build_resources(settings)`; tests pass their own fakes. This is the
composition root: the one place where concrete implementations (Ollama, Postgres) are
chosen and wired together.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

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
    # LangGraph checkpointer (agent state between "proposal ready" and "user decided").
    # Tests inject an in-memory saver; otherwise `open()` creates a Postgres-backed one.
    checkpointer: BaseCheckpointSaver[Any] | None = None
    _pool: Any = field(default=None, repr=False)
    _kit_agent: Any = field(default=None, repr=False)
    _interview_agent: Any = field(default=None, repr=False)
    # Voice engines (heavy): built lazily on first use; tests inject fakes.
    stt: Any = None
    tts: Any = None
    # Image generation (optional, M8): None = disabled. Tests inject a fake.
    imagegen: Any = None
    email: Any = None  # EmailSender; built lazily, tests inject a MemoryEmailSender
    _imagegen_built: bool = field(default=False, repr=False)

    def voice_stt(self) -> Any:
        if self.stt is None:
            from app.ai.voice import build_stt

            self.stt = build_stt(self.settings.stt_provider, self.settings.stt_model)
        return self.stt

    def voice_tts(self) -> Any:
        if self.tts is None:
            from app.ai.voice import build_tts

            self.tts = build_tts(
                self.settings.tts_provider,
                self.settings.tts_model_path,
                self.settings.tts_voices_path,
            )
        return self.tts

    def email_sender(self) -> Any:
        if self.email is None:
            from app.core.email import build_email_sender

            s = self.settings
            self.email = build_email_sender(
                s.email_provider,
                host=s.smtp_host,
                port=s.smtp_port,
                username=s.smtp_username,
                password=s.smtp_password.get_secret_value() if s.smtp_password else None,
                sender=s.smtp_from,
                starttls=s.smtp_starttls,
            )
        return self.email

    def image_generator(self) -> Any:
        """The configured generator, or None when image generation is disabled."""
        if self.imagegen is None and not self._imagegen_built:
            from app.ai.imagegen import build_image_generator

            s = self.settings
            self.imagegen = build_image_generator(
                s.image_provider,
                base_url=s.comfyui_url,
                model=s.image_model,
                steps=s.image_steps,
                timeout_s=s.image_timeout_s,
            )
        self._imagegen_built = True
        return self.imagegen

    async def open(self) -> None:
        if self.checkpointer is not None:
            return
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self.settings.procrastinate_conninfo,
            open=False,
            min_size=1,
            max_size=4,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        await self._pool.open()
        saver = AsyncPostgresSaver(self._pool)
        await saver.setup()  # idempotent; LangGraph manages its own checkpoint* tables
        self.checkpointer = saver

    @property
    def kit_agent(self) -> Any:
        if self._kit_agent is None:
            if self.checkpointer is None:
                raise RuntimeError("Resources.open() must run before using the kit agent")
            from app.modules.kits.agent import build_graph

            self._kit_agent = build_graph(self.checkpointer)
        return self._kit_agent

    @property
    def interview_agent(self) -> Any:
        if self._interview_agent is None:
            if self.checkpointer is None:
                raise RuntimeError("Resources.open() must run before using the interviewer")
            from app.modules.interviews.agent import build_graph

            self._interview_agent = build_graph(self.checkpointer)
        return self._interview_agent

    async def aclose(self) -> None:
        await self.ai.aclose()
        if self._pool is not None:
            await self._pool.close()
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
