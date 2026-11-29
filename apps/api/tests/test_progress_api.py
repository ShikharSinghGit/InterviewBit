"""Dashboard from real stored records; edits flag changed topics; reports; isolation."""

from __future__ import annotations

from typing import Any

import pytest

from app.ai.providers.fake import FakeLLMProvider
from app.modules.practice.tasks import evaluate_attempt_task
from app.modules.progress.tasks import readiness_report_task
from tests.conftest import ClientFactory, LoggedIn, register
from tests.m5_fixtures import M5Script
from tests.test_kits import make_kit, ops


@pytest.fixture
def script(fake_llm: FakeLLMProvider) -> M5Script:
    s = M5Script()
    fake_llm._script = s
    return s


async def answer(user: LoggedIn, question_id: str, text: str = "A solid, complete answer.") -> None:
    resp = await user.client.post(
        "/api/v1/practice/attempts",
        headers=user.csrf,
        json={"question_id": question_id, "answer": text},
    )
    body = resp.json()
    await evaluate_attempt_task(job_id=body["job_id"], attempt_id=body["attempt"]["id"])


async def dashboard(user: LoggedIn, **params: str) -> dict[str, Any]:
    resp = await user.client.get("/api/v1/progress/dashboard", params=params)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


def topic_row(d: dict[str, Any], topic_id: str) -> dict[str, Any]:
    return next(t for t in d["topics"] if t["topic_id"] == topic_id)


async def test_dashboard_requires_a_kit(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    assert (await alice.client.get("/api/v1/progress/dashboard")).status_code == 404


async def test_dashboard_reflects_stored_attempts(
    client_factory: ClientFactory, script: M5Script
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    empty = await dashboard(alice)
    assert empty["overall_progress"] == 0 and empty["status_counts"]["not_started"] == 8
    assert empty["readiness"]["score"] == 0 and empty["readiness"]["confidence"] == "low"

    topic = kit["skills"][0]["topics"][0]
    for q in topic["questions"]:  # 2 questions x 75 → in progress
        await answer(alice, q["id"])
    await answer(alice, topic["questions"][0]["id"])  # 3rd attempt → practiced
    d = await dashboard(alice)
    row = topic_row(d, topic["id"])
    assert row["status"] == "practiced" and row["practice_attempts"] == 3
    assert row["mastery"] == 75.0 and row["questions_attempted"] == 2
    assert d["questions_attempted"] == 2 and d["questions_total"] == 12
    assert d["evaluations_total"] == 3
    assert sum(p["count"] for p in d["score_trend"]) == 3
    assert d["formula_version"] == 1
    # Reproducible: recomputing from the same stored records yields identical results.
    again = await dashboard(alice)
    assert {k: v for k, v in again.items() if k != "as_of"} == {
        k: v for k, v in d.items() if k != "as_of"
    }

    # Technology filter scopes topics; React's progress is non-zero, FastAPI's is zero.
    react = await dashboard(alice, skill_id=kit["skills"][0]["id"])
    fastapi = await dashboard(alice, skill_id=kit["skills"][1]["id"])
    assert {t["skill_name"] for t in react["topics"]} == {"React"}
    assert react["overall_progress"] > 0 and fastapi["overall_progress"] == 0


async def test_editing_a_practised_topic_flags_it_for_revision(
    client_factory: ClientFactory, script: M5Script
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    topic = kit["skills"][0]["topics"][0]
    await answer(alice, topic["questions"][0]["id"])
    assert topic_row(await dashboard(alice), topic["id"])["status"] == "in_progress"

    await ops(
        alice,
        kit,
        {
            "op": "update_topic",
            "topic_id": topic["id"],
            "set": {"description": "Now covers Server Components too."},
        },
    )
    d = await dashboard(alice)
    row = topic_row(d, topic["id"])
    assert row["status"] == "needs_revision" and row["content_changed"]
    assert any(
        a["kind"] == "review_changed" and a["topic_id"] == topic["id"] for a in d["next_actions"]
    )
    # History survives the edit: the attempt still counts.
    assert row["practice_attempts"] == 1


async def test_readiness_report_and_markdown_export(
    client_factory: ClientFactory, script: M5Script
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    await answer(alice, kit["skills"][0]["topics"][0]["questions"][0]["id"])
    created = (
        await alice.client.post("/api/v1/progress/readiness-reports", headers=alice.csrf)
    ).json()
    assert created["status"] == "generating"
    await readiness_report_task(job_id=created["job_id"], report_id=created["id"])
    report = (await alice.client.get(f"/api/v1/progress/readiness-reports/{created['id']}")).json()
    assert report["status"] == "ready" and report["verdict"] == "not_enough_data"  # 1 answer
    assert report["metrics"]["evaluations"] == 1
    assert report["narrative"]["summary"] == "You are making steady progress."

    md = await alice.client.get("/api/v1/progress/report.md")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    text = md.text
    assert "## Verdict: Not enough practice data yet to judge" in text
    assert "You are making steady progress." in text and "| React |" in text


async def test_progress_is_private(client_factory: ClientFactory, script: M5Script) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    kit = await make_kit(alice)
    created = (
        await alice.client.post("/api/v1/progress/readiness-reports", headers=alice.csrf)
    ).json()
    assert (
        await bob.client.get("/api/v1/progress/dashboard", params={"kit_id": kit["id"]})
    ).status_code == 404
    assert (
        await bob.client.post(
            "/api/v1/progress/readiness-reports", headers=bob.csrf, params={"kit_id": kit["id"]}
        )
    ).status_code == 404
    assert (
        await bob.client.get(f"/api/v1/progress/readiness-reports/{created['id']}")
    ).status_code == 404
    assert (await bob.client.get("/api/v1/progress/readiness-reports")).json() == []
