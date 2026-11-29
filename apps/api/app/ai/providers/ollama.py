"""Ollama adapter (local models via http://localhost:11434).

Uses Ollama's native `/api/chat` endpoint over httpx (no extra SDK dependency):
- `format: <JSON schema>` enables constrained decoding, so the model can only emit
  tokens that keep the output valid against the schema. Big reliability win for 8B models.
- `keep_alive` controls how long the model stays in (unified) memory after a call.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.ai.providers.base import (
    ProviderError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai.types import LLMChunk, LLMRequest, LLMResponse, Locality, ProviderHealth


class OllamaProvider:
    kind = "ollama"

    def __init__(
        self,
        name: str,
        base_url: str,
        *,
        keep_alive: str = "10m",
        locality: Locality = "local",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = name
        self.locality: Locality = locality
        self.base_url = base_url.rstrip("/")
        self.keep_alive = keep_alive
        self._client = client or httpx.AsyncClient(base_url=self.base_url)
        self._owns_client = client is None

    # ------------------------------------------------------------------ helpers
    def _payload(self, req: LLMRequest, *, stream: bool) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if req.temperature is not None:
            options["temperature"] = req.temperature
        if req.max_tokens is not None:
            options["num_predict"] = req.max_tokens
        if req.num_ctx is not None:
            options["num_ctx"] = req.num_ctx
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": [
                {"role": m.role, "content": m.content, **({"images": m.images} if m.images else {})}
                for m in req.messages
            ],
            "stream": stream,
            "options": options,
            "keep_alive": self.keep_alive,
        }
        if req.json_schema is not None:
            payload["format"] = req.json_schema
        if req.think is not None:
            payload["think"] = req.think
        return payload

    def _map_status(self, resp: httpx.Response, model: str) -> ProviderError:
        try:
            detail = resp.json().get("error", resp.text)
        except ValueError:
            detail = resp.text
        if resp.status_code == 404:
            return ProviderRequestError(
                self.name, f"model '{model}' not found. Run: ollama pull {model} ({detail})"
            )
        if resp.status_code == 429:
            return ProviderRateLimitedError(self.name, str(detail))
        if resp.status_code >= 500:
            return ProviderUnavailableError(self.name, f"HTTP {resp.status_code}: {detail}")
        return ProviderRequestError(self.name, f"HTTP {resp.status_code}: {detail}")

    def _timeout(self, req: LLMRequest) -> httpx.Timeout:
        # Connect fast-fails (Ollama not running); read timeout covers model load + generation.
        return httpx.Timeout(req.timeout_s, connect=5.0)

    # ------------------------------------------------------------------ API
    async def generate(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        try:
            resp = await self._client.post(
                "/api/chat",
                json=self._payload(request, stream=False),
                timeout=self._timeout(request),
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, f"timed out after {request.timeout_s}s") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(self.name, f"cannot reach Ollama: {exc}") from exc
        if resp.status_code != 200:
            raise self._map_status(resp, request.model)
        data = resp.json()
        return LLMResponse(
            text=data.get("message", {}).get("content", ""),
            provider=self.name,
            model=data.get("model", request.model),
            tokens_in=data.get("prompt_eval_count"),
            tokens_out=data.get("eval_count"),
            latency_ms=int((time.perf_counter() - started) * 1000),
            finish_reason=data.get("done_reason"),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        try:
            async with self._client.stream(
                "POST",
                "/api/chat",
                json=self._payload(request, stream=True),
                timeout=self._timeout(request),
            ) as resp:
                if resp.status_code != 200:
                    await resp.aread()
                    raise self._map_status(resp, request.model)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise ProviderUnavailableError(self.name, str(data["error"]))
                    if data.get("done"):
                        yield LLMChunk(
                            text=data.get("message", {}).get("content", ""),
                            done=True,
                            tokens_in=data.get("prompt_eval_count"),
                            tokens_out=data.get("eval_count"),
                            finish_reason=data.get("done_reason"),
                        )
                        return
                    yield LLMChunk(text=data.get("message", {}).get("content", ""))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, f"timed out after {request.timeout_s}s") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError(self.name, f"cannot reach Ollama: {exc}") from exc

    async def unload_all(self) -> list[str]:
        """Evict loaded models from (unified) memory, e.g. before an image job (best effort)."""
        try:
            resp = await self._client.get("/api/ps", timeout=httpx.Timeout(3.0))
            resp.raise_for_status()
            names = [m["name"] for m in resp.json().get("models", [])]
            for name in names:
                await self._client.post(
                    "/api/generate",
                    json={"model": name, "keep_alive": 0},
                    timeout=httpx.Timeout(30.0),
                )
            return names
        except (httpx.HTTPError, KeyError, ValueError):
            return []

    async def health(self) -> ProviderHealth:
        try:
            resp = await self._client.get("/api/tags", timeout=httpx.Timeout(3.0))
            resp.raise_for_status()
            models = [m["name"] for m in resp.json().get("models", [])]
            return ProviderHealth(provider=self.name, ok=True, detail="reachable", models=models)
        except (httpx.HTTPError, ValueError) as exc:
            return ProviderHealth(provider=self.name, ok=False, detail=f"unreachable: {exc}")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
