"""Kit-change agent end to end: real LangGraph graph + in-memory checkpointer + scripted model."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.ai.providers.base import ProviderUnavailableError
from app.ai.providers.fake import FakeLLMProvider
from app.ai.types import LLMRequest
from app.modules.kits.agent import thread_config
from app.modules.kits.tasks import propose_task
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.kit_fixtures import scripted_kit
from tests.test_kits import make_kit, ops

QUESTIONS = {
    "questions": [
        {
            "prompt": f"Practice question number {i}?",
            "qtype": "coding",
            "difficulty": "medium",
            "key_points": ["a"],
        }
        for i in range(1, 4)
    ]
}


class Script:
    """Scripted model: kit generation as in test_kits; change plans from a queue."""

    def __init__(self) -> None:
        self.plans: list[Any] = []

    def __call__(self, request: LLMRequest) -> str:
        title = (request.json_schema or {}).get("title")
        if title == "ChangePlanOut":
            item = self.plans.pop(0)
            if isinstance(item, Exception):
                raise item
            return json.dumps(item)
        if title == "QuestionsOut":
            return json.dumps(QUESTIONS)
        return scripted_kit(request)


def plan(*changes: dict[str, Any], feasible: bool = True, message: str = "") -> dict[str, Any]:
    return {
        "understanding": "Adjust the kit",
        "feasible": feasible,
        "message_to_user": message,
        "changes": [{"reason": "requested", **c} for c in changes],
    }


@pytest.fixture
def script(fake_llm: FakeLLMProvider) -> Script:
    s = Script()
    fake_llm._script = s
    return s


async def propose(user: LoggedIn, kit: dict[str, Any], **body: Any) -> dict[str, Any]:
    resp = await user.client.post(
        f"/api/v1/kits/{kit['id']}/proposals",
        headers=user.csrf,
        json=body or {"request": "please adjust"},
    )
    assert resp.status_code == 202, resp.text
    created = resp.json()
    await propose_task(job_id=created["job"]["id"], proposal_id=created["proposal"]["id"])
    return dict((await user.client.get(f"/api/v1/proposals/{created['proposal']['id']}")).json())


async def thread_exists(resources: Resources, proposal_id: str) -> bool:
    assert resources.checkpointer is not None
    return await resources.checkpointer.aget_tuple(thread_config(proposal_id)) is not None


async def test_proposal_preview_then_partial_approval(
    client_factory: ClientFactory, script: Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(
        plan(
            {"action": "add_skill", "name": "AWS", "priority": "high", "count": 2},
            {"action": "set_skill_priority", "target": "S2", "priority": "high"},
            {"action": "add_questions", "target": "S1.T1", "count": 2},
            {"action": "set_duration", "days": 15},
        )
    )
    p = await propose(alice, kit, request="Add AWS and focus more on FastAPI")
    assert p["status"] == "ready" and not p["is_stale"]
    assert [c["title"] for c in p["changes"]] == [
        "Add technology: AWS",
        "FastAPI: priority medium → high",
        "Add 2 question(s) to React fundamentals",
        "Preparation window → 15 days",
    ]
    assert "ops" not in p["changes"][0]  # internal ops are not exposed
    # Nothing changed yet: proposals never modify the kit on their own.
    assert (await alice.client.get(f"/api/v1/kits/{kit['id']}")).json()["current_version"] == 1
    assert await thread_exists(resources, p["id"])  # paused at the approval interrupt

    resp = await alice.client.post(
        f"/api/v1/proposals/{p['id']}/approve", headers=alice.csrf, json={"change_indexes": [0, 1]}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["proposal"]["status"] == "applied" and body["proposal"]["applied_indexes"] == [0, 1]
    new_kit = body["kit"]
    names = {s["name"]: s for s in new_kit["skills"]}
    assert new_kit["current_version"] == 2 and new_kit["duration_days"] == kit["duration_days"]
    assert names["AWS"]["source"] == "ai" and len(names["AWS"]["topics"]) == 2
    assert names["FastAPI"]["priority"] == "high"
    versions = (await alice.client.get(f"/api/v1/kits/{kit['id']}/versions")).json()
    assert versions[0]["author"] == "ai_proposal" and versions[0]["summary"].startswith("AI:")
    assert not await thread_exists(resources, p["id"])  # checkpoint purged after decision


async def test_invalid_plan_is_repaired_once(
    client_factory: ClientFactory, script: Script, fake_llm: FakeLLMProvider
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans += [
        plan({"action": "remove_topic", "target": "S9.T9"}),
        plan({"action": "remove_topic", "target": "S1.T2"}),
    ]
    p = await propose(alice, kit, request="Drop the advanced React topic")
    assert p["status"] == "ready" and p["changes"][0]["title"] == "Remove topic: Advanced React"
    interpret_calls = [
        r for r in fake_llm.requests if (r.json_schema or {}).get("title") == "ChangePlanOut"
    ]
    assert len(interpret_calls) == 2
    assert "previous plan had problems" in interpret_calls[1].messages[-2].content


async def test_unclear_request_yields_no_changes(
    client_factory: ClientFactory, script: Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(plan(feasible=False, message="Did you mean a specific technology?"))
    p = await propose(alice, kit, request="make it better")
    assert p["status"] == "no_changes" and p["message"].startswith("Did you mean")
    assert not await thread_exists(resources, p["id"])


async def test_reject_leaves_kit_untouched(client_factory: ClientFactory, script: Script) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(plan({"action": "remove_skill", "target": "S1"}))
    p = await propose(alice, kit, request="Remove React")
    resp = await alice.client.post(f"/api/v1/proposals/{p['id']}/reject", headers=alice.csrf)
    assert resp.json()["proposal"]["status"] == "rejected"
    after = (await alice.client.get(f"/api/v1/kits/{kit['id']}")).json()
    assert after["current_version"] == 1 and after["skills"][0]["name"] == "React"
    again = await alice.client.post(
        f"/api/v1/proposals/{p['id']}/approve", headers=alice.csrf, json={}
    )
    assert again.status_code == 409


async def test_stale_proposal_is_never_applied(
    client_factory: ClientFactory, script: Script
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(plan({"action": "set_skill_priority", "target": "S1", "priority": "low"}))
    p = await propose(alice, kit, request="React matters less")
    assert (await ops(alice, kit, {"op": "set_duration", "days": 20})).status_code == 200
    listed = (await alice.client.get(f"/api/v1/kits/{kit['id']}/proposals")).json()
    assert listed[0]["is_stale"] is True
    resp = await alice.client.post(
        f"/api/v1/proposals/{p['id']}/approve", headers=alice.csrf, json={}
    )
    assert resp.status_code == 409 and resp.json()["proposal_status"] == "stale"
    after = (await alice.client.get(f"/api/v1/kits/{kit['id']}")).json()
    assert after["skills"][0]["priority"] == "high" and after["current_version"] == 2


async def test_regenerate_a_technology_section(
    client_factory: ClientFactory, script: Script, fake_llm: FakeLLMProvider
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    react = kit["skills"][0]
    old_ids = [t["id"] for t in react["topics"]]
    p = await propose(
        alice, kit, mode="regenerate_skill", kit_skill_id=react["id"], instructions="more hands-on"
    )
    assert not any((r.json_schema or {}).get("title") == "ChangePlanOut" for r in fake_llm.requests)
    (c,) = p["changes"]
    assert c["action"] == "replace_topics" and c["impact"]["topics_removed"] == 2
    body = (
        await alice.client.post(f"/api/v1/proposals/{p['id']}/approve", headers=alice.csrf, json={})
    ).json()
    new_ids = [t["id"] for t in body["kit"]["skills"][0]["topics"]]
    assert new_ids and not set(new_ids) & set(old_ids)
    # The previous topics are still recoverable with their original ids.
    restored = (
        await alice.client.post(
            f"/api/v1/kits/{kit['id']}/versions/1/restore",
            headers=alice.csrf,
            json={"expected_version": 2},
        )
    ).json()
    assert [t["id"] for t in restored["skills"][0]["topics"]] == old_ids


async def test_more_questions_for_a_topic(client_factory: ClientFactory, script: Script) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    topic = kit["skills"][1]["topics"][0]
    p = await propose(alice, kit, mode="more_questions", topic_id=topic["id"])
    assert p["changes"][0]["impact"]["questions_added"] == 3
    body = (
        await alice.client.post(f"/api/v1/proposals/{p['id']}/approve", headers=alice.csrf, json={})
    ).json()
    qs = body["kit"]["skills"][1]["topics"][0]["questions"]
    assert len(qs) == 5 and qs[-1]["source"] == "ai"


async def test_model_failure_marks_proposal_failed(
    client_factory: ClientFactory, script: Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(ProviderUnavailableError("fake", "model offline"))
    p = await propose(alice, kit, request="Add Go")
    assert p["status"] == "failed" and "model offline" in p["error"]
    assert not await thread_exists(resources, p["id"])


async def test_request_validation_and_single_flight(
    client_factory: ClientFactory, script: Script
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    url = f"/api/v1/kits/{kit['id']}/proposals"
    assert (await alice.client.post(url, headers=alice.csrf, json={})).status_code == 422
    assert (
        await alice.client.post(url, headers=alice.csrf, json={"mode": "regenerate_skill"})
    ).status_code == 422
    assert (
        await alice.client.post(
            url,
            headers=alice.csrf,
            json={"mode": "more_questions", "topic_id": "00000000-0000-0000-0000-000000000000"},
        )
    ).status_code == 404
    assert (
        await alice.client.post(url, headers=alice.csrf, json={"request": "add go"})
    ).status_code == 202
    assert (
        await alice.client.post(url, headers=alice.csrf, json={"request": "add rust"})
    ).status_code == 409


async def test_users_cannot_touch_each_others_proposals(
    client_factory: ClientFactory, script: Script
) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    kit = await make_kit(alice)
    script.plans.append(plan({"action": "set_duration", "days": 10}))
    p = await propose(alice, kit, request="Shorter")
    for method, path in [
        ("GET", f"/api/v1/proposals/{p['id']}"),
        ("POST", f"/api/v1/proposals/{p['id']}/approve"),
        ("POST", f"/api/v1/proposals/{p['id']}/reject"),
        ("GET", f"/api/v1/kits/{kit['id']}/proposals"),
        ("POST", f"/api/v1/kits/{kit['id']}/proposals"),
    ]:
        resp = await bob.client.request(method, path, headers=bob.csrf, json={"request": "x" * 5})
        assert resp.status_code == 404, (method, path)
    assert (await alice.client.get(f"/api/v1/proposals/{p['id']}")).json()["status"] == "ready"


async def test_account_deletion_purges_agent_checkpoints(
    client_factory: ClientFactory, script: Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    kit = await make_kit(alice)
    script.plans.append(plan({"action": "set_duration", "days": 10}))
    p = await propose(alice, kit, request="Shorter")
    assert await thread_exists(resources, p["id"])
    resp = await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert resp.status_code == 204
    assert not await thread_exists(resources, p["id"])
