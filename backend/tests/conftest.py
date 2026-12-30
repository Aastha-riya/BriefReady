"""Real PostgreSQL + PostgREST fixtures. They are skipped unless both variables are set:

TEST_DATABASE_URL  superuser URL of a disposable server, e.g. postgresql://postgres@localhost:5432/postgres
POSTGREST_BIN      path to the postgrest executable
"""
import base64
import hashlib
import hmac
import json
import os
import socket
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[2]
SECRET = "test-only-secret-that-is-at-least-32-characters"


def apply_schema(url: str) -> None:
    import psycopg
    files = [Path(__file__).parent / "supabase_stub.sql", *sorted((ROOT / "supabase/migrations").glob("*.sql"))]
    with psycopg.connect(url, autocommit=True) as db:
        for f in files:
            db.execute(f.read_text())


@pytest.fixture(scope="session")
def new_database():
    """Factory: create an empty database with the schema applied, return its URL."""
    admin = os.getenv("TEST_DATABASE_URL")
    if not admin:
        pytest.skip("TEST_DATABASE_URL is not set")
    import psycopg
    made = []

    def make():
        name = f"br_test_{uuid.uuid4().hex[:10]}"
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute(f"create database {name}")
        made.append(name)
        url = admin.rsplit("/", 1)[0] + "/" + name
        apply_schema(url)
        return url

    yield make
    with psycopg.connect(admin, autocommit=True) as db:
        for name in made:
            db.execute(f"drop database if exists {name} with (force)")


def token(sub: str) -> str:
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=")
    body = part({"alg": "HS256", "typ": "JWT"}) + b"." + part(
        {"sub": sub, "role": "authenticated", "exp": int(time.time()) + 3600})
    sig = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).rstrip(b"=")
    return (body + b"." + sig).decode()


@pytest.fixture(scope="session")
def rest(new_database):
    """(database URL, PostgREST base URL)."""
    binary = os.getenv("POSTGREST_BIN")
    if not binary:
        pytest.skip("POSTGREST_BIN is not set")
    url = new_database()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        **os.environ, "PGRST_DB_URI": url, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "anon",
        "PGRST_JWT_SECRET": SECRET, "PGRST_SERVER_PORT": str(port)})
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    else:
        server.kill()
        pytest.fail("PostgREST did not start")
    yield url, base
    server.terminate()
    server.wait()
