"""OpenAI-compatible Chat Completions adapter.

One adapter covers many vendors that expose `/chat/completions` (Groq, Gemini's OpenAI-compatible
endpoint, OpenRouter, LM Studio, vLLM, and paid OpenAI-style APIs). Which vendor is used is pure
configuration (config/ai.yaml + env). The API key is read from the env var NAMED in config, so
the key itself never appears in config files, logs, or the frontend.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from app.ai.providers.base import (
    ProviderError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai.types import LLMChunk, LLMRequest, LLMResponse, Locality, ProviderHealth

StructuredMode = Literal["json_schema", "json_object", "prompt"]


class OpenAICompatibleProvider:
    kind = "openai_compatible"

    def __init__(
        self,
        name: str,
        base_url: str,
        *,
        api_key: str | None,
        locality: Locality = "cloud",
        structured_output: StructuredMode = "json_schema",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = name
        self.locality: Locality = locality
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.structured_output = structured_output
        self._client = client or httpx.AsyncClient(base_url=self.base_url)
        self._owns_client = client is None

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def _payload(self, req: LLMRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": [{"role": m.role, "content": m.content} for m in req.messages],
            "stream": stream,
        }
        if req.temperature is not None:
            payload["temperature"] = req.temperature
        if req.max_tokens is not None:
            payload["max_tokens"] = req.max_tokens
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if req.json_schema is not None:
            if self.structured_output == "json_schema":
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": str(req.json_schema.get("title", "output"))[:64],
                        "schema": req.json_schema,
                        "strict": False,
                    },
                }
            elif self.structured_output == "json_object":
                payload["response_format"] = {"type": "json_object"}
            # "prompt": rely on the schema instruction AIService already adds to the messages.
        return payload

    def _map_status(self, resp: httpx.Response) -> ProviderError:
        try:
            body = resp.json()
            detail = (
                body.get("error", {}).get("message")
                if isinstance(body.get("error"), dict)
                else body.get("error") or resp.text
            )
        except ValueError:
            detail = resp.text
        detail = str(detail)[:300]
        if resp.status_code in (401, 403):
            return ProviderRequestError(
                self.name, f"authentication failed (check the API key): {detail}"
            )
        if resp.status_code == 429:
            return ProviderRateLimitedError(self.name, f"provider quota/rate limit: {detail}")
        if resp.status_code >= 500:
            return ProviderUnavailableError(self.name, f"HTTP {resp.status_code}: {detail}")
        return ProviderRequestError(self.name, f"HTTP {resp.status_code}: {detail}")

    def _require_key(self) -> None:
        if not self._api_key:
            raise ProviderUnavailableError(self.name, "not configured (API key env var is empty)")

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self._require_key()
        started = time.perf_counter()
        try:
            resp = await self._client.post(
                "/chat/completions",
                json=self._payload(request, stream=False),
                headers=self._headers(),
                timeout=httpx.Timeout(request.timeout_s, connect=10.0),
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, f"timed out after {request.timeout_s}s") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(self.name, f"cannot reach provider: {exc}") from exc
        if resp.status_code != 200:
            raise self._map_status(resp)
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=(choice.get("message") or {}).get("content") or "",
            provider=self.name,
            model=data.get("model", request.model),
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            latency_ms=int((time.perf_counter() - started) * 1000),
            finish_reason=choice.get("finish_reason"),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        self._require_key()
        tokens_in = tokens_out = None
        finish: str | None = None
        try:
            async with self._client.stream(
                "POST",
                "/chat/completions",
                json=self._payload(request, stream=True),
                headers=self._headers(),
                timeout=httpx.Timeout(request.timeout_s, connect=10.0),
            ) as resp:
                if resp.status_code != 200:
                    await resp.aread()
                    raise self._map_status(resp)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    if event.get("usage"):
                        tokens_in = event["usage"].get("prompt_tokens")
                        tokens_out = event["usage"].get("completion_tokens")
                    for choice in event.get("choices") or []:
                        delta = (choice.get("delta") or {}).get("content")
                        if delta:
                            yield LLMChunk(text=delta)
                        finish = choice.get("finish_reason") or finish
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, f"timed out after {request.timeout_s}s") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(self.name, f"cannot reach provider: {exc}") from exc
        yield LLMChunk(done=True, tokens_in=tokens_in, tokens_out=tokens_out, finish_reason=finish)

    async def health(self) -> ProviderHealth:
        if not self._api_key:
            return ProviderHealth(
                provider=self.name,
                ok=False,
                detail="not configured (add the API key to .env to enable)",
            )
        try:
            resp = await self._client.get(
                "/models", headers=self._headers(), timeout=httpx.Timeout(5.0)
            )
            if resp.status_code != 200:
                return ProviderHealth(
                    provider=self.name, ok=False, detail=f"HTTP {resp.status_code}"
                )
            models = [m.get("id", "") for m in resp.json().get("data", [])][:50]
            return ProviderHealth(provider=self.name, ok=True, detail="reachable", models=models)
        except (httpx.HTTPError, ValueError) as exc:
            return ProviderHealth(provider=self.name, ok=False, detail=f"unreachable: {exc}")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
