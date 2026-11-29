"""Builds provider instances from config.

To add a vendor later (e.g. an OpenAI-compatible API in M4):
    1. write `app/ai/providers/openai_compat.py` implementing `LLMProvider`
    2. register it here:  PROVIDER_FACTORIES["openai_compatible"] = _build_openai_compat
    3. add a `providers:` block in config/ai.yaml and point a purpose's chain at it
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from app.ai.config import AIConfig, ProviderConfig
from app.ai.providers.base import LLMProvider
from app.ai.providers.ollama import OllamaProvider

ProviderFactory = Callable[[str, ProviderConfig], LLMProvider]


def _build_ollama(name: str, cfg: ProviderConfig) -> LLMProvider:
    return OllamaProvider(
        name,
        cfg.base_url or "http://localhost:11434",
        keep_alive=cfg.keep_alive or "10m",
        locality=cfg.locality or "local",
    )


def _build_openai_compat(name: str, cfg: ProviderConfig) -> LLMProvider:
    from app.ai.config import env_values
    from app.ai.providers.openai_compat import OpenAICompatibleProvider

    if not cfg.base_url:
        raise ValueError(f"Provider '{name}' (openai_compatible) needs base_url")
    return OpenAICompatibleProvider(
        name,
        cfg.base_url,
        api_key=(env_values().get(cfg.api_key_env) or None) if cfg.api_key_env else None,
        locality=cfg.locality or "cloud",
        structured_output=cfg.structured_output,
    )


PROVIDER_FACTORIES: dict[str, ProviderFactory] = {
    "ollama": _build_ollama,
    "openai_compatible": _build_openai_compat,
}


class SlidingWindowLimiter:
    """In-process requests-per-minute guard (enough for a single API/worker process;
    a shared Postgres/Redis-backed limiter replaces it when we scale horizontally)."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: deque[float] = deque()

    def try_acquire(self) -> bool:
        now = time.monotonic()
        while self._hits and now - self._hits[0] > 60:
            self._hits.popleft()
        if len(self._hits) >= self.per_minute:
            return False
        self._hits.append(now)
        return True


class ProviderRegistry:
    def __init__(self, providers: dict[str, LLMProvider], configs: dict[str, ProviderConfig]):
        self._providers = providers
        self._configs = configs
        self._limiters = {
            name: SlidingWindowLimiter(cfg.requests_per_minute)
            for name, cfg in configs.items()
            if cfg.requests_per_minute
        }

    def get(self, name: str) -> LLMProvider:
        return self._providers[name]

    def find(self, name: str) -> LLMProvider | None:
        """None when the provider is disabled in config (e.g. a cloud provider not set up)."""
        return self._providers.get(name)

    def config(self, name: str) -> ProviderConfig:
        return self._configs[name]

    def try_acquire(self, name: str) -> bool:
        limiter = self._limiters.get(name)
        return limiter.try_acquire() if limiter else True

    def all(self) -> dict[str, LLMProvider]:
        return dict(self._providers)

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()


def build_registry(config: AIConfig) -> ProviderRegistry:
    providers: dict[str, LLMProvider] = {}
    for name, cfg in config.providers.items():
        if not cfg.enabled:
            continue  # chains referencing it simply skip it
        factory = PROVIDER_FACTORIES.get(cfg.kind)
        if factory is None:
            raise ValueError(
                f"Provider '{name}' has unknown kind '{cfg.kind}'. "
                f"Known kinds: {sorted(PROVIDER_FACTORIES)}"
            )
        providers[name] = factory(name, cfg)
    return ProviderRegistry(providers, config.providers)
