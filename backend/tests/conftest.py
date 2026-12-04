"""Point the app at local throwaway PostgreSQL/Redis before importing src."""
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("DATABASE_URL", "postgresql://lab@127.0.0.1:55432/labtest")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:56379/1")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-12")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import socket

import pytest


def _listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


_POSTGRES = urlparse(os.environ["DATABASE_URL"])
_REDIS = urlparse(os.environ["REDIS_URL"])
SERVERS_UP = _listening(_POSTGRES.hostname, _POSTGRES.port or 5432) and _listening(
    _REDIS.hostname, _REDIS.port or 6379
)


def _ensure_database():
    import psycopg

    admin, _, name = os.environ["DATABASE_URL"].rpartition("/")
    with psycopg.connect(f"{admin}/postgres", autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone() is None:
            conn.execute(f'CREATE DATABASE "{name}"')


@pytest.fixture(scope="session")
def server_pool():
    if not SERVERS_UP:
        pytest.skip("local PostgreSQL/Redis test servers are not available")
    _ensure_database()
    from src.database import migrate, pool

    pool.open(wait=True)
    migrate()
    yield pool
    pool.close()


@pytest.fixture()
def db(server_pool):
    with server_pool.connection() as conn:
        conn.execute(
            "TRUNCATE experiment_sessions, experiments, reviews, runs, datasets, audit_events, users CASCADE"
        )
    from src.cache import client

    client.flushdb()
    return server_pool
