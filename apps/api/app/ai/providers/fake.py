"""Deterministic in-memory provider for tests (and offline UI development).

Scripted responses are consumed in order; an Exception in the script is raised instead,
which lets tests simulate outages, timeouts and invalid JSON without a real model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable

from app.ai.types import LLMChunk, LLMRequest, LLMResponse, Locality, ProviderHealth

Script = list[str | Exception] | Callable[[LLMRequest], str]


class FakeLLMProvider:
    kind = "fake"

    def __init__(
        self, name: str = "fake", script: Script | None = None, *, locality: Locality = "local"
    ) -> None:
        self.name = name
        self.locality: Locality = locality
        self._script: Script = script if script is not None else []
        self.requests: list[LLMRequest] = []

    def _next(self, request: LLMRequest) -> str:
        self.requests.append(request)
        if callable(self._script):
            return self._script(request)
        if not self._script:
            return '{"ok": true}'
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def generate(self, request: LLMRequest) -> LLMResponse:
        text = self._next(request)
        return LLMResponse(
            text=text,
            provider=self.name,
            model=request.model,
            tokens_in=10,
            tokens_out=len(text.split()),
            latency_ms=1,
            finish_reason="stop",
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        text = self._next(request)
        for word in text.split(" "):
            yield LLMChunk(text=word + " ")
        yield LLMChunk(done=True, tokens_in=10, tokens_out=len(text.split()), finish_reason="stop")

    async def health(self) -> ProviderHealth:
        return ProviderHealth(provider=self.name, ok=True, detail="fake", models=["fake-model"])

    async def aclose(self) -> None:
        return None
