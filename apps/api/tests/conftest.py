"""Test fixtures.

- Uses a dedicated `interviewready_test` database (never the dev DB).
- Schema is created once per session from the ORM metadata; tables are truncated per test.
- AI calls go to FakeLLMProvider (deterministic, no Ollama needed).
- procrastinate uses its InMemoryConnector, so no worker is needed; tests run tasks directly.
"""

from __future__ import annotations

import os

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://localhost:5432/interviewready_test"
)
os.environ["DATABASE_URL"] = TEST_DB_URL  # before app modules read settings
os.environ["ENV"] = "test"

from collections.abc import AsyncIterator, Callable, Iterator  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from typing import Any  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from asgi_lifespan import LifespanManager  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from procrastinate.testing import InMemoryConnector  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.ai.config import AIConfig  # noqa: E402
from app.ai.providers.fake import FakeLLMProvider  # noqa: E402
from app.ai.registry import ProviderRegistry  # noqa: E402
from app.ai.service import AIService  # noqa: E402
from app.ai.usage import db_run_recorder  # noqa: E402
from app.ai.voice import FakeSTT, FakeTTS  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.email import MemoryEmailSender  # noqa: E402
from app.core.storage import LocalStorage  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402
from app.modules.jobs.queue import queue_app  # noqa: E402
from app.modules.plans import config as plans_config  # noqa: E402
from app.modules.plans.config import PlansConfig, load_plans  # noqa: E402
from app.runtime import Resources, set_worker_resources  # noqa: E402

VALID_CHECK_JSON = (
    '{"greeting": "Welcome!", "interview_tip": "Use STAR for behavioral answers.", '
    '"topic": "Behavioral"}'
)


def make_ai_config(**purpose_overrides: Any) -> AIConfig:
    purpose = {"chain": ["fake/fake-model"], "temperature": 0, **purpose_overrides}
    # Every cloud-eligible purpose also lists a fake CLOUD provider after the local one, so
    # tests can prove it's only used with consent (and only ever receives redacted text).
    with_cloud = {**purpose, "chain": ["fake/fake-model", "cloudfake/cloud-model"]}
    purposes = {name: purpose for name in ("system_check", "resume_extraction")}
    purposes |= {
        name: with_cloud
        for name in (
            "vision",  # local-only by POLICY (ai_prefs.LOCAL_ONLY); the cloud slot proves it
            "mentor_chat",
            "kit_generation",
            "kit_modification",
            "answer_evaluation",
            "interviewer",
            "readiness_report",
        )
    }
    return AIConfig.model_validate(
        {
            "providers": {
                "fake": {"kind": "fake"},
                "cloudfake": {"kind": "fake", "locality": "cloud"},
            },
            "purposes": purposes,
        }
    )


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(env="test", database_url=TEST_DB_URL, cookie_secure=True)


@pytest.fixture(scope="session")
async def database(settings: Settings) -> AsyncIterator[Database]:
    db = Database(settings.database_url)
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield db
    await db.dispose()


@pytest.fixture(autouse=True)
async def _clean_tables(database: Database) -> AsyncIterator[None]:
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with database.engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def plans(settings: Settings) -> Iterator[PlansConfig]:
    """Fresh copy of config/plans.yaml per test; tests may tighten limits via set_limit()."""
    cfg = load_plans(settings.plans_path)
    plans_config.use(cfg)
    yield cfg
    plans_config.use(None)


def set_limit(cfg: PlansConfig, feature: str, window: str, limit: int, plan: str = "free") -> None:
    cfg.plans[plan].quotas.setdefault(feature, {})[window] = limit  # type: ignore[index]


@pytest.fixture
def mailbox() -> MemoryEmailSender:
    return MemoryEmailSender()


@pytest.fixture
def fake_llm() -> FakeLLMProvider:
    return FakeLLMProvider("fake", script=lambda _req: VALID_CHECK_JSON)


@pytest.fixture
def cloud_llm() -> FakeLLMProvider:
    return FakeLLMProvider(
        "cloudfake", script=lambda _req: "Answer from the cloud provider", locality="cloud"
    )


@pytest.fixture
def resources(
    settings: Settings,
    database: Database,
    fake_llm: FakeLLMProvider,
    cloud_llm: FakeLLMProvider,
    tmp_path: Any,
    mailbox: MemoryEmailSender,
) -> Resources:
    config = make_ai_config()
    registry = ProviderRegistry({"fake": fake_llm, "cloudfake": cloud_llm}, config.providers)
    ai = AIService(config, registry, recorder=db_run_recorder(database.session_factory))
    return Resources(
        settings=settings,
        db=database,
        ai=ai,
        storage=LocalStorage(tmp_path / "storage"),
        checkpointer=InMemorySaver(),
        stt=FakeSTT(),
        tts=FakeTTS(),
        email=mailbox,
    )


@pytest.fixture
def in_memory_queue() -> Any:
    connector = InMemoryConnector()
    with queue_app.replace_connector(connector):
        yield connector


@pytest.fixture
async def app(settings: Settings, resources: Resources, in_memory_queue: Any) -> AsyncIterator[Any]:
    application = create_app(settings, resources)
    async with LifespanManager(application):
        set_worker_resources(resources)
        yield application
        set_worker_resources(None)


ClientFactory = Callable[[], httpx.AsyncClient]


@pytest.fixture
async def client_factory(app: Any) -> AsyncIterator[ClientFactory]:
    """Each client has its own cookie jar = an independent browser."""
    clients: list[httpx.AsyncClient] = []

    def make() -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver")
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()


@pytest.fixture
async def client(client_factory: ClientFactory) -> httpx.AsyncClient:
    return client_factory()


@dataclass
class LoggedIn:
    client: httpx.AsyncClient
    email: str
    password: str
    user: dict[str, Any] = field(default_factory=dict)

    @property
    def csrf(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.client.cookies.get("ir_csrf") or ""}


async def register(
    client: httpx.AsyncClient,
    email: str = "alice@example.com",
    password: str = "correct-horse-battery",
    name: str = "Alice",
) -> LoggedIn:
    resp = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": password, "display_name": name}
    )
    assert resp.status_code == 201, resp.text
    return LoggedIn(client=client, email=email, password=password, user=resp.json())
