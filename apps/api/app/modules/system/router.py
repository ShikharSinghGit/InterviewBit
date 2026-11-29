from __future__ import annotations

from fastapi import APIRouter, status
from pydantic import BaseModel
from sqlalchemy import text

from app.ai.types import ProviderHealth
from app.core.deps import AIDep, DbDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.jobs import service as jobs
from app.modules.jobs.schemas import JobOut
from app.modules.jobs.tasks import SYSTEM_CHECK_KIND, ai_system_check

router = APIRouter(tags=["system"])


class HealthOut(BaseModel):
    status: str
    database: bool


class PurposeOut(BaseModel):
    purpose: str
    chain: list[str]


class AIHealthOut(BaseModel):
    providers: list[ProviderHealth]
    purposes: list[PurposeOut]


@router.get("/health", response_model=HealthOut)
async def health(db: DbDep) -> HealthOut:
    """Public liveness probe. Reveals nothing sensitive."""
    try:
        await db.execute(text("SELECT 1"))
        return HealthOut(status="ok", database=True)
    except Exception:
        return HealthOut(status="degraded", database=False)


@router.get("/ai/health", response_model=AIHealthOut)
async def ai_health(_: CurrentUser, ai: AIDep) -> AIHealthOut:
    return AIHealthOut(
        providers=await ai.health(),
        purposes=[
            PurposeOut(purpose=name, chain=[str(r) for r in cfg.chain])
            for name, cfg in ai.config.purposes.items()
        ],
    )


@router.post("/system/ai-check", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def start_ai_check(user: CurrentUser, db: DbDep) -> JobOut:
    """Queue an end-to-end AI check: API → queue → worker → Ollama → validated JSON → DB."""
    job = await jobs.enqueue(db, user_id=user.id, kind=SYSTEM_CHECK_KIND, task=ai_system_check)
    return JobOut.model_validate(job)
