from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.schemas.experiments import (
    CloseInput, ExperimentDetail, ExperimentInput, ExperimentItem, OutcomeInput, SessionItem,
)
from src.security import current_user, require
from src.services import experiments


router = APIRouter(prefix="/experiments", tags=["Prompt sign experiments"])


@router.post("", response_model=ExperimentItem, status_code=201)
def create(data: ExperimentInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"experiment:{user['id']}", 10):
        raise Problem(429, "experiment_limited", "Experiment quota reached.")
    return experiments.create(data, user["id"])


@router.get("", response_model=list[ExperimentItem])
def list_experiments(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return experiments.list_experiments(limit, offset)


@router.get("/{experiment_id}", response_model=ExperimentDetail)
def detail(experiment_id: UUID, _user=Depends(current_user)):
    return experiments.detail(experiment_id)


@router.post("/{experiment_id}/sessions", response_model=SessionItem, status_code=201)
def open_session(
    experiment_id: UUID,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"open-session:{user['id']}", 60):
        raise Problem(429, "session_limited", "Session quota reached.")
    return experiments.open_session(experiment_id, user["id"], key)


@router.get("/{experiment_id}/sessions", response_model=list[SessionItem])
def list_sessions(
    experiment_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return experiments.list_sessions(experiment_id, limit, offset)


@router.get("/{experiment_id}/sessions/{session_id}", response_model=SessionItem)
def read_session(experiment_id: UUID, session_id: UUID, _user=Depends(current_user)):
    return experiments.read_session(experiment_id, session_id)


@router.post("/{experiment_id}/sessions/{session_id}/close", response_model=SessionItem)
def close_session(
    experiment_id: UUID,
    session_id: UUID,
    data: CloseInput,
    user=Depends(require(Role.ANALYST)),
):
    return experiments.close_session(experiment_id, session_id, user["id"], data.actual_sign)


@router.put("/{experiment_id}/sessions/{session_id}/outcome", response_model=SessionItem)
def record_outcome(
    experiment_id: UUID,
    session_id: UUID,
    data: OutcomeInput,
    user=Depends(require(Role.ANALYST)),
):
    return experiments.record_outcome(experiment_id, session_id, user["id"], data.dwell_seconds)


@router.get("/{experiment_id}/effect")
def effect(experiment_id: UUID, _user=Depends(current_user)):
    return experiments.effect(experiment_id)
