"""Imports every ORM model so `Base.metadata` is complete (used by Alembic & tests)."""

from app.ai.models import AIRun
from app.core.db import Base
from app.modules.audit.models import AuditLog
from app.modules.auth.models import LoginAttempt, UserSession
from app.modules.goals.models import TargetGoal
from app.modules.jobs.models import BackgroundJob
from app.modules.resumes.models import CandidateSkill, Resume, ResumeAnalysis, Skill
from app.modules.users.models import User

__all__ = [
    "AIRun",
    "AuditLog",
    "BackgroundJob",
    "Base",
    "CandidateSkill",
    "LoginAttempt",
    "Resume",
    "ResumeAnalysis",
    "Skill",
    "TargetGoal",
    "User",
    "UserSession",
]
