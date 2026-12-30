"""Sign in with Google, using Streamlit's built-in OpenID Connect login.

Accounts are matched on Google's permanent user ID, never on email alone, so a
password account registered with someone else's address cannot capture them.
"""
import secrets
import uuid
from contextlib import closing
from datetime import datetime, timedelta

import streamlit as st

import account
from core import auth, db


def configured() -> bool:
    try:
        return "client_id" in st.secrets["auth"]
    except Exception:
        return False


def _find(sub):
    account.load(0)  # makes sure the user_meta table exists
    with closing(db.get_connection(db.DB_PATH_DEFAULT)) as c:
        for row in c.execute("SELECT user_id, data FROM user_meta"):
            if f'"google_sub": "{sub}"' in row["data"]:
                return db.get_user_by_id(row["user_id"])
    return None


def sign_in(info) -> None:
    """Start an app session for a verified Google identity."""
    if not info.get("email_verified") or not info.get("sub"):
        raise auth.AuthError("Google could not verify this email address.")
    user = _find(info["sub"])
    if user is None:
        if db.get_user_by_email(info["email"]):
            raise auth.AuthError("This email already has a password account. Log in with your password.")
        user = auth.register_user(info["email"], secrets.token_urlsafe(32),
                                  (info.get("name") or info["email"])[:150])
        account.save(user.id, {"google_sub": info["sub"]})
    st.session_state.update(
        user_id=user.id, user_email=user.email, session_token=str(uuid.uuid4()),
        session_expires_at=(datetime.now() + timedelta(hours=auth.SESSION_LIFETIME_HOURS)).isoformat())


def login_button() -> None:
    if not configured():
        return
    if st.user.get("is_logged_in"):
        try:
            sign_in(st.user.to_dict())
            st.rerun()
        except auth.AuthError as e:
            st.error(str(e))
            st.button("Use a different Google account", on_click=st.logout)
    else:
        st.button("Continue with Google", on_click=st.login, key="google_login")


def logout() -> None:
    auth.logout_user()
    st.session_state.clear()
    if configured() and st.user.get("is_logged_in"):
        st.logout()
