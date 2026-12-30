from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.pipeline import check_evidence
from core.schemas import UserRecord
from test_core import make, SRC

APP = str(Path(__file__).parents[1] / "app.py")

USER = UserRecord(
    id=1,
    email="analyst@example.com",
    full_name="Analyst",
    org_name=None,
    created_at="2024-01-01T00:00:00",
    updated_at="2024-01-01T00:00:00",
)


@pytest.fixture
def authed(monkeypatch):
    """Make app.py treat the AppTest session as authenticated."""
    monkeypatch.setattr("core.auth.get_current_user", lambda *a, **k: USER)


def test_pages_and_edit_persistence(authed):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state.base, at.session_state.request = check_evidence(make(), SRC), SRC
    at.session_state.answers, at.session_state.run = {}, 1
    go = lambda p: at.sidebar.radio[0].set_value(p).run()
    for p in ["Dashboard", "Requirements", "Intelligence", "Clarification Studio", "Project"]:
        go(p)
        assert not at.exception
    at.text_area[0].input("my edit").run()
    go("Dashboard")
    go("Project")
    assert at.text_area[0].value == "my edit"


def test_brief_edit_survives_clarification(authed):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state.base, at.session_state.request = check_evidence(make(), SRC), SRC
    at.session_state.answers, at.session_state.run = {}, 1
    go = lambda p: at.sidebar.radio[0].set_value(p).run()
    go("Project")
    at.text_area[0].input("my edit").run()
    at.session_state.answers = {"Q1": ("yes", "add it")}
    go("Dashboard")
    go("Project")
    assert not at.exception and at.text_area[0].value == "my edit"


def test_authenticated_sidebar(authed):
    """Validates: Requirements 32.2, 32.6"""
    # Feature: briefready-2.0, app-level auth gating
    at = AppTest.from_file(APP, default_timeout=30).run()
    options = list(at.sidebar.radio[0].options)
    assert "Login" not in options and "Register" not in options
    assert "Workspace" in options and "Review" in options
    assert any(b.label == "Logout" for b in at.sidebar.button)
    assert any(USER.email in (md.value or "") for md in at.sidebar.markdown)


def test_unauthenticated_sees_only_login_register():
    """Validates: Requirements 25.3, 25.4, 25.5"""
    # Feature: briefready-2.0, unauthenticated routing restricted to Login/Register
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    options = list(at.sidebar.radio[0].options)
    assert set(options) == {"Login", "Register"}
    assert at.sidebar.radio[0].value == "Login"
    assert not at.text_area  # Workspace request box is blocked
    assert any(b.label == "Login" for b in at.button)


def test_unauthenticated_register_toggle_and_validation():
    """Validates: Requirements 25.6, 25.8"""
    # Feature: briefready-2.0, register page navigation and password confirmation
    at = AppTest.from_file(APP, default_timeout=30).run()
    register_link = next(b for b in at.button if b.label == "Need an account? Register")
    register_link.click().run()
    assert at.sidebar.radio[0].value == "Register"
    assert not at.exception
    labels = [t.label for t in at.text_input]
    assert "Full name" in labels and "Confirm password" in labels
    at.text_input[0].set_value("Analyst")
    at.text_input[1].set_value("new.user@example.com")
    at.text_input[2].set_value("password123")
    at.text_input[3].set_value("password456")
    submit = next(b for b in at.button if b.label == "Register")
    submit.click().run()
    assert any("do not match" in (e.value or "") for e in at.error)


UPDATED = UserRecord(
    id=1,
    email="renamed@example.com",
    full_name="Analyst Renamed",
    org_name="Acme Ltd",
    created_at="2024-01-01T00:00:00",
    updated_at="2024-01-02T00:00:00",
)


def _page_text(at):
    """Concatenate all rendered text/markdown elements of the main area."""
    chunks = []
    for kind in ("header", "subheader", "markdown", "text", "caption", "info"):
        for el in getattr(at, kind, []) or []:
            chunks.append(getattr(el, "value", "") or "")
    return "\n".join(chunks)


def _set_input(at, label, value):
    ti = next(t for t in at.text_input if t.label == label)
    ti.set_value(value).run()


def test_profile_page_in_sidebar_and_displays_details(authed):
    """Validates: Requirements 27.1, 27.4"""
    # Feature: briefready-2.0, Profile page rendering
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "Profile" in at.sidebar.radio[0].options
    at.sidebar.radio[0].set_value("Profile").run()
    assert not at.exception  # reachable without any analysis in session
    labels = [t.label for t in at.text_input]
    assert "Full name" in labels and "Email" in labels
    assert "Organisation (optional)" in labels
    text = _page_text(at)
    assert USER.full_name in text
    assert USER.email in text
    assert "No organisation set" in text  # org_name is None → placeholder


def test_profile_save_changes_updates_sidebar_email(authed, monkeypatch):
    """Validates: Requirements 27.2, 27.4, 27.6"""
    # Feature: briefready-2.0, Profile update flow
    captured = {}

    def fake_update(user_id, full_name, email, org_name=None, db_path=None):
        captured.update(
            user_id=user_id, full_name=full_name, email=email, org_name=org_name
        )
        return UPDATED

    monkeypatch.setattr("core.auth.update_profile", fake_update)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("Profile").run()
    _set_input(at, "Full name", "Analyst Renamed")
    _set_input(at, "Email", "renamed@example.com")
    _set_input(at, "Organisation (optional)", "Acme Ltd")
    submit = next(b for b in at.button if b.label == "Save Changes")
    submit.click().run()
    assert captured == {
        "user_id": USER.id,
        "full_name": "Analyst Renamed",
        "email": "renamed@example.com",
        "org_name": "Acme Ltd",
    }
    assert any(
        "Profile updated successfully" in (e.value or "") for e in at.success
    )
    assert any(
        UPDATED.email in (md.value or "") for md in at.sidebar.markdown
    )


def test_profile_blank_organisation_saved_as_none(authed, monkeypatch):
    """Validates: Requirements 27.4"""
    # Feature: briefready-2.0, blank org stored as null
    captured = {}

    def fake_update(user_id, full_name, email, org_name=None, db_path=None):
        captured["org_name"] = org_name
        return UPDATED

    monkeypatch.setattr("core.auth.update_profile", fake_update)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("Profile").run()
    _set_input(at, "Organisation (optional)", "")
    submit = next(b for b in at.button if b.label == "Save Changes")
    submit.click().run()
    assert captured["org_name"] is None


def test_profile_auth_error_shown_without_sidebar_change(authed, monkeypatch):
    """Validates: Requirements 27.3"""
    # Feature: briefready-2.0, duplicate email rejected on profile update
    import core.auth as auth_mod

    def failing_update(user_id, full_name, email, org_name=None, db_path=None):
        raise auth_mod.AuthError("That email address is already in use.")

    monkeypatch.setattr("core.auth.update_profile", failing_update)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("Profile").run()
    _set_input(at, "Email", "taken@example.com")
    submit = next(b for b in at.button if b.label == "Save Changes")
    submit.click().run()
    assert any(
        "already in use" in (e.value or "") for e in at.error
    )
    # Sidebar still shows the original email — record untouched.
    assert any(USER.email in (md.value or "") for md in at.sidebar.markdown)


def test_profile_overlong_full_name_rejected_before_auth_layer(authed, monkeypatch):
    """Validates: Requirements 27.5"""
    # Feature: briefready-2.0, client-side 150-character guard
    def must_not_be_called(*a, **k):
        raise AssertionError("update_profile() must not be called for invalid input")

    monkeypatch.setattr("core.auth.update_profile", must_not_be_called)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("Profile").run()
    _set_input(at, "Full name", "A" * 151)
    submit = next(b for b in at.button if b.label == "Save Changes")
    submit.click().run()
    assert any("150" in (e.value or "") for e in at.error)


def _go_settings(at):
    at.sidebar.radio[0].set_value("Settings").run()


def test_settings_page_in_sidebar_and_displays_account_information(authed):
    """Validates: Requirements 28.1, 28.7"""
    # Feature: briefready-2.0, Settings page rendering
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "Settings" in at.sidebar.radio[0].options
    _go_settings(at)
    assert not at.exception  # reachable without any analysis in session
    labels = [t.label for t in at.text_input]
    assert "Current password" in labels
    assert "New password" in labels
    assert "Confirm new password" in labels
    assert any(b.label == "Change Password" for b in at.button)
    text = _page_text(at)
    assert USER.full_name in text
    assert USER.email in text
    assert USER.created_at[:10] in text  # member-since date


def test_settings_password_mismatch_shown_without_auth_call(authed, monkeypatch):
    """Validates: Requirement 28.3"""
    # Feature: briefready-2.0, client-side confirmation guard
    def must_not_be_called(*a, **k):
        raise AssertionError("change_password() must not be called on mismatch")

    monkeypatch.setattr("core.auth.change_password", must_not_be_called)
    at = AppTest.from_file(APP, default_timeout=30).run()
    _go_settings(at)
    _set_input(at, "Current password", "password123")
    _set_input(at, "New password", "newpassword456")
    _set_input(at, "Confirm new password", "different789")
    submit = next(b for b in at.button if b.label == "Change Password")
    submit.click().run()
    assert any("Passwords do not match" in (e.value or "") for e in at.error)


def test_settings_change_password_calls_auth_with_session_user(authed, monkeypatch):
    """Validates: Requirements 28.2, 28.5"""
    # Feature: briefready-2.0, change-password flow
    captured = {}

    def fake_change(user_id, current_password, new_password, db_path=None):
        captured.update(
            user_id=user_id,
            current_password=current_password,
            new_password=new_password,
        )

    monkeypatch.setattr("core.auth.change_password", fake_change)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state["user_id"] = USER.id
    _go_settings(at)
    _set_input(at, "Current password", "password123")
    _set_input(at, "New password", "newpassword456")
    _set_input(at, "Confirm new password", "newpassword456")
    submit = next(b for b in at.button if b.label == "Change Password")
    submit.click().run()
    assert captured == {
        "user_id": USER.id,
        "current_password": "password123",
        "new_password": "newpassword456",
    }
    assert any(
        "Password changed successfully" in (e.value or "") for e in at.success
    )


def test_settings_auth_error_shown(authed, monkeypatch):
    """Validates: Requirement 28.4"""
    # Feature: briefready-2.0, wrong current password rejected by auth layer
    import core.auth as auth_mod

    def failing_change(user_id, current_password, new_password, db_path=None):
        raise auth_mod.AuthError("Current password is incorrect.")

    monkeypatch.setattr("core.auth.change_password", failing_change)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state["user_id"] = USER.id
    _go_settings(at)
    _set_input(at, "Current password", "wrongpassword")
    _set_input(at, "New password", "newpassword456")
    _set_input(at, "Confirm new password", "newpassword456")
    submit = next(b for b in at.button if b.label == "Change Password")
    submit.click().run()
    assert any(
        "Current password is incorrect." in (e.value or "") for e in at.error
    )
