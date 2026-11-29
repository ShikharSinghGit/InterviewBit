"""OpenAI-compatible adapter (httpx MockTransport) + provider enablement + redaction."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.config import AIConfig
from app.ai.providers.base import (
    LLMProvider,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)
from app.ai.providers.fake import FakeLLMProvider
from app.ai.providers.openai_compat import OpenAICompatibleProvider
from app.ai.redaction import redact_text
from app.ai.registry import ProviderRegistry, build_registry
from app.ai.service import AIService
from app.ai.types import AICallContext, LLMRequest, Message

REQ = LLMRequest(
    model="m",
    messages=[Message(role="user", content="hi")],
    temperature=0.2,
    max_tokens=99,
    json_schema={"title": "Out", "type": "object"},
)


def provider(
    handler: httpx.MockTransport, *, key: str | None = "sk-test", mode: str = "json_schema"
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        "groq",
        "https://api.example.com/v1",
        api_key=key,
        structured_output=mode,  # type: ignore[arg-type]
        client=httpx.AsyncClient(base_url="https://api.example.com/v1", transport=handler),
    )


def test_is_an_llm_provider() -> None:
    assert isinstance(OpenAICompatibleProvider("x", "https://x", api_key=None), LLMProvider)


async def test_generate_payload_auth_and_usage() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    resp = await provider(httpx.MockTransport(handle)).generate(REQ)
    body = seen["body"]
    assert seen["auth"] == "Bearer sk-test"
    assert body["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert body["max_tokens"] == 99 and body["temperature"] == 0.2  # type: ignore[index]
    assert resp.tokens_in == 7 and resp.tokens_out == 3


async def test_json_object_mode() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    await provider(httpx.MockTransport(handle), mode="json_object").generate(REQ)
    assert seen["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, ProviderRequestError), (429, ProviderRateLimitedError), (503, ProviderUnavailableError)],
)
async def test_error_mapping(status: int, error: type[Exception]) -> None:
    p = provider(
        httpx.MockTransport(lambda r: httpx.Response(status, json={"error": {"message": "x"}}))
    )
    with pytest.raises(error):
        await p.generate(REQ)


async def test_missing_key_is_unavailable_not_a_crash() -> None:
    p = provider(httpx.MockTransport(lambda r: httpx.Response(200)), key=None)
    with pytest.raises(ProviderUnavailableError, match="not configured"):
        await p.generate(REQ)
    health = await p.health()
    assert not health.ok and "not configured" in health.detail


async def test_stream_parses_sse_and_usage() -> None:
    events = [
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
    ]
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    p = provider(httpx.MockTransport(lambda r: httpx.Response(200, text=body)))
    chunks = [c async for c in p.stream(REQ)]
    assert "".join(c.text for c in chunks) == "Hello"
    assert chunks[-1].done and chunks[-1].tokens_out == 2


def test_disabled_and_keyless_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_CLOUD_KEY", "sk-1")
    config = AIConfig.model_validate(
        {
            "providers": {
                "ollama": {"kind": "ollama"},
                "cloud": {
                    "kind": "openai_compatible",
                    "base_url": "https://x/v1",
                    "api_key_env": "TEST_CLOUD_KEY",
                },
                "off": {"kind": "openai_compatible", "base_url": "https://y/v1", "enabled": False},
            },
            "purposes": {"p": {"chain": ["ollama/m", "cloud/m", "off/m"]}},
        }
    )
    registry = build_registry(config)
    assert registry.find("off") is None
    cloud = registry.find("cloud")
    assert cloud is not None and cloud.locality == "cloud"
    assert cloud.configured  # type: ignore[attr-defined]


# ------------------------------------------------------------------ redaction & policy


def test_redaction_removes_contact_details_but_not_tech_numbers() -> None:
    text = (
        "Reach me at jane.doe@example.com or +1 (555) 123-4567, "
        "https://linkedin.com/in/jane and github.com/jane. Jane Doe used React 18.3.1, "
        "Python 3.13 and worked 2019-2024 on 2,000,000 requests/day."
    )
    out = redact_text(text, ("Jane Doe", "Jane"))
    assert "@" not in out and "555" not in out and "linkedin" not in out and "github" not in out
    assert "Jane" not in out and "[name]" in out
    for keep in ("React 18.3.1", "Python 3.13", "2019-2024", "2,000,000"):
        assert keep in out


def _ai(local: FakeLLMProvider, cloud: FakeLLMProvider) -> AIService:
    config = AIConfig.model_validate(
        {
            "providers": {
                "local": {"kind": "fake"},
                "cloud": {"kind": "fake", "locality": "cloud"},
                "gone": {"kind": "fake", "enabled": False},
            },
            "purposes": {"p": {"chain": ["local/m", "gone/m", "cloud/m"]}},
        }
    )
    return AIService(config, ProviderRegistry({"local": local, "cloud": cloud}, config.providers))


async def test_cloud_only_with_consent_and_always_redacted() -> None:
    local = FakeLLMProvider("local", ["local answer", "local answer"])
    cloud = FakeLLMProvider("cloud", ["cloud answer"], locality="cloud")
    ai = _ai(local, cloud)
    msgs = [Message(role="user", content="I'm jane@example.com, call +44 20 7946 0958")]

    resp = await ai.generate("p", msgs, ctx=AICallContext(allow_cloud=False, prefer_cloud=True))
    assert resp.provider == "local" and cloud.requests == []  # prefer without consent = no

    resp = await ai.generate(
        "p", msgs, ctx=AICallContext(allow_cloud=True, prefer_cloud=True, redact_terms=("jane",))
    )
    assert resp.provider == "cloud"
    sent = cloud.requests[0].messages[0].content
    assert "jane" not in sent.lower() and "7946" not in sent and "[email]" in sent
    assert "jane@example.com" in local.requests[0].messages[0].content  # local gets the original


async def test_cloud_is_fallback_when_local_fails_and_consented() -> None:
    local = FakeLLMProvider("local", [ProviderUnavailableError("local", "down")])
    cloud = FakeLLMProvider("cloud", ["from cloud"], locality="cloud")
    resp = await _ai(local, cloud).generate(
        "p", [Message(role="user", content="q")], ctx=AICallContext(allow_cloud=True)
    )
    assert resp.provider == "cloud"
