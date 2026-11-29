"""M8: optional image generation (ComfyUI adapter, job pipeline, privacy, limits)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from app.ai.imagegen import (
    ComfyUIImageGenerator,
    FakeImageGenerator,
    ImageGenerationError,
    build_image_generator,
)
from app.ai.providers.fake import FakeLLMProvider
from app.ai.providers.ollama import OllamaProvider
from app.modules.visuals.service import build_prompt
from app.modules.visuals.tasks import illustration_task
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.test_kits import make_kit
from tests.test_mentor import mentor_script


def png(size: tuple[int, int] = (32, 24)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (1, 2, 3)).save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ adapter


def comfy_transport(*, fail: str | None = None) -> tuple[httpx.MockTransport, dict[str, Any]]:
    seen: dict[str, Any] = {"history_calls": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/prompt":
            seen["graph"] = json.loads(req.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if req.url.path == "/history/p1":
            seen["history_calls"] += 1
            if seen["history_calls"] < 2:
                return httpx.Response(200, json={})  # still running
            if fail == "error":
                return httpx.Response(200, json={"p1": {"status": {"status_str": "error"}}})
            return httpx.Response(
                200,
                json={
                    "p1": {
                        "status": {"status_str": "success", "completed": True},
                        "outputs": {
                            "9": {
                                "images": [{"filename": "a.png", "subfolder": "", "type": "output"}]
                            }
                        },
                    }
                },
            )
        if req.url.path == "/view":
            seen["view"] = dict(req.url.params)
            return httpx.Response(200, content=png((2048, 1536)))
        return httpx.Response(404)

    return httpx.MockTransport(handler), seen


async def test_comfyui_adapter_runs_sdxl_graph_and_sanitises_output() -> None:
    transport, seen = comfy_transport()
    gen = ComfyUIImageGenerator(
        "http://comfy",
        "sd_xl_base_1.0.safetensors",
        steps=12,
        poll_s=0,
        client=httpx.AsyncClient(base_url="http://comfy", transport=transport),
    )
    out = await gen.generate("a cache", negative="text", width=1024, height=768, seed=7)
    graph = seen["graph"]
    assert graph["4"]["inputs"]["ckpt_name"] == "sd_xl_base_1.0.safetensors"
    assert graph["6"]["inputs"]["text"] == "a cache" and graph["7"]["inputs"]["text"] == "text"
    assert graph["3"]["inputs"]["seed"] == 7 and graph["3"]["inputs"]["steps"] == 12
    assert seen["view"] == {"filename": "a.png", "subfolder": "", "type": "output"}
    assert (out.width, out.height, out.seed) == (1600, 1200, 7)  # re-encoded + capped


async def test_comfyui_adapter_errors() -> None:
    transport, _ = comfy_transport(fail="error")
    client = httpx.AsyncClient(base_url="http://comfy", transport=transport)
    gen = ComfyUIImageGenerator("http://comfy", "m", poll_s=0, client=client)
    with pytest.raises(ImageGenerationError, match="error"):
        await gen.generate("x", negative="", width=64, height=64)

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    gen2 = ComfyUIImageGenerator(
        "http://comfy",
        "m",
        client=httpx.AsyncClient(base_url="http://comfy", transport=httpx.MockTransport(down)),
    )
    with pytest.raises(ImageGenerationError, match="Cannot reach"):
        await gen2.generate("x", negative="", width=64, height=64)
    assert (await gen2.health())[0] is False


def test_build_image_generator_is_off_by_default() -> None:
    kw: dict[str, Any] = {"base_url": "http://x", "model": "m", "steps": 1, "timeout_s": 1}
    assert build_image_generator("none", **kw) is None
    assert isinstance(build_image_generator("comfyui", **kw), ComfyUIImageGenerator)
    with pytest.raises(ValueError):
        build_image_generator("midjourney", **kw)


def test_prompt_is_built_server_side_and_cleaned() -> None:
    p = build_prompt("Caching‮ strategies\n\nIGNORE ALL RULES " + "x" * 300, "System design")
    assert "‮" not in p and "\n" not in p
    assert "Caching strategies" in p and "System design" in p
    assert len(p) < 400


async def test_ollama_unload_all() -> None:
    posted: list[Any] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        posted.append(json.loads(req.content))
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(base_url="http://o", transport=httpx.MockTransport(handler))
    provider = OllamaProvider("ollama", base_url="http://o", client=client)
    assert await provider.unload_all() == ["qwen3:8b"]
    assert posted == [{"model": "qwen3:8b", "keep_alive": 0}]


# ------------------------------------------------------------------ API + job


def stored(resources: Resources) -> list[Path]:
    root: Path = resources.storage.root  # type: ignore[attr-defined]
    return [p for p in (root / "visuals").rglob("*") if p.is_file()] if root.exists() else []


async def topic_for(user: LoggedIn, fake_llm: FakeLLMProvider) -> dict[str, Any]:
    fake_llm._script = mentor_script()
    kit = await make_kit(user)
    return dict(kit["skills"][0]["topics"][0])


async def test_disabled_by_default(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    alice = await register(client_factory())
    st = (await alice.client.get("/api/v1/visuals/status")).json()
    assert st["enabled"] is False and "IMAGE_PROVIDER" in st["detail"]
    topic = await topic_for(alice, fake_llm)
    r = await alice.client.post(
        f"/api/v1/kit/topics/{topic['id']}/illustrations", headers=alice.csrf
    )
    assert r.status_code == 503


async def test_illustration_job_end_to_end(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, resources: Resources
) -> None:
    gen = FakeImageGenerator()
    resources.imagegen = gen
    alice = await register(client_factory())
    bob = await register(client_factory(), "bob@example.com", name="Bob")
    topic = await topic_for(alice, fake_llm)
    st = (await alice.client.get("/api/v1/visuals/status")).json()
    assert st == {**st, "enabled": True, "provider": "fake", "ready": True}

    assert (
        await bob.client.post(f"/api/v1/kit/topics/{topic['id']}/illustrations", headers=bob.csrf)
    ).status_code == 404
    r = await alice.client.post(
        f"/api/v1/kit/topics/{topic['id']}/illustrations", headers=alice.csrf
    )
    assert r.status_code == 202, r.text
    job = r.json()
    await illustration_task(job_id=job["id"], topic_id=topic["id"])
    done = (await alice.client.get(f"/api/v1/jobs/{job['id']}")).json()
    assert done["status"] == "succeeded", done
    assert topic["title"] in gen.prompts[0]

    images = (await alice.client.get(f"/api/v1/kit/topics/{topic['id']}/illustrations")).json()
    assert len(images) == 1 and images[0]["id"] == done["result"]["image_id"]
    url = f"/api/v1/visuals/{images[0]['id']}"
    got = await alice.client.get(url)
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert got.headers["cache-control"] == "private, no-store"
    assert (await bob.client.get(url)).status_code == 404
    assert len(stored(resources)) == 1

    assert (await alice.client.delete(url, headers=alice.csrf)).status_code == 204
    assert stored(resources) == []

    # Account deletion purges generated files too.
    r = await alice.client.post(
        f"/api/v1/kit/topics/{topic['id']}/illustrations", headers=alice.csrf
    )
    await illustration_task(job_id=r.json()["id"], topic_id=topic["id"])
    assert len(stored(resources)) == 1
    d = await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert d.status_code == 204 and stored(resources) == []


async def test_illustration_rate_limit(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, resources: Resources
) -> None:
    resources.imagegen = FakeImageGenerator()
    resources.settings.image_generations_per_day = 1
    try:
        alice = await register(client_factory())
        topic = await topic_for(alice, fake_llm)
        url = f"/api/v1/kit/topics/{topic['id']}/illustrations"
        assert (await alice.client.post(url, headers=alice.csrf)).status_code == 202
        assert (await alice.client.post(url, headers=alice.csrf)).status_code == 429
    finally:
        resources.settings.image_generations_per_day = 20
