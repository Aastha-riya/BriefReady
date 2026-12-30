"""Projects, versions, review records and profile. The owner always comes from the token."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, StringConstraints

from api.auth import current_user, database
from core import supa
from core.schemas import Analysis, ChangeHistoryRow, ChangeRequest, DecisionRecord, ProjectRecord, VersionRecord

router = APIRouter(prefix="/api", tags=["projects"], dependencies=[Depends(current_user)])

Status = Literal["Draft", "Under Review", "Approved", "Completed"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Short = Annotated[str, StringConstraints(max_length=500)]


class NewProject(BaseModel):
    name: Name


class ProjectData(BaseModel):
    description: Short | None = None
    done: list[str] | None = None
    draft: dict | None = None


class ProjectPatch(ProjectData):
    name: Name | None = None
    status: Status | None = None


class NewVersion(BaseModel):
    analysis: Analysis
    tasks: list[dict] = []
    change_summary: Short = ""
    base_version: int | None = None
    request: Annotated[str, StringConstraints(max_length=20_000)] | None = None


class NewDecision(BaseModel):
    kind: Literal["approved", "rejected", "change_request"]
    requirement_id: Short
    reason: Short = ""


class Freeze(BaseModel):
    version_id: int


class NewChange(BaseModel):
    frozen_version_id: int
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    category: Short = ""


class ProfilePatch(BaseModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)] | None = None
    org_name: Short | None = None
    data: dict[str, Short | bool] = Field(default={}, max_length=20)


@router.get("/projects", response_model=list[ProjectRecord])
def list_projects(search: str = "", status: Status | None = None, date_from: str | None = Query(None),
                  date_to: str | None = Query(None), db=Depends(database)):
    return supa.list_projects(db, search, status, date_from, date_to)


@router.post("/projects", response_model=ProjectRecord, status_code=201)
def create_project(body: NewProject, db=Depends(database)):
    return supa.create_project(db, body.name)


@router.get("/projects/{project_id}")
def get_project(project_id: int, db=Depends(database)):
    return {**supa.require_project(db, project_id).model_dump(), "data": supa.get_project_data(db, project_id)}


@router.patch("/projects/{project_id}", status_code=204)
def update_project(project_id: int, body: ProjectPatch, db=Depends(database)):
    supa.require_project(db, project_id)
    if body.name is not None or body.status is not None:
        supa.update_project(db, project_id, body.name, body.status)
    data = body.model_dump(include={"description", "done", "draft"}, exclude_none=True)
    if data:
        supa.merge_project_data(db, project_id, data)
    return Response(status_code=204)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, db=Depends(database)):
    supa.delete_project(db, project_id)
    return Response(status_code=204)


@router.get("/projects/{project_id}/versions", response_model=list[VersionRecord])
def list_versions(project_id: int, db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.list_versions(db, project_id)


@router.post("/projects/{project_id}/versions", response_model=VersionRecord, status_code=201)
def save_version(project_id: int, body: NewVersion, db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.save_version(db, project_id, body.analysis, body.tasks, body.change_summary, body.request,
                             body.base_version)


@router.get("/projects/{project_id}/history", response_model=list[ChangeHistoryRow])
def history(project_id: int, db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.list_change_history(db, project_id)


@router.get("/projects/{project_id}/decisions", response_model=list[DecisionRecord])
def list_decisions(project_id: int, db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.list_decisions(db, project_id)


@router.post("/projects/{project_id}/decisions", response_model=DecisionRecord, status_code=201)
def record_decision(project_id: int, body: NewDecision, user=Depends(current_user), db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.record_decision(db, project_id, body.kind, body.requirement_id, user["email"] or user["id"],
                                body.reason)


@router.post("/projects/{project_id}/freeze", status_code=204)
def freeze(project_id: int, body: Freeze, db=Depends(database)):
    supa.freeze_scope(db, project_id, body.version_id)
    return Response(status_code=204)


@router.get("/projects/{project_id}/change-requests", response_model=list[ChangeRequest])
def list_changes(project_id: int, db=Depends(database)):
    supa.require_project(db, project_id)
    return supa.list_change_requests(db, project_id)


@router.post("/projects/{project_id}/change-requests", response_model=ChangeRequest, status_code=201)
def add_change(project_id: int, body: NewChange, db=Depends(database)):
    return supa.save_change_request(db, project_id, body.frozen_version_id, body.description, body.category)


@router.get("/profile")
def get_profile(db=Depends(database)):
    return supa.get_profile(db)


@router.patch("/profile")
def save_profile(body: ProfilePatch, db=Depends(database)):
    return supa.save_profile(db, body.full_name, body.org_name, body.data)
