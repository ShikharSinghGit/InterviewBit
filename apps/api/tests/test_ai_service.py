"""AIService unit tests: routing, fallback, data policy, structured output, usage records."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from app.ai.config import AIConfig, ChainRef, load_ai_config
from app.ai.providers.base import ProviderTimeoutError, ProviderUnavailableError
from app.ai.providers.fake import FakeLLMProvider
from app.ai.registry import ProviderRegistry
from app.ai.service import AIInvalidOutputError, AIService, AIUnavailableError, RunRecord
from app.ai.types import AICallContext, Message

MSGS = [Message(role="user", content="hi")]
CTX = AICallContext()


class Answer(BaseModel):
    answer: str
    score: int


def build(
    providers: dict[str, FakeLLMProvider], chain: list[str], **provider_cfg: dict[str, object]
) -> tuple[AIService, list[RunRecord]]:
    config = AIConfig.model_validate(
        {
            "providers": {n: {"kind": "fake", **provider_cfg.get(n, {})} for n in providers},
            "purposes": {"p": {"chain": chain, "repair_attempts": 1}},
        }
    )
    records: list[RunRecord] = []

    async def recorder(r: RunRecord) -> None:
        records.append(r)

    return AIService(
        config, ProviderRegistry(dict(providers), config.providers), recorder=recorder
    ), records


async def test_structured_output_validates_into_pydantic_model() -> None:
    fake = FakeLLMProvider("a", ['{"answer": "42", "score": 3}'])
    ai, records = build({"a": fake}, ["a/m1"])
    result = await ai.generate_structured("p", MSGS, Answer, ctx=CTX)
    assert result.data == Answer(answer="42", score=3)
    assert not result.repaired
    assert fake.requests[0].json_schema == Answer.model_json_schema()  # constrained decoding
    assert [r.status for r in records] == ["success"]


async def test_markdown_fences_are_tolerated() -> None:
    fake = FakeLLMProvider("a", ['```json\n{"answer": "x", "score": 1}\n```'])
    ai, _ = build({"a": fake}, ["a/m1"])
    assert (await ai.generate_structured("p", MSGS, Answer, ctx=CTX)).data.answer == "x"


async def test_invalid_output_triggers_one_repair_retry() -> None:
    fake = FakeLLMProvider("a", ['{"answer": "x"}', '{"answer": "x", "score": 2}'])
    ai, records = build({"a": fake}, ["a/m1"])
    result = await ai.generate_structured("p", MSGS, Answer, ctx=CTX)
    assert result.repaired and result.data.score == 2
    assert [r.status for r in records] == ["invalid_output", "success"]
    repair_prompt = fake.requests[1].messages[-1].content
    assert "did not match the schema" in repair_prompt


async def test_gives_up_after_repair_budget() -> None:
    fake = FakeLLMProvider("a", ["not json", "still not json"])
    ai, _ = build({"a": fake}, ["a/m1"])
    with pytest.raises(AIInvalidOutputError):
        await ai.generate_structured("p", MSGS, Answer, ctx=CTX)


async def test_falls_back_to_next_provider_on_failure() -> None:
    primary = FakeLLMProvider("a", [ProviderUnavailableError("a", "down")])
    backup = FakeLLMProvider("b", ["hello"])
    ai, records = build({"a": primary, "b": backup}, ["a/m1", "b/m2"])
    resp = await ai.generate("p", MSGS, ctx=CTX)
    assert resp.text == "hello" and resp.provider == "b"
    assert [(r.provider, r.status, r.error_kind) for r in records] == [
        ("a", "error", "unavailable"),
        ("b", "success", None),
    ]


async def test_all_providers_failing_raises_unavailable() -> None:
    a = FakeLLMProvider("a", [ProviderTimeoutError("a", "slow")])
    ai, _ = build({"a": a}, ["a/m1"])
    with pytest.raises(AIUnavailableError) as exc:
        await ai.generate("p", MSGS, ctx=CTX)
    assert "slow" in exc.value.detail


async def test_cloud_provider_never_used_without_consent() -> None:
    cloud = FakeLLMProvider("cloud", ["from cloud"], locality="cloud")
    ai, records = build({"cloud": cloud}, ["cloud/big-model"])
    with pytest.raises(AIUnavailableError) as exc:
        await ai.generate("p", MSGS, ctx=AICallContext(allow_cloud=False))
    assert "not permitted" in exc.value.detail
    assert cloud.requests == [] and records == []  # nothing was sent

    resp = await ai.generate("p", MSGS, ctx=AICallContext(allow_cloud=True))
    assert resp.text == "from cloud"


async def test_local_preferred_cloud_skipped_in_mixed_chain() -> None:
    local = FakeLLMProvider("local", [ProviderUnavailableError("local", "down")])
    cloud = FakeLLMProvider("cloud", ["x"], locality="cloud")
    ai, _ = build({"local": local, "cloud": cloud}, ["local/m", "cloud/m"])
    with pytest.raises(AIUnavailableError):
        await ai.generate("p", MSGS, ctx=CTX)  # fallback must NOT leak to cloud silently
    assert cloud.requests == []


async def test_local_rate_limit_skips_provider() -> None:
    a = FakeLLMProvider("a", ["one", "two"])
    b = FakeLLMProvider("b", ["from b"])
    ai, records = build({"a": a, "b": b}, ["a/m", "b/m"], a={"requests_per_minute": 1})
    assert (await ai.generate("p", MSGS, ctx=CTX)).provider == "a"
    assert (await ai.generate("p", MSGS, ctx=CTX)).provider == "b"
    assert "rate_limited" in [r.status for r in records]


async def test_stream_yields_chunks_and_records_usage() -> None:
    fake = FakeLLMProvider("a", ["hello streaming world"])
    ai, records = build({"a": fake}, ["a/m"])
    chunks = [c async for c in ai.stream("p", MSGS, ctx=CTX)]
    assert "".join(c.text for c in chunks).strip() == "hello streaming world"
    assert chunks[-1].done and records[0].streamed and records[0].status == "success"


async def test_cost_estimate_from_config() -> None:
    fake = FakeLLMProvider("a", ["one two three four"])
    ai, records = build(
        {"a": fake}, ["a/m"], a={"cost_per_1k_input_usd": 1.0, "cost_per_1k_output_usd": 2.0}
    )
    await ai.generate("p", MSGS, ctx=CTX)
    # fake reports 10 tokens in, 4 tokens out → (10*1 + 4*2)/1000
    assert float(records[0].est_cost_usd) == pytest.approx(0.018)


# ------------------------------------------------------------------ config


def test_chain_ref_allows_slashes_in_model_name() -> None:
    ref = ChainRef.parse("ollama/hf.co/org/model:Q4_K_M")
    assert ref.provider == "ollama" and ref.model == "hf.co/org/model:Q4_K_M"


def test_config_rejects_unknown_provider_in_chain() -> None:
    with pytest.raises(ValueError, match="unknown provider"):
        AIConfig.model_validate({"providers": {}, "purposes": {"p": {"chain": ["x/m"]}}})


def test_env_interpolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "ai.yaml"
    cfg.write_text(
        "providers:\n  ollama:\n    kind: ollama\n    base_url: ${OLLAMA_BASE_URL:-http://x}\n"
        "purposes:\n  p:\n    chain: ['${LLM_PROVIDER:-ollama}/${LLM_MODEL:-default:1b}']\n"
    )
    monkeypatch.setenv("LLM_MODEL", "gemma3:12b")
    loaded = load_ai_config(cfg)
    assert str(loaded.purposes["p"].chain[0]) == "ollama/gemma3:12b"
    assert loaded.providers["ollama"].base_url == "http://x"


def test_repo_ai_yaml_is_valid() -> None:
    from app.core.config import get_settings

    config = load_ai_config(get_settings().ai_config_path)
    assert "system_check" in config.purposes


def test_dotenv_values_and_empty_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: values only in .env must reach ai.yaml; empty values fall back to defaults."""
    import app.core.config as core_config

    (tmp_path / ".env").write_text("LLM_MODEL=from-dotenv:1b\nCLOUD_LLM_BASE_URL=\n")
    monkeypatch.setattr(core_config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(core_config, "API_ROOT", tmp_path / "api")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("CLOUD_LLM_BASE_URL", raising=False)
    cfg = tmp_path / "ai.yaml"
    cfg.write_text(
        "providers:\n  ollama:\n    kind: ollama\n"
        "    base_url: ${CLOUD_LLM_BASE_URL:-http://fallback}\n"
        "purposes:\n  p:\n    chain: ['ollama/${LLM_MODEL:-default:1b}']\n"
    )
    loaded = load_ai_config(cfg)
    assert str(loaded.purposes["p"].chain[0]) == "ollama/from-dotenv:1b"
    assert loaded.providers["ollama"].base_url == "http://fallback"
    monkeypatch.setenv("LLM_MODEL", "from-process-env:2b")  # real env wins over .env
    assert str(load_ai_config(cfg).purposes["p"].chain[0]) == "ollama/from-process-env:2b"
