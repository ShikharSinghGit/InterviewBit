"""AI change proposals: API contracts + lifecycle (create → generate → approve/reject).

Approval resumes the paused LangGraph thread with the user's decision. Once a proposal reaches
a terminal state its checkpoint thread is deleted (privacy: the durable record is the
`kit_change_proposals` row, which is covered by account deletion cascades).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

import structlog
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.errors import AppError, ConflictError, NotFoundError
from app.modules.audit import service as audit
from app.modules.jobs import service as jobs
from app.modules.jobs.models import BackgroundJob
from app.modules.jobs.schemas import JobOut
from app.modules.kits import ops as kit_ops
from app.modules.kits.agent import AgentContext, thread_config
from app.modules.kits.models import KitChangeProposal, PrepKit
from app.runtime import Resources

log = structlog.get_logger(__name__)
PROPOSE_KIND = "kit.propose"
TERMINAL = frozenset({"applied", "rejected", "stale", "failed", "no_changes"})

# --------------------------------------------------------------------------- contracts


class ProposalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["request", "regenerate_skill", "more_questions"] = "request"
    request: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
        | None
    ) = None
    kit_skill_id: uuid.UUID | None = None
    topic_id: uuid.UUID | None = None
    instructions: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None
    ) = None

    @model_validator(mode="after")
    def _mode_fields(self) -> ProposalCreate:
        if self.mode == "request" and not self.request:
            raise ValueError("'request' is required")
        if self.mode == "regenerate_skill" and not self.kit_skill_id:
            raise ValueError("'kit_skill_id' is required to regenerate a technology")
        if self.mode == "more_questions" and not self.topic_id:
            raise ValueError("'topic_id' is required to add questions")
        return self


class ChangeImpact(BaseModel):
    topics_added: int
    topics_removed: int
    questions_added: int
    questions_removed: int
    affected_topic_ids: list[str]


class ProposedChange(BaseModel):
    index: int
    action: str
    kind: str
    title: str
    details: list[str]
    reason: str
    impact: ChangeImpact


class ProposalOut(BaseModel):
    id: uuid.UUID
    kit_id: uuid.UUID
    base_version: int
    mode: str
    request: str
    status: str
    is_stale: bool
    understanding: str | None
    message: str | None
    changes: list[ProposedChange]
    applied_indexes: list[int]
    applied_version: int | None
    error: str | None
    job_id: uuid.UUID | None
    created_at: datetime
    decided_at: datetime | None


class CreateProposalOut(BaseModel):
    proposal: ProposalOut
    job: JobOut


class ApproveIn(BaseModel):
    change_indexes: list[int] | None = Field(
        default=None, max_length=50, description="Changes to apply; omit to apply all"
    )


class DecisionOut(BaseModel):
    proposal: ProposalOut
    kit: Any | None = None  # KitOut (kept loose to avoid a schema cycle in OpenAPI)


# --------------------------------------------------------------------------- read


async def to_out(db: AsyncSession, p: KitChangeProposal) -> ProposalOut:
    await db.refresh(p)
    kit = await db.get(PrepKit, p.kit_id)
    stale = p.status == "ready" and (kit is None or kit.current_version != p.base_version)
    return ProposalOut(
        id=p.id,
        kit_id=p.kit_id,
        base_version=p.base_version,
        mode=p.mode,
        request=p.request,
        status=p.status,
        is_stale=stale,
        understanding=p.understanding,
        message=p.message,
        changes=[
            ProposedChange.model_validate({k: v for k, v in c.items() if k != "ops"})
            for c in p.changes
        ],
        applied_indexes=p.applied_indexes,
        applied_version=p.applied_version,
        error=p.error,
        job_id=p.job_id,
        created_at=p.created_at,
        decided_at=p.decided_at,
    )


async def get_for_user(
    db: AsyncSession, proposal_id: uuid.UUID, user_id: uuid.UUID
) -> KitChangeProposal:
    p = await db.scalar(
        select(KitChangeProposal).where(
            KitChangeProposal.id == proposal_id, KitChangeProposal.user_id == user_id
        )
    )
    if p is None:
        raise NotFoundError("Proposal not found")
    return p


async def list_for_kit(
    db: AsyncSession, kit_id: uuid.UUID, user_id: uuid.UUID
) -> list[KitChangeProposal]:
    rows = await db.scalars(
        select(KitChangeProposal)
        .where(KitChangeProposal.kit_id == kit_id, KitChangeProposal.user_id == user_id)
        .order_by(KitChangeProposal.created_at.desc())
        .limit(20)
    )
    return list(rows.all())


# --------------------------------------------------------------------------- create


async def create(
    db: AsyncSession,
    *,
    kit_id: uuid.UUID,
    user_id: uuid.UUID,
    body: ProposalCreate,
    ip: str | None,
    proposals_per_hour: int = 20,
) -> tuple[KitChangeProposal, BackgroundJob]:
    from app.modules.kits.tasks import propose_task  # avoid import cycle

    kit = await db.scalar(select(PrepKit).where(PrepKit.id == kit_id, PrepKit.user_id == user_id))
    if kit is None:
        raise NotFoundError("Preparation kit not found")
    if kit.status not in kit_ops.EDITABLE_STATUSES:
        raise ConflictError(f"This kit can't be changed while it is {kit.status}")
    busy = await db.scalar(
        select(KitChangeProposal.id).where(
            KitChangeProposal.kit_id == kit.id, KitChangeProposal.status == "generating"
        )
    )
    if busy:
        raise ConflictError("The AI is already working on a proposal for this kit")
    await ratelimit.enforce(
        db,
        KitChangeProposal,
        user_id=user_id,
        limit=proposals_per_hour,
        window=timedelta(hours=1),
        what="AI change requests",
    )
    rows = await kit_ops.load_rows(db, kit.id)
    scope: dict[str, Any] = {}
    request = body.request or ""
    if body.mode == "regenerate_skill":
        sk = rows.skills.get(body.kit_skill_id)  # type: ignore[arg-type]
        if sk is None or sk.deleted_at is not None:
            raise NotFoundError("Technology not found in this kit")
        scope = {"kit_skill_id": str(sk.id), "instructions": body.instructions}
        request = request or f"Regenerate the topics for {sk.name}" + (
            f": {body.instructions}" if body.instructions else ""
        )
    elif body.mode == "more_questions":
        t = rows.topics.get(body.topic_id)  # type: ignore[arg-type]
        if t is None or t.deleted_at is not None:
            raise NotFoundError("Topic not found in this kit")
        scope = {"topic_id": str(t.id), "instructions": body.instructions}
        request = request or f"More interview questions for {t.title}" + (
            f": {body.instructions}" if body.instructions else ""
        )
    proposal = KitChangeProposal(
        user_id=user_id,
        kit_id=kit.id,
        base_version=kit.current_version,
        mode=body.mode,
        request=request[:1000],
        scope=scope,
        status="generating",
    )
    db.add(proposal)
    audit.record(
        db, "kit.proposal_requested", user_id=user_id, ip=ip, kit_id=str(kit.id), mode=body.mode
    )
    await db.commit()
    job = await jobs.enqueue(
        db, user_id=user_id, kind=PROPOSE_KIND, task=propose_task, proposal_id=str(proposal.id)
    )
    proposal.job_id = job.id
    await db.commit()
    return proposal, job


# --------------------------------------------------------------------------- decide


async def _delete_thread(resources: Resources, proposal_id: uuid.UUID) -> None:
    try:
        if resources.checkpointer is not None:
            await resources.checkpointer.adelete_thread(str(proposal_id))
    except Exception:  # cleanup must never break the user-facing action
        log.exception("kit.proposal_thread_cleanup_failed", proposal_id=str(proposal_id))


async def decide(
    db: AsyncSession,
    resources: Resources,
    *,
    proposal_id: uuid.UUID,
    user_id: uuid.UUID,
    approve: bool,
    indexes: list[int] | None,
    ip: str | None,
) -> KitChangeProposal:
    p = await get_for_user(db, proposal_id, user_id)
    if p.status != "ready":
        raise ConflictError(f"This proposal is {p.status.replace('_', ' ')} and can't be changed")
    if approve and indexes is not None:
        valid = {c["index"] for c in p.changes}
        if not indexes or not set(indexes) <= valid:
            raise AppError("Choose at least one of the proposed changes")
    kit = await db.get(PrepKit, p.kit_id)
    if approve and (kit is None or kit.current_version != p.base_version):
        p.status = "stale"
        await db.commit()
        await _delete_thread(resources, p.id)
        raise ConflictError(
            "Your kit changed after this proposal was made. Ask again to get an "
            "up-to-date proposal.",
            proposal_status="stale",
        )
    context = AgentContext(
        session_factory=resources.db.session_factory,
        ai=resources.ai,
        user_id=user_id,
        kit_id=p.kit_id,
        ip=ip,
    )
    await resources.kit_agent.ainvoke(
        Command(resume={"action": "approve" if approve else "reject", "indexes": indexes}),
        thread_config(p.id),
        context=context,
    )
    await _delete_thread(resources, p.id)
    await db.refresh(p)
    audit.record(db, f"kit.proposal_{p.status}", user_id=user_id, ip=ip, proposal_id=str(p.id))
    await db.commit()
    if p.status == "failed":
        raise AppError(p.error or "The proposed changes could not be applied")
    if p.status == "stale":
        raise ConflictError(
            "Your kit changed after this proposal was made.", proposal_status="stale"
        )
    return p


async def purge_user_threads(db: AsyncSession, resources: Resources, user_id: uuid.UUID) -> None:
    """Account deletion: remove any agent checkpoints still holding this user's data."""
    ids = (
        await db.scalars(
            select(KitChangeProposal.id).where(
                KitChangeProposal.user_id == user_id,
                KitChangeProposal.status.in_(("generating", "ready")),
            )
        )
    ).all()
    for pid in ids:
        await _delete_thread(resources, pid)
