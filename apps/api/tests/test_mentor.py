"""AI preferences/consent + mentor chat (streaming, grounding, privacy, limits, isolation)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.ai.providers.base import ProviderUnavailableError
from app.ai.providers.fake import FakeLLMProvider
from app.ai.types import LLMRequest
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.kit_fixtures import scripted_kit
from tests.test_kits import make_kit


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


async def send(user: LoggedIn, conv_id: str, content: str) -> tuple[int, list[tuple[str, Any]]]:
    async with user.client.stream(
        "POST",
        f"/api/v1/mentor/conversations/{conv_id}/messages",
        json={"content": content},
        headers=user.csrf,
    ) as resp:
        body = (await resp.aread()).decode()
    return resp.status_code, parse_sse(body) if resp.status_code == 200 else []


async def new_conv(user: LoggedIn, **body: Any) -> dict[str, Any]:
    resp = await user.client.post("/api/v1/mentor/conversations", json=body, headers=user.csrf)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


def mentor_script(answer: str = "Generators yield values lazily.") -> Any:
    def script(request: LLMRequest) -> str:
        if request.json_schema:  # kit generation calls
            return scripted_kit(request)
        return answer

    return script


async def enable_cloud(user: LoggedIn, *, prefer: bool = True) -> httpx.Response:
    return await user.client.put(
        "/api/v1/me/ai-preferences",
        headers=user.csrf,
        json={
            "cloud_enabled": True,
            "cloud_purposes": ["mentor_chat"],
            "prefer_cloud": prefer,
            "consent": True,
        },
    )


# ------------------------------------------------------------------ preferences


async def test_preferences_default_local_and_require_consent(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    prefs = (await alice.client.get("/api/v1/me/ai-preferences")).json()
    assert prefs["cloud_enabled"] is False and prefs["local_only_purposes"] == [
        "resume_extraction",
        "vision",
    ]
    no_consent = await alice.client.put(
        "/api/v1/me/ai-preferences",
        headers=alice.csrf,
        json={"cloud_enabled": True, "cloud_purposes": ["mentor_chat"], "consent": False},
    )
    assert no_consent.status_code == 400
    not_eligible = await alice.client.put(
        "/api/v1/me/ai-preferences",
        headers=alice.csrf,
        json={"cloud_enabled": True, "cloud_purposes": ["resume_extraction"], "consent": True},
    )
    assert not_eligible.status_code == 422  # resume analysis can never be sent to the cloud
    ok = (await enable_cloud(alice)).json()
    assert ok["cloud_enabled"] and ok["consented_at"] and ok["cloud_purposes"] == ["mentor_chat"]
    off = (
        await alice.client.put(
            "/api/v1/me/ai-preferences",
            headers=alice.csrf,
            json={"cloud_enabled": False, "cloud_purposes": ["mentor_chat"], "prefer_cloud": True},
        )
    ).json()
    assert off == {
        **off,
        "cloud_enabled": False,
        "cloud_purposes": [],
        "prefer_cloud": False,
        "consented_at": None,
    }


# ------------------------------------------------------------------ mentor


async def test_streams_answer_and_persists_conversation(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = mentor_script("Generators yield values lazily, one at a time.")
    alice = await register(client_factory())
    conv = await new_conv(alice)
    status, events = await send(alice, conv["id"], "Explain Python generators")
    assert status == 200
    kinds = [e for e, _ in events]
    assert kinds[0] == "user" and kinds[-1] == "done" and kinds.count("token") > 3
    answer = "".join(d["text"] for e, d in events if e == "token")
    assert answer.strip() == "Generators yield values lazily, one at a time."
    assert events[-1][1]["provider"] == "fake"

    saved = (await alice.client.get(f"/api/v1/mentor/conversations/{conv['id']}")).json()
    assert saved["title"] == "Explain Python generators"
    assert [(m["role"], m["status"]) for m in saved["messages"]] == [
        ("user", "complete"),
        ("assistant", "complete"),
    ]
    assert saved["messages"][1]["provider"] == "fake"

    await send(alice, conv["id"], "Give me an example")
    history = fake_llm.requests[-1].messages
    assert [m.role for m in history] == ["system", "user", "assistant", "user"]


async def test_grounded_in_goal_and_kit_but_never_raw_resume(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = mentor_script()
    alice = await register(client_factory())
    kit = await make_kit(alice)  # sets a senior full-stack goal and generates a kit
    topic = kit["skills"][1]["topics"][0]
    conv = await new_conv(alice, topic_id=topic["id"])
    assert conv["title"] == topic["title"] and conv["topic_title"] == topic["title"]
    await send(alice, conv["id"], "Quiz me")
    system = fake_llm.requests[-1].messages[0].content
    assert "<candidate_context>" in system and "Senior Full-Stack Engineer" in system
    assert "FastAPI (medium)" in system and f"Current topic: {topic['title']}" in system
    assert "<resume>" not in system


async def test_cloud_used_only_with_consent_and_redacted(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, cloud_llm: FakeLLMProvider
) -> None:
    fake_llm._script = mentor_script("local answer")
    alice = await register(client_factory(), email="alice.w@example.com", name="Alice Walker")
    conv = await new_conv(alice)
    _, events = await send(alice, conv["id"], "I'm Alice Walker (alice.w@example.com). Help?")
    assert events[-1][1]["provider"] == "fake" and cloud_llm.requests == []

    assert (await enable_cloud(alice)).status_code == 200
    _, events = await send(alice, conv["id"], "Ping me at +1 555 010 9999 about Kubernetes")
    assert events[-1][1]["provider"] == "cloudfake"
    sent = "\n".join(m.content for m in cloud_llm.requests[0].messages)
    assert "Kubernetes" in sent
    for leaked in ("Alice", "Walker", "alice.w@example.com", "555 010 9999"):
        assert leaked not in sent, leaked
    usage = (await alice.client.get("/api/v1/ai/usage")).json()["rows"]
    assert {(r["provider"], r["locality"]) for r in usage} == {
        ("fake", "local"),
        ("cloudfake", "cloud"),
    }


async def test_provider_failure_is_reported_and_saved(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = [ProviderUnavailableError("fake", "ollama is not running")]
    alice = await register(client_factory())
    conv = await new_conv(alice)
    status, events = await send(alice, conv["id"], "Hello?")
    assert status == 200 and events[-1][0] == "error"
    assert "ollama is not running" in events[-1][1]["detail"]
    saved = (await alice.client.get(f"/api/v1/mentor/conversations/{conv['id']}")).json()
    assert saved["messages"][-1]["status"] == "error"


async def test_rate_limited(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, resources: Resources
) -> None:
    fake_llm._script = mentor_script()
    resources.settings.mentor_messages_per_minute = 2
    try:
        alice = await register(client_factory())
        conv = await new_conv(alice)
        assert (await send(alice, conv["id"], "one"))[0] == 200
        assert (await send(alice, conv["id"], "two"))[0] == 200
        status, _ = await send(alice, conv["id"], "three")
        assert status == 429
    finally:
        resources.settings.mentor_messages_per_minute = 8


async def test_conversations_are_private_and_deletable(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = mentor_script()
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    conv = await new_conv(alice)
    await send(alice, conv["id"], "secret question")
    assert (await bob.client.get("/api/v1/mentor/conversations")).json() == []
    assert (await bob.client.get(f"/api/v1/mentor/conversations/{conv['id']}")).status_code == 404
    assert (await send(bob, conv["id"], "hi"))[0] == 404
    assert (
        await bob.client.delete(f"/api/v1/mentor/conversations/{conv['id']}", headers=bob.csrf)
    ).status_code == 404
    assert (
        await alice.client.delete(f"/api/v1/mentor/conversations/{conv['id']}", headers=alice.csrf)
    ).status_code == 204
    assert (await alice.client.get("/api/v1/mentor/conversations")).json() == []
    # someone else's topic can't be attached
    resp = await bob.client.post(
        "/api/v1/mentor/conversations",
        headers=bob.csrf,
        json={"topic_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert resp.status_code == 404
