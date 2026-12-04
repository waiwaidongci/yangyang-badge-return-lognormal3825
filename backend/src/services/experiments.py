"""Run prompt-sign experiments pinned to one approved duration model."""
import secrets

from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import signs
from src.enums import RunState, Sign, Verdict
from src.errors import Problem
from src.models import audit, experiments, runs


def create(data, actor_id):
    with pool.connection() as conn:
        run = runs.require_run(conn, data.run_id)
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "An experiment requires a successful run.")
        review = runs.fetch_review(conn, data.run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "model_not_approved", "An experiment requires an approved run.")
        try:
            model = signs.pin_model(run["report"])
        except ValueError as error:
            raise Problem(409, "model_unusable", str(error)) from None
        item, created = experiments.insert_experiment(conn, data.name, run["id"], model, actor_id)
        if not created and item["run_id"] != run["id"]:
            raise Problem(409, "experiment_name_conflict", "That name already identifies a different experiment.")
        if created:
            audit.record(conn, actor_id, "experiment.created", item["id"], {"name": data.name, "run_id": str(run["id"])})
        return item


def _draw():
    return secrets.randbelow(2**53) / 2**53


def _insert_draw(conn, experiment_id, actor_id, key, sign, propensity, eligible):
    try:
        with conn.transaction():
            row = experiments.insert_session(conn, experiment_id, actor_id, key, sign, propensity, eligible)
        return row, True
    except UniqueViolation as error:
        if error.diag.constraint_name == "session_request_key":
            # A concurrent retry with the same key already stored the original draw.
            return experiments.session_by_key(conn, experiment_id, key), False
        if error.diag.constraint_name == "experiment_new_sign_holder":
            return None, None
        raise


def open_session(experiment_id, actor_id, key):
    with pool.connection() as conn:
        experiments.require_experiment(conn, experiment_id)
        if key is not None:
            existing = experiments.session_by_key(conn, experiment_id, key)
            if existing is not None:
                return existing
        row = None
        if experiments.current_holder(conn, experiment_id) is None:
            outcomes = [
                (entry["assigned_sign"], entry["long_dwell"])
                for entry in experiments.eligible_outcomes(conn, experiment_id)
            ]
            probability = signs.allocation_probability(outcomes)
            if _draw() < probability:
                row, created = _insert_draw(conn, experiment_id, actor_id, key, Sign.NEW, probability, True)
            else:
                row, created = _insert_draw(conn, experiment_id, actor_id, key, Sign.OLD, round(1.0 - probability, 6), True)
            if created is False:
                return row
        if row is None:
            # The shared new sign is occupied until that session closes; open with the old sign.
            row, created = _insert_draw(conn, experiment_id, actor_id, key, Sign.OLD, 1.0, False)
            if created is False:
                return row
        audit.record(conn, actor_id, "experiment_session.opened", row["id"], {
            "assigned_sign": row["assigned_sign"], "propensity": row["propensity"], "eligible": row["eligible"],
        })
        return row


def close_session(experiment_id, session_id, actor_id, actual_sign):
    with pool.connection() as conn:
        experiments.require_experiment(conn, experiment_id)
        session = experiments.require_session(conn, experiment_id, session_id, lock=True)
        if session["closed_at"] is not None:
            if actual_sign is not None and session["actual_sign"] is None:
                return experiments.set_actual_sign(conn, session_id, actual_sign)
            if actual_sign is not None and session["actual_sign"] != actual_sign:
                raise Problem(409, "close_conflict", "Session already closed with a different reported sign.")
            return session
        session = experiments.close_session(conn, session_id, actual_sign)
        audit.record(conn, actor_id, "experiment_session.closed", session_id, {"actual_sign": actual_sign})
        return session


def record_outcome(experiment_id, session_id, actor_id, dwell_seconds):
    with pool.connection() as conn:
        experiment = experiments.require_experiment(conn, experiment_id)
        session = experiments.require_session(conn, experiment_id, session_id, lock=True)
        if session["dwell_seconds"] is not None:
            if session["dwell_seconds"] == dwell_seconds:
                return session
            raise Problem(409, "outcome_conflict", "A different dwell record already exists for this session.")
        verdict = signs.classify(experiment["model"], dwell_seconds)
        session = experiments.set_outcome(conn, session_id, dwell_seconds, verdict["long_dwell"])
        audit.record(conn, actor_id, "experiment_session.outcome_recorded", session_id, {
            "dwell_seconds": dwell_seconds, "long_dwell": verdict["long_dwell"],
        })
        return session


def list_experiments(limit, offset):
    with pool.connection() as conn:
        return experiments.list_experiments(conn, limit, offset)


def detail(experiment_id):
    with pool.connection() as conn:
        experiment = experiments.require_experiment(conn, experiment_id)
        holder = experiments.current_holder(conn, experiment_id)
        outcomes = [
            (entry["assigned_sign"], entry["long_dwell"])
            for entry in experiments.eligible_outcomes(conn, experiment_id)
        ]
        counts = experiments.session_counts(conn, experiment_id)
    return {
        "id": experiment["id"], "name": experiment["name"], "run_id": experiment["run_id"],
        "created_at": experiment["created_at"], "model": experiment["model"],
        "new_sign_holder": holder["id"] if holder else None,
        "allocation_probability": signs.allocation_probability(outcomes),
        "sessions": counts,
    }


def list_sessions(experiment_id, limit, offset):
    with pool.connection() as conn:
        experiments.require_experiment(conn, experiment_id)
        return experiments.list_sessions(conn, experiment_id, limit, offset)


def read_session(experiment_id, session_id):
    with pool.connection() as conn:
        experiments.require_experiment(conn, experiment_id)
        return experiments.require_session(conn, experiment_id, session_id)


def effect(experiment_id):
    with pool.connection() as conn:
        experiment = experiments.require_experiment(conn, experiment_id)
        rows = experiments.sessions_for_effect(conn, experiment_id)
    return {"experiment_id": experiment["id"], "run_id": experiment["run_id"], **signs.effect(rows)}
