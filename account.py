"""Profile extras and preferences. Stored per user in the user_meta table."""
import json
from contextlib import closing
from html import escape

import streamlit as st

from core.db import (DB_PATH_DEFAULT, PersistenceError, get_connection, list_change_history,
                     list_projects, rename_project, update_project_status)

PAGES = ["Workspace", "Dashboard", "Projects"]
STATUSES = ["All", "Draft", "Under Review", "Approved", "Completed"]
FIELDS = {"display_name": "Display name", "job_title": "Job title", "department": "Team or department",
          "industry": "Industry", "bio": "Short bio", "workspace": "Workspace description"}


def load(user_id) -> dict:
    with closing(get_connection(DB_PATH_DEFAULT)) as c, c:
        c.execute("CREATE TABLE IF NOT EXISTS user_meta (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        row = c.execute("SELECT data FROM user_meta WHERE user_id=?", (user_id,)).fetchone()
    return json.loads(row["data"]) if row else {}


def save(user_id, changes: dict) -> None:
    data = {**load(user_id), **changes}
    with closing(get_connection(DB_PATH_DEFAULT)) as c, c:
        c.execute("INSERT OR REPLACE INTO user_meta VALUES (?, ?)", (user_id, json.dumps(data)))


def profile_header(user) -> None:
    meta = load(user.id)
    initials = "".join(w[0] for w in user.full_name.split()[:2]).upper()
    sub = " · ".join(x for x in (meta.get("job_title"), user.org_name, user.email) if x)
    st.html(f"<div class='panel' style='--c:#8b5cf6;display:flex;gap:16px;align-items:center'>"
            f"<div class='avatar'>{escape(initials)}</div><div><h4>{escape(user.full_name)}</h4>{escape(sub)}"
            f"<br><small>Member since {escape(user.created_at[:10])}</small></div></div>")
    projects = list_projects(user_id=user.id)
    cols = st.columns(4)
    cols[0].metric("Projects", len(projects))
    cols[1].metric("Draft", sum(p.status == "Draft" for p in projects))
    cols[2].metric("Completed", sum(p.status == "Completed" for p in projects))
    cols[3].metric("Last activity", max((p.updated_at[:10] for p in projects), default="None yet"))


def profile_details(user) -> None:
    meta = load(user.id)
    st.subheader("Professional details")
    with st.form("meta_form"):
        values = {k: (st.text_area if k in ("bio", "workspace") else st.text_input)(
            label, value=meta.get(k, ""), max_chars=500) for k, label in FIELDS.items()}
        if st.form_submit_button("Save details"):
            save(user.id, values)
            st.success("Details saved.")


def preferences(user) -> None:
    meta = load(user.id)
    with st.form("pref_form"):
        page = st.selectbox("Page to open after login", PAGES, PAGES.index(meta.get("start_page", "Workspace")))
        status = st.selectbox("Default project status filter", STATUSES,
                              STATUSES.index(meta.get("status_filter", "All")))
        if st.form_submit_button("Save preferences"):
            save(user.id, {"start_page": page, "status_filter": status})
            st.success("Preferences saved.")


def apply_defaults(user_id) -> None:
    """Runs before the navigation widgets are created."""
    state = st.session_state
    if state.get("pending_nav"):
        state.nav = state.pop("pending_nav")
    if state.get("prefs_for") != user_id:
        meta = load(user_id)
        state.prefs_for = user_id
        state.setdefault("nav", meta.get("start_page", "Workspace"))
        state.setdefault("proj_status_filter", meta.get("status_filter", "All"))


# ── Individual project workspace ───────────────────────────────────────

def project_data(project_id) -> dict:
    with closing(get_connection(DB_PATH_DEFAULT)) as c, c:
        c.execute("CREATE TABLE IF NOT EXISTS project_meta (project_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        row = c.execute("SELECT data FROM project_meta WHERE project_id=?", (project_id,)).fetchone()
    return json.loads(row["data"]) if row else {}


def save_project(project_id, changes: dict) -> None:
    data = {**project_data(project_id), **changes}
    with closing(get_connection(DB_PATH_DEFAULT)) as c, c:
        c.execute("INSERT OR REPLACE INTO project_meta VALUES (?, ?)", (project_id, json.dumps(data)))


def project_header(project_id, user_id) -> bool:
    """Name, status, description and history. False if the user does not own the project."""
    project = next((p for p in list_projects(user_id=user_id) if p.id == project_id), None)
    if project is None:
        return False
    meta = project_data(project_id)
    st.header(project.name)
    st.caption(f"{project.status}, last updated {project.updated_at[:10]}")
    if meta.get("description"):
        st.write(meta["description"])
    with st.expander("Edit project information"):
        with st.form(f"project_{project_id}"):
            name = st.text_input("Name", project.name, max_chars=100)
            description = st.text_area("Description", meta.get("description", ""), max_chars=500)
            status = st.selectbox("Status", STATUSES[1:], STATUSES[1:].index(project.status))
            if st.form_submit_button("Save project"):
                try:
                    if not name.strip():
                        raise PersistenceError("Enter a project name.")
                    if status != project.status:
                        update_project_status(project_id, status)
                    rename_project(project_id, name.strip(), user_id)
                    save_project(project_id, {"description": description})
                    st.rerun()
                except PersistenceError as e:
                    st.error(str(e))
    with st.expander("History"):
        history = list_change_history(project_id)
        for h in history:
            st.write(f"Version {h.version_number}, {h.timestamp[:10]}: {h.summary}")
        if not history:
            st.write("No saved changes yet.")
    return True


def deliverables_checklist(project_id, tasks) -> None:
    st.subheader("Deliverables checklist")
    done = set(project_data(project_id).get("done", []))
    checked = {t.title for i, t in enumerate(tasks)
               if st.checkbox(t.title, t.title in done, key=f"dl_{project_id}_{i}")}
    if not tasks:
        st.info("No deliverables in this brief.")
    elif checked != done:
        save_project(project_id, {"done": sorted(checked)})
