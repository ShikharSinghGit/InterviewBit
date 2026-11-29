"""Ollama adapter tests using httpx.MockTransport (no running Ollama needed)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.providers.base import (
    LLMProvider,
    ProviderRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai.providers.ollama import OllamaProvider
from app.ai.types import LLMRequest, Message

REQ = LLMRequest(
    model="qwen3:8b",
    messages=[Message(role="user", content="hi")],
    temperature=0,
    max_tokens=50,
    num_ctx=4096,
    think=False,
    json_schema={"type": "object"},
)


def provider(handler: httpx.MockTransport) -> OllamaProvider:
    return OllamaProvider(
        "ollama",
        "http://ollama",
        client=httpx.AsyncClient(base_url="http://ollama", transport=handler),
    )


def test_satisfies_protocol() -> None:
    assert isinstance(OllamaProvider("o", "http://x"), LLMProvider)


async def test_generate_sends_native_payload_and_maps_response() -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "qwen3:8b",
                "message": {"role": "assistant", "content": '{"a":1}'},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
        )

    resp = await provider(httpx.MockTransport(handle)).generate(REQ)
    assert seen["format"] == {"type": "object"}
    assert seen["options"] == {"temperature": 0, "num_predict": 50, "num_ctx": 4096}
    assert seen["think"] is False and seen["stream"] is False
    assert resp.text == '{"a":1}' and resp.tokens_in == 12 and resp.tokens_out == 5


async def test_missing_model_maps_to_request_error_with_hint() -> None:
    p = provider(
        httpx.MockTransport(
            lambda r: httpx.Response(404, json={"error": "model 'qwen3:8b' not found"})
        )
    )
    with pytest.raises(ProviderRequestError, match="ollama pull qwen3:8b"):
        await p.generate(REQ)


async def test_connection_refused_maps_to_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderUnavailableError):
        await provider(httpx.MockTransport(boom)).generate(REQ)


async def test_timeout_maps_to_timeout_error() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderTimeoutError):
        await provider(httpx.MockTransport(slow)).generate(REQ)


async def test_stream_parses_ndjson() -> None:
    lines = [
        {"message": {"content": "Hel"}, "done": False},
        {"message": {"content": "lo"}, "done": False},
        {"message": {"content": ""}, "done": True, "prompt_eval_count": 3, "eval_count": 2},
    ]
    body = "\n".join(json.dumps(x) for x in lines)
    p = provider(httpx.MockTransport(lambda r: httpx.Response(200, text=body)))
    chunks = [c async for c in p.stream(REQ)]
    assert "".join(c.text for c in chunks) == "Hello"
    assert chunks[-1].done and chunks[-1].tokens_out == 2


async def test_health_lists_models() -> None:
    p = provider(
        httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]}))
    )
    health = await p.health()
    assert health.ok and health.models == ["qwen3:8b"]
