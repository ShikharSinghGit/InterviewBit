from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from app.ai.providers.fake import FakeLLMProvider
from app.core.db import Database
from app.modules.resumes.models import CandidateSkill, Resume, ResumeAnalysis, Skill
from app.modules.resumes.tasks import analyze_resume_task
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.resume_fixtures import (
    make_docx,
    make_pdf,
    make_scanned_pdf,
    scripted_analysis,
    scripted_analysis_with_ocr,
)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(autouse=True)
def _script_llm(fake_llm: FakeLLMProvider) -> None:
    fake_llm._script = scripted_analysis


async def upload(
    user: LoggedIn, data: bytes | None = None, name: str = "cv.docx", mime: str = DOCX_MIME
) -> Any:
    return await user.client.post(
        "/api/v1/resumes",
        files={"file": (name, data if data is not None else make_docx(), mime)},
        headers=user.csrf,
    )


async def upload_and_analyse(user: LoggedIn, **kw: Any) -> dict[str, Any]:
    resp = await upload(user, **kw)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    await analyze_resume_task(job_id=body["job"]["id"], resume_id=body["resume"]["id"])
    return dict(body)


async def test_upload_queues_analysis_job(
    client_factory: ClientFactory, in_memory_queue: Any
) -> None:
    alice = await register(client_factory())
    resp = await upload(alice)
    assert resp.status_code == 202
    body = resp.json()
    assert body["resume"]["status"] == "processing" and body["job"]["status"] == "queued"
    (job,) = in_memory_queue.jobs.values()
    assert job["task_name"] == "resume.analyze"
    assert job["args"] == {"job_id": body["job"]["id"], "resume_id": body["resume"]["id"]}


async def test_full_analysis_flow_docx(client_factory: ClientFactory, database: Database) -> None:
    alice = await register(client_factory())
    body = await upload_and_analyse(alice)
    rid = body["resume"]["id"]

    job = (await alice.client.get(f"/api/v1/jobs/{body['job']['id']}")).json()
    assert job["status"] == "succeeded" and job["result"]["demonstrated"] == 2

    resume = (await alice.client.get(f"/api/v1/resumes/{rid}")).json()
    assert resume["status"] == "analyzed" and resume["latest_analysis_id"]

    analysis = (await alice.client.get(f"/api/v1/resumes/{rid}/analysis")).json()
    levels = {s["slug"]: s["claim_level"] for s in analysis["skills"]}
    assert levels == {
        "nextjs": "demonstrated",
        "react": "demonstrated",
        "kubernetes": "claimed",
        "python": "claimed",
        "graphql": "claimed",
    }
    k8s = next(s for s in analysis["skills"] if s["slug"] == "kubernetes")
    assert k8s["downgraded"] is True
    assert analysis["ai_generated"] is True
    assert analysis["goal_defaults"] == {
        "target_role": "Senior Frontend Engineer",
        "target_level": "senior",
        "years_experience": 8,
    }
    assert analysis["insights"]["knowledge_gaps"][0]["area"] == "System design"

    async with database.session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(CandidateSkill)) == 5
        assert await db.scalar(select(func.count()).select_from(Skill)) == 5


async def test_pdf_upload_and_reanalysis_keeps_history(
    client_factory: ClientFactory, database: Database
) -> None:
    alice = await register(client_factory())
    body = await upload_and_analyse(alice, data=make_pdf(), name="cv.pdf", mime="application/pdf")
    rid = body["resume"]["id"]
    again = await alice.client.post(f"/api/v1/resumes/{rid}/analyze", headers=alice.csrf)
    assert again.status_code == 202
    await analyze_resume_task(job_id=again.json()["job"]["id"], resume_id=rid)
    async with database.session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ResumeAnalysis)) == 2
        # catalogue is shared: second analysis reuses existing skill rows
        assert await db.scalar(select(func.count()).select_from(Skill)) == 5


async def test_reanalysis_blocked_while_processing(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    rid = (await upload(alice)).json()["resume"]["id"]
    resp = await alice.client.post(f"/api/v1/resumes/{rid}/analyze", headers=alice.csrf)
    assert resp.status_code == 409


async def test_duplicate_file_conflicts(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    first = await upload(alice)
    dup = await upload(alice)
    assert dup.status_code == 409
    assert dup.json()["resume_id"] == first.json()["resume"]["id"]


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("cv.pdf", b"PK\x03\x04 not a pdf", 415),
        ("cv.txt", b"plain text resume", 415),
        ("cv.docx", b"", 400),
    ],
)
async def test_invalid_uploads_rejected(
    client_factory: ClientFactory, name: str, data: bytes, status: int
) -> None:
    alice = await register(client_factory())
    resp = await upload(alice, data=data, name=name)
    assert resp.status_code == status, resp.text


async def test_oversized_upload_rejected_before_parsing(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    resp = await upload(alice, data=b"%PDF-" + b"0" * (6 * 1024 * 1024), name="cv.pdf")
    assert resp.status_code == 413


async def test_unreadable_resume_marks_failure(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    body = await upload_and_analyse(alice, data=make_docx(["Hi"]))
    resume = (await alice.client.get(f"/api/v1/resumes/{body['resume']['id']}")).json()
    assert resume["status"] == "failed" and "scanned" in resume["error"]
    job = (await alice.client.get(f"/api/v1/jobs/{body['job']['id']}")).json()
    assert job["status"] == "failed"


async def test_upload_requires_csrf(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    resp = await alice.client.post(
        "/api/v1/resumes", files={"file": ("cv.docx", make_docx(), DOCX_MIME)}
    )
    assert resp.status_code == 403


async def test_download_original_is_owner_only_attachment(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    data = make_docx()
    rid = (await upload(alice, data=data, name="My CV.docx")).json()["resume"]["id"]
    resp = await alice.client.get(f"/api/v1/resumes/{rid}/file")
    assert resp.status_code == 200 and resp.content == data
    assert resp.headers["content-disposition"].startswith("attachment;")
    assert resp.headers["cache-control"] == "private, no-store"
    assert (await bob.client.get(f"/api/v1/resumes/{rid}/file")).status_code == 404


async def test_users_cannot_touch_each_others_resumes(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    rid = (await upload_and_analyse(alice))["resume"]["id"]

    assert (await bob.client.get("/api/v1/resumes")).json() == []
    for method, path in [
        ("GET", f"/api/v1/resumes/{rid}"),
        ("GET", f"/api/v1/resumes/{rid}/analysis"),
        ("POST", f"/api/v1/resumes/{rid}/analyze"),
        ("DELETE", f"/api/v1/resumes/{rid}"),
    ]:
        resp = await bob.client.request(method, path, headers=bob.csrf)
        assert resp.status_code == 404, (method, path)
    assert (await alice.client.get(f"/api/v1/resumes/{rid}")).status_code == 200


async def test_worker_rechecks_ownership(client_factory: ClientFactory) -> None:
    """A job owned by Bob must not be able to analyse Alice's resume."""
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    rid = (await upload(alice)).json()["resume"]["id"]
    bob_job = (await upload(bob)).json()["job"]["id"]
    await analyze_resume_task(job_id=bob_job, resume_id=rid)
    job = (await bob.client.get(f"/api/v1/jobs/{bob_job}")).json()
    assert job["status"] == "failed" and job["error"] == "Resume not found"


async def test_delete_removes_rows_and_file(
    client_factory: ClientFactory, database: Database, resources: Resources
) -> None:
    alice = await register(client_factory())
    rid = (await upload_and_analyse(alice))["resume"]["id"]
    async with database.session_factory() as db:
        key = await db.scalar(select(Resume.storage_key).where(Resume.id == uuid.UUID(rid)))
    assert key and await resources.storage.exists(key)
    resp = await alice.client.delete(f"/api/v1/resumes/{rid}", headers=alice.csrf)
    assert resp.status_code == 204
    assert not await resources.storage.exists(key)
    async with database.session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ResumeAnalysis)) == 0
        assert await db.scalar(select(func.count()).select_from(CandidateSkill)) == 0


async def test_account_deletion_removes_resume_files(
    client_factory: ClientFactory, resources: Resources
) -> None:
    alice = await register(client_factory())
    await upload_and_analyse(alice)
    root = Path(resources.storage.root)  # type: ignore[attr-defined]
    assert any(root.rglob("*.docx"))
    resp = await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert resp.status_code == 204
    assert not any(root.rglob("*.docx"))


async def test_per_user_resume_limit(client_factory: ClientFactory, resources: Resources) -> None:
    resources.settings.resumes_per_user_limit = 1
    try:
        alice = await register(client_factory())
        assert (await upload(alice)).status_code == 202
        second = await upload(alice, data=make_docx(["A different resume " * 20]))
        assert second.status_code == 409 and second.json()["type"].endswith("resume_limit")
    finally:
        resources.settings.resumes_per_user_limit = 10


async def test_scanned_pdf_is_read_with_local_ocr(
    client_factory: ClientFactory,
    fake_llm: FakeLLMProvider,
    cloud_llm: FakeLLMProvider,
    resources: Resources,
) -> None:
    fake_llm._script = scripted_analysis_with_ocr
    resources.settings.resume_ocr_max_pages = 2
    try:
        alice = await register(client_factory())
        body = await upload_and_analyse(
            alice, data=make_scanned_pdf(3), name="scan.pdf", mime="application/pdf"
        )
    finally:
        resources.settings.resume_ocr_max_pages = 3
    ocr_calls = [r for r in fake_llm.requests if any(m.images for m in r.messages)]
    assert len(ocr_calls) == 2  # capped pages, one call per page
    assert "Transcribe page 2" in ocr_calls[1].messages[-1].content
    assert cloud_llm.requests == []
    rid = body["resume"]["id"]
    resume = (await alice.client.get(f"/api/v1/resumes/{rid}")).json()
    assert resume["status"] == "analyzed", resume
    analysis = (await alice.client.get(f"/api/v1/resumes/{rid}/analysis")).json()
    assert any("scanned PDF" in w for w in analysis["warnings"])
    assert any("only the first part" in w for w in analysis["warnings"])  # 3 pages, 2 read


async def test_scanned_pdf_with_unreadable_ocr_fails_clearly(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider
) -> None:
    fake_llm._script = lambda r: "[unclear]" if any(m.images for m in r.messages) else "{}"
    alice = await register(client_factory())
    body = await upload_and_analyse(
        alice, data=make_scanned_pdf(), name="scan.pdf", mime="application/pdf"
    )
    resume = (await alice.client.get(f"/api/v1/resumes/{body['resume']['id']}")).json()
    assert resume["status"] == "failed" and "even with OCR" in resume["error"]


async def test_ocr_can_be_disabled(
    client_factory: ClientFactory, fake_llm: FakeLLMProvider, resources: Resources
) -> None:
    resources.settings.resume_ocr_enabled = False
    try:
        alice = await register(client_factory())
        body = await upload_and_analyse(
            alice, data=make_scanned_pdf(), name="scan.pdf", mime="application/pdf"
        )
    finally:
        resources.settings.resume_ocr_enabled = True
    resume = (await alice.client.get(f"/api/v1/resumes/{body['resume']['id']}")).json()
    assert resume["status"] == "failed" and "scanned" in resume["error"]
    assert not any(any(m.images for m in r.messages) for r in fake_llm.requests)
