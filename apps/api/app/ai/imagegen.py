"""Image generation providers (M8). Disabled unless IMAGE_PROVIDER is set.

ComfyUI is driven over its HTTP API as a SEPARATE process (it is GPL-3; we never import it).
The workflow is a plain SDXL text-to-image graph. Output is validated and re-encoded by
`app.ai.images.sanitize` before it is stored, exactly like user uploads.
"""

from __future__ import annotations

import asyncio
import random
import time
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.ai.images import sanitize
from app.core.errors import AppError


class ImageGenerationError(AppError):
    status, code, title = 502, "image_generation_failed", "Image generation failed"


class ImageGenerationDisabledError(AppError):
    status, code, title = 503, "image_generation_disabled", "Image generation is not enabled"


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes  # sanitised PNG
    width: int
    height: int
    seed: int
    latency_ms: int


class ImageGenerator(Protocol):
    name: str
    model: str

    async def generate(
        self, prompt: str, *, negative: str, width: int, height: int, seed: int | None = None
    ) -> GeneratedImage: ...

    async def health(self) -> tuple[bool, str]: ...


def sdxl_workflow(
    *, ckpt: str, prompt: str, negative: str, width: int, height: int, seed: int, steps: int
) -> dict[str, object]:
    """ComfyUI API-format graph: checkpoint → text encoders → KSampler → VAE decode → save."""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": 7.0,
                "sampler_name": "dpmpp_2m",
                "scheduler": "karras",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "interviewready", "images": ["8", 0]},
        },
    }


class ComfyUIImageGenerator:
    name = "comfyui"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        steps: int = 25,
        timeout_s: float = 600,
        poll_s: float = 1.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.steps = steps
        self.timeout_s = timeout_s
        self.poll_s = poll_s
        self._client = client or httpx.AsyncClient(base_url=base_url.rstrip("/"))

    async def generate(
        self, prompt: str, *, negative: str, width: int, height: int, seed: int | None = None
    ) -> GeneratedImage:
        started = time.perf_counter()
        seed = seed if seed is not None else random.randint(0, 2**31 - 1)  # noqa: S311 (not crypto)
        graph = sdxl_workflow(
            ckpt=self.model,
            prompt=prompt,
            negative=negative,
            width=width,
            height=height,
            seed=seed,
            steps=self.steps,
        )
        try:
            resp = await self._client.post(
                "/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex}, timeout=30
            )
            if resp.status_code != 200:
                raise ImageGenerationError(f"ComfyUI rejected the job ({resp.status_code})")
            prompt_id = resp.json()["prompt_id"]
            image_ref = await self._wait(prompt_id)
            img = await self._client.get("/view", params=image_ref, timeout=60)
            img.raise_for_status()
        except httpx.HTTPError as exc:
            raise ImageGenerationError(f"Cannot reach ComfyUI: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise ImageGenerationError("Unexpected response from ComfyUI") from exc
        clean = await asyncio.to_thread(sanitize, img.content, max_bytes=50 * 1024 * 1024)
        return GeneratedImage(
            data=clean.data,
            width=clean.width,
            height=clean.height,
            seed=seed,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    async def _wait(self, prompt_id: str) -> dict[str, str]:
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            resp = await self._client.get(f"/history/{prompt_id}", timeout=10)
            resp.raise_for_status()
            entry = resp.json().get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ImageGenerationError("ComfyUI reported an error for this job")
                for output in entry.get("outputs", {}).values():
                    for image in output.get("images", []):
                        return {
                            "filename": image["filename"],
                            "subfolder": image.get("subfolder", ""),
                            "type": image.get("type", "output"),
                        }
                if status.get("completed"):
                    raise ImageGenerationError("ComfyUI finished without producing an image")
            await asyncio.sleep(self.poll_s)
        raise ImageGenerationError(f"Image generation timed out after {self.timeout_s:.0f}s")

    async def health(self) -> tuple[bool, str]:
        try:
            resp = await self._client.get("/system_stats", timeout=3)
            resp.raise_for_status()
            return True, "ComfyUI reachable"
        except httpx.HTTPError as exc:
            return False, f"ComfyUI not reachable: {exc.__class__.__name__}"


class FakeImageGenerator:
    """Deterministic generator for tests / UI development (a flat colour PNG)."""

    name = "fake"
    model = "fake-image"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def generate(
        self, prompt: str, *, negative: str, width: int, height: int, seed: int | None = None
    ) -> GeneratedImage:
        import io

        from PIL import Image

        self.prompts.append(prompt)
        buf = io.BytesIO()
        Image.new("RGB", (width, height), (40, 90, 160)).save(buf, "PNG")
        clean = sanitize(buf.getvalue())
        return GeneratedImage(clean.data, clean.width, clean.height, seed or 0, 1)

    async def health(self) -> tuple[bool, str]:
        return True, "fake"


def build_image_generator(
    provider: str, *, base_url: str, model: str, steps: int, timeout_s: float
) -> ImageGenerator | None:
    if provider in ("", "none"):
        return None
    if provider == "comfyui":
        return ComfyUIImageGenerator(base_url, model, steps=steps, timeout_s=timeout_s)
    if provider == "fake":
        return FakeImageGenerator()
    raise ValueError(f"Unknown IMAGE_PROVIDER: {provider!r} (expected none | comfyui)")
