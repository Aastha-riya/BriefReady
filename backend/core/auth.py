"""
core/auth.py — Authentication Layer for BriefReady 2.0

Provides user registration, login, logout, session management,
profile updates, and password changes using bcrypt hashing and
Streamlit session state for session tokens.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
import streamlit as st

import core.db as db
from core.db import PersistenceError
from core.schemas import UserRecord

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DB_PATH_DEFAULT = "briefready.db"
SESSION_LIFETIME_HOURS = int(os.environ.get("SESSION_LIFETIME_HOURS", "8"))


# ---------------------------------------------------------------------------
# Custom exception
# ---------------------------------------------------------------------------


class AuthError(Exception):
    """Raised when an authentication or authorisation operation fails."""


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_email(email: str) -> None:
    """Raise AuthError if email is not in the form local@domain."""
    parts = email.split("@")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise AuthError("Invalid email address.")


def _password_bytes(password: str) -> bytes:
    """Return the UTF-8 bytes bcrypt will actually hash.

    bcrypt only considers the first 72 bytes of a password; recent bcrypt
    releases raise ValueError for longer input instead of truncating. The
    auth layer accepts passwords of 8–128 characters, so we truncate to
    bcrypt's limit here (same policy for hashing and verification).
    """
    return password.encode("utf-8")[:72]


def _validate_password_length(password: str) -> None:
    """Raise AuthError if password is not 8–128 characters."""
    if not (8 <= len(password) <= 128):
        raise AuthError("Password must be between 8 and 128 characters.")


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def register_user(
    email: str,
    password: str,
    full_name: str,
    org_name: Optional[str] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> UserRecord:
    """Register a new user and return a UserRecord.

    Validates email and password, hashes the password with bcrypt, and
    persists the user. Raises AuthError for invalid input or duplicate email.
    """
    _validate_email(email)
    _validate_password_length(password)

    password_hash = bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt())

    try:
        return db.create_user(
            email,
            password_hash.decode(),
            full_name,
            org_name,
            db_path,
        )
    except PersistenceError as exc:
        raise AuthError(
            "An account with that email address is already registered."
        ) from exc


def login_user(
    email: str,
    password: str,
    db_path: str = DB_PATH_DEFAULT,
) -> UserRecord:
    """Authenticate and log in a user.

    Sets session state keys: user_id, user_email, session_token,
    session_expires_at. Raises AuthError on invalid credentials.
    """
    try:
        user = db.get_user_by_email(email, db_path)
        if user is None:
            raise AuthError("Invalid email or password")

        hash_str = db._get_user_hash(email, db_path)
        if hash_str is None:
            raise AuthError("Invalid email or password")

        hash_bytes = hash_str.encode()
        if not bcrypt.checkpw(_password_bytes(password), hash_bytes):
            raise AuthError("Invalid email or password")

        st.session_state["user_id"] = user.id
        st.session_state["user_email"] = user.email
        st.session_state["session_token"] = str(uuid.uuid4())
        st.session_state["session_expires_at"] = (
            datetime.now() + timedelta(hours=SESSION_LIFETIME_HOURS)
        ).isoformat()

        return user
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("Invalid email or password") from exc


def logout_user() -> None:
    """Clear all session state keys related to the authenticated session."""
    for key in (
        "user_id",
        "user_email",
        "session_token",
        "session_expires_at",
        "project_id",
        "version_id",
    ):
        st.session_state.pop(key, None)


def get_current_user(db_path: str = DB_PATH_DEFAULT) -> Optional[UserRecord]:
    """Return the currently authenticated UserRecord, or None.

    Returns None if session state is missing, the session has expired,
    or the user no longer exists in the database.
    """
    user_id = st.session_state.get("user_id")
    session_expires_at = st.session_state.get("session_expires_at")

    if user_id is None or session_expires_at is None:
        return None

    try:
        if datetime.fromisoformat(session_expires_at) < datetime.now():
            return None
    except (ValueError, TypeError):
        return None

    user = db.get_user_by_id(user_id, db_path)
    if user is None:
        return None

    return user


def require_auth() -> bool:
    """Ensure a valid authenticated session exists.

    If no valid session is found, clears session state and stops the
    Streamlit execution. Returns True if the session is valid.
    """
    user = get_current_user()
    if user is None:
        logout_user()
        st.stop()
        return False
    return True


def update_profile(
    user_id: int,
    full_name: str,
    email: str,
    org_name: Optional[str] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> UserRecord:
    """Update the user's profile (full_name, email, org_name).

    Validates inputs, updates the DB, and syncs session state email if
    it changed. Raises AuthError for invalid input or duplicate email.
    """
    if not (1 <= len(full_name) <= 150):
        raise AuthError("Full name must be between 1 and 150 characters.")

    _validate_email(email)

    try:
        updated = db.update_user(user_id, full_name, email, org_name, db_path)
    except PersistenceError as exc:
        raise AuthError("That email address is already in use.") from exc

    # Sync session state email if changed
    if st.session_state.get("user_email") != email:
        st.session_state["user_email"] = email

    return updated


def change_password(
    user_id: int,
    current_password: str,
    new_password: str,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Change the user's password.

    Verifies the current password, validates the new one, ensures they
    differ, and updates the stored hash. Raises AuthError on failure.
    """
    hash_str = db._get_user_hash_by_id(user_id, db_path)
    if hash_str is None:
        raise AuthError("Current password is incorrect.")

    hash_bytes = hash_str.encode()
    if not bcrypt.checkpw(_password_bytes(current_password), hash_bytes):
        raise AuthError("Current password is incorrect.")

    _validate_password_length(new_password)

    if new_password == current_password:
        raise AuthError("New password must differ from the current one.")

    new_hash = bcrypt.hashpw(_password_bytes(new_password), bcrypt.gensalt())
    db.update_password(user_id, new_hash.decode(), db_path)
