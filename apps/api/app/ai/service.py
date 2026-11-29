"""AIService: the single entry point business code uses for LLM work.

    result = await ai.generate_structured("resume_extraction", messages, ResumeProfile, ctx=ctx)

Responsibilities
1. Purpose routing: purpose → ordered provider chain (config/ai.yaml).
2. Data policy: cloud providers are skipped unless the call context allows it.
3. Fallback: on provider failure (down, timeout, quota) try the next chain entry.
4. Structured output: JSON-schema constrained generation → Pydantic validation →
   bounded "repair" retry that feeds the validation error back to the model.
5. Usage recording: every provider attempt becomes an `ai_runs` row (no prompt content).
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TypeVar

import structlog
from pydantic import BaseModel, ValidationError

from app.ai.config import AIConfig, ChainRef, PurposeConfig
from app.ai.providers.base import LLMProvider, ProviderError
from app.ai.redaction import redact_messages
from app.ai.registry import ProviderRegistry
from app.ai.types import AICallContext, LLMChunk, LLMRequest, LLMResponse, Message, ProviderHealth
from app.core.errors import AppError

log = structlog.get_logger(__name__)
T = TypeVar("T", bound=BaseModel)


# --------------------------------------------------------------------------- errors


class AIUnavailableError(AppError):
    status, code, title = 503, "ai_unavailable", "AI provider unavailable"


class AIInvalidOutputError(AppError):
    status, code, title = 502, "ai_invalid_output", "AI returned an invalid response"


# --------------------------------------------------------------------------- usage recording


@dataclass
class RunRecord:
    purpose: str
    provider: str
    model: str
    locality: str
    status: str
    attempt: int = 1
    streamed: bool = False
    user_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    error_kind: str | None = None
    error_message: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int | None = None
    est_cost_usd: Decimal = Decimal(0)


RunRecorder = Callable[[RunRecord], Awaitable[None]]


async def _noop_recorder(_: RunRecord) -> None:
    return None


@dataclass
class StructuredResult[M: BaseModel]:
    data: M
    response: LLMResponse
    repaired: bool = False
    attempts: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- policy


class DataPolicy:
    """Decides whether a provider may receive data for a given call.

    Local providers are always allowed. Cloud providers require `ctx.allow_cloud`, which
    only consent-checking code may set (M4). This is the guarantee that private resume
    data is never sent to an external provider silently.
    """

    def allowed(self, provider: LLMProvider, ctx: AICallContext) -> bool:
        if provider.locality == "local":
            return True
        return ctx.allow_cloud


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def _strip_fences(text: str) -> str:
    m = _FENCE.match(text)
    return m.group(1) if m else text.strip()


# --------------------------------------------------------------------------- service


class AIService:
    def __init__(
        self,
        config: AIConfig,
        registry: ProviderRegistry,
        *,
        recorder: RunRecorder = _noop_recorder,
        policy: DataPolicy | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.recorder = recorder
        self.policy = policy or DataPolicy()

    # ------------------------------------------------------------------ public API
    async def generate(
        self, purpose: str, messages: list[Message], *, ctx: AICallContext
    ) -> LLMResponse:
        pcfg = self.config.purpose(purpose)
        return await self._run_chain(purpose, pcfg, messages, ctx=ctx, json_schema=None)

    async def generate_structured(
        self, purpose: str, messages: list[Message], schema: type[T], *, ctx: AICallContext
    ) -> StructuredResult[T]:
        pcfg = self.config.purpose(purpose)
        json_schema = schema.model_json_schema()
        convo = [
            *messages,
            Message(
                role="system",
                content=(
                    "Respond ONLY with a single JSON object that conforms to this JSON schema. "
                    "No prose, no markdown fences.\n" + json.dumps(json_schema)
                ),
            ),
        ]
        attempts: list[str] = []
        last_error: str = ""
        for attempt in range(1, pcfg.repair_attempts + 2):
            response = await self._run_chain(
                purpose,
                pcfg,
                convo,
                ctx=ctx,
                json_schema=json_schema,
                attempt=attempt,
                validator=lambda text: schema.model_validate_json(_strip_fences(text)),
            )
            attempts.append(f"{response.provider}/{response.model}")
            try:
                data = schema.model_validate_json(_strip_fences(response.text))
                return StructuredResult(
                    data=data, response=response, repaired=attempt > 1, attempts=attempts
                )
            except ValidationError as exc:
                last_error = exc.json(include_url=False, include_input=False)[:2000]
                log.warning("ai.structured_invalid", purpose=purpose, attempt=attempt)
                convo = [
                    *convo,
                    Message(role="assistant", content=response.text[:4000]),
                    Message(
                        role="user",
                        content=(
                            "Your previous output did not match the schema. Validation errors:\n"
                            f"{last_error}\nReturn the corrected JSON object only."
                        ),
                    ),
                ]
        raise AIInvalidOutputError(
            f"Model output failed validation after {len(attempts)} attempt(s)",
            purpose=purpose,
        )

    async def stream(
        self, purpose: str, messages: list[Message], *, ctx: AICallContext
    ) -> AsyncIterator[LLMChunk]:
        """Stream tokens. Fallback is only possible before the first token is emitted."""
        pcfg = self.config.purpose(purpose)
        errors: list[str] = []
        for ref, provider in self._eligible(purpose, pcfg, ctx, errors):
            request = self._request(
                pcfg, ref, messages, json_schema=None, provider=provider, ctx=ctx
            )
            emitted = False
            loop_started = _now_ms()
            try:
                async for chunk in provider.stream(request):
                    emitted = True
                    if chunk.done:
                        chunk = chunk.model_copy(
                            update={"provider": provider.name, "model": ref.model}
                        )
                        await self._record_success(
                            purpose,
                            ref,
                            provider,
                            ctx,
                            LLMResponse(
                                text="",
                                provider=provider.name,
                                model=ref.model,
                                tokens_in=chunk.tokens_in,
                                tokens_out=chunk.tokens_out,
                                latency_ms=_now_ms() - loop_started,
                            ),
                            streamed=True,
                        )
                    yield chunk
                return
            except ProviderError as exc:
                await self._record_error(purpose, ref, provider, ctx, exc, streamed=True)
                if emitted:
                    raise AIUnavailableError("The AI provider failed mid-response") from exc
                errors.append(str(exc))
        raise AIUnavailableError(self._unavailable_detail(purpose, errors))

    async def free_local_memory(self) -> list[str]:
        """Ask local providers that support it to unload their models (frees RAM for SDXL)."""
        freed: list[str] = []
        for p in self.registry.all().values():
            unload = getattr(p, "unload_all", None)
            if unload is not None:
                freed += await unload()
        return freed

    async def health(self) -> list[ProviderHealth]:
        return [await p.health() for p in self.registry.all().values()]

    async def aclose(self) -> None:
        await self.registry.aclose()

    # ------------------------------------------------------------------ internals
    def _request(
        self,
        pcfg: PurposeConfig,
        ref: ChainRef,
        messages: list[Message],
        *,
        json_schema: dict[str, object] | None,
        provider: LLMProvider | None = None,
        ctx: AICallContext | None = None,
    ) -> LLMRequest:
        if provider is not None and provider.locality == "cloud":
            # Central enforcement: nothing reaches a cloud provider without PII redaction.
            messages = redact_messages(messages, ctx.redact_terms if ctx else ())
        return LLMRequest(
            model=ref.model,
            messages=messages,
            temperature=pcfg.temperature,
            max_tokens=pcfg.max_tokens,
            timeout_s=pcfg.timeout_s,
            num_ctx=pcfg.num_ctx,
            think=pcfg.think,
            json_schema=json_schema,
        )

    def _eligible(
        self, purpose: str, pcfg: PurposeConfig, ctx: AICallContext, errors: list[str]
    ) -> list[tuple[ChainRef, LLMProvider]]:
        eligible = []
        for ref in pcfg.chain:
            provider = self.registry.find(ref.provider)
            if provider is None:
                errors.append(f"{ref}: skipped (provider not enabled)")
                continue
            if not self.policy.allowed(provider, ctx):
                errors.append(f"{ref}: skipped (cloud processing not permitted for this data)")
                continue
            eligible.append((ref, provider))
        if ctx.prefer_cloud and ctx.allow_cloud:
            # User preference: try their consented cloud provider first, local as fallback.
            eligible.sort(key=lambda pair: pair[1].locality != "cloud")
        return eligible

    async def _run_chain(
        self,
        purpose: str,
        pcfg: PurposeConfig,
        messages: list[Message],
        *,
        ctx: AICallContext,
        json_schema: dict[str, object] | None,
        attempt: int = 1,
        validator: Callable[[str], object] | None = None,
    ) -> LLMResponse:
        errors: list[str] = []
        for ref, provider in self._eligible(purpose, pcfg, ctx, errors):
            if not self.registry.try_acquire(ref.provider):
                errors.append(f"{ref}: local rate limit reached")
                await self.recorder(
                    self._base_record(purpose, ref, provider, ctx, "rate_limited", attempt=attempt)
                )
                continue
            try:
                response = await provider.generate(
                    self._request(
                        pcfg, ref, messages, json_schema=json_schema, provider=provider, ctx=ctx
                    )
                )
            except ProviderError as exc:
                errors.append(str(exc))
                await self._record_error(purpose, ref, provider, ctx, exc, attempt=attempt)
                log.warning(
                    "ai.provider_failed", purpose=purpose, provider=str(ref), error_kind=exc.kind
                )
                continue
            status = "success"
            if validator is not None:
                try:
                    validator(response.text)
                except (ValidationError, ValueError):
                    status = "invalid_output"
            await self._record_success(
                purpose, ref, provider, ctx, response, status=status, attempt=attempt
            )
            return response
        raise AIUnavailableError(self._unavailable_detail(purpose, errors))

    @staticmethod
    def _unavailable_detail(purpose: str, errors: list[str]) -> str:
        return f"No AI provider could serve '{purpose}'. " + "; ".join(errors)

    def _base_record(
        self,
        purpose: str,
        ref: ChainRef,
        provider: LLMProvider,
        ctx: AICallContext,
        status: str,
        *,
        attempt: int = 1,
        streamed: bool = False,
    ) -> RunRecord:
        return RunRecord(
            purpose=purpose,
            provider=provider.name,
            model=ref.model,
            locality=provider.locality,
            status=status,
            attempt=attempt,
            streamed=streamed,
            user_id=ctx.user_id,
            job_id=ctx.job_id,
        )

    async def _record_success(
        self,
        purpose: str,
        ref: ChainRef,
        provider: LLMProvider,
        ctx: AICallContext,
        response: LLMResponse,
        *,
        status: str = "success",
        attempt: int = 1,
        streamed: bool = False,
    ) -> None:
        cfg = self.registry.config(ref.provider)
        cost = (
            Decimal(str(cfg.cost_per_1k_input_usd)) * (response.tokens_in or 0)
            + Decimal(str(cfg.cost_per_1k_output_usd)) * (response.tokens_out or 0)
        ) / 1000
        record = self._base_record(
            purpose, ref, provider, ctx, status, attempt=attempt, streamed=streamed
        )
        record.tokens_in, record.tokens_out = response.tokens_in, response.tokens_out
        record.latency_ms, record.est_cost_usd = response.latency_ms, cost
        await self.recorder(record)

    async def _record_error(
        self,
        purpose: str,
        ref: ChainRef,
        provider: LLMProvider,
        ctx: AICallContext,
        exc: ProviderError,
        *,
        attempt: int = 1,
        streamed: bool = False,
    ) -> None:
        record = self._base_record(
            purpose, ref, provider, ctx, "error", attempt=attempt, streamed=streamed
        )
        record.error_kind, record.error_message = exc.kind, exc.message[:500]
        await self.recorder(record)


def _now_ms() -> int:
    return int(time.perf_counter() * 1000)
