from __future__ import annotations

import pytest

from app.modules.resumes.files import (
    ExtractionError,
    InvalidFileError,
    check_docx_container,
    detect_type,
    extract_text,
    safe_filename,
)
from tests.resume_fixtures import make_docx, make_pdf, make_zip_bomb

LIMITS = {"max_pages": 10, "max_chars": 30_000, "min_chars": 100}


def test_detect_type_requires_matching_signature() -> None:
    assert detect_type("cv.pdf", make_pdf()[:1024]) == "pdf"
    assert detect_type("CV.DOCX", make_docx()[:1024]) == "docx"
    with pytest.raises(InvalidFileError, match="does not look like"):
        detect_type("cv.pdf", b"PK\x03\x04 actually a zip")
    with pytest.raises(InvalidFileError, match="Only PDF and DOCX"):
        detect_type("cv.exe", b"MZ")
    with pytest.raises(InvalidFileError):
        detect_type("cv.doc", b"\xd0\xcf\x11\xe0")  # legacy .doc not supported


def test_docx_zip_bomb_rejected() -> None:
    with pytest.raises(InvalidFileError, match="unsafe size"):
        check_docx_container(make_zip_bomb())


def test_zip_without_word_document_rejected() -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    with pytest.raises(InvalidFileError, match="Not a Word document"):
        check_docx_container(buf.getvalue())


def test_extracts_text_from_pdf_and_docx() -> None:
    pdf = extract_text(make_pdf(), "pdf", **LIMITS)
    assert "Next.js App Router" in pdf.text and pdf.page_count == 1 and not pdf.truncated
    doc = extract_text(make_docx(), "docx", **LIMITS)
    assert "design system in TypeScript" in doc.text and doc.page_count is None


def test_image_only_or_tiny_documents_fail_clearly() -> None:
    with pytest.raises(ExtractionError, match="scanned"):
        extract_text(make_docx(["Hi"]), "docx", **LIMITS)


def test_long_text_is_truncated() -> None:
    out = extract_text(
        make_docx(["word " * 400] * 5), "docx", max_pages=10, max_chars=500, min_chars=10
    )
    assert out.truncated and len(out.text) == 500


def test_corrupted_pdf_fails_cleanly() -> None:
    with pytest.raises(ExtractionError):
        extract_text(b"%PDF-1.4\n garbage", "pdf", **LIMITS)


def test_safe_filename_strips_paths_and_control_chars() -> None:
    assert safe_filename("../../etc/passwd\x00.pdf") == "passwd.pdf"
    assert safe_filename("C:\\Users\\me\\My CV.docx") == "My CV.docx"
    assert safe_filename(None) == "resume"
