from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.ai.providers.fake import FakeLLMProvider
from app.core.db import Database
from app.modules.goals.models import TargetGoal
from tests.conftest import ClientFactory, register
from tests.resume_fixtures import scripted_analysis
from tests.test_resumes_api import upload_and_analyse

GOAL = {"target_role": "Senior Backend Engineer", "target_level": "senior", "years_experience": 8}


async def test_no_goal_yet_returns_null(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    resp = await alice.client.get("/api/v1/goals/active")
    assert resp.status_code == 200 and resp.json() is None


async def test_minimal_goal_then_progressive_details(
    client_factory: ClientFactory, database: Database
) -> None:
    alice = await register(client_factory())
    first = await alice.client.put("/api/v1/goals/active", json=GOAL, headers=alice.csrf)
    assert first.status_code == 200 and first.json()["days_until_interview"] is None

    in_15 = (datetime.now(UTC).date() + timedelta(days=15)).isoformat()
    second = await alice.client.put(
        "/api/v1/goals/active",
        headers=alice.csrf,
        json={
            **GOAL,
            "interview_date": in_15,
            "hours_per_week": 10,
            "target_companies": ["Acme", " acme ", ""],
            "focus_skills": ["System Design"],
            "job_description": "  Build scalable APIs.  ",
        },
    )
    body = second.json()
    assert body["days_until_interview"] == 15
    assert body["target_companies"] == ["Acme"]  # trimmed + de-duplicated
    assert body["job_description"] == "Build scalable APIs."
    assert (await alice.client.get("/api/v1/goals/active")).json()["id"] == body["id"]

    async with database.session_factory() as db:  # history kept, only one active
        assert await db.scalar(select(func.count()).select_from(TargetGoal)) == 2
        assert await db.scalar(select(func.count()).where(TargetGoal.is_active)) == 1


async def test_goal_validation(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    for bad in [
        {**GOAL, "interview_date": yesterday},
        {**GOAL, "target_level": "wizard"},
        {**GOAL, "years_experience": 99},
        {**GOAL, "target_role": "   "},
    ]:
        resp = await alice.client.put("/api/v1/goals/active", json=bad, headers=alice.csrf)
        assert resp.status_code == 422, bad


async def test_goal_cannot_reference_another_users_analysis(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = scripted_analysis
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    rid = (await upload_and_analyse(alice))["resume"]["id"]
    analysis_id = (await alice.client.get(f"/api/v1/resumes/{rid}/analysis")).json()["id"]

    bob_resp = await bob.client.put(
        "/api/v1/goals/active", headers=bob.csrf, json={**GOAL, "resume_analysis_id": analysis_id}
    )
    assert bob_resp.status_code == 404
    ok = await alice.client.put(
        "/api/v1/goals/active", headers=alice.csrf, json={**GOAL, "resume_analysis_id": analysis_id}
    )
    assert ok.status_code == 200
    assert (await bob.client.get("/api/v1/goals/active")).json() is None
