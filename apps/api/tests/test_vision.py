"""M8: image sanitising + mentor image attachments (local-only vision, ownership, cleanup)."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.ai.images import InvalidImageError, sanitize, sniff
from app.ai.providers.fake import FakeLLMProvider
from app.modules.plans.config import PlansConfig
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register, set_limit
from tests.test_mentor import enable_cloud, mentor_script, new_conv, parse_sse


def make_image(fmt: str = "PNG", size: tuple[int, int] = (64, 48), *, exif: bool = False) -> bytes:
    img = Image.new("RGB", size, (200, 30, 30))
    out = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SecretCam"  # Make
        ex[0x8825] = {2: (51.0, 30.0, 0.0)}  # GPS block
        img.save(out, fmt, exif=ex.tobytes())
    else:
        img.save(out, fmt)
    return out.getvalue()


# ------------------------------------------------------------------ sanitize


def test_sniff_by_magic_bytes_not_extension() -> None:
    assert sniff(make_image("PNG")) == "png"
    assert sniff(make_image("JPEG")) == "jpeg"
    assert sniff(make_image("WEBP")) == "webp"
    for bad in (b"%PDF-1.7 ...", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"GIF89a...."):
        with pytest.raises(InvalidImageError):
            sniff(bad)


def test_sanitize_strips_metadata_and_downscales() -> None:
    clean = sanitize(make_image("JPEG", (4000, 1000), exif=True))
    assert clean.mime == "image/jpeg" and (clean.width, clean.height) == (1600, 400)
    assert b"SecretCam" not in clean.data
    with Image.open(io.BytesIO(clean.data)) as img:
        assert not img.getexif()
    webp = sanitize(make_image("WEBP"))
    assert webp.mime == "image/png"  # re-encoded to a format every model/browser reads


def test_sanitize_rejects_corrupt_and_oversize() -> None:
    png = make_image("PNG")
    with pytest.raises(InvalidImageError):
        sanitize(png[:40])  # truncated
    with pytest.raises(InvalidImageError):
        sanitize(b"")
    with pytest.raises(InvalidImageError):
        sanitize(png, max_bytes=10)


# ------------------------------------------------------------------ attachments API


async def upload(user: LoggedIn, conv_id: str, data: bytes, name: str = "a.png") -> httpx.Response:
    return await user.client.post(
        f"/api/v1/mentor/conversations/{conv_id}/attachments",
        files={"file": (name, data, "application/octet-stream")},
        headers=user.csrf,
    )


async def send_with_image(user: LoggedIn, conv_id: str, text: str, image_id: str) -> httpx.Response:
    return await user.client.post(
        f"/api/v1/mentor/conversations/{conv_id}/messages",
        json={"content": text, "image_id": image_id},
        headers=user.csrf,
    )


def stored_files(resources: Resources) -> list[Path]:
    root: Path = resources.storage.root  # type: ignore[attr-defined]
    return [p for p in (root / "mentor").rglob("*") if p.is_file()] if root.exists() else []


async def test_image_message_uses_local_vision_even_when_cloud_preferred(
    client_factory: ClientFactory,
    fake_llm: FakeLLMProvider,
    cloud_llm: FakeLLMProvider,
    resources: Resources,
) -> None:
    fake_llm._script = mentor_script("The diagram shows a load balancer in front of two servers.")
    alice = await register(client_factory())
    assert (await enable_cloud(alice, prefer=True)).status_code == 200
    conv = await new_conv(alice)

    resp = await upload(alice, conv["id"], make_image("JPEG", exif=True), "photo.jpg")
    assert resp.status_code == 201, resp.text
    att = resp.json()
    assert att["mime"] == "image/jpeg" and att["width"] == 64

    r = await send_with_image(alice, conv["id"], "What does this diagram show?", att["id"])
    events = parse_sse(r.text)
    assert events[-1][0] == "done" and events[-1][1]["provider"] == "fake"
    assert cloud_llm.requests == []  # images never leave the machine
    last = fake_llm.requests[-1].messages[-1]
    assert last.role == "user" and len(last.images) == 1
    assert all(not m.images for m in fake_llm.requests[-1].messages[:-1])

    saved = (await alice.client.get(f"/api/v1/mentor/conversations/{conv['id']}")).json()
    assert saved["messages"][0]["attachment_id"] == att["id"]
    assert saved["messages"][1]["attachment_id"] is None

    img = await alice.client.get(
        f"/api/v1/mentor/conversations/{conv['id']}/attachments/{att['id']}"
    )
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert img.headers["cache-control"] == "private, no-store"
    assert b"SecretCam" not in img.content

    again = await send_with_image(alice, conv["id"], "And again?", att["id"])
    assert again.status_code == 404  # an attachment is used by exactly one message

    # Text-only follow-ups go back to the normal (cloud-preferred) mentor route.
    await alice.client.post(
        f"/api/v1/mentor/conversations/{conv['id']}/messages",
        json={"content": "Thanks"},
        headers=alice.csrf,
    )
    assert len(cloud_llm.requests) == 1
    assert all(not m.images for m in cloud_llm.requests[0].messages)


async def test_rejects_non_images(client_factory: ClientFactory, resources: Resources) -> None:
    alice = await register(client_factory())
    conv = await new_conv(alice)
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    for data in (svg, b"%PDF-1.7\n", make_image("PNG")[:50]):
        resp = await upload(alice, conv["id"], data, "x.png")
        assert resp.status_code == 415, resp.text
    resources.settings.mentor_image_max_bytes = 100
    try:
        big = await upload(alice, conv["id"], make_image("PNG", (300, 300)))
        assert big.status_code == 413
    finally:
        resources.settings.mentor_image_max_bytes = 8 * 1024 * 1024
    assert stored_files(resources) == []


async def test_attachments_are_owner_only(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), "bob@example.com", name="Bob")
    conv = await new_conv(alice)
    att = (await upload(alice, conv["id"], make_image())).json()
    bob_conv = await new_conv(bob)
    url = f"/api/v1/mentor/conversations/{conv['id']}/attachments/{att['id']}"
    assert (await bob.client.get(url)).status_code == 404
    assert (await upload(bob, conv["id"], make_image())).status_code == 404
    # Bob can't smuggle Alice's image into his own conversation either.
    r = await send_with_image(bob, bob_conv["id"], "what is this?", att["id"])
    assert r.status_code == 404


async def test_image_upload_rate_limit(
    client_factory: ClientFactory, resources: Resources, plans: PlansConfig
) -> None:
    alice = await register(client_factory())
    conv = await new_conv(alice)
    set_limit(plans, "mentor_images", "hour", 1)
    assert (await upload(alice, conv["id"], make_image())).status_code == 201
    assert (await upload(alice, conv["id"], make_image())).status_code == 429


async def test_files_deleted_with_conversation_and_account(
    client_factory: ClientFactory, resources: Resources
) -> None:
    alice = await register(client_factory())
    c1, c2 = await new_conv(alice), await new_conv(alice)
    await upload(alice, c1["id"], make_image())
    await upload(alice, c2["id"], make_image())
    assert len(stored_files(resources)) == 2
    r = await alice.client.delete(f"/api/v1/mentor/conversations/{c1['id']}", headers=alice.csrf)
    assert r.status_code == 204 and len(stored_files(resources)) == 1
    r = await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert r.status_code == 204, r.text
    assert stored_files(resources) == []


async def test_large_but_allowed_image_is_not_blocked_by_body_limit(
    client_factory: ClientFactory,
) -> None:
    """Regression (M9 security review): the global body limit was sized for resumes (5 MB)."""
    import os

    alice = await register(client_factory())
    conv = await new_conv(alice)
    img = Image.frombytes("RGB", (1400, 1400), os.urandom(1400 * 1400 * 3))  # incompressible
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = buf.getvalue()
    assert 5.3 * 1024 * 1024 < len(data) < 8 * 1024 * 1024
    resp = await upload(alice, conv["id"], data)
    assert resp.status_code == 201, resp.text
