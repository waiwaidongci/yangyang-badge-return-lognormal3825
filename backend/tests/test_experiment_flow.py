"""End-to-end flow of the prompt-sign experiment against local servers."""
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from src.enums import Role, Verdict


@pytest.fixture()
def users(db):
    from src.models import users as user_model
    from src.security import password_digest

    ids = {}
    with db.connection() as conn:
        for role in Role:
            user_model.insert(conn, role.value, role.value, password_digest("Local-badge-2026!"))
            ids[role.value] = user_model.by_username(conn, role.value)["id"]
    return ids


def _token(user_id):
    from src.security import issue_token

    return {"Authorization": f"Bearer {issue_token(str(user_id))}"}


@pytest.fixture()
def api(db):
    from fastapi.testclient import TestClient

    from src.app import app

    return TestClient(app)


@pytest.fixture()
def run_id(db, users):
    from src.domain.fixture import sample_rows
    from src.models import runs as run_model
    from src.routes.reviews import ReviewInput
    from src.schemas.datasets import DatasetInput
    from src.schemas.runs import RunInput
    from src.services import datasets as dataset_service
    from src.services import publication
    from src.services.compute import process_one

    batch = dataset_service.ingest(DatasetInput(name="flow-batch", rows=sample_rows()), users["analyst"])
    run, _created = run_model.submit(RunInput(dataset_id=batch["id"]), users["analyst"], "flow-run")
    assert process_one()
    publication.decide(run["id"], users["reviewer"], ReviewInput(verdict=Verdict.APPROVE, note="meets the handoff rule"))
    return run["id"]


def _create_experiment(api, analyst_id, run_id, name="sign-trial"):
    response = api.post("/api/experiments", json={"name": name, "run_id": str(run_id)}, headers=_token(analyst_id))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _open(api, analyst_id, experiment_id, key):
    response = api.post(
        f"/api/experiments/{experiment_id}/sessions",
        headers={**_token(analyst_id), "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _close(api, analyst_id, experiment_id, session_id, actual_sign=None):
    body = {} if actual_sign is None else {"actual_sign": actual_sign}
    response = api.post(
        f"/api/experiments/{experiment_id}/sessions/{session_id}/close", json=body, headers=_token(analyst_id),
    )
    assert response.status_code == 200, response.text
    return response.json()


def _outcome(api, analyst_id, experiment_id, session_id, dwell_seconds):
    return api.put(
        f"/api/experiments/{experiment_id}/sessions/{session_id}/outcome",
        json={"dwell_seconds": dwell_seconds}, headers=_token(analyst_id),
    )


def _effect(api, analyst_id, experiment_id):
    response = api.get(f"/api/experiments/{experiment_id}/effect", headers=_token(analyst_id))
    assert response.status_code == 200, response.text
    return response.json()


def test_experiment_requires_an_approved_run(api, users, run_id):
    from src.domain.fixture import sample_rows
    from src.models import runs as run_model
    from src.schemas.datasets import DatasetInput
    from src.schemas.runs import RunInput
    from src.services import datasets as dataset_service

    batch = dataset_service.ingest(DatasetInput(name="pending-batch", rows=sample_rows()), users["analyst"])
    pending, _created = run_model.submit(RunInput(dataset_id=batch["id"]), users["analyst"], "pending-run")
    analyst = _token(users["analyst"])
    response = api.post("/api/experiments", json={"name": "exp-pending", "run_id": str(pending["id"])}, headers=analyst)
    assert response.status_code == 409
    response = api.post("/api/experiments", json={"name": "exp-missing", "run_id": str(uuid4())}, headers=analyst)
    assert response.status_code == 404
    response = api.post("/api/experiments", json={"name": "exp-reader", "run_id": str(run_id)}, headers=_token(users["reader"]))
    assert response.status_code == 403
    assert api.post("/api/experiments", json={"name": "exp-anon", "run_id": str(run_id)}).status_code == 401


def test_full_experiment_flow(api, users, run_id, monkeypatch):
    from src.services import experiments as service

    analyst_id = users["analyst"]
    monkeypatch.setattr(service, "_draw", lambda: 0.0)  # draws the new sign whenever it is free
    experiment_id = _create_experiment(api, analyst_id, run_id)

    again = api.post(
        "/api/experiments", json={"name": "sign-trial", "run_id": str(run_id)}, headers=_token(analyst_id),
    )
    assert again.status_code == 201 and again.json()["id"] == experiment_id

    detail = api.get(f"/api/experiments/{experiment_id}", headers=_token(analyst_id)).json()
    assert detail["allocation_probability"] == 0.5
    assert detail["model"]["review_tail"] > 0
    assert detail["new_sign_holder"] is None

    first = _open(api, analyst_id, experiment_id, "s-1")
    assert first["assigned_sign"] == "new" and first["propensity"] == 0.5 and first["eligible"]

    replay = _open(api, analyst_id, experiment_id, "s-1")
    assert replay["id"] == first["id"]  # a retry reads back the original draw

    second = _open(api, analyst_id, experiment_id, "s-2")
    assert second["assigned_sign"] == "old" and second["propensity"] == 1.0 and not second["eligible"]

    detail = api.get(f"/api/experiments/{experiment_id}", headers=_token(analyst_id)).json()
    assert detail["new_sign_holder"] == first["id"]

    _close(api, analyst_id, experiment_id, first["id"])
    third = _open(api, analyst_id, experiment_id, "s-3")
    assert third["assigned_sign"] == "new" and third["eligible"]

    assert _outcome(api, analyst_id, experiment_id, first["id"], 30).json()["long_dwell"] is False
    assert _outcome(api, analyst_id, experiment_id, third["id"], 35).json()["long_dwell"] is False
    assert _outcome(api, analyst_id, experiment_id, second["id"], 900).json()["long_dwell"] is True
    _close(api, analyst_id, experiment_id, third["id"])  # release the shared new sign

    detail = api.get(f"/api/experiments/{experiment_id}", headers=_token(analyst_id)).json()
    assert 0.5 < detail["allocation_probability"] <= 0.9  # the better sign earns more draws

    monkeypatch.setattr(service, "_draw", lambda: 0.99)  # draws the old sign whenever it is free
    fourth = _open(api, analyst_id, experiment_id, "s-4")
    assert fourth["assigned_sign"] == "old" and fourth["eligible"] and fourth["propensity"] < 1.0
    fifth = _open(api, analyst_id, experiment_id, "s-5")
    assert fifth["assigned_sign"] == "old" and fifth["eligible"]
    assert _outcome(api, analyst_id, experiment_id, fourth["id"], 900).json()["long_dwell"] is True
    assert _outcome(api, analyst_id, experiment_id, fifth["id"], 40).json()["long_dwell"] is False

    report = _effect(api, analyst_id, experiment_id)
    assert report["excluded_sessions"] == 1  # the forced-old session never counts
    assert report["signs"]["new"] == {
        "sessions": 2, "long_dwells": 0, "weight_total": 4.0,
        "adjusted_long_dwell_rate": 0.0, "unadjusted_long_dwell_rate": 0.0,
    }
    old = report["signs"]["old"]
    assert old["sessions"] == 2 and old["long_dwells"] == 1
    expected_old_rate = (1 / fourth["propensity"]) / (1 / fourth["propensity"] + 1 / fifth["propensity"])
    assert old["adjusted_long_dwell_rate"] == pytest.approx(expected_old_rate, abs=1e-6)
    assert report["adjusted_long_dwell_reduction"] == pytest.approx(expected_old_rate, abs=1e-6)

    # A temporary swap is recorded but the effect still follows the original draw.
    _close(api, analyst_id, experiment_id, fourth["id"], actual_sign="new")
    report = _effect(api, analyst_id, experiment_id)
    assert report["swapped_sessions"] == 1
    assert report["signs"]["old"]["sessions"] == 2

    # A late record is backfilled into the effect; the stored draw never changes.
    sixth = _open(api, analyst_id, experiment_id, "s-6")
    _close(api, analyst_id, experiment_id, sixth["id"])
    pending = _effect(api, analyst_id, experiment_id)["pending_outcomes"]
    assert _outcome(api, analyst_id, experiment_id, sixth["id"], 900).json()["long_dwell"] is True
    report = _effect(api, analyst_id, experiment_id)
    assert report["pending_outcomes"] == pending - 1
    assert report["signs"]["old"]["long_dwells"] == 2
    reread = api.get(
        f"/api/experiments/{experiment_id}/sessions/{sixth['id']}", headers=_token(analyst_id),
    ).json()
    assert reread["assigned_sign"] == sixth["assigned_sign"] and reread["propensity"] == sixth["propensity"]


def test_close_and_outcome_are_idempotent(api, users, run_id, monkeypatch):
    from src.services import experiments as service

    analyst_id = users["analyst"]
    monkeypatch.setattr(service, "_draw", lambda: 0.0)
    experiment_id = _create_experiment(api, analyst_id, run_id)
    session = _open(api, analyst_id, experiment_id, "s-1")

    _close(api, analyst_id, experiment_id, session["id"])
    again = _close(api, analyst_id, experiment_id, session["id"])
    assert again["closed_at"] is not None
    filled = _close(api, analyst_id, experiment_id, session["id"], actual_sign="old")
    assert filled["actual_sign"] == "old"  # a swap may still be reported after closing
    conflict = api.post(
        f"/api/experiments/{experiment_id}/sessions/{session['id']}/close",
        json={"actual_sign": "new"}, headers=_token(analyst_id),
    )
    assert conflict.status_code == 409

    assert _outcome(api, analyst_id, experiment_id, session["id"], 900).status_code == 200
    assert _outcome(api, analyst_id, experiment_id, session["id"], 900).status_code == 200
    assert _outcome(api, analyst_id, experiment_id, session["id"], 30).status_code == 409


def test_concurrent_opens_share_one_new_sign(db, users, run_id, monkeypatch):
    from src.schemas.experiments import ExperimentInput
    from src.services import experiments as service

    monkeypatch.setattr(service, "_draw", lambda: 0.0)
    experiment = service.create(ExperimentInput(name="race-trial", run_id=run_id), users["analyst"])
    barrier = threading.Barrier(8)

    def open_one(index):
        barrier.wait()
        return service.open_session(experiment["id"], users["analyst"], f"race-{index}")

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(open_one, range(8)))
    holders = [row for row in results if row["assigned_sign"] == "new"]
    assert len(holders) == 1
    forced = [row for row in results if row["assigned_sign"] == "old"]
    assert len(forced) == 7
    assert all(row["eligible"] is False and row["propensity"] == 1.0 for row in forced)


def test_same_key_retry_never_double_occupies(db, users, run_id, monkeypatch):
    from src.schemas.experiments import ExperimentInput
    from src.services import experiments as service

    monkeypatch.setattr(service, "_draw", lambda: 0.0)
    experiment = service.create(ExperimentInput(name="dup-trial", run_id=run_id), users["analyst"])
    barrier = threading.Barrier(2)

    def open_same(_index):
        barrier.wait()
        return service.open_session(experiment["id"], users["analyst"], "dup-key")

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(open_same, range(2)))
    assert results[0]["id"] == results[1]["id"]
    assert len(service.list_sessions(experiment["id"], 30, 0)) == 1
