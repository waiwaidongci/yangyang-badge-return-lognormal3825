from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.enums import Sign


class ExperimentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    run_id: UUID


class ExperimentItem(BaseModel):
    id: UUID
    name: str
    run_id: UUID
    created_at: datetime


class ExperimentDetail(ExperimentItem):
    model: dict[str, Any]
    new_sign_holder: UUID | None
    allocation_probability: float
    sessions: dict[str, int]


class SessionItem(BaseModel):
    id: UUID
    experiment_id: UUID
    assigned_sign: Sign
    propensity: float
    eligible: bool
    actual_sign: Sign | None
    dwell_seconds: float | None
    long_dwell: bool | None
    opened_at: datetime
    closed_at: datetime | None
    outcome_at: datetime | None


class CloseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actual_sign: Sign | None = None


class OutcomeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    dwell_seconds: float = Field(ge=1, le=3600)
