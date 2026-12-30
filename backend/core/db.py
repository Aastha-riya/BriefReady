"""
core/db.py — Persistence Layer for BriefReady 2.0

All DB operations use sqlite3 from the Python stdlib. No ORM.
Every public function wraps sqlite3.Error in PersistenceError.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Callable, Optional

from core.changes import diff_requirements
from core.schemas import (
    Analysis,
    ChangeHistoryRow,
    ChangeRequest,
    DecisionRecord,
    ProjectRecord,
    UserRecord,
    VersionRecord,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DB_PATH_DEFAULT = "briefready.db"

# ---------------------------------------------------------------------------
# Project status state machine (Requirement 13.3)
# ---------------------------------------------------------------------------

# Allowed statuses in progression order.
PROJECT_STATUSES = ("Draft", "Under Review", "Approved", "Completed")

_STATUS_ORDER = {status: index for index, status in enumerate(PROJECT_STATUSES)}

# ---------------------------------------------------------------------------
# Custom exception
# ---------------------------------------------------------------------------


class PersistenceError(Exception):
    """Raised when a database operation fails."""


def _validate_status_transition(current_status: str, new_status: str) -> None:
    """
    Enforce the Project_Status state machine (Requirement 13.3):
    forward progression (including skips) is allowed, and any state may be
    reset to Draft. Any other backward move is rejected.
    """
    if new_status not in _STATUS_ORDER:
        raise PersistenceError(
            f"Invalid project status {new_status!r}; "
            f"expected one of {list(PROJECT_STATUSES)}."
        )
    if (
        new_status != "Draft"
        and _STATUS_ORDER[new_status] < _STATUS_ORDER[current_status]
    ):
        raise PersistenceError(
            f"Invalid status transition {current_status!r} -> {new_status!r}; "
            "only forward progression or a reset to 'Draft' is allowed."
        )


# ---------------------------------------------------------------------------
# Migration registry
# ---------------------------------------------------------------------------

MigrationFn = Callable[[sqlite3.Connection], None]

_MIGRATIONS: list[tuple[int, MigrationFn]] = []


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    full_name       TEXT NOT NULL,
    org_name        TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'Draft',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES projects(id),
    version_number  INTEGER NOT NULL,
    analysis_json   TEXT NOT NULL,
    tasks_json      TEXT NOT NULL DEFAULT '[]',
    change_summary  TEXT NOT NULL DEFAULT '',
    scope_frozen    INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS change_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES projects(id),
    version_id      INTEGER NOT NULL REFERENCES versions(id),
    version_number  INTEGER NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',
    added_ids       TEXT NOT NULL DEFAULT '[]',
    modified_ids    TEXT NOT NULL DEFAULT '[]',
    removed_ids     TEXT NOT NULL DEFAULT '[]',
    timestamp       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decision_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES projects(id),
    kind            TEXT NOT NULL,
    requirement_id  TEXT NOT NULL,
    analyst         TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    timestamp       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS change_requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id        INTEGER NOT NULL REFERENCES projects(id),
    frozen_version_id INTEGER NOT NULL REFERENCES versions(id),
    description       TEXT NOT NULL,
    category          TEXT NOT NULL DEFAULT '',
    timestamp         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_versions (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);
"""


def _now_iso() -> str:
    """Return current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _row_to_project(row: sqlite3.Row) -> ProjectRecord:
    return ProjectRecord(
        id=row["id"],
        name=row["name"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_version(row: sqlite3.Row) -> VersionRecord:
    return VersionRecord(
        id=row["id"],
        project_id=row["project_id"],
        version_number=row["version_number"],
        analysis_json=row["analysis_json"],
        tasks_json=row["tasks_json"],
        change_summary=row["change_summary"],
        created_at=row["created_at"],
    )


def _row_to_change_history(row: sqlite3.Row) -> ChangeHistoryRow:
    added = json.loads(row["added_ids"])
    modified = json.loads(row["modified_ids"])
    removed = json.loads(row["removed_ids"])
    return ChangeHistoryRow(
        id=row["id"],
        project_id=row["project_id"],
        version_id=row["version_id"],
        version_number=row["version_number"],
        summary=row["summary"],
        added=added,
        modified=modified,
        removed=removed,
        timestamp=row["timestamp"],
    )


def _row_to_decision(row: sqlite3.Row) -> DecisionRecord:
    return DecisionRecord(
        id=str(row["id"]),
        kind=row["kind"],
        requirement_id=row["requirement_id"],
        analyst=row["analyst"],
        reason=row["reason"],
        timestamp=row["timestamp"],
    )


def _row_to_change_request(row: sqlite3.Row) -> ChangeRequest:
    return ChangeRequest(
        id=str(row["id"]),
        description=row["description"],
        category=row["category"],
        frozen_version_id=row["frozen_version_id"],
        timestamp=row["timestamp"],
    )


def _row_to_user(row: sqlite3.Row) -> UserRecord:
    return UserRecord(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        org_name=row["org_name"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------


def get_connection(db_path: str = DB_PATH_DEFAULT) -> sqlite3.Connection:
    """Return a connection with WAL mode and foreign key enforcement enabled."""
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to open database '{db_path}': {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Initialisation
# ---------------------------------------------------------------------------


def init_db(db_path: str = DB_PATH_DEFAULT) -> None:
    """Create all tables and run pending migrations. Called on app startup."""
    try:
        conn = get_connection(db_path)
        with conn:
            conn.executescript(_DDL)
        apply_migrations(conn)
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to initialise database: {exc}") from exc


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------


def create_project(name: str, user_id: Optional[int] = None, db_path: str = DB_PATH_DEFAULT) -> ProjectRecord:
    """Insert a new project owned by user_id and return its record."""
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        with conn:
            cur = conn.execute(
                "INSERT INTO projects (name, status, created_at, updated_at, user_id) "
                "VALUES (?, 'Draft', ?, ?, ?)",
                (name, now, now, user_id),
            )
            project_id = cur.lastrowid
        conn.close()
        return ProjectRecord(
            id=project_id,
            name=name,
            status="Draft",
            created_at=now,
            updated_at=now,
        )
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to create project '{name}': {exc}") from exc


def list_projects(
    user_id: Optional[int] = None,
    search: str = "",
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> list[ProjectRecord]:
    """Return projects matching the given filters, ordered by created_at DESC.

    When user_id is provided, only projects owned by that user are returned.
    """
    try:
        conn = get_connection(db_path)
        query = "SELECT * FROM projects WHERE 1=1"
        params: list = []

        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        if search:
            conn.create_function("pylower", 1, str.lower)
            query += " AND instr(pylower(name), ?) > 0"
            params.append(search.lower())
        if status:
            query += " AND status = ?"
            params.append(status)
        if date_from:
            query += " AND created_at >= ?"
            params.append(date_from)
        if date_to:
            query += " AND created_at <= ?"
            params.append(date_to)

        query += " ORDER BY created_at DESC"
        rows = conn.execute(query, params).fetchall()
        conn.close()
        return [_row_to_project(r) for r in rows]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to list projects: {exc}") from exc


def update_project_status(
    project_id: int,
    status: str,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Update a project's status and updated_at timestamp.

    Enforces the status state machine: forward progression (including
    skips) and resets to Draft succeed; other backward transitions raise
    PersistenceError and leave the stored status unchanged.
    """
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT status FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if row is None:
            conn.close()
            raise PersistenceError(
                f"Cannot update status: project {project_id} not found."
            )
        _validate_status_transition(row["status"], status)
        with conn:
            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, project_id),
            )
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to update status for project {project_id}: {exc}"
        ) from exc


def get_project(
    project_id: int, db_path: str = DB_PATH_DEFAULT
) -> Optional[ProjectRecord]:
    """Return a single project by ID, or None if not found."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return _row_to_project(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to get project {project_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


def save_version(
    project_id: int,
    analysis: Analysis,
    tasks: list[dict],
    change_summary: str = "",
    db_path: str = DB_PATH_DEFAULT,
    user_id: Optional[int] = None,
) -> VersionRecord:
    """Serialise and persist a new version; version_number is MAX+1 (or 1).

    When user_id is provided, the project's ownership is verified first;
    a mismatch raises PersistenceError and nothing is written (Requirement 26.4).
    """
    try:
        now = _now_iso()
        analysis_json = analysis.model_dump_json()
        tasks_json = json.dumps(tasks)

        conn = get_connection(db_path)
        if user_id is not None:
            proj_row = conn.execute(
                "SELECT user_id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if proj_row is None or proj_row["user_id"] != user_id:
                conn.close()
                raise PersistenceError(
                    f"User {user_id} does not own project {project_id}; "
                    "version was not saved."
                )
        with conn:
            row = conn.execute(
                "SELECT MAX(version_number) AS max_v FROM versions WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            max_v = row["max_v"] if row["max_v"] is not None else 0
            version_number = max_v + 1

            cur = conn.execute(
                "INSERT INTO versions "
                "(project_id, version_number, analysis_json, tasks_json, "
                " change_summary, scope_frozen, created_at) "
                "VALUES (?, ?, ?, ?, ?, 0, ?)",
                (project_id, version_number, analysis_json, tasks_json,
                 change_summary, now),
            )
            version_id = cur.lastrowid

            # Update project's updated_at
            conn.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (now, project_id),
            )
        conn.close()

        return VersionRecord(
            id=version_id,
            project_id=project_id,
            version_number=version_number,
            analysis_json=analysis_json,
            tasks_json=tasks_json,
            change_summary=change_summary,
            created_at=now,
        )
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to save version for project {project_id}: {exc}"
        ) from exc


def load_latest_version(
    project_id: int,
    user_id: Optional[int] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> Optional[VersionRecord]:
    """Return the most recent version for a project, or None.

    If user_id is provided, verify project ownership first; return None if
    the project does not belong to that user.
    """
    try:
        conn = get_connection(db_path)
        if user_id is not None:
            proj_row = conn.execute(
                "SELECT user_id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if proj_row is None or proj_row["user_id"] != user_id:
                conn.close()
                return None
        row = conn.execute(
            "SELECT * FROM versions WHERE project_id = ? "
            "ORDER BY version_number DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return _row_to_version(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to load latest version for project {project_id}: {exc}"
        ) from exc


def load_version(
    version_id: int, db_path: str = DB_PATH_DEFAULT
) -> Optional[VersionRecord]:
    """Return a specific version by its ID, or None."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT * FROM versions WHERE id = ?", (version_id,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return _row_to_version(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to load version {version_id}: {exc}"
        ) from exc


def list_versions(
    project_id: int, db_path: str = DB_PATH_DEFAULT
) -> list[VersionRecord]:
    """Return all versions for a project, ordered by version_number ASC."""
    try:
        conn = get_connection(db_path)
        rows = conn.execute(
            "SELECT * FROM versions WHERE project_id = ? ORDER BY version_number ASC",
            (project_id,),
        ).fetchall()
        conn.close()
        return [_row_to_version(r) for r in rows]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to list versions for project {project_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Change History
# ---------------------------------------------------------------------------


def record_change_history(
    project_id: int,
    version: VersionRecord,
    previous_analysis: Optional[Analysis],
    db_path: str = DB_PATH_DEFAULT,
) -> ChangeHistoryRow:
    """
    Compute the diff between version's Analysis and previous_analysis,
    persist a ChangeHistoryRow, and return it.
    """
    try:
        new_analysis = Analysis.model_validate_json(version.analysis_json)

        if previous_analysis is None:
            added = [r.id for r in new_analysis.requirements]
            modified: list[str] = []
            removed: list[str] = []
        else:
            diff = diff_requirements(previous_analysis.requirements, new_analysis.requirements)
            added, modified, removed = diff["added"], diff["modified"], diff["removed"]

        parts: list[str] = []
        if added:
            parts.append(f"{len(added)} added")
        if modified:
            parts.append(f"{len(modified)} modified")
        if removed:
            parts.append(f"{len(removed)} removed")
        summary = version.change_summary or (", ".join(parts) if parts else "No changes")

        now = _now_iso()
        conn = get_connection(db_path)
        with conn:
            cur = conn.execute(
                "INSERT INTO change_history "
                "(project_id, version_id, version_number, summary, "
                " added_ids, modified_ids, removed_ids, timestamp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    version.id,
                    version.version_number,
                    summary,
                    json.dumps(added),
                    json.dumps(modified),
                    json.dumps(removed),
                    now,
                ),
            )
            row_id = cur.lastrowid
        conn.close()

        return ChangeHistoryRow(
            id=row_id,
            project_id=project_id,
            version_id=version.id,
            version_number=version.version_number,
            summary=summary,
            added=added,
            modified=modified,
            removed=removed,
            timestamp=now,
        )
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to record change history for project {project_id}: {exc}"
        ) from exc


def list_change_history(
    project_id: int, db_path: str = DB_PATH_DEFAULT
) -> list[ChangeHistoryRow]:
    """Return all change history rows for a project, ordered newest first.

    Rows are sorted by timestamp DESC so the Change History view shows the
    most recent entry first (Requirement 14.2). Ties on timestamp are broken
    by id DESC so that rows inserted later within the same clock resolution
    appear before earlier ones.
    """
    try:
        conn = get_connection(db_path)
        rows = conn.execute(
            "SELECT * FROM change_history WHERE project_id = ? "
            "ORDER BY timestamp DESC, id DESC",
            (project_id,),
        ).fetchall()
        conn.close()
        return [_row_to_change_history(r) for r in rows]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to list change history for project {project_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Review Workflow
# ---------------------------------------------------------------------------


def record_decision(
    project_id: int,
    record: DecisionRecord,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Persist a decision record for a project."""
    try:
        conn = get_connection(db_path)
        with conn:
            conn.execute(
                "INSERT INTO decision_records "
                "(project_id, kind, requirement_id, analyst, reason, timestamp) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    record.kind,
                    record.requirement_id,
                    record.analyst,
                    record.reason,
                    record.timestamp,
                ),
            )
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to record decision for project {project_id}: {exc}"
        ) from exc


def list_decisions(
    project_id: int, db_path: str = DB_PATH_DEFAULT
) -> list[DecisionRecord]:
    """Return all decision records for a project, ordered by timestamp ASC."""
    try:
        conn = get_connection(db_path)
        rows = conn.execute(
            "SELECT * FROM decision_records WHERE project_id = ? ORDER BY timestamp ASC",
            (project_id,),
        ).fetchall()
        conn.close()
        return [_row_to_decision(r) for r in rows]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to list decisions for project {project_id}: {exc}"
        ) from exc


def set_scope_freeze(
    project_id: int,
    version_id: int,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Set scope_frozen=1 on the specified version."""
    try:
        conn = get_connection(db_path)
        with conn:
            conn.execute(
                "UPDATE versions SET scope_frozen = 1 "
                "WHERE id = ? AND project_id = ?",
                (version_id, project_id),
            )
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to freeze scope for project {project_id}, "
            f"version {version_id}: {exc}"
        ) from exc


def save_change_request(
    cr: ChangeRequest, db_path: str = DB_PATH_DEFAULT
) -> ChangeRequest:
    """Persist a change request and return it with the DB-assigned ID."""
    try:
        # Derive project_id from frozen_version_id
        conn = get_connection(db_path)
        version_row = conn.execute(
            "SELECT project_id FROM versions WHERE id = ?",
            (cr.frozen_version_id,),
        ).fetchone()
        if version_row is None:
            raise PersistenceError(
                f"Version {cr.frozen_version_id} not found; "
                "cannot save change request."
            )
        project_id = version_row["project_id"]

        with conn:
            cur = conn.execute(
                "INSERT INTO change_requests "
                "(project_id, frozen_version_id, description, category, timestamp) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    project_id,
                    cr.frozen_version_id,
                    cr.description,
                    cr.category,
                    cr.timestamp,
                ),
            )
            row_id = cur.lastrowid
        conn.close()

        return ChangeRequest(
            id=str(row_id),
            description=cr.description,
            category=cr.category,
            frozen_version_id=cr.frozen_version_id,
            timestamp=cr.timestamp,
        )
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to save change request: {exc}") from exc


def list_change_requests(
    project_id: int, db_path: str = DB_PATH_DEFAULT
) -> list[ChangeRequest]:
    """Return all change requests for a project, ordered by timestamp ASC."""
    try:
        conn = get_connection(db_path)
        rows = conn.execute(
            "SELECT * FROM change_requests WHERE project_id = ? ORDER BY timestamp ASC",
            (project_id,),
        ).fetchall()
        conn.close()
        return [_row_to_change_request(r) for r in rows]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to list change requests for project {project_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------


def register_migration(version: int, fn: MigrationFn) -> None:
    """Add a migration to the registry. Idempotent — ignores duplicates."""
    for existing_version, _ in _MIGRATIONS:
        if existing_version == version:
            return
    _MIGRATIONS.append((version, fn))
    _MIGRATIONS.sort(key=lambda t: t[0])


def apply_migrations(conn: sqlite3.Connection) -> int:
    """
    Read the current schema_version from the DB, apply all registered
    migrations with version > current in ascending order.
    Rolls back and re-raises on failure. Returns the new schema version.
    """
    try:
        row = conn.execute(
            "SELECT MAX(version) AS v FROM schema_versions"
        ).fetchone()
        current_version: int = row["v"] if row["v"] is not None else 0

        pending = [
            (v, fn) for v, fn in _MIGRATIONS if v > current_version
        ]

        if not pending:
            return current_version

        new_version = current_version
        for version, fn in pending:
            # Run each migration inside a savepoint so that a failure rolls
            # back both the migration's DML and its DDL. A bare
            # conn.rollback() is insufficient here: Python's sqlite3 legacy
            # isolation level only opens transactions for DML statements, so
            # CREATE TABLE executed by a migration would otherwise be committed
            # in autocommit mode and survive the rollback.
            conn.execute("SAVEPOINT briefready_migration")
            try:
                fn(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO schema_versions (version, applied_at) "
                    "VALUES (?, ?)",
                    (version, _now_iso()),
                )
                conn.execute("RELEASE SAVEPOINT briefready_migration")
                conn.commit()
                new_version = version
            except Exception as exc:
                try:
                    conn.execute("ROLLBACK TO SAVEPOINT briefready_migration")
                    conn.execute("RELEASE SAVEPOINT briefready_migration")
                except sqlite3.Error:
                    conn.rollback()
                raise PersistenceError(
                    f"Migration to version {version} failed and was rolled back: {exc}"
                ) from exc

        return new_version
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to apply migrations: {exc}") from exc


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


def create_user(
    email: str,
    password_hash: str,
    full_name: str,
    org_name: Optional[str] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> UserRecord:
    """Insert a new user and return a UserRecord (no password_hash field)."""
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        with conn:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, full_name, org_name, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (email, password_hash, full_name, org_name, now, now),
            )
            user_id = cur.lastrowid
        conn.close()
        return UserRecord(
            id=user_id,
            email=email,
            full_name=full_name,
            org_name=org_name,
            created_at=now,
            updated_at=now,
        )
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(f"Failed to create user '{email}': {exc}") from exc


def get_user_by_email(
    email: str, db_path: str = DB_PATH_DEFAULT
) -> Optional[UserRecord]:
    """Return a UserRecord (no password_hash) for the given email, or None."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return _row_to_user(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to get user by email '{email}': {exc}"
        ) from exc


def get_user_by_id(
    user_id: int, db_path: str = DB_PATH_DEFAULT
) -> Optional[UserRecord]:
    """Return a UserRecord (no password_hash) for the given ID, or None."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return _row_to_user(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to get user by id {user_id}: {exc}"
        ) from exc


def update_user(
    user_id: int,
    full_name: str,
    email: str,
    org_name: Optional[str] = None,
    db_path: str = DB_PATH_DEFAULT,
) -> UserRecord:
    """Update a user's profile fields (full_name, email, org_name).

    Raises PersistenceError on duplicate email constraint violation.
    Returns the updated UserRecord.
    """
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        with conn:
            conn.execute(
                "UPDATE users SET full_name = ?, email = ?, org_name = ?, "
                "updated_at = ? WHERE id = ?",
                (full_name, email, org_name, now, user_id),
            )
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        conn.close()
        if row is None:
            raise PersistenceError(f"User {user_id} not found after update.")
        return _row_to_user(row)
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to update user {user_id}: {exc}"
        ) from exc


def update_password(
    user_id: int, new_password_hash: str, db_path: str = DB_PATH_DEFAULT
) -> None:
    """Update a user's stored password hash."""
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        with conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (new_password_hash, now, user_id),
            )
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to update password for user {user_id}: {exc}"
        ) from exc


def _get_user_hash(email: str, db_path: str = DB_PATH_DEFAULT) -> Optional[str]:
    """Private helper used only by auth.py. Returns raw password_hash or None."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return row["password_hash"]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to retrieve hash for '{email}': {exc}"
        ) from exc


def _get_user_hash_by_id(user_id: int, db_path: str = DB_PATH_DEFAULT) -> Optional[str]:
    """Private helper used only by auth.py. Returns raw password_hash by user ID or None."""
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return row["password_hash"]
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to retrieve hash for user id {user_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Project ownership operations
# ---------------------------------------------------------------------------


def rename_project(
    project_id: int,
    new_name: str,
    user_id: int,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Rename a project. Raises PersistenceError if project doesn't belong to user_id."""
    try:
        now = _now_iso()
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT user_id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if row is None:
            conn.close()
            raise PersistenceError(
                f"Project {project_id} not found."
            )
        if row["user_id"] != user_id:
            conn.close()
            raise PersistenceError(
                f"User {user_id} does not own project {project_id}."
            )
        with conn:
            conn.execute(
                "UPDATE projects SET name = ?, updated_at = ? WHERE id = ?",
                (new_name, now, project_id),
            )
        conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to rename project {project_id}: {exc}"
        ) from exc


def delete_project(
    project_id: int,
    user_id: int,
    db_path: str = DB_PATH_DEFAULT,
) -> None:
    """Delete a project and all its associated data.

    Verifies ownership, then cascade-deletes change_requests, decision_records,
    change_history, versions, and projects rows within a single transaction.
    Rolls back and raises PersistenceError on any failure.
    """
    try:
        conn = get_connection(db_path)
        row = conn.execute(
            "SELECT user_id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if row is None:
            conn.close()
            raise PersistenceError(
                f"Project {project_id} not found."
            )
        if row["user_id"] != user_id:
            conn.close()
            raise PersistenceError(
                f"User {user_id} does not own project {project_id}."
            )
        try:
            with conn:
                conn.execute(
                    "DELETE FROM change_requests WHERE project_id = ?", (project_id,)
                )
                conn.execute(
                    "DELETE FROM decision_records WHERE project_id = ?", (project_id,)
                )
                conn.execute(
                    "DELETE FROM change_history WHERE project_id = ?", (project_id,)
                )
                conn.execute(
                    "DELETE FROM versions WHERE project_id = ?", (project_id,)
                )
                conn.execute(
                    "DELETE FROM projects WHERE id = ?", (project_id,)
                )
        except sqlite3.Error as exc:
            raise PersistenceError(
                f"Failed to delete project {project_id}; transaction rolled back: {exc}"
            ) from exc
        finally:
            conn.close()
    except PersistenceError:
        raise
    except sqlite3.Error as exc:
        raise PersistenceError(
            f"Failed to delete project {project_id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Migration v2 — add user_id column to projects
# ---------------------------------------------------------------------------


def _migration_v2_add_user_id(conn: sqlite3.Connection) -> None:
    conn.execute(
        "ALTER TABLE projects ADD COLUMN user_id INTEGER REFERENCES users(id)"
    )


register_migration(2, _migration_v2_add_user_id)
