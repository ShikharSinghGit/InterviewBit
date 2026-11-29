"""Plan definitions loaded from config/plans.yaml (version-controlled)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.plans.features import FEATURES

Window = Literal["minute", "hour", "day", "month"]
WINDOWS: tuple[Window, ...] = ("minute", "hour", "day", "month")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    description: str = ""
    quotas: dict[str, dict[Window, int]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _known_features(self) -> Plan:
        unknown = set(self.quotas) - set(FEATURES)
        if unknown:
            raise ValueError(f"Unknown quota feature(s): {sorted(unknown)}")
        for feature, limits in self.quotas.items():
            if any(v < 0 for v in limits.values()):
                raise ValueError(f"Negative limit for {feature}")
        return self


class PlansConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int
    default_plan: str
    plans: dict[str, Plan]

    @model_validator(mode="after")
    def _default_exists(self) -> PlansConfig:
        if self.default_plan not in self.plans:
            raise ValueError(f"default_plan {self.default_plan!r} is not defined")
        return self

    def plan(self, plan_id: str) -> tuple[str, Plan]:
        """Resolve a stored plan id; unknown ids (plan removed from config) use the default."""
        if plan_id in self.plans:
            return plan_id, self.plans[plan_id]
        return self.default_plan, self.plans[self.default_plan]


def load_plans(path: Path) -> PlansConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return PlansConfig.model_validate(raw)


_current: PlansConfig | None = None


def current(path: Path | None = None) -> PlansConfig:
    """Process-wide plans (loaded once). Tests replace it with `use(...)`."""
    global _current
    if _current is None:
        from app.core.config import get_settings

        _current = load_plans(path or get_settings().plans_path)
    return _current


def use(config: PlansConfig | None) -> None:
    global _current
    _current = config
