from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.core.deps import DbDep, client_ip
from app.core.errors import NotFoundError
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs.schemas import JobOut
from app.modules.kits import ops, proposals, service
from app.modules.kits.models import KitVersion, PrepKit
from app.modules.kits.schedule import ScheduleOut
from app.modules.kits.schemas import (
    CreateKitOut,
    KitOut,
    KitSummary,
    OpsRequest,
    VersionDetailOut,
    VersionedRequest,
    VersionOut,
)
from app.runtime import Resources

router = APIRouter(tags=["kits"])


@router.post("/kits", response_model=CreateKitOut, status_code=status.HTTP_202_ACCEPTED)
async def create_kit(user: CurrentUser, request: Request, db: DbDep) -> CreateKitOut:
    """Generate a new kit from the active target goal (+ latest resume analysis)."""
    kit, job = await service.create(
        db, user_id=user.id, ip=client_ip(request), settings=request.app.state.settings
    )
    return CreateKitOut(kit=KitSummary.model_validate(kit), job=JobOut.model_validate(job))


@router.get("/kits", response_model=list[KitSummary])
async def list_kits(user: CurrentUser, db: DbDep) -> list[KitSummary]:
    kits = await db.scalars(
        select(PrepKit).where(PrepKit.user_id == user.id).order_by(PrepKit.created_at.desc())
    )
    return [KitSummary.model_validate(k) for k in kits.all()]


@router.get("/kits/current", response_model=KitOut | None)
async def current_kit(user: CurrentUser, db: DbDep) -> KitOut | None:
    kit = await service.current_for_user(db, user.id)
    return await ops.kit_out(db, kit) if kit else None


@router.get("/kits/{kit_id}", response_model=KitOut)
async def get_kit(kit_id: uuid.UUID, user: CurrentUser, db: DbDep) -> KitOut:
    return await ops.kit_out(db, await service.get_for_user(db, kit_id, user.id))


@router.post("/kits/{kit_id}/ops", response_model=KitOut)
async def apply_ops(
    kit_id: uuid.UUID, body: OpsRequest, user: CurrentUser, request: Request, db: DbDep
) -> KitOut:
    """Apply edits atomically. 409 `version_conflict` if `expected_version` is stale."""
    kit, changed = await ops.apply_ops(
        db, kit_id=kit_id, user_id=user.id, request=body, ip=client_ip(request)
    )
    return await ops.kit_out(db, kit, changed=changed)


@router.post("/kits/{kit_id}/approve", response_model=KitOut)
async def approve_kit(
    kit_id: uuid.UUID, body: VersionedRequest, user: CurrentUser, request: Request, db: DbDep
) -> KitOut:
    kit = await service.approve(
        db,
        kit_id=kit_id,
        user_id=user.id,
        expected_version=body.expected_version,
        ip=client_ip(request),
    )
    return await ops.kit_out(db, kit)


@router.get("/kits/{kit_id}/versions", response_model=list[VersionOut])
async def list_versions(kit_id: uuid.UUID, user: CurrentUser, db: DbDep) -> list[VersionOut]:
    await service.get_for_user(db, kit_id, user.id)
    rows = await db.scalars(
        select(KitVersion).where(KitVersion.kit_id == kit_id).order_by(KitVersion.version_no.desc())
    )
    return [VersionOut.model_validate(v) for v in rows.all()]


@router.get("/kits/{kit_id}/versions/{version_no}", response_model=VersionDetailOut)
async def get_version(
    kit_id: uuid.UUID, version_no: int, user: CurrentUser, db: DbDep
) -> VersionDetailOut:
    await service.get_for_user(db, kit_id, user.id)
    v = await db.scalar(
        select(KitVersion).where(KitVersion.kit_id == kit_id, KitVersion.version_no == version_no)
    )
    if v is None:
        raise NotFoundError("Version not found")
    return VersionDetailOut.model_validate(v)


@router.post("/kits/{kit_id}/versions/{version_no}/restore", response_model=KitOut)
async def restore_version(
    kit_id: uuid.UUID,
    version_no: int,
    body: VersionedRequest,
    user: CurrentUser,
    request: Request,
    db: DbDep,
) -> KitOut:
    kit, changed = await ops.restore_version(
        db,
        kit_id=kit_id,
        user_id=user.id,
        version_no=version_no,
        expected_version=body.expected_version,
        ip=client_ip(request),
    )
    return await ops.kit_out(db, kit, changed=changed)


@router.get("/kits/{kit_id}/schedule", response_model=ScheduleOut)
async def get_schedule(kit_id: uuid.UUID, user: CurrentUser, db: DbDep) -> ScheduleOut:
    return await service.schedule(db, await service.get_for_user(db, kit_id, user.id))


@router.get("/kits/{kit_id}/export.md")
async def export_kit(kit_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    kit = await service.get_for_user(db, kit_id, user.id)
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", kit.title).strip("-")[:80] or "kit"
    return Response(
        content=await service.export_markdown(db, kit),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.md"',
            "Cache-Control": "private, no-store",
        },
    )


# --------------------------------------------------------------------------- AI proposals (M3b)


def _resources(request: Request) -> Resources:
    res: Resources = request.app.state.resources
    return res


@router.post(
    "/kits/{kit_id}/proposals",
    response_model=proposals.CreateProposalOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_proposal(
    kit_id: uuid.UUID,
    body: proposals.ProposalCreate,
    user: CurrentUser,
    request: Request,
    db: DbDep,
) -> proposals.CreateProposalOut:
    """Ask the AI for changes. Nothing changes until the proposal is approved."""
    p, job = await proposals.create(
        db,
        kit_id=kit_id,
        user_id=user.id,
        body=body,
        ip=client_ip(request),
        proposals_per_hour=request.app.state.settings.proposals_per_hour,
    )
    return proposals.CreateProposalOut(
        proposal=await proposals.to_out(db, p), job=JobOut.model_validate(job)
    )


@router.get("/kits/{kit_id}/proposals", response_model=list[proposals.ProposalOut])
async def list_proposals(
    kit_id: uuid.UUID, user: CurrentUser, db: DbDep
) -> list[proposals.ProposalOut]:
    await service.get_for_user(db, kit_id, user.id)
    return [
        await proposals.to_out(db, p) for p in await proposals.list_for_kit(db, kit_id, user.id)
    ]


@router.get("/proposals/{proposal_id}", response_model=proposals.ProposalOut)
async def get_proposal(
    proposal_id: uuid.UUID, user: CurrentUser, db: DbDep
) -> proposals.ProposalOut:
    return await proposals.to_out(db, await proposals.get_for_user(db, proposal_id, user.id))


@router.post("/proposals/{proposal_id}/approve", response_model=proposals.DecisionOut)
async def approve_proposal(
    proposal_id: uuid.UUID,
    body: proposals.ApproveIn,
    user: CurrentUser,
    request: Request,
    db: DbDep,
) -> proposals.DecisionOut:
    p = await proposals.decide(
        db,
        _resources(request),
        proposal_id=proposal_id,
        user_id=user.id,
        approve=True,
        indexes=body.change_indexes,
        ip=client_ip(request),
    )
    kit = await service.get_for_user(db, p.kit_id, user.id)
    return proposals.DecisionOut(
        proposal=await proposals.to_out(db, p),
        kit=(await ops.kit_out(db, kit)).model_dump(mode="json"),
    )


@router.post("/proposals/{proposal_id}/reject", response_model=proposals.DecisionOut)
async def reject_proposal(
    proposal_id: uuid.UUID, user: CurrentUser, request: Request, db: DbDep
) -> proposals.DecisionOut:
    p = await proposals.decide(
        db,
        _resources(request),
        proposal_id=proposal_id,
        user_id=user.id,
        approve=False,
        indexes=None,
        ip=client_ip(request),
    )
    return proposals.DecisionOut(proposal=await proposals.to_out(db, p))
