"""Store sign experiments and their session draws in one place."""
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.errors import Problem


EXPERIMENT_FIELDS = "id, name, run_id, created_at"
SESSION_FIELDS = ("id, experiment_id, request_key, assigned_sign, propensity, eligible, "
                  "actual_sign, dwell_seconds, long_dwell, opened_at, closed_at, outcome_at")


def insert_experiment(conn, name, run_id, model, actor_id):
    created = conn.execute(
        f"INSERT INTO experiments(id,name,run_id,model,created_by) VALUES (%s,%s,%s,%s,%s) "
        f"ON CONFLICT(name) DO NOTHING RETURNING {EXPERIMENT_FIELDS}",
        (uuid4(), name, run_id, Jsonb(model), actor_id),
    ).fetchone()
    if created is not None:
        return created, True
    return conn.execute(f"SELECT {EXPERIMENT_FIELDS} FROM experiments WHERE name=%s", (name,)).fetchone(), False


def require_experiment(conn, experiment_id):
    row = conn.execute("SELECT * FROM experiments WHERE id=%s", (experiment_id,)).fetchone()
    if row is None:
        raise Problem(404, "experiment_missing", "Experiment was not found.")
    return row


def list_experiments(conn, limit, offset):
    return conn.execute(
        f"SELECT {EXPERIMENT_FIELDS} FROM experiments ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def session_by_key(conn, experiment_id, key):
    return conn.execute(
        f"SELECT {SESSION_FIELDS} FROM experiment_sessions WHERE experiment_id=%s AND request_key=%s",
        (experiment_id, key),
    ).fetchone()


def require_session(conn, experiment_id, session_id, lock=False):
    statement = f"SELECT {SESSION_FIELDS} FROM experiment_sessions WHERE id=%s AND experiment_id=%s"
    if lock:
        statement += " FOR UPDATE"
    row = conn.execute(statement, (session_id, experiment_id)).fetchone()
    if row is None:
        raise Problem(404, "session_missing", "Session was not found.")
    return row


def list_sessions(conn, experiment_id, limit, offset):
    return conn.execute(
        f"SELECT {SESSION_FIELDS} FROM experiment_sessions WHERE experiment_id=%s "
        f"ORDER BY opened_at DESC, id DESC LIMIT %s OFFSET %s",
        (experiment_id, limit, offset),
    ).fetchall()


def current_holder(conn, experiment_id):
    return conn.execute(
        f"SELECT {SESSION_FIELDS} FROM experiment_sessions "
        f"WHERE experiment_id=%s AND assigned_sign='new' AND closed_at IS NULL",
        (experiment_id,),
    ).fetchone()


def insert_session(conn, experiment_id, actor_id, key, sign, propensity, eligible):
    return conn.execute(
        f"INSERT INTO experiment_sessions(id,experiment_id,request_key,assigned_sign,propensity,eligible,opened_by) "
        f"VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {SESSION_FIELDS}",
        (uuid4(), experiment_id, key, sign, propensity, eligible, actor_id),
    ).fetchone()


def eligible_outcomes(conn, experiment_id):
    return conn.execute(
        "SELECT assigned_sign, long_dwell FROM experiment_sessions "
        "WHERE experiment_id=%s AND eligible AND long_dwell IS NOT NULL",
        (experiment_id,),
    ).fetchall()


def close_session(conn, session_id, actual_sign):
    return conn.execute(
        f"UPDATE experiment_sessions SET closed_at=now(), actual_sign=COALESCE(%s, actual_sign) "
        f"WHERE id=%s RETURNING {SESSION_FIELDS}",
        (actual_sign, session_id),
    ).fetchone()


def set_actual_sign(conn, session_id, actual_sign):
    return conn.execute(
        f"UPDATE experiment_sessions SET actual_sign=%s WHERE id=%s AND actual_sign IS NULL "
        f"RETURNING {SESSION_FIELDS}",
        (actual_sign, session_id),
    ).fetchone()


def set_outcome(conn, session_id, dwell_seconds, long_dwell):
    return conn.execute(
        f"UPDATE experiment_sessions SET dwell_seconds=%s, long_dwell=%s, outcome_at=now() "
        f"WHERE id=%s RETURNING {SESSION_FIELDS}",
        (dwell_seconds, long_dwell, session_id),
    ).fetchone()


def sessions_for_effect(conn, experiment_id):
    return conn.execute(
        "SELECT assigned_sign, propensity, eligible, actual_sign, long_dwell "
        "FROM experiment_sessions WHERE experiment_id=%s",
        (experiment_id,),
    ).fetchall()


def session_counts(conn, experiment_id):
    return conn.execute(
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE closed_at IS NULL) AS open, "
        "count(*) FILTER (WHERE assigned_sign = 'new') AS assigned_new, "
        "count(*) FILTER (WHERE eligible) AS eligible, "
        "count(*) FILTER (WHERE long_dwell IS NOT NULL) AS with_outcome "
        "FROM experiment_sessions WHERE experiment_id=%s",
        (experiment_id,),
    ).fetchone()
