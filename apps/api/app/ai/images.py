"""Image intake for vision features: strict validation + sanitising re-encode.

- Magic-byte check (PNG / JPEG / WebP only), size cap, decompression-bomb guard.
- Re-encoded with Pillow: strips EXIF/metadata (e.g. GPS location) and any trailing payloads.
- Downscaled to <= 1600 px on the long side (enough for diagrams/screenshots; faster inference).
Images are LOCAL-ONLY for AI: text redaction can't remove what's inside a picture.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError

MAX_SIDE = 1600
MAX_PIXELS = 40_000_000  # decompression-bomb guard


class InvalidImageError(AppError):
    status, code, title = 415, "invalid_image", "Unsupported image"


@dataclass(frozen=True)
class CleanImage:
    data: bytes
    mime: str
    width: int
    height: int

    @property
    def b64(self) -> str:
        return base64.b64encode(self.data).decode()


def sniff(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise InvalidImageError("Only PNG, JPEG or WebP images are supported")


def sanitize(data: bytes, *, max_bytes: int = 8 * 1024 * 1024) -> CleanImage:
    if not data:
        raise InvalidImageError("The image is empty")
    if len(data) > max_bytes:
        raise InvalidImageError(f"Image is larger than {max_bytes // (1024 * 1024)} MB")
    kind = sniff(data)
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()  # structural check without decoding everything
        with Image.open(io.BytesIO(data)) as src:
            src.load()
            if src.width * src.height > MAX_PIXELS:
                raise InvalidImageError("Image dimensions are too large")
            oriented = ImageOps.exif_transpose(src)  # honour rotation before metadata is dropped
            img: Image.Image = oriented.convert(
                "RGBA" if oriented.mode in ("RGBA", "LA", "P") else "RGB"
            )
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            if kind == "jpeg":
                img.convert("RGB").save(out, "JPEG", quality=88)  # no exif= → metadata dropped
                mime = "image/jpeg"
            else:
                img.save(out, "PNG", optimize=True)
                mime = "image/png"
            return CleanImage(data=out.getvalue(), mime=mime, width=img.width, height=img.height)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise InvalidImageError("The image could not be read safely") from exc
