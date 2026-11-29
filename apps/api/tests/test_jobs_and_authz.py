from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from app.ai.models import AIRun
from app.ai.providers.base import ProviderUnavailableError
from app.ai.providers.fake import FakeLLMProvider
from app.core.db import Database
from app.modules.jobs.models import BackgroundJob
from app.modules.jobs.tasks import ai_system_check
from tests.conftest import ClientFactory, register


async def test_ai_check_job_end_to_end(
    client_factory: ClientFactory, in_memory_queue: Any, database: Database
) -> None:
    alice = await register(client_factory())
    resp = await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)
    assert resp.status_code == 202
    job = resp.json()
    assert job["status"] == "queued"

    # procrastinate received exactly one task for this job
    queued = list(in_memory_queue.jobs.values())
    assert len(queued) == 1 and queued[0]["task_name"] == "system.ai_check"
    assert queued[0]["args"] == {"job_id": job["id"]}

    await ai_system_check(job_id=job["id"])  # what the worker would execute

    done = (await alice.client.get(f"/api/v1/jobs/{job['id']}")).json()
    assert done["status"] == "succeeded" and done["progress"] == 100
    assert done["result"]["output"]["topic"] == "Behavioral"
    assert done["result"]["provider"] == "fake"

    async with database.session_factory() as db:
        runs = (await db.scalars(select(AIRun))).all()
    assert len(runs) == 1
    assert runs[0].status == "success" and str(runs[0].user_id) == alice.user["id"]
    assert str(runs[0].job_id) == job["id"]


async def test_ai_check_job_reports_provider_failure(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = [ProviderUnavailableError("fake", "connection refused")]
    alice = await register(client_factory())
    job = (await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)).json()
    await ai_system_check(job_id=job["id"])
    done = (await alice.client.get(f"/api/v1/jobs/{job['id']}")).json()
    assert done["status"] == "failed"
    assert "connection refused" in done["error"]


async def test_task_is_idempotent_for_finished_jobs(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, database: Database
) -> None:
    alice = await register(client_factory())
    job = (await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)).json()
    await ai_system_check(job_id=job["id"])
    calls = len(fake_llm.requests)
    await ai_system_check(job_id=job["id"])  # re-delivery must not re-run the work
    assert len(fake_llm.requests) == calls


async def test_users_cannot_access_each_others_jobs(client_factory: ClientFactory) -> None:
    alice = await register(client_factory(), email="alice@example.com")
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    job = (await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)).json()

    assert (await bob.client.get(f"/api/v1/jobs/{job['id']}")).status_code == 404
    assert (await bob.client.get(f"/api/v1/jobs/{job['id']}/events")).status_code == 404
    # indistinguishable from a job that doesn't exist
    assert (await bob.client.get(f"/api/v1/jobs/{uuid.uuid4()}")).status_code == 404
    assert (await alice.client.get(f"/api/v1/jobs/{job['id']}")).status_code == 200


async def test_job_events_stream_ends_on_terminal_state(
    client_factory: ClientFactory, database: Database
) -> None:
    alice = await register(client_factory())
    job = (await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)).json()
    await ai_system_check(job_id=job["id"])
    async with alice.client.stream("GET", f"/api/v1/jobs/{job['id']}/events") as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = (await resp.aread()).decode()
    assert "event: job" in body and '"status":"succeeded"' in body


async def test_protected_routes_require_auth(client_factory: ClientFactory) -> None:
    c = client_factory()
    for method, path in [
        ("GET", f"/api/v1/jobs/{uuid.uuid4()}"),
        ("POST", "/api/v1/system/ai-check"),
        ("GET", "/api/v1/ai/health"),
    ]:
        assert (await c.request(method, path)).status_code == 401, path


async def test_job_row_deleted_with_account(
    client_factory: ClientFactory, database: Database
) -> None:
    alice = await register(client_factory())
    await alice.client.post("/api/v1/system/ai-check", headers=alice.csrf)
    await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    async with database.session_factory() as db:
        assert (await db.scalars(select(BackgroundJob))).all() == []
