"""Imports every ORM model so `Base.metadata` is complete (used by Alembic, tests and the worker,
which never imports the HTTP routers)."""

from app.ai.models import AIRun
from app.core.db import Base
from app.modules.ai_prefs.models import UserAIPreferences
from app.modules.audit.models import AuditLog
from app.modules.auth.models import LoginAttempt, UserSession
from app.modules.goals.models import TargetGoal
from app.modules.interviews.models import InterviewSession, SessionTurn, VoiceClip
from app.modules.jobs.models import BackgroundJob
from app.modules.kits.models import (
    KitChangeProposal,
    KitQuestion,
    KitSkill,
    KitTopic,
    KitVersion,
    PrepKit,
)
from app.modules.mentor.models import MentorAttachment, MentorConversation, MentorMessage
from app.modules.plans.models import QuotaOverride, UsageEvent
from app.modules.practice.models import Attempt, Evaluation
from app.modules.progress.models import ReadinessReport
from app.modules.resumes.models import CandidateSkill, Resume, ResumeAnalysis, Skill
from app.modules.users.models import User
from app.modules.visuals.models import GeneratedImage

__all__ = [
    "AIRun",
    "Attempt",
    "AuditLog",
    "BackgroundJob",
    "Base",
    "CandidateSkill",
    "Evaluation",
    "GeneratedImage",
    "InterviewSession",
    "KitChangeProposal",
    "KitQuestion",
    "KitSkill",
    "KitTopic",
    "KitVersion",
    "LoginAttempt",
    "MentorAttachment",
    "MentorConversation",
    "MentorMessage",
    "PrepKit",
    "QuotaOverride",
    "ReadinessReport",
    "Resume",
    "ResumeAnalysis",
    "SessionTurn",
    "Skill",
    "TargetGoal",
    "UsageEvent",
    "User",
    "UserAIPreferences",
    "UserSession",
    "VoiceClip",
]
