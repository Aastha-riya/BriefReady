"""
Property-based tests for user data isolation and project delete cascade.

Feature: briefready-2.0

Property 34: User data isolation — list_projects scoped
  Validates: Requirements 26.2, 29.1

Property 35: Unauthorised version access rejected
  Validates: Requirements 26.3

Property 36: Project delete cascade completeness
  Validates: Requirements 30.4, 30.5
"""

import json
import os
import sqlite3
import tempfile

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.db import (
    PersistenceError,
    create_project,
    create_user,
    delete_project,
    init_db,
    list_projects,
    load_latest_version,
    record_change_history,
    record_decision,
    save_change_request,
    save_version,
)
from core.schemas import (
    Analysis,
    ChangeRequest,
    DecisionRecord,
    Requirement,
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _make_db() -> str:
    """Create a fresh temporary SQLite database and return its path."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    init_db(path)
    return path


def _minimal_analysis() -> Analysis:
    return Analysis(
        project_overview="test",
        requirements=[
            Requirement(
                id="R1",
                description="placeholder",
                category="Functional",
                status="CONFIRMED",
            )
        ],
    )


def _make_user(db: str, suffix: str = "") -> object:
    """Create a test user and return the UserRecord."""
    return create_user(
        email=f"user{suffix}@example.com",
        password_hash="hashed_pw",
        full_name=f"User {suffix}",
        db_path=db,
    )


# ---------------------------------------------------------------------------
# Property 34: User data isolation — list_projects scoped
# Validates: Requirements 26.2, 29.1
# ---------------------------------------------------------------------------


@given(
    n_a=st.integers(min_value=1, max_value=4),
    n_b=st.integers(min_value=1, max_value=4),
)
@settings(max_examples=50, deadline=None)
def test_list_projects_scoped_by_user(n_a: int, n_b: int) -> None:
    """
    **Validates: Requirements 26.2, 29.1**

    # Feature: briefready-2.0, Property 34: User data isolation — list_projects scoped

    list_projects(user_id=A.id) must return exactly the projects owned by
    user A — zero rows owned by B, regardless of filters, and vice versa.
    """
    db = _make_db()
    try:
        user_a = _make_user(db, "A")
        user_b = _make_user(db, "B")

        # Create projects for user A
        projects_a = [
            create_project(f"Project-A-{i}", user_id=user_a.id, db_path=db)
            for i in range(n_a)
        ]
        # Create projects for user B
        projects_b = [
            create_project(f"Project-B-{i}", user_id=user_b.id, db_path=db)
            for i in range(n_b)
        ]

        ids_a = {p.id for p in projects_a}
        ids_b = {p.id for p in projects_b}

        # list_projects for A should return only A's projects
        results_a = list_projects(user_id=user_a.id, db_path=db)
        result_ids_a = {r.id for r in results_a}

        assert result_ids_a == ids_a, (
            f"list_projects(user_a) returned {result_ids_a}, expected {ids_a}"
        )
        # None of B's projects should appear
        assert not (result_ids_a & ids_b), (
            f"list_projects(user_a) leaked project ids from user_b: "
            f"{result_ids_a & ids_b}"
        )

        # list_projects for B should return only B's projects
        results_b = list_projects(user_id=user_b.id, db_path=db)
        result_ids_b = {r.id for r in results_b}

        assert result_ids_b == ids_b, (
            f"list_projects(user_b) returned {result_ids_b}, expected {ids_b}"
        )
        assert not (result_ids_b & ids_a), (
            f"list_projects(user_b) leaked project ids from user_a: "
            f"{result_ids_b & ids_a}"
        )
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


def test_list_projects_scoped_no_cross_leak_with_filters() -> None:
    """
    **Validates: Requirements 26.2, 29.1**

    # Feature: briefready-2.0, Property 34: User data isolation — list_projects scoped

    Unit example: search / status filters still respect user_id scoping.
    """
    db = _make_db()
    try:
        user_a = _make_user(db, "A2")
        user_b = _make_user(db, "B2")

        create_project("Alpha", user_id=user_a.id, db_path=db)
        create_project("Alpha", user_id=user_b.id, db_path=db)
        create_project("Beta", user_id=user_a.id, db_path=db)

        # With search filter — should only find A's matching project
        results = list_projects(user_id=user_a.id, search="Alpha", db_path=db)
        assert len(results) == 1
        assert results[0].name == "Alpha"

        # B has one "Alpha" project; it must not appear in A's results
        results_b = list_projects(user_id=user_b.id, search="Alpha", db_path=db)
        assert len(results_b) == 1
        assert all(r.id != results[0].id for r in results_b)
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 35: Unauthorised version access rejected
# Validates: Requirements 26.3
# ---------------------------------------------------------------------------


@given(dummy=st.none())
@settings(max_examples=20, deadline=None)
def test_unauthorised_version_access_rejected(dummy: None) -> None:
    """
    **Validates: Requirements 26.3**

    # Feature: briefready-2.0, Property 35: Unauthorised version access rejected

    load_latest_version(project_id, user_id=B.id) returns None when the
    project belongs to user A. The authorised user (A) can still access it.
    """
    db = _make_db()
    try:
        user_a = _make_user(db, "A3")
        user_b = _make_user(db, "B3")

        project = create_project("Private Project", user_id=user_a.id, db_path=db)
        save_version(project.id, _minimal_analysis(), [], db_path=db)

        # Authorised access — should succeed
        version = load_latest_version(project.id, user_id=user_a.id, db_path=db)
        assert version is not None, (
            "load_latest_version returned None for the owning user"
        )

        # Unauthorised access — must return None, not raise
        result = load_latest_version(project.id, user_id=user_b.id, db_path=db)
        assert result is None, (
            f"load_latest_version returned a version record for a non-owner user: "
            f"got version_id={result.id if result else None}"
        )
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


def test_load_latest_version_without_user_id_still_works() -> None:
    """
    Backward-compat: load_latest_version without user_id returns the version
    regardless of ownership (no ownership check performed).
    """
    db = _make_db()
    try:
        user_a = _make_user(db, "A4")
        project = create_project("Compat Project", user_id=user_a.id, db_path=db)
        save_version(project.id, _minimal_analysis(), [], db_path=db)

        # No user_id supplied — must still return the version
        version = load_latest_version(project.id, db_path=db)
        assert version is not None
        assert version.project_id == project.id
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


def test_unauthorised_access_nonexistent_project() -> None:
    """
    load_latest_version for a project_id that does not exist returns None
    regardless of user_id.
    """
    db = _make_db()
    try:
        user_a = _make_user(db, "A5")
        result = load_latest_version(99999, user_id=user_a.id, db_path=db)
        assert result is None
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 36: Project delete cascade completeness
# Validates: Requirements 30.4, 30.5
# ---------------------------------------------------------------------------


def _count_rows(db_path: str, table: str, project_id: int) -> int:
    """Return the number of rows with project_id in a given table."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM {table} WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        return row["cnt"]
    finally:
        conn.close()


def _count_projects(db_path: str, project_id: int) -> int:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        return row["cnt"]
    finally:
        conn.close()


@given(dummy=st.none())
@settings(max_examples=20, deadline=None)
def test_delete_project_cascade_completeness(dummy: None) -> None:
    """
    **Validates: Requirements 30.4, 30.5**

    # Feature: briefready-2.0, Property 36: Project delete cascade completeness

    After delete_project(), all five tables (projects, versions, change_history,
    decision_records, change_requests) contain zero rows for that project_id.
    """
    db = _make_db()
    try:
        user = _make_user(db, "X")
        project = create_project("Cascade Test", user_id=user.id, db_path=db)
        pid = project.id

        # Save a version
        analysis = _minimal_analysis()
        version = save_version(pid, analysis, [], db_path=db)

        # Record change history
        record_change_history(pid, version, None, db_path=db)

        # Record a decision
        record_decision(
            pid,
            DecisionRecord(
                id="D1",
                kind="approved",
                requirement_id="R1",
                analyst="tester",
                reason="all good",
                timestamp="2024-01-01T00:00:00+00:00",
            ),
            db_path=db,
        )

        # Freeze scope and save a change request
        # (change_requests require a frozen version; set scope_frozen manually)
        conn = sqlite3.connect(db)
        conn.execute("UPDATE versions SET scope_frozen = 1 WHERE id = ?", (version.id,))
        conn.commit()
        conn.close()

        save_change_request(
            ChangeRequest(
                id="CR1",
                description="new feature",
                category="Feature",
                frozen_version_id=version.id,
                timestamp="2024-01-01T00:00:00+00:00",
            ),
            db_path=db,
        )

        # Verify data exists before deletion
        assert _count_projects(db, pid) == 1
        assert _count_rows(db, "versions", pid) >= 1
        assert _count_rows(db, "change_history", pid) >= 1
        assert _count_rows(db, "decision_records", pid) >= 1
        assert _count_rows(db, "change_requests", pid) >= 1

        # Delete the project
        delete_project(pid, user_id=user.id, db_path=db)

        # Assert all five tables have zero rows for this project_id
        assert _count_projects(db, pid) == 0, (
            "projects table still has rows after delete_project()"
        )
        assert _count_rows(db, "versions", pid) == 0, (
            "versions table still has rows after delete_project()"
        )
        assert _count_rows(db, "change_history", pid) == 0, (
            "change_history table still has rows after delete_project()"
        )
        assert _count_rows(db, "decision_records", pid) == 0, (
            "decision_records table still has rows after delete_project()"
        )
        assert _count_rows(db, "change_requests", pid) == 0, (
            "change_requests table still has rows after delete_project()"
        )
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


def test_delete_project_rejects_non_owner() -> None:
    """
    delete_project() raises PersistenceError when user_id does not own the project.
    The project and its data are not deleted.
    """
    db = _make_db()
    try:
        owner = _make_user(db, "Owner")
        intruder = _make_user(db, "Intruder")

        project = create_project("Protected", user_id=owner.id, db_path=db)
        save_version(project.id, _minimal_analysis(), [], db_path=db)

        with pytest.raises(PersistenceError):
            delete_project(project.id, user_id=intruder.id, db_path=db)

        # Project still exists
        assert _count_projects(db, project.id) == 1
        assert _count_rows(db, "versions", project.id) == 1
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass


def test_delete_project_cascade_other_project_unaffected() -> None:
    """
    Deleting project A must not remove any rows belonging to project B.
    """
    db = _make_db()
    try:
        user = _make_user(db, "Shared")

        project_a = create_project("Project A", user_id=user.id, db_path=db)
        project_b = create_project("Project B", user_id=user.id, db_path=db)

        save_version(project_a.id, _minimal_analysis(), [], db_path=db)
        version_b = save_version(project_b.id, _minimal_analysis(), [], db_path=db)
        record_change_history(project_b.id, version_b, None, db_path=db)

        delete_project(project_a.id, user_id=user.id, db_path=db)

        # Project B data is intact
        assert _count_projects(db, project_b.id) == 1
        assert _count_rows(db, "versions", project_b.id) == 1
        assert _count_rows(db, "change_history", project_b.id) == 1

        # Project A is gone
        assert _count_projects(db, project_a.id) == 0
    finally:
        try:
            os.unlink(db)
        except OSError:
            pass
