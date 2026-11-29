"""Provider interfaces (capability-based, not vendor-based).

Business logic depends ONLY on these Protocols. Swapping Ollama for another vendor means
writing one adapter class that satisfies `LLMProvider` and registering its `kind` in
`app.ai.registry`. No service, route or workflow changes.

STT / TTS / image / embedding interfaces are declared now so the seams exist; their
adapters arrive in their milestones (voice M7, visuals M8, RAG when needed).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from app.ai.types import LLMChunk, LLMRequest, LLMResponse, Locality, ProviderHealth

# --------------------------------------------------------------------------- errors


class ProviderError(Exception):
    """Base for provider failures. All subclasses allow falling back to the next provider."""

    kind = "provider_error"

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.message = message


class ProviderUnavailableError(ProviderError):
    kind = "unavailable"  # connection refused, 5xx


class ProviderTimeoutError(ProviderError):
    kind = "timeout"


class ProviderRateLimitedError(ProviderError):
    kind = "rate_limited"  # remote 429 or local quota


class ProviderRequestError(ProviderError):
    kind = "bad_request"  # 4xx, e.g. model not installed


# --------------------------------------------------------------------------- interfaces


@runtime_checkable
class LLMProvider(Protocol):
    name: str  # instance name from config, e.g. "ollama"
    kind: str  # adapter type, e.g. "ollama", "openai_compatible"
    locality: Locality

    async def generate(self, request: LLMRequest) -> LLMResponse: ...

    def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]: ...

    async def health(self) -> ProviderHealth: ...

    async def aclose(self) -> None: ...


class EmbeddingProvider(Protocol):
    name: str
    locality: Locality

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...


class STTProvider(Protocol):
    name: str
    locality: Locality

    async def transcribe(self, audio: bytes, *, mime: str, language: str | None = None) -> str: ...


class TTSProvider(Protocol):
    name: str
    locality: Locality

    def synthesize_stream(self, text: str, *, voice: str) -> AsyncIterator[bytes]: ...


class ImageProvider(Protocol):
    name: str
    locality: Locality

    async def generate_image(self, prompt: str, *, width: int, height: int) -> bytes: ...
