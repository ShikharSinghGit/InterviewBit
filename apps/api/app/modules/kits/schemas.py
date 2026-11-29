"""Kit API contracts: the operation language + read models."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.jobs.schemas import JobOut

Priority = Literal["high", "medium", "low"]
SkillKind = Literal["technical", "system_design", "behavioral"]
QType = Literal["conceptual", "coding", "system_design", "behavioral", "practical"]
Difficulty = Literal["easy", "medium", "hard"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]

# --------------------------------------------------------------------------- operations
# One language for manual edits (M3a) and AI-proposed changes (M3b). Every op is validated
# twice: shape here (Pydantic), and references/ownership in ops.apply_ops.


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewQuestion(_Op):
    prompt: Prompt
    qtype: QType = "conceptual"
    difficulty: Difficulty = "medium"
    key_points: list[Annotated[str, StringConstraints(max_length=200)]] = Field(
        default_factory=list, max_length=6
    )


class NewTopic(_Op):
    title: Title
    description: LongText | None = None
    priority: Priority = "medium"
    optional: bool = False
    est_minutes: int = Field(default=60, ge=5, le=600)
    questions: list[NewQuestion] = Field(default_factory=list, max_length=10)


class AddSkill(_Op):
    op: Literal["add_skill"]
    name: Name
    priority: Priority = "medium"
    kind: SkillKind = "technical"
    optional: bool = False
    position: int | None = Field(default=None, ge=0)
    rationale: Annotated[str, StringConstraints(max_length=400)] | None = None
    topics: list[NewTopic] = Field(default_factory=list, max_length=12)  # nested content


class SkillPatch(_Op):
    name: Name | None = None
    priority: Priority | None = None
    optional: bool | None = None


class UpdateSkill(_Op):
    op: Literal["update_skill"]
    kit_skill_id: uuid.UUID
    set: SkillPatch


class RemoveSkill(_Op):
    op: Literal["remove_skill"]
    kit_skill_id: uuid.UUID


class MoveSkill(_Op):
    op: Literal["move_skill"]
    kit_skill_id: uuid.UUID
    position: int = Field(ge=0)


class AddTopic(_Op):
    op: Literal["add_topic"]
    kit_skill_id: uuid.UUID
    title: Title
    description: LongText | None = None
    priority: Priority = "medium"
    optional: bool = False
    est_minutes: int = Field(default=60, ge=5, le=600)
    position: int | None = Field(default=None, ge=0)
    questions: list[NewQuestion] = Field(default_factory=list, max_length=10)


class TopicPatch(_Op):
    title: Title | None = None
    description: LongText | None = None
    priority: Priority | None = None
    optional: bool | None = None
    est_minutes: int | None = Field(default=None, ge=5, le=600)
    notes: LongText | None = None


class UpdateTopic(_Op):
    op: Literal["update_topic"]
    topic_id: uuid.UUID
    set: TopicPatch


class RemoveTopic(_Op):
    op: Literal["remove_topic"]
    topic_id: uuid.UUID


class MoveTopic(_Op):
    op: Literal["move_topic"]
    topic_id: uuid.UUID
    position: int = Field(ge=0)
    kit_skill_id: uuid.UUID | None = None  # move to another technology


class AddQuestion(_Op):
    op: Literal["add_question"]
    topic_id: uuid.UUID
    prompt: Prompt
    qtype: QType = "conceptual"
    difficulty: Difficulty = "medium"
    key_points: list[Annotated[str, StringConstraints(max_length=200)]] = Field(
        default_factory=list, max_length=6
    )


class QuestionPatch(_Op):
    prompt: Prompt | None = None
    qtype: QType | None = None
    difficulty: Difficulty | None = None


class UpdateQuestion(_Op):
    op: Literal["update_question"]
    question_id: uuid.UUID
    set: QuestionPatch


class RemoveQuestion(_Op):
    op: Literal["remove_question"]
    question_id: uuid.UUID


class SetDuration(_Op):
    op: Literal["set_duration"]
    days: int = Field(ge=1, le=365)


KitOp = Annotated[
    AddSkill
    | UpdateSkill
    | RemoveSkill
    | MoveSkill
    | AddTopic
    | UpdateTopic
    | RemoveTopic
    | MoveTopic
    | AddQuestion
    | UpdateQuestion
    | RemoveQuestion
    | SetDuration,
    Field(discriminator="op"),
]


class OpsRequest(BaseModel):
    expected_version: int = Field(ge=0)
    ops: list[KitOp] = Field(min_length=1, max_length=50)
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


class VersionedRequest(BaseModel):
    expected_version: int = Field(ge=0)


# --------------------------------------------------------------------------- read models


class QuestionOut(BaseModel):
    id: uuid.UUID
    prompt: str
    qtype: str
    difficulty: str
    key_points: list[str]
    source: str
    position: int


class TopicOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    priority: str
    optional: bool
    est_minutes: int
    notes: str | None
    source: str
    position: int
    questions: list[QuestionOut]


class SkillOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    priority: str
    optional: bool
    rationale: str | None
    source: str
    position: int
    topics: list[TopicOut]


class KitTotals(BaseModel):
    skills: int
    topics: int
    questions: int
    est_minutes: int
    mandatory_minutes: int


class KitSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    status: str
    current_version: int
    approved_version: int | None
    approved_at: datetime | None
    duration_days: int
    error: str | None
    generation_job_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class KitOut(KitSummary):
    target_role: str | None = None
    target_level: str | None = None
    interview_date: date | None = None
    hours_per_week: int | None = None
    skills: list[SkillOut] = Field(default_factory=list)
    totals: KitTotals | None = None
    changed_topic_ids: list[uuid.UUID] = Field(
        default_factory=list, description="Topics whose content changed in the last operation"
    )


class CreateKitOut(BaseModel):
    kit: KitSummary
    job: JobOut


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version_no: int
    author: str
    summary: str
    created_at: datetime
    changed_topic_ids: list[str]


class VersionDetailOut(VersionOut):
    snapshot: dict[str, object]
    change_ops: list[dict[str, object]]
