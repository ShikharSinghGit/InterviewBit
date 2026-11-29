from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, File, Request, Response, UploadFile, status

from app.core.deps import DbDep, SettingsDep, StorageDep, client_ip
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs.schemas import JobOut
from app.modules.resumes import service
from app.modules.resumes.files import FileTooLargeError
from app.modules.resumes.schemas import AnalysisOut, ResumeOut, UploadOut

router = APIRouter(tags=["resumes"])

MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _out(resume: object, latest_analysis_id: uuid.UUID | None = None) -> ResumeOut:
    out = ResumeOut.model_validate(resume)
    out.latest_analysis_id = latest_analysis_id
    return out


@router.post("/resumes", response_model=UploadOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_resume(
    user: CurrentUser,
    request: Request,
    db: DbDep,
    storage: StorageDep,
    settings: SettingsDep,
    file: UploadFile = File(..., description="PDF or DOCX, max 5 MB"),
) -> UploadOut:
    data = await file.read(settings.resume_max_bytes + 1)
    if len(data) > settings.resume_max_bytes:
        raise FileTooLargeError(f"Maximum size is {settings.resume_max_bytes // (1024 * 1024)} MB")
    result = await service.upload(
        db,
        storage,
        settings,
        user_id=user.id,
        filename=file.filename,
        data=data,
        ip=client_ip(request),
    )
    return UploadOut(resume=_out(result.resume), job=JobOut.model_validate(result.job))


@router.get("/resumes", response_model=list[ResumeOut])
async def list_resumes(user: CurrentUser, db: DbDep) -> list[ResumeOut]:
    return [_out(r, a) for r, a in await service.list_for_user(db, user.id)]


@router.get("/resumes/{resume_id}", response_model=ResumeOut)
async def get_resume(resume_id: uuid.UUID, user: CurrentUser, db: DbDep) -> ResumeOut:
    resume = await service.get_for_user(db, resume_id, user.id)
    latest = await service.latest_analysis_ids(db, [resume.id])
    return _out(resume, latest.get(resume.id))


@router.get("/resumes/{resume_id}/analysis", response_model=AnalysisOut)
async def get_analysis(resume_id: uuid.UUID, user: CurrentUser, db: DbDep) -> AnalysisOut:
    return await service.latest_analysis(db, resume_id, user.id)


@router.post(
    "/resumes/{resume_id}/analyze", response_model=UploadOut, status_code=status.HTTP_202_ACCEPTED
)
async def reanalyze(resume_id: uuid.UUID, user: CurrentUser, db: DbDep) -> UploadOut:
    result = await service.reanalyze(db, user_id=user.id, resume_id=resume_id)
    return UploadOut(resume=_out(result.resume), job=JobOut.model_validate(result.job))


@router.get("/resumes/{resume_id}/file")
async def download_original(
    resume_id: uuid.UUID, user: CurrentUser, db: DbDep, storage: StorageDep
) -> Response:
    """Owner-only download. Never served from a public path; always as an attachment."""
    resume = await service.get_for_user(db, resume_id, user.id)
    data = await storage.get(resume.storage_key)
    filename = quote(resume.original_filename)
    return Response(
        content=data,
        media_type=MIME[resume.file_type],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: uuid.UUID, user: CurrentUser, request: Request, db: DbDep, storage: StorageDep
) -> Response:
    await service.delete(db, storage, user_id=user.id, resume_id=resume_id, ip=client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
