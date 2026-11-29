from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

TargetLevel = Literal["junior", "mid", "senior", "staff", "principal", "lead", "manager"]


def _clean_list(values: list[str], *, max_len: int) -> list[str]:
    seen: list[str] = []
    for v in values:
        v = v.strip()[:max_len]
        if v and v.lower() not in {s.lower() for s in seen}:
            seen.append(v)
    return seen


class GoalIn(BaseModel):
    """Progressive questionnaire: only role, level and years are required."""

    target_role: str = Field(min_length=1, max_length=120)
    target_level: TargetLevel
    years_experience: int = Field(ge=0, le=50)
    interview_date: date | None = None
    hours_per_week: int | None = Field(default=None, ge=1, le=80)
    target_companies: list[str] = Field(default_factory=list, max_length=10)
    job_description: str | None = Field(default=None, max_length=20_000)
    focus_skills: list[str] = Field(default_factory=list, max_length=20)
    resume_analysis_id: uuid.UUID | None = None

    @field_validator("target_role")
    @classmethod
    def _role(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("target role must not be blank")
        return v

    @field_validator("interview_date")
    @classmethod
    def _date(cls, v: date | None) -> date | None:
        if v is not None and v < datetime.now(UTC).date():
            raise ValueError("interview date cannot be in the past")
        return v

    @field_validator("target_companies")
    @classmethod
    def _companies(cls, v: list[str]) -> list[str]:
        return _clean_list(v, max_len=80)

    @field_validator("focus_skills")
    @classmethod
    def _skills(cls, v: list[str]) -> list[str]:
        return _clean_list(v, max_len=60)

    @field_validator("job_description")
    @classmethod
    def _jd(cls, v: str | None) -> str | None:
        return v.strip() or None if v else None


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    target_role: str
    target_level: str
    years_experience: int
    interview_date: date | None
    hours_per_week: int | None
    target_companies: list[str]
    job_description: str | None
    focus_skills: list[str]
    resume_analysis_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def days_until_interview(self) -> int | None:
        if self.interview_date is None:
            return None
        return (self.interview_date - datetime.now(UTC).date()).days
