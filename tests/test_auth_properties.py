"""
Property-based tests for core/auth.py — Auth Layer.

Property 32: bcrypt password hash round-trip
  Validates: Requirements 25.1, 25.3, 28.7

Property 33: Duplicate email registration rejected
  Validates: Requirements 25.2

Property 37: Session expiry clears state
  Validates: Requirements 32.1, 32.4

Property 38: Profile update email uniqueness
  Validates: Requirements 27.3
"""

import os
import sqlite3
import tempfile
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import bcrypt
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import core.auth as auth
from core.auth import AuthError
from core.db import init_db


# ---------------------------------------------------------------------------
# Shared helpers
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
    """Return a stand-in for the streamlit module as used by core.auth.

    session_state is a plain dict supporting get/set/pop, and stop() records
    that it was invoked so require_auth() can be exercised under pytest.
    """
    state: dict = {}
    return SimpleNamespace(
        session_state=state,
        stop=lambda: state.setdefault("__stopped__", True),
    )


def _count_users_by_email(db_path: str, email: str) -> int:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE email = ?", (email,)
        ).fetchone()
        return row["cnt"]
    finally:
        conn.close()


def _get_user_email_by_id(db_path: str, user_id: int) -> str:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return row["email"]
    finally:
        conn.close()


# Password strings of 8–128 chars. Surrogates and NUL are excluded so the
# text is UTF-8 encodable; the auth layer truncates to bcrypt's 72-byte
# input limit before hashing, matching bcrypt 5.x behaviour.
_auth_password = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs",),
        blacklist_characters="\x00",
    ),
    min_size=8,
    max_size=128,
)

_email_nonce = st.integers(min_value=0, max_value=10**9)


# ---------------------------------------------------------------------------
# Property 32: bcrypt password hash round-trip
# Feature: briefready-2.0, Property 32: bcrypt password hash round-trip
# Validates: Requirements 25.1, 25.3, 28.7
# ---------------------------------------------------------------------------


@given(password=_auth_password)
@settings(max_examples=10, deadline=None)
def test_bcrypt_password_hash_round_trip(password: str) -> None:
    """
    **Validates: Requirements 25.1, 25.3, 28.7**

    # Feature: briefready-2.0, Property 32: bcrypt password hash round-trip

    For any valid password (8–128 chars), hashing then verifying with the
    same password succeeds, and verifying any differing password fails.
    Hashing uses the same 72-byte truncation as core.auth.
    """
    pw_bytes = auth._password_bytes(password)

    hash_bytes = bcrypt.hashpw(pw_bytes, bcrypt.gensalt())

    assert bcrypt.checkpw(pw_bytes, hash_bytes) is True

    # A differing string that differs within the bytes bcrypt considers:
    # mutate the first character so the difference survives truncation.
    different = ("!" if password[0] != "!" else "?") + password[1:]
    assert different != password
    assert bcrypt.checkpw(auth._password_bytes(different), hash_bytes) is False


def test_register_login_round_trip_long_password() -> None:
    """
    Unit example for Requirements 25.1 / 28.7: a 128-character password
    (longer than bcrypt's 72-byte input limit) registers, logs in, and
    fails login with the wrong password.
    """
    db = _make_db()
    try:
        email = "longpw@example.com"
        password = "p" * 128
        auth.register_user(email, password, "Long Pw", db_path=db)

        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            user = auth.login_user(email, password, db_path=db)
            assert user.email == email
            assert fake.session_state["user_id"] == user.id
            assert fake.session_state["user_email"] == email
            assert isinstance(fake.session_state["session_token"], str)
            assert "session_expires_at" in fake.session_state

            with pytest.raises(AuthError):
                auth.login_user(email, "wrong-password", db_path=db)
    finally:
        _cleanup(db)


# ---------------------------------------------------------------------------
# Property 33: Duplicate email registration rejected
# Feature: briefready-2.0, Property 33: Duplicate email registration rejected
# Validates: Requirements 25.2
# ---------------------------------------------------------------------------


@given(nonce=_email_nonce)
@settings(max_examples=10, deadline=None)
def test_duplicate_email_registration_rejected(nonce: int) -> None:
    """
    **Validates: Requirements 25.2**

    # Feature: briefready-2.0, Property 33: Duplicate email registration rejected

    A second register_user() call with an already-registered email raises
    AuthError, and the users table still holds exactly one row for that
    email (the original registration is neither duplicated nor removed).
    """
    db = _make_db()
    try:
        email = f"dup-{nonce}@example.com"

        record = auth.register_user(
            email, "password123", "First User", db_path=db
        )
        assert record.email == email

        with pytest.raises(AuthError):
            auth.register_user(
                email, "password456", "Second User", db_path=db
            )

        assert _count_users_by_email(db, email) == 1
    finally:
        _cleanup(db)


def test_register_user_rejects_invalid_input() -> None:
    """Unit examples for email/password validation in register_user()."""
    db = _make_db()
    try:
        for bad_email in ("", "no-at-sign", "@nodomain", "nolocal@", "a@b@c"):
            with pytest.raises(AuthError):
                auth.register_user(
                    bad_email, "password123", "Bad Email", db_path=db
                )

        with pytest.raises(AuthError):
            auth.register_user(
                "short@example.com", "short", "Short Pw", db_path=db
            )
        with pytest.raises(AuthError):
            auth.register_user(
                "long@example.com", "x" * 129, "Long Pw", db_path=db
            )

        # Nothing was persisted by the rejected attempts.
        assert _count_users_by_email(db, "short@example.com") == 0
    finally:
        _cleanup(db)


def test_login_user_rejects_unknown_email() -> None:
    """Unit example: login with an unregistered email raises AuthError."""
    db = _make_db()
    try:
        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            with pytest.raises(AuthError):
                auth.login_user(
                    "ghost@example.com", "password123", db_path=db
                )
        assert "user_id" not in fake.session_state
    finally:
        _cleanup(db)


# ---------------------------------------------------------------------------
# Property 37: Session expiry clears state
# Feature: briefready-2.0, Property 37: Session expiry clears state
# Validates: Requirements 32.1, 32.4
# ---------------------------------------------------------------------------


@given(nonce=_email_nonce)
@settings(max_examples=10, deadline=None)
def test_session_expiry_clears_state(nonce: int) -> None:
    """
    **Validates: Requirements 32.1, 32.4**

    # Feature: briefready-2.0, Property 37: Session expiry clears state

    After login, setting session_expires_at one second in the past makes
    get_current_user() return None; require_auth() then does not return
    True (it clears session state and calls st.stop()).
    """
    db = _make_db()
    try:
        email = f"expire-{nonce}@example.com"
        password = "password123"
        auth.register_user(email, password, "Expiring User", db_path=db)

        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            user = auth.login_user(email, password, db_path=db)
            assert fake.session_state["user_id"] == user.id

            # Expire the session one second in the past.
            fake.session_state["session_expires_at"] = (
                datetime.now() - timedelta(seconds=1)
            ).isoformat()

            assert auth.get_current_user(db_path=db) is None

            assert auth.require_auth() is not True
            assert fake.session_state.get("__stopped__") is True

            for key in (
                "user_id",
                "user_email",
                "session_token",
                "session_expires_at",
                "project_id",
                "version_id",
            ):
                assert key not in fake.session_state, (
                    f"logout_user() left {key!r} in session state after expiry"
                )
    finally:
        _cleanup(db)


# ---------------------------------------------------------------------------
# Property 38: Profile update email uniqueness
# Feature: briefready-2.0, Property 38: Profile update email uniqueness
# Validates: Requirements 27.3
# ---------------------------------------------------------------------------


@given(nonce=_email_nonce)
@settings(max_examples=10, deadline=None)
def test_profile_update_email_uniqueness(nonce: int) -> None:
    """
    **Validates: Requirements 27.3**

    # Feature: briefready-2.0, Property 38: Profile update email uniqueness

    update_profile() for user A with user B's email raises AuthError and
    leaves A's stored email unchanged.
    """
    db = _make_db()
    try:
        a_email = f"alice-{nonce}@example.com"
        b_email = f"bob-{nonce}@example.com"

        user_a = auth.register_user(
            a_email, "password123", "Alice Original", db_path=db
        )
        user_b = auth.register_user(
            b_email, "password123", "Bob Other", db_path=db
        )

        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            with pytest.raises(AuthError):
                auth.update_profile(
                    user_a.id,
                    full_name="Alice",
                    email=user_b.email,
                    db_path=db,
                )

        assert _get_user_email_by_id(db, user_a.id) == a_email
        assert _get_user_email_by_id(db, user_b.id) == b_email
        assert _count_users_by_email(db, a_email) == 1
        assert _count_users_by_email(db, b_email) == 1
    finally:
        _cleanup(db)


def test_update_profile_success_syncs_session_email() -> None:
    """
    Unit example for Requirement 27.3: a valid profile update persists the
    new email and syncs session state's user_email.
    """
    db = _make_db()
    try:
        user = auth.register_user(
            "carol@example.com", "password123", "Carol", db_path=db
        )
        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            fake.session_state["user_email"] = user.email
            updated = auth.update_profile(
                user.id,
                full_name="Carol Renamed",
                email="carol.new@example.com",
                org_name="Acme",
                db_path=db,
            )
            assert updated.email == "carol.new@example.com"
            assert fake.session_state["user_email"] == "carol.new@example.com"

        assert (
            _get_user_email_by_id(db, user.id) == "carol.new@example.com"
        )
    finally:
        _cleanup(db)


def test_update_profile_rejects_invalid_input() -> None:
    """Unit examples: full_name and email validation in update_profile()."""
    db = _make_db()
    try:
        user = auth.register_user(
            "dave@example.com", "password123", "Dave", db_path=db
        )
        with pytest.raises(AuthError):
            auth.update_profile(
                user.id, full_name="", email="dave@example.com", db_path=db
            )
        with pytest.raises(AuthError):
            auth.update_profile(
                user.id,
                full_name="D" * 151,
                email="dave@example.com",
                db_path=db,
            )
        with pytest.raises(AuthError):
            auth.update_profile(
                user.id, full_name="Dave", email="not-an-email", db_path=db
            )
    finally:
        _cleanup(db)


def test_change_password_verifies_and_updates() -> None:
    """
    Unit example for Requirements 28.x: change_password() rejects a wrong
    current password and a reused new password, and a successful change
    makes the new password the only working credential.
    """
    db = _make_db()
    try:
        email = "eve@example.com"
        old_pw = "password123"
        new_pw = "password456"
        user = auth.register_user(email, old_pw, "Eve", db_path=db)

        with pytest.raises(AuthError):
            auth.change_password(user.id, "wrong-password", new_pw, db_path=db)

        with pytest.raises(AuthError):
            auth.change_password(user.id, old_pw, old_pw, db_path=db)

        with pytest.raises(AuthError):
            auth.change_password(user.id, old_pw, "short", db_path=db)

        auth.change_password(user.id, old_pw, new_pw, db_path=db)

        fake = _fake_st()
        with patch("core.auth.st", new=fake):
            with pytest.raises(AuthError):
                auth.login_user(email, old_pw, db_path=db)
            assert auth.login_user(email, new_pw, db_path=db).id == user.id
    finally:
        _cleanup(db)
