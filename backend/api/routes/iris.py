"""IRIS chat. Project context and history are read on the server, as the signed-in user."""
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, StringConstraints

from api.auth import current_user, database
from api.routes.analysis import _ai
from core import iris, supa
from core.schemas import Analysis

router = APIRouter(prefix="/api/iris", tags=["iris"], dependencies=[Depends(current_user)])


class Question(BaseModel):
    project_id: int | None = None
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def _check(db, project_id):
    if project_id is not None:
        supa.require_project(db, project_id)  # 404 unless this user owns it


@router.get("/history")
def history(project_id: int | None = None, db=Depends(database)):
    _check(db, project_id)
    return supa.chat_history(db, project_id)


@router.delete("/history", status_code=204)
def clear(project_id: int | None = None, db=Depends(database)):
    _check(db, project_id)
    supa.clear_chat(db, project_id)
    return Response(status_code=204)


@router.post("/chat")
def chat(body: Question, user=Depends(current_user), db=Depends(database)):
    _check(db, body.project_id)
    brief = ""
    if body.project_id is not None:
        latest = supa.load_latest_version(db, body.project_id)
        if latest:
            brief = iris.context(supa.get_project_data(db, body.project_id).get("request", ""),
                                 Analysis.model_validate_json(latest.analysis_json))
    past = supa.chat_history(db, body.project_id)
    messages = _ai(lambda client, model: iris.reply(client, model, past, brief, body.question))
    supa.save_chat(db, user["id"], body.project_id, messages)
    return messages
