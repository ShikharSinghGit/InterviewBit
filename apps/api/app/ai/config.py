"""Centralised AI configuration: `config/ai.yaml` with `${ENV_VAR:-default}` interpolation.

The YAML file holds *structure* (which providers exist, which purpose uses which chain).
Environment variables hold *choices and secrets* (LLM_MODEL, API keys). So switching the
model is an env change, and adding a vendor is a YAML block + adapter, with no code changes in
business logic.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from app.ai.types import Locality

_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def _interpolate(value: Any) -> Any:
    if isinstance(value, str):

        def repl(m: re.Match[str]) -> str:
            name, default = m.group(1), m.group(2)
            resolved = os.environ.get(name, default)
            if resolved is None:
                raise ValueError(f"ai.yaml references ${{{name}}} but it is not set")
            return resolved

        return _ENV_PATTERN.sub(repl, value)
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    return value


class ProviderConfig(BaseModel):
    kind: str  # adapter type registered in app.ai.registry
    base_url: str | None = None
    api_key_env: str | None = None  # NAME of the env var holding the key (never the key itself)
    locality: Locality | None = None  # override adapter default
    keep_alive: str | None = None
    requests_per_minute: int | None = Field(default=None, ge=1)  # local quota guard
    cost_per_1k_input_usd: float = 0.0
    cost_per_1k_output_usd: float = 0.0


class ChainRef(BaseModel):
    provider: str
    model: str

    @classmethod
    def parse(cls, raw: str) -> ChainRef:
        provider, sep, model = raw.partition("/")
        if not sep or not provider or not model:
            raise ValueError(f"chain entry must be 'provider/model', got {raw!r}")
        return cls(provider=provider, model=model)

    def __str__(self) -> str:
        return f"{self.provider}/{self.model}"


class PurposeConfig(BaseModel):
    chain: list[ChainRef] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1)
    timeout_s: float = Field(default=120.0, gt=0)
    num_ctx: int | None = Field(default=None, ge=512)
    think: bool | None = None
    repair_attempts: int = Field(default=1, ge=0, le=3)  # structured-output repair retries

    @field_validator("chain", mode="before")
    @classmethod
    def _parse_chain(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [ChainRef.parse(x) if isinstance(x, str) else x for x in v]
        return v


class AIConfig(BaseModel):
    providers: dict[str, ProviderConfig]
    purposes: dict[str, PurposeConfig]

    @model_validator(mode="after")
    def _chains_reference_known_providers(self) -> AIConfig:
        for name, purpose in self.purposes.items():
            for ref in purpose.chain:
                if ref.provider not in self.providers:
                    raise ValueError(
                        f"purpose '{name}' references unknown provider '{ref.provider}'"
                    )
        return self

    def purpose(self, name: str) -> PurposeConfig:
        try:
            return self.purposes[name]
        except KeyError as exc:
            raise KeyError(f"Unknown AI purpose '{name}'. Add it to config/ai.yaml") from exc


def load_ai_config(path: Path) -> AIConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return AIConfig.model_validate(_interpolate(raw))
