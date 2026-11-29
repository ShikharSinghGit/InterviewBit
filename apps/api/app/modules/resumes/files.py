"""Upload validation and text extraction. Everything here treats the file as hostile.

Validation layers (cheapest first):
1. size cap (checked while reading, so an oversized upload is never fully buffered)
2. extension allow-list (.pdf, .docx)
3. magic bytes: the declared type must match the file's actual signature
4. DOCX: zip-bomb guard (entry count, total uncompressed size, compression ratio) and a
   required `word/document.xml`; macro-enabled (.docm) content types are rejected
5. extraction limits: page cap, character cap, wall-clock timeout (run in a worker thread)
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Literal

from app.core.errors import AppError

FileType = Literal["pdf", "docx"]

DOCX_MAX_ENTRIES = 500
DOCX_MAX_UNCOMPRESSED = 25 * 1024 * 1024
DOCX_MAX_RATIO = 100


class InvalidFileError(AppError):
    status, code, title = 415, "invalid_file", "Unsupported or invalid file"


class FileTooLargeError(AppError):
    status, code, title = 413, "file_too_large", "File too large"


class ExtractionError(AppError):
    """Readable file, but we cannot get usable text out of it (shown to the user)."""

    status, code, title = 422, "extraction_failed", "Could not read the resume"


class LowTextError(ExtractionError):
    """Parsed fine but almost no text: likely a scanned/image-only document (OCR candidate)."""


def safe_filename(name: str | None) -> str:
    """Display-only name: strip paths and control characters, cap length."""
    base = (name or "resume").replace("\\", "/").split("/")[-1]
    base = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C").strip()
    return (base or "resume")[:200]


def detect_type(filename: str, head: bytes) -> FileType:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf" and head.lstrip()[:5] == b"%PDF-":
        return "pdf"
    if ext == "docx" and head[:4] == b"PK\x03\x04":
        return "docx"
    if ext in ("pdf", "docx"):
        raise InvalidFileError(f"The file content does not look like a valid .{ext} file")
    raise InvalidFileError("Only PDF and DOCX resumes are supported")


def check_docx_container(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > DOCX_MAX_ENTRIES:
                raise InvalidFileError("DOCX has too many internal entries")
            total = sum(i.file_size for i in infos)
            compressed = sum(i.compress_size for i in infos) or 1
            if total > DOCX_MAX_UNCOMPRESSED or total / compressed > DOCX_MAX_RATIO:
                raise InvalidFileError("DOCX expands to an unsafe size")
            names = {i.filename for i in infos}
            if "word/document.xml" not in names:
                raise InvalidFileError("Not a Word document (word/document.xml missing)")
            if "[Content_Types].xml" in names:
                ctypes = zf.read("[Content_Types].xml")
                if b"macroEnabled" in ctypes:
                    raise InvalidFileError("Macro-enabled documents are not accepted")
    except zipfile.BadZipFile as exc:
        raise InvalidFileError("Corrupted DOCX file") from exc


# --------------------------------------------------------------------------- extraction


@dataclass(frozen=True)
class ExtractedText:
    text: str
    page_count: int | None
    truncated: bool


_WS = re.compile(r"[ \t\u00a0]+")
_BLANKS = re.compile(r"\n{3,}")


def normalise_text(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = "\n".join(_WS.sub(" ", line).strip() for line in text.splitlines())
    return _BLANKS.sub("\n\n", text).strip()


def _extract_pdf(data: bytes, max_pages: int) -> tuple[str, int]:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = pdf.pages
            if len(pages) > max_pages:
                raise ExtractionError(f"Resume has {len(pages)} pages; the limit is {max_pages}.")
            text = "\n\n".join((p.extract_text() or "") for p in pages)
            return text, len(pages)
    except PDFPasswordIncorrect as exc:
        raise ExtractionError("Password-protected PDFs are not supported") from exc
    except ExtractionError:
        raise
    except Exception as exc:  # pdfminer raises many exception types for malformed files
        raise ExtractionError("The PDF could not be parsed") from exc


def _extract_docx(data: bytes) -> str:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("The DOCX could not be parsed") from exc
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:  # many resume templates put content in tables
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if cell.text not in cells:  # merged cells repeat their text
                    cells.append(cell.text)
            parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_text(
    data: bytes, file_type: FileType, *, max_pages: int, max_chars: int, min_chars: int
) -> ExtractedText:
    """Synchronous & CPU-bound: call via `asyncio.to_thread` from async code."""
    if file_type == "pdf":
        raw, pages = _extract_pdf(data, max_pages)
    else:
        raw, pages = _extract_docx(data), None
    text = normalise_text(raw)
    if len(text) < min_chars:
        raise LowTextError(
            "Very little text could be read. If this is a scanned/image document, please upload "
            "a text-based PDF or DOCX (scanned PDFs are read with local OCR when available)."
        )
    truncated = len(text) > max_chars
    return ExtractedText(text=text[:max_chars], page_count=pages, truncated=truncated)
