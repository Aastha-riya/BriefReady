"""
Full auth-layer integration test — Task 26 checkpoint.

Feature: briefready-2.0, Task 26: full auth integration checkpoint
Validates: Requirements 25.1–25.9, 26.1–26.7, 32.1–32.6

Exercises register/login/logout/change_password end to end against a
temporary database, plus per-user project isolation between two accounts,
mirroring the Auth Layer and Persistence Layer sections of design.md.
"""

import os
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import bcrypt
import pytest

import core.auth as auth
from core.auth import AuthError
from core.db import create_project, init_db, list_projects
from core.schemas import UserRecord

AUTH_SESSION_KEYS = (
    "user_id",
    "user_email",
    "session_token",
    "session_expires_at",
    "project_id",
    "version_id",
)


# ---------------------------------------------------------------------------
# Helpers (same conventions as tests/test_auth_properties.py)
# ---------------------------------------------------------------------------


def _make_db() -> str:
    """Create a fresh temporary SQLite database and return its path.

    A temp file (not ":memory:") is used because core/db.py opens a new
    connection per operation; sqlite3 ":memory:" would hand each call a
    distinct empty database. All auth/db calls therefore share this file.
    """
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    init_db(path)
    return path


def _cleanup(db_path: str) -> None:
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(db_path + suffix)
        except OSError:
            pass


def _fake_st() -> SimpleNamespace:
    """Return a stand-in for the streamlit module as used by core.auth."""
    state: dict = {}
    return SimpleNamespace(session_state=state)


def _stored_hash_by_email(db_path: str, email: str) -> str:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        assert row is not None
        return row["password_hash"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Integration test — Task 26 checkpoint
# ---------------------------------------------------------------------------


def test_full_auth_integration_checkpoint() -> None:
    """
    # Feature: briefready-2.0, Task 26: full auth integration checkpoint
    **Validates: Requirements 25.1–25.9, 26.1–26.7, 32.1–32.6**

    End-to-end walk through the auth layer against a temporary DB:
    registration, duplicate rejection, login success/failure, per-user
    project isolation, logout clearing session state, and password change
    verified directly against the stored bcrypt hash.
    """
    db = _make_db()
    try:
        email = "checkpoint-a@example.com"
        password = "password123"

        # 1–2. Registration returns a UserRecord.
        user_a = auth.register_user(
            email, password, "User A", org_name="Org A", db_path=db
        )
        assert isinstance(user_a, UserRecord)
        assert user_a.email == email
        assert user_a.full_name == "User A"
        assert user_a.org_name == "Org A"

        # 3. Duplicate email registration raises AuthError.
        with pytest.raises(AuthError):
            auth.register_user(
                email, "password456", "User A Again", db_path=db
            )

        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            # 4. Login with correct credentials sets session state keys.
            logged_in = auth.login_user(email, password, db_path=db)
            assert logged_in.id == user_a.id
            assert fake.session_state["user_id"] == user_a.id
            assert fake.session_state["user_email"] == email
            assert isinstance(fake.session_state["session_token"], str)
            assert fake.session_state["session_token"]
            assert "session_expires_at" in fake.session_state

            # 5. Login with a wrong password raises AuthError.
            with pytest.raises(AuthError):
                auth.login_user(email, "totally-wrong", db_path=db)

        # 6. Project scoped to user A is invisible to user B.
        project = create_project(
            "A's Private Project", user_id=user_a.id, db_path=db
        )
        assert project.id is not None

        user_b = auth.register_user(
            "checkpoint-b@example.com", "password456", "User B", db_path=db
        )
        assert user_b.id != user_a.id

        projects_b = list_projects(user_id=user_b.id, db_path=db)
        assert projects_b == [], (
            "list_projects(user_id=B.id) leaked user A's project: "
            f"{[p.name for p in projects_b]}"
        )

        projects_a = list_projects(user_id=user_a.id, db_path=db)
        assert [p.id for p in projects_a] == [project.id]

        with patch("core.auth.st", new=fake):
            # 7. Logout clears every auth session state key.
            auth.logout_user()
            for key in AUTH_SESSION_KEYS:
                assert key not in fake.session_state, (
                    f"logout_user() left {key!r} in session state"
                )

        # 8. change_password() with the correct current password updates the
        #    stored hash, which verifies against the new password only.
        new_password = "password789"
        with patch("core.auth.st", new=_fake_st()):
            auth.change_password(
                user_a.id, password, new_password, db_path=db
            )

        stored_hash = _stored_hash_by_email(db, email).encode()
        assert bcrypt.checkpw(
            auth._password_bytes(new_password), stored_hash
        ), "stored hash does not verify against the new password"
        assert not bcrypt.checkpw(
            auth._password_bytes(password), stored_hash
        ), "stored hash still verifies against the old password"

        # The new credential logs in; the old one no longer does.
        with patch("core.auth.st", new=fake):
            fake.session_state.clear()
            with pytest.raises(AuthError):
                auth.login_user(email, password, db_path=db)
            assert (
                auth.login_user(email, new_password, db_path=db).id
                == user_a.id
            )
    finally:
        _cleanup(db)
