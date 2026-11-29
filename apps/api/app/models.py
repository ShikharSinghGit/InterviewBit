"""Imports every ORM model so `Base.metadata` is complete (used by Alembic, tests and the worker,
which never imports the HTTP routers)."""

from app.ai.models import AIRun
from app.core.db import Base
from app.modules.audit.models import AuditLog
from app.modules.auth.models import LoginAttempt, UserSession
from app.modules.goals.models import TargetGoal
from app.modules.jobs.models import BackgroundJob
from app.modules.kits.models import (
    KitChangeProposal,
    KitQuestion,
    KitSkill,
    KitTopic,
    KitVersion,
    PrepKit,
)
from app.modules.resumes.models import CandidateSkill, Resume, ResumeAnalysis, Skill
from app.modules.users.models import User

__all__ = [
    "AIRun",
    "AuditLog",
    "BackgroundJob",
    "Base",
    "CandidateSkill",
    "KitChangeProposal",
    "KitQuestion",
    "KitSkill",
    "KitTopic",
    "KitVersion",
    "LoginAttempt",
    "PrepKit",
    "Resume",
    "ResumeAnalysis",
    "Skill",
    "TargetGoal",
    "User",
    "UserSession",
]
