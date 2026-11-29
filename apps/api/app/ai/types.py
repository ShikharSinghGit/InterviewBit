"""Vendor-neutral request/response types shared by all AI providers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant"]
Locality = Literal["local", "cloud"]
Sensitivity = Literal["public", "personal"]


class Message(BaseModel):
    role: Role
    content: str
    images: list[str] = Field(default_factory=list)  # base64-encoded, for vision models (M8)


class LLMRequest(BaseModel):
    model: str
    messages: list[Message]
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_s: float = 120.0
    json_schema: dict[str, Any] | None = None  # constrained decoding when supported
    num_ctx: int | None = None  # context window (Ollama-specific; ignored elsewhere)
    think: bool | None = None  # reasoning toggle for models that support it


class LLMResponse(BaseModel):
    text: str
    provider: str
    model: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int
    finish_reason: str | None = None


class LLMChunk(BaseModel):
    text: str = ""
    done: bool = False
    provider: str | None = None  # set by AIService on the final chunk
    model: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None


class ProviderHealth(BaseModel):
    provider: str
    ok: bool
    detail: str = ""
    models: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class AICallContext:
    """Who/what an AI call is for. Drives data-policy decisions and usage attribution.

    `allow_cloud` must only be set to True by code that has checked the user's explicit
    consent (consent management arrives in M4). Default False: user data never leaves the
    machine silently.
    """

    user_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    sensitivity: Sensitivity = "personal"
    allow_cloud: bool = False
    prefer_cloud: bool = False  # user preference; only meaningful when allow_cloud
    redact_terms: tuple[str, ...] = ()  # user-identifying terms removed before cloud calls
