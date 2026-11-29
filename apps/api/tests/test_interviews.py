"""Mock interviewer end to end: real LangGraph graph + in-memory checkpointer + scripted model."""

from __future__ import annotations

from typing import Any

import pytest

from app.ai.providers.base import ProviderUnavailableError
from app.ai.providers.fake import FakeLLMProvider
from app.modules.interviews.agent import thread_config
from app.modules.interviews.tasks import interview_turn_task
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.m5_fixtures import M5Script
from tests.test_kits import make_kit


@pytest.fixture
def script(fake_llm: FakeLLMProvider) -> M5Script:
    s = M5Script()
    fake_llm._script = s
    return s


async def start(user: LoggedIn, **body: Any) -> dict[str, Any]:
    resp = await user.client.post(
        "/api/v1/interviews", headers=user.csrf, json={"questions": 2, "max_followups": 1, **body}
    )
    assert resp.status_code == 202, resp.text
    s = resp.json()
    await interview_turn_task(job_id=s["job_id"], session_id=s["id"], action="start", text="")
    return await get(user, s["id"])


async def get(user: LoggedIn, sid: str) -> dict[str, Any]:
    return dict((await user.client.get(f"/api/v1/interviews/{sid}")).json())


async def respond(user: LoggedIn, sid: str, action: str, text: str = "") -> dict[str, Any]:
    resp = await user.client.post(
        f"/api/v1/interviews/{sid}/respond",
        headers=user.csrf,
        json={"action": action, "text": text},
    )
    assert resp.status_code == 202, resp.text
    await interview_turn_task(
        job_id=resp.json()["job_id"], session_id=sid, action=action, text=text
    )
    return await get(user, sid)


async def checkpoint(resources: Resources, sid: str) -> bool:
    assert resources.checkpointer is not None
    return await resources.checkpointer.aget_tuple(thread_config(sid)) is not None


def kinds(session: dict[str, Any]) -> list[tuple[str, str]]:
    return [(t["role"], t["kind"]) for t in session["turns"]]


async def test_full_interview_with_followup_skip_and_report(
    client_factory: ClientFactory, script: M5Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    s = await start(alice, interview_type="technical")
    assert s["status"] == "active" and s["waiting_for_candidate"]
    first_q = s["turns"][0]["content"]
    kit_prompts = [
        q["prompt"] for sk in kit["skills"] for t in sk["topics"] for q in t["questions"]
    ]
    assert first_q in kit_prompts  # uses the candidate's own kit questions first
    assert "GeneratedQuestion" not in script.calls
    assert await checkpoint(resources, s["id"])

    script.assessments.append(
        {
            "coverage": "partial",
            "followup_needed": True,
            "followup_question": "How would you handle errors there?",
        }
    )
    s = await respond(alice, s["id"], "answer", "My first answer with some detail.")
    assert kinds(s)[-1] == ("interviewer", "followup")

    s = await respond(alice, s["id"], "answer", "With retries and clear error messages.")
    assert kinds(s)[-1] == ("interviewer", "question") and s["turns"][-1]["question_index"] == 1

    s = await respond(alice, s["id"], "skip")
    assert s["status"] == "completed" and kinds(s)[-1] == ("interviewer", "closing")
    report = s["report"]
    assert [q["skipped"] for q in report["questions"]] == [False, True]
    assert report["questions"][1]["score"] == 0  # skipped → auto zero, no AI call
    assert report["questions"][0]["score"] == 75.0 and s["overall_score"] == 37.5
    assert report["summary"] == "Solid basics." and report["ai_estimate"] is True
    assert not await checkpoint(resources, s["id"])  # agent state purged after the interview

    attempts = (await alice.client.get("/api/v1/practice/attempts")).json()
    assert {a["context"] for a in attempts} == {"mock"}
    assert "Follow-up: How would you handle errors there?" in attempts[-1]["question"]


async def test_clarify_keeps_waiting_and_end_early(
    client_factory: ClientFactory, script: M5Script
) -> None:
    alice = await register(client_factory())
    await make_kit(alice)
    s = await start(alice, interview_type="behavioral")
    s = await respond(alice, s["id"], "clarify", "Do you mean at my last job?")
    assert kinds(s)[-2:] == [("candidate", "clarification"), ("interviewer", "clarify_reply")]
    assert s["status"] == "active" and s["waiting_for_candidate"]
    s = await respond(alice, s["id"], "end")
    assert s["status"] == "completed" and len(s["report"]["questions"]) == 1
    assert s["report"]["questions"][0]["skipped"] is True


async def test_general_questions_without_a_kit(
    client_factory: ClientFactory, script: M5Script
) -> None:
    alice = await register(client_factory())
    s = await start(alice, interview_type="system_design", questions=1)
    assert s["turns"][0]["content"] == "Generated: explain caching strategies."


async def test_turn_taking_is_enforced(client_factory: ClientFactory, script: M5Script) -> None:
    alice = await register(client_factory())
    resp = await alice.client.post("/api/v1/interviews", headers=alice.csrf, json={})
    sid = resp.json()["id"]
    # Interviewer hasn't asked yet (job still queued): no answers, no second interview.
    assert (
        await alice.client.post(
            f"/api/v1/interviews/{sid}/respond",
            headers=alice.csrf,
            json={"action": "answer", "text": "x"},
        )
    ).status_code == 409
    assert (
        await alice.client.post("/api/v1/interviews", headers=alice.csrf, json={})
    ).status_code == 409
    bad = await alice.client.post(
        f"/api/v1/interviews/{sid}/respond",
        headers=alice.csrf,
        json={"action": "answer", "text": ""},
    )
    assert bad.status_code == 422


async def test_failure_marks_session_failed(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, resources: Resources
) -> None:
    fake_llm._script = [ProviderUnavailableError("fake", "model crashed")]
    alice = await register(client_factory())
    s = await start(alice, interview_type="technical", questions=1)  # no kit → must generate
    assert s["status"] == "failed" and "model crashed" in s["error"]
    assert not await checkpoint(resources, s["id"])


async def test_interviews_are_private(client_factory: ClientFactory, script: M5Script) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    s = await start(alice, questions=1)
    assert (await bob.client.get(f"/api/v1/interviews/{s['id']}")).status_code == 404
    assert (
        await bob.client.post(
            f"/api/v1/interviews/{s['id']}/respond", headers=bob.csrf, json={"action": "end"}
        )
    ).status_code == 404
    assert (await bob.client.get("/api/v1/interviews")).json() == []


async def test_account_deletion_purges_interview_checkpoint(
    client_factory: ClientFactory, script: M5Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    s = await start(alice, questions=1)
    assert await checkpoint(resources, s["id"])
    await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert not await checkpoint(resources, s["id"])
