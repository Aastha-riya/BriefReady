"""Brief Review Mode: explicit Confirm / Clarify / Edit / Reject with undo and autosave."""
import json

import streamlit as st

import account
from core.schemas import Analysis

LABELS = {"CONFIRMED": "Confirmed", "UNCLEAR": "Needs clarification", "MISSING": "Missing", "EXCLUDED": "Rejected"}


def _state():
    s = st.session_state
    key = (s.get("run"), s.get("project_id"), s.get("version_id"))
    if s.get("rv_key") != key:
        saved = account.project_data(s.project_id).get("draft") if s.get("project_id") else None
        reviewed = saved["reviewed"] if saved and saved["version"] == s.get("version_id") else []
        s.rv_key, s.rv_done, s.rv_undo, s.rv_redo, s.rv_rev, s.rv_saved = key, set(reviewed), [], [], 0, None
    return s


def _snapshot(s):
    impact = [r.model_copy() for r in s.impact.requirements] if s.get("impact") else None
    return s.base.model_dump_json(), impact, set(s.rv_done)


def _autosave(s):
    s.rv_rev += 1
    if not s.get("project_id"):
        s.rv_saved = "Kept for this session only. Open or create a project to save it."
        return
    try:
        current = s.impact.requirements if s.get("impact") else s.base.requirements
        data = s.base.model_copy(update={"requirements": current})
        account.save_project(s.project_id, {"draft": {
            "version": s.get("version_id"), "analysis": data.model_dump_json(), "reviewed": sorted(s.rv_done)}})
        s.rv_saved = "All changes saved"
    except Exception as e:
        s.rv_saved = f"Not saved: {e}"


def _act(req_id, status=None, text_key=None):
    s = _state()
    s.rv_undo.append(_snapshot(s))
    s.rv_redo.clear()
    lists = [s.base.requirements] + ([s.impact.requirements] if s.get("impact") else [])
    for reqs in lists:
        for i, r in enumerate(reqs):
            if r.id != req_id:
                continue
            if text_key:
                text = s[text_key].strip()
                if text and text != r.description:
                    # Edited wording must be confirmed again. The source quote is kept.
                    reqs[i] = r.model_copy(update={"description": text, "status": "UNCLEAR"})
            else:
                reqs[i] = r.model_copy(update={"status": status})
    if text_key:
        s.rv_done.discard(req_id)
    else:
        s.rv_done.add(req_id)
    _autosave(s)


def _step(source, target):
    s = _state()
    if not s[source]:
        return
    s[target].append(_snapshot(s))
    base, impact, done = s[source].pop()
    s.base = Analysis.model_validate_json(base)
    if impact is not None:
        s.impact.requirements = impact
    s.rv_done = done
    _autosave(s)


def restore(version_id, project_id, analysis):
    """Return the autosaved draft for this version, if there is one."""
    draft = account.project_data(project_id).get("draft")
    if draft and draft["version"] == version_id:
        return Analysis.model_validate_json(draft["analysis"])
    return analysis


def render(a, source):
    s = _state()
    total = len(a.requirements)
    done = sum(r.id in s.rv_done for r in a.requirements)
    st.progress(done / total if total else 0.0, text=f"Reviewed {done} of {total} requirements")
    undo, redo, status = st.columns([1, 1, 4])
    undo.button("Undo", on_click=_step, args=("rv_undo", "rv_redo"), disabled=not s.rv_undo, key="rv_u")
    redo.button("Redo", on_click=_step, args=("rv_redo", "rv_undo"), disabled=not s.rv_redo, key="rv_r")
    if s.rv_saved:
        status.caption(s.rv_saved)
    for r in a.requirements:
        with st.container(border=True):
            left, right = st.columns(2)
            left.caption("Client's words")
            left.text(r.quote or "No direct quote. Treat this as an AI assumption.")
            right.caption(f"{r.id}, {LABELS[r.status]}" + (", reviewed" if r.id in s.rv_done else ""))
            right.write(r.description)
            c1, c2, c3, c4 = st.columns(4)
            c1.button("Confirm", key=f"ok_{r.id}", on_click=_act, args=(r.id, "CONFIRMED"),
                      help="Approve this as a requirement")
            c2.button("Clarify", key=f"cl_{r.id}", on_click=_act, args=(r.id, "UNCLEAR"),
                      help="Mark as needing an answer from the client")
            with c3.popover("Edit"):
                key = f"tx_{r.id}_{s.rv_rev}"
                st.text_area("Requirement", r.description, key=key)
                st.button("Save wording", key=f"sv_{r.id}", on_click=_act, args=(r.id, None, key))
            c4.button("Reject", key=f"no_{r.id}", on_click=_act, args=(r.id, "EXCLUDED"),
                      help="Leave this out of the scope. You can undo it.")
    with st.expander("Full original request"):
        st.text(source or "Not stored with this project.")
