"""IRIS floating panel: read-only, project-aware chat. History is stored per user and project."""
import json
from contextlib import closing

import streamlit as st
from groq import Groq

import extras
from core import db
from core.iris import PROMPT

def _db(sql, args):
    with closing(db.get_connection(db.DB_PATH_DEFAULT)) as c, c:
        c.execute("CREATE TABLE IF NOT EXISTS iris_chat (user_id INTEGER, project_id INTEGER, data TEXT, "
                  "PRIMARY KEY (user_id, project_id))")
        return c.execute(sql, args).fetchone()


def history(user_id, project_id) -> list:
    row = _db("SELECT data FROM iris_chat WHERE user_id=? AND project_id=?", (user_id, project_id))
    return json.loads(row["data"]) if row else []


def context(user_id):
    """(project_id, brief text). Only the open project, and only if this user owns it."""
    s = st.session_state
    pid, a, request = s.get("project_id"), s.get("base"), s.get("request", "")
    if pid:
        if not any(p.id == pid for p in db.list_projects(user_id=user_id)):
            return 0, ""
        if a is None:
            _, a = extras.latest(pid, user_id)
    if a is None:
        return pid or 0, ""
    reqs = s.impact.requirements if s.get("impact") else a.requirements
    data = {"original_request": request, "overview": a.project_overview,
            "requirements": [{"id": r.id, "text": r.description, "status": r.status} for r in reqs],
            "unclear_wording": [{"phrase": x.phrase, "why": x.explanation} for x in a.ambiguities],
            "client_questions": [q.question for q in a.clarification_questions],
            "deliverables": [t.title for t in a.deliverables]}
    return pid or 0, json.dumps(data)[:20000]


def ask(client, model, user_id, project_id, brief, question) -> None:
    messages = history(user_id, project_id) + [{"role": "user", "content": question}]
    system = PROMPT + "\nPROJECT DATA:\n" + (brief or "No project is open.")
    reply = client.chat.completions.create(
        model=model, max_completion_tokens=1200,
        messages=[{"role": "system", "content": system}, *messages[-12:]]).choices[0].message.content
    messages.append({"role": "assistant", "content": reply or "I couldn't generate a response."})
    _db("INSERT OR REPLACE INTO iris_chat VALUES (?, ?, ?)", (user_id, project_id, json.dumps(messages[-100:])))


def panel(user_id, api_key, model) -> None:
    with st.container(key="iris_fab"), st.popover("💬 Ask IRIS"):
        project_id, brief = context(user_id)
        st.caption("About the open brief" if brief else "General help. Open a project for project answers.")
        box = st.container(height=320)
        question = st.chat_input("Ask IRIS", key="iris_input", max_chars=2000)
        failed = None
        if question:
            failed = question
            if not api_key:
                box.error("IRIS has no GROQ_API_KEY. Add it to .env and restart the app.")
            else:
                try:
                    with st.spinner("IRIS is thinking"):
                        ask(Groq(api_key=api_key, timeout=60), model, user_id, project_id, brief, question)
                    failed = None
                except Exception as e:
                    box.error(f"IRIS could not reply ({type(e).__name__}): {str(e)[:200]}")
        messages = history(user_id, project_id)
        for m in messages:
            box.chat_message(m["role"]).markdown(m["content"])
        if failed:
            box.chat_message("user").markdown(failed)
        if messages:
            with st.expander("Copy last reply"):
                st.code(messages[-1]["content"], language=None, wrap_lines=True)
            st.button("Clear conversation", key="iris_clear", on_click=_db,
                      args=("DELETE FROM iris_chat WHERE user_id=? AND project_id=?", (user_id, project_id)))
