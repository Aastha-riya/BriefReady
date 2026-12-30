"""Supabase auth and data access, used by the API. The Streamlit app still uses core/db.py.

Every call runs as the signed-in user, so Row Level Security enforces ownership.
Never share one client between sessions and never give it the service-role key.
"""
import json
from datetime import datetime, timezone

from core.changes import diff_requirements
from core.db import PersistenceError
from core.schemas import (Analysis, ChangeHistoryRow, ChangeRequest, DecisionRecord, ProjectRecord,
                          VersionRecord)


def new_client(url: str, anon_key: str):
    from supabase import create_client
    return create_client(url, anon_key)


def sign_up(client, email: str, password: str, full_name: str):
    """Returns the user. Supabase emails a confirmation link if that is enabled."""
    return client.auth.sign_up({"email": email, "password": password,
                                "options": {"data": {"full_name": full_name}}}).user


def sign_in(client, email: str, password: str):
    return client.auth.sign_in_with_password({"email": email, "password": password}).user


def sign_out(client) -> None:
    client.auth.sign_out()


class NotFound(PersistenceError):
    """The row does not exist, or Row Level Security hides it from this user."""


class Conflict(PersistenceError):
    """The change clashes with the current data."""


_CODES = {"P0002": NotFound, "PT409": Conflict, "23514": Conflict, "23505": Conflict}


def _run(query) -> list:
    try:
        data = query.execute().data
    except Exception as exc:
        kind = _CODES.get(getattr(exc, "code", None), PersistenceError)
        raise kind(f"Database request failed: {exc}") from exc
    if not data:
        return []
    return data if isinstance(data, list) else [data]  # single-row functions return an object


def rest_client(url: str, key: str, token: str):
    """A new client for one request, acting as the signed-in user."""
    from postgrest import SyncPostgrestClient
    return SyncPostgrestClient(f"{url.rstrip('/')}/rest/v1",
                               headers={"apikey": key, "Authorization": f"Bearer {token}"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project(row) -> ProjectRecord:
    return ProjectRecord(**{k: row[k] for k in ("id", "name", "status", "created_at", "updated_at")})


def get_project(client, project_id: int):
    rows = _run(client.table("projects").select("*").eq("id", project_id))
    return _project(rows[0]) if rows else None


def require_project(client, project_id: int) -> ProjectRecord:
    project = get_project(client, project_id)
    if project is None:
        raise NotFound(f"Project {project_id} not found.")
    return project


def list_projects(client, search: str = "", status=None, date_from=None, date_to=None) -> list[ProjectRecord]:
    query = client.table("projects").select("*")
    if status:
        query = query.eq("status", status)
    if date_from:
        query = query.gte("created_at", date_from)
    if date_to:
        query = query.lte("created_at", date_to)
    rows = _run(query.order("created_at", desc=True))
    return [_project(r) for r in rows if search.casefold() in r["name"].casefold()]


def create_project(client, name: str) -> ProjectRecord:
    return _project(_run(client.table("projects").insert({"name": name}))[0])


def update_project(client, project_id: int, name: str | None = None, status: str | None = None) -> None:
    """Name and status change in one statement, so neither is applied alone."""
    values = {k: v for k, v in (("name", name), ("status", status)) if v is not None}
    if not _run(client.table("projects").update({**values, "updated_at": _now()}).eq("id", project_id)):
        raise NotFound(f"Project {project_id} not found.")


def rename_project(client, project_id: int, name: str) -> None:
    update_project(client, project_id, name=name)


def update_project_status(client, project_id: int, status: str) -> None:
    update_project(client, project_id, status=status)


def delete_project(client, project_id: int) -> None:
    if not _run(client.table("projects").delete().eq("id", project_id)):
        raise NotFound(f"Project {project_id} not found.")


def get_project_data(client, project_id: int) -> dict:
    """Description, original request, checklist ticks and review draft."""
    rows = _run(client.table("projects").select("data").eq("id", project_id))
    if not rows:
        raise NotFound(f"Project {project_id} not found.")
    return rows[0]["data"]


def merge_project_data(client, project_id: int, patch: dict) -> None:
    _run(client.rpc("merge_project_data", {"p_project_id": project_id, "p_patch": patch}))


def _version(row) -> VersionRecord:
    return VersionRecord(
        id=row["id"], project_id=row["project_id"], version_number=row["version_number"],
        analysis_json=json.dumps(row["analysis_json"]), tasks_json=json.dumps(row["tasks_json"]),
        change_summary=row["change_summary"], created_at=row["created_at"])


def list_versions(client, project_id: int) -> list[VersionRecord]:
    query = client.table("versions").select("*").eq("project_id", project_id).order("version_number")
    return [_version(r) for r in _run(query)]


def load_latest_version(client, project_id: int):
    versions = list_versions(client, project_id)
    return versions[-1] if versions else None


def load_version(client, project_id: int, version_id: int):
    rows = _run(client.table("versions").select("*").eq("project_id", project_id).eq("id", version_id))
    return _version(rows[0]) if rows else None


def save_version(client, project_id: int, analysis: Analysis, tasks: list, change_summary: str = "",
                 request: str | None = None,
                 expected: int | None = None) -> VersionRecord:
    """Save a snapshot and its change history in one transaction."""
    previous = load_latest_version(client, project_id)
    if expected is not None and expected != (previous.version_number if previous else 0):
        raise Conflict("A newer version was saved")
    before = Analysis.model_validate_json(previous.analysis_json).requirements if previous else []
    diff = diff_requirements(before, analysis.requirements)
    counts = ", ".join(f"{len(diff[k])} {k}" for k in ("added", "modified", "removed") if diff[k])
    rows = _run(client.rpc("save_version", {
        "p_project_id": project_id,
        "p_expected_latest": previous.version_number if previous else 0,
        "p_analysis": analysis.model_dump(mode="json"), "p_tasks": tasks,
        "p_change_summary": change_summary,
        "p_history_summary": change_summary or counts or "No changes",
        "p_added": diff["added"], "p_modified": diff["modified"], "p_removed": diff["removed"],
        "p_request": request}))
    return _version(rows[0])


def list_change_history(client, project_id: int) -> list[ChangeHistoryRow]:
    query = client.table("change_history").select("*").eq("project_id", project_id)
    return [ChangeHistoryRow(
        id=r["id"], project_id=r["project_id"], version_id=r["version_id"], version_number=r["version_number"],
        summary=r["summary"], added=r["added_ids"], modified=r["modified_ids"], removed=r["removed_ids"],
        timestamp=r["timestamp"]) for r in _run(query.order("version_number", desc=True))]


def _decision(row) -> DecisionRecord:
    return DecisionRecord(**{**{k: row[k] for k in ("kind", "requirement_id", "analyst", "reason", "timestamp")},
                             "id": str(row["id"])})


def record_decision(client, project_id: int, kind: str, requirement_id: str, analyst: str,
                    reason: str = "") -> DecisionRecord:
    return _decision(_run(client.table("decision_records").insert({
        "project_id": project_id, "kind": kind, "requirement_id": requirement_id,
        "analyst": analyst, "reason": reason}))[0])


def list_decisions(client, project_id: int) -> list[DecisionRecord]:
    query = client.table("decision_records").select("*").eq("project_id", project_id)
    return [_decision(r) for r in _run(query.order("timestamp"))]


def freeze_scope(client, project_id: int, version_id: int) -> None:
    _run(client.rpc("freeze_scope", {"p_project_id": project_id, "p_version_id": version_id}))


def _change_request(row) -> ChangeRequest:
    return ChangeRequest(id=str(row["id"]), description=row["description"], category=row["category"],
                         frozen_version_id=row["frozen_version_id"], timestamp=row["timestamp"])


def save_change_request(client, project_id: int, frozen_version_id: int, description: str,
                        category: str = "") -> ChangeRequest:
    if load_version(client, project_id, frozen_version_id) is None:
        raise NotFound(f"Version {frozen_version_id} not found.")
    return _change_request(_run(client.table("change_requests").insert({
        "project_id": project_id, "frozen_version_id": frozen_version_id,
        "description": description, "category": category}))[0])


def list_change_requests(client, project_id: int) -> list[ChangeRequest]:
    query = client.table("change_requests").select("*").eq("project_id", project_id)
    return [_change_request(r) for r in _run(query.order("timestamp"))]


def get_profile(client) -> dict:
    rows = _run(client.table("profiles").select("full_name,org_name,data"))
    return rows[0] if rows else {"full_name": "", "org_name": None, "data": {}}


def save_profile(client, full_name: str | None = None, org_name: str | None = None, data: dict | None = None) -> dict:
    row = _run(client.rpc("save_profile", {"p_full_name": full_name, "p_org_name": org_name,
                                           "p_data": data or {}}))[0]
    return {k: row[k] for k in ("full_name", "org_name", "data")}


def _chat(client, project_id: int | None):
    query = client.table("iris_chats").select("messages")
    return query.is_("project_id", "null") if project_id is None else query.eq("project_id", project_id)


def chat_history(client, project_id: int | None) -> list:
    rows = _run(_chat(client, project_id))
    return rows[0]["messages"] if rows else []


def save_chat(client, user_id: str, project_id: int | None, messages: list) -> None:
    _run(client.table("iris_chats").upsert(
        {"user_id": user_id, "project_id": project_id, "messages": messages}, on_conflict="user_id,project_id"))


def clear_chat(client, project_id: int | None) -> None:
    query = client.table("iris_chats").delete()
    _run(query.is_("project_id", "null") if project_id is None else query.eq("project_id", project_id))
