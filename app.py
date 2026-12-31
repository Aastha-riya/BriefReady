import json
import os
import sys
from datetime import datetime
from pathlib import Path
import networkx as nx
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from groq import Groq
sys.path.insert(0, str(Path(__file__).parent / "backend"))  # shared business logic

from ui import brief_board, card, cards, matrix, overview, radar, tiles, evidence_coverage_bar, highlight, dependency_graph_v2, risk_heatmap, readiness_gauge
from core.pipeline import MAX_CHARS, MODEL, analyse, apply_answers, brief, graph, impact, merge_tasks, review, scope_questions
from core.evidence import apply_manual_correction, dismiss_unsupported_claim
from core.srs import generate_srs, export_pdf, export_brief_pdf, export_file_stem, split_brief_sections
from core.review import generate_review, compute_approval_summary, compute_readiness_score
from core.schemas import DecisionRecord, ChangeRequest
from core.db import (
    PersistenceError,
    create_project,
    delete_project,
    get_project,
    init_db,
    list_change_history,
    list_change_requests,
    list_decisions,
    list_projects,
    list_versions,
    load_latest_version,
    load_version,
    record_change_history,
    record_decision,
    rename_project,
    save_change_request,
    save_version,
    set_scope_freeze,
    update_project_status,
)
from core.changes import diff_requirements, latest_two, set_moscow, stability_percent
import core.auth as auth
load_dotenv()
st.set_page_config(page_title="BriefReady", page_icon="📋", layout="wide")
try:
    init_db()
except PersistenceError as _db_err:
    st.error(f"Database initialisation failed: {_db_err}")
st.html(f"<style>{(Path(__file__).parent / 'assets/style.css').read_text()}</style>")
def secret(name, default=None):
    try:
        return st.secrets[name]
    except Exception:
        return os.getenv(name, default)
EXAMPLE = ("Build a modern online store for my bakery with product listings, a cart and online payments. "
           "It must be live by Friday. We will send photos next month, and the site needs all product photos at launch. "
           "Keep it simple and user-friendly.")
s = st.session_state
s.setdefault("auth_page", "Login")


def _auth_gate():
    """Require a valid authenticated session before any app page renders."""
    return auth.require_auth()


def render_login_page():
    """Render the Login page for unauthenticated visitors."""
    st.header("Sign in to BriefReady")
    with st.form("login_form"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login")
    if submitted:
        try:
            auth.login_user(email, password)
            st.rerun()
        except auth.AuthError as e:
            st.error(str(e))
    if st.button("Need an account? Register"):
        s.auth_page = "Register"
        st.rerun()


def render_register_page():
    """Render the Register page for unauthenticated visitors."""
    st.header("Create your account")
    with st.form("register_form"):
        full_name = st.text_input("Full name")
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        confirm_password = st.text_input("Confirm password", type="password")
        org_name = st.text_input("Organisation (optional)")
        submitted = st.form_submit_button("Register")
    if submitted:
        if password != confirm_password:
            st.error("Passwords do not match.")
        else:
            try:
                auth.register_user(email, password, full_name, org_name or None)
                st.success("Account created. Sign in with your email and password.")
            except auth.AuthError as e:
                st.error(str(e))
    if st.button("Already have an account? Login"):
        s.auth_page = "Login"
        st.rerun()


def _brief_project_name():
    """Resolve the active project's name for export file naming (Req 31.6).

    Reads existing session state and the Persistence Layer only; falls back to
    "brief" when no project is loaded or the lookup fails.
    """
    pid = s.get("project_id")
    if pid:
        try:
            rec = get_project(pid)
            if rec is not None and rec.name:
                return rec.name
        except PersistenceError:
            pass
    return "brief"


def _clipboard_html(brief_text):
    """Build the copy-to-clipboard component markup (Requirement 31.1).

    The brief text is embedded as a JSON string literal (quotes, backslashes
    and newlines escaped; `</` escaped so the payload cannot close the script
    tag). The snippet tries the async Clipboard API first and falls back to a
    hidden textarea + document.execCommand('copy') when the API is unavailable
    or the write is rejected (e.g. insecure context).
    """
    payload = json.dumps(brief_text or "").replace("</", "<\\/")
    return (
        "<button id='brief-copy-btn' style='padding:6px 14px;border-radius:8px;"
        "border:1px solid #475569;background:#1e293b;color:#f1f5f9;"
        "cursor:pointer'>Copy brief to clipboard</button>"
        "<script>\n"
        "(function() {\n"
        "  var btn = document.getElementById('brief-copy-btn');\n"
        "  var text = " + payload + ";\n"
        "  function fallback() {\n"
        "    var ta = document.createElement('textarea');\n"
        "    ta.value = text; document.body.appendChild(ta); ta.select();\n"
        "    var ok = false;\n"
        "    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }\n"
        "    document.body.removeChild(ta); report(ok);\n"
        "  }\n"
        "  function report(ok) {\n"
        "    btn.textContent = ok ? 'Copied to clipboard' : 'Copying failed — use the fallback box';\n"
        "  }\n"
        "  btn.addEventListener('click', function() {\n"
        "    if (navigator.clipboard && window.isSecureContext) {\n"
        "      navigator.clipboard.writeText(text).then(function() { report(true); }, fallback);\n"
        "    } else { fallback(); }\n"
        "  });\n"
        "})();\n"
        "</script>"
    )


def _render_brief_exports(brief_text=None):
    """Render the brief export controls (Requirements 31.1–31.7).

    Clipboard copy, Markdown download, PDF download and single-section export.
    Every control is a pure read of existing session state: nothing in
    st.session_state is written, so exporting one section can never alter any
    other section or unrelated key (s.answers, s.tasks, s.project_id, ...).
    Pass brief_text=None to render disabled controls with an explanatory
    message when no Analysis has been generated yet (Requirement 31.5).
    """
    ready = bool(brief_text)
    project_name = _brief_project_name()
    stem = export_file_stem(project_name)
    copy_col, md_col, pdf_col = st.columns(3)

    if not ready:
        st.info("Generate an analysis first — brief copy and export actions stay "
                "disabled until a brief exists.")

    with copy_col:
        copy_clicked = st.button("Copy to Clipboard", key="brief_copy_btn", disabled=not ready)
    with md_col:
        st.download_button("Download Markdown", brief_text or "", file_name=f"{stem}.md",
                           mime="text/markdown", key="brief_md_btn", disabled=not ready)
    with pdf_col:
        if ready:
            import tempfile
            try:
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                    tmp_path = tmp.name
                export_brief_pdf(brief_text, tmp_path)
                with open(tmp_path, "rb") as f:
                    pdf_bytes = f.read()
                os.unlink(tmp_path)
                st.download_button("Download PDF", pdf_bytes, file_name=f"{stem}.pdf",
                                   mime="application/pdf", key="brief_pdf_btn")
            except Exception as e:
                st.error(f"PDF export failed ({type(e).__name__}): {e}. "
                         "No file is offered for download.")
        else:
            st.download_button("Download PDF", "", file_name=f"{stem}.pdf",
                               mime="application/pdf", key="brief_pdf_btn", disabled=True)

    if copy_clicked:
        components.html(_clipboard_html(brief_text), height=44)
        st.success("Copied to clipboard")
        st.caption("If your browser blocked the clipboard, copy the text manually below.")
        st.text_area("Select all and copy", brief_text, height=200,
                     key=f"brief_copy_fallback{hash(brief_text)}")

    if ready:
        sections = split_brief_sections(brief_text)
        if sections:
            with st.expander("Export a single section"):
                st.caption("Each button downloads that section only, formatted as plain "
                           "Markdown. The rest of the brief is left unchanged.")
                sec_cols = st.columns(3)
                for idx, (title, body) in enumerate(sections):
                    with sec_cols[idx % 3]:
                        st.download_button(
                            title,
                            body,
                            file_name=f"{export_file_stem(project_name + ' ' + title)}.md",
                            mime="text/markdown",
                            key=f"brief_section_btn{idx}",
                        )


import account
import review_mode
import extras
import google_auth
import iris


def _go(target):
    s.nav = target


_current_user = auth.get_current_user()
if _current_user is None:
    st.html("<div class='hero'><h1>BriefReady</h1><p>Clarity Before Commitment. Turn a vague client request into a brief you can check.</p></div>")
    auth_choice = st.sidebar.radio("Account", ["Login", "Register"],
                                    index=0 if s.auth_page == "Login" else 1)
    s.auth_page = auth_choice
    if auth_choice == "Login":
        render_login_page()
        google_auth.login_button()
    else:
        render_register_page()
    st.stop()

_auth_gate()
account.apply_defaults(_current_user.id)
st.sidebar.html("<div class='brand'><b>◆</b> BriefReady<small>Turn client requests into clear project briefs</small></div>")
st.sidebar.button("＋ New brief", type="primary", use_container_width=True, on_click=_go, args=("Workspace",))
page = st.sidebar.radio("Go to", ["Workspace", "Dashboard", "Requirements", "Intelligence", "Evidence", "Clarification Studio", "Specification", "Project", "Projects", "Profile", "Settings", "Review"], key="nav")
extras.sidebar(_current_user.id)
iris.panel(_current_user.id, secret("GROQ_API_KEY"), secret("GROQ_MODEL", MODEL))
st.sidebar.divider()
st.sidebar.markdown(f"Signed in as **{st.session_state.get('user_email') or _current_user.email}**")
if st.sidebar.button("Logout"):
    google_auth.logout()
    st.rerun()
if page == "Workspace":
    extras.onboarding(_current_user.id)
    for col, (tag, title, text) in zip(st.columns(3), [("1", "Paste", "Add the client's request as written."),
            ("2", "Check", "See what is confirmed, unclear, missing or in conflict."),
            ("3", "Agree", "Resolve questions and export the brief.")]):
        with col:
            card(tag, title, [("", text)])
    if st.button("Use example request"):
        s.request = EXAMPLE
    text = st.text_area("Client request", value=s.get("request", ""), max_chars=MAX_CHARS, height=220)
    if st.button("Analyse request", type="primary"):
        key = secret("GROQ_API_KEY")
        if not key:
            st.error("Add GROQ_API_KEY to .env or Streamlit secrets, then try again.")
        else:
            try:
                with st.spinner("Analysing the request"):
                    s.base = analyse(text, Groq(api_key=key, timeout=60, max_retries=5), secret("GROQ_MODEL", MODEL))
                s.request, s.answers, s.run = text, {}, s.get("run", 0) + 1
                s.verdicts, s.history, s.impact = {}, [], None
                st.success("Done. Open the Dashboard.")
                st.button("Open brief", on_click=_go, args=("Dashboard",))
            except (ValueError, RuntimeError) as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Groq request failed ({type(e).__name__}). Check your key and connection.")
    st.stop()
if page == "Profile":
    profile_user = auth.get_current_user()
    if profile_user is None:
        auth.logout_user()
        st.info("Your session has expired. Please log in again.")
        st.stop()

    st.header(f"Profile — {profile_user.full_name}")
    if s.pop("profile_saved", False):
        st.success("Profile updated successfully")

    account.profile_header(profile_user)
    st.subheader("Account details")
    st.write(f"**Full name:** {profile_user.full_name}")
    st.write(f"**Email:** {profile_user.email}")
    st.write(f"**Organisation:** {profile_user.org_name or 'No organisation set'}")

    st.subheader("Edit profile")
    full_name = st.text_input("Full name", value=profile_user.full_name, key="profile_full_name")
    email = st.text_input("Email", value=profile_user.email, key="profile_email")
    org_name = st.text_input("Organisation (optional)", value=profile_user.org_name or "",
                             key="profile_org_name")
    if st.button("Save Changes", key="profile_save_btn"):
        candidate_name = full_name.strip()
        if len(candidate_name) > 150:
            st.error("Full name must be 150 characters or fewer.")
        else:
            try:
                updated = auth.update_profile(
                    profile_user.id,
                    candidate_name,
                    email.strip(),
                    org_name.strip() or None,
                )
                st.session_state["user_email"] = updated.email
                s.profile_saved = True
                st.rerun()
            except auth.AuthError as e:
                st.error(str(e))
    account.profile_details(profile_user)
    st.stop()
elif page == "Settings":
    settings_user = auth.get_current_user()
    if settings_user is None:
        auth.logout_user()
        st.info("Your session has expired. Please log in again.")
        st.stop()

    st.header("Settings")

    sec, pref, acc, about = st.tabs(["Security", "Workspace", "Account", "About"])
    with sec:
        st.subheader("Change Password")
        current_password = st.text_input("Current password", type="password",
                                         key="settings_current_password")
        new_password = st.text_input("New password", type="password",
                                     key="settings_new_password")
        confirm_new_password = st.text_input("Confirm new password", type="password",
                                             key="settings_confirm_password")
        if st.button("Change Password", key="settings_change_password_btn"):
            if new_password != confirm_new_password:
                st.error("Passwords do not match")
            else:
                try:
                    auth.change_password(st.session_state["user_id"],
                                         current_password, new_password)
                    st.success("Password changed successfully")
                except auth.AuthError as e:
                    st.error(str(e))

    with pref:
        account.preferences(settings_user)
    with acc:
        st.subheader("Account Information")
        st.write(f"**Full name:** {settings_user.full_name}")
        st.write(f"**Email:** {settings_user.email}")
        st.write(f"**Member since:** {settings_user.created_at[:10]}")
    with about:
        st.write("**BriefReady** turns a vague client request into a brief you can check.")
    st.stop()
if page == "Project" and s.get("project_id"):
    if not account.project_header(s.project_id, s.get("user_id")):
        s.project_id = None
if page == "Project" and "base" not in s:
    # Brief page without an Analysis: export/copy controls render disabled (Req 31.5).
    st.header("Project brief")
    _render_brief_exports(None)
    st.stop()
if "base" not in s:
    st.info("No brief is open. Start a new one or pick a saved project.")
    st.button("Start a new brief", type="primary", on_click=_go, args=("Workspace",), key="empty_new")
    st.button("View projects", on_click=_go, args=("Projects",), key="empty_projects")
    st.stop()
a = apply_answers(s.base, s.answers)
s.setdefault("verdicts", {}); s.setdefault("history", [])
s.setdefault("undo_stack", []); s.setdefault("redo_stack", [])
s.setdefault("project_id", None); s.setdefault("version_id", None)
s.setdefault("review_doc", None); s.setdefault("decisions", [])
if s.get("impact"):
    for name in type(s.impact).model_fields:
        setattr(a, name, getattr(s.impact, name).copy())
a.scope_risks = [x for x in a.scope_risks if s.answers.get(f"SCOPE:{x.title}", ("unsure",))[0] == "unsure"]
a = review(a, s.verdicts)
if page not in ("Dashboard", "Project"):
    with st.expander("Original client request"):
        st.text(s.get("request", ""))
rows = cards
if page in ("Dashboard", "Project") and st.toggle("Review mode", key="review_on"):
    review_mode.render(a, s.get("request", ""))
    st.stop()
if page == "Project" and s.get("project_id"):
    brief_board(a, s.get("request", ""), _go)
    account.deliverables_checklist(s.project_id, a.deliverables)
    extras.timeline(s.project_id)
    st.divider()
if page == "Dashboard":
    brief_board(a, s.get("request", ""), _go)
    st.divider()
    st.subheader("Readiness and projects")
    count = lambda x: sum(r.status == x for r in a.requirements)
    stats = [("Requirements", len(a.requirements)), ("Confirmed", count("CONFIRMED")), ("Unclear", count("UNCLEAR")),
             ("Missing", count("MISSING")), ("Scope risks", len(a.scope_risks)),
             ("Contradictions", len(a.contradictions)), ("Open questions", len(a.clarification_questions))]
    tiles(stats)

    # ── Readiness Score ──────────────────────────────────────────────
    _total_reqs = len(a.requirements)
    confirmed_pct = round(100 * count("CONFIRMED") / _total_reqs) if _total_reqs else 0
    answered_pct  = round(100 * len(s.answers) / len(s.base.clarification_questions)) if s.base.clarification_questions else 100
    moscow_pct    = round(100 * sum(1 for r in a.requirements if r.moscow) / _total_reqs) if _total_reqs else 0
    readiness     = compute_readiness_score(a.coverage_score, confirmed_pct, answered_pct, moscow_pct)
    readiness_gauge(readiness)

    # ── Readiness banners ────────────────────────────────────────────
    if readiness >= 80:
        st.success(f"✅ Specification is ready for development hand-off (Readiness Score: {readiness}%)")
    elif readiness < 50:
        factor_names = ["Coverage Score", "Confirmed Requirements", "Questions Answered", "MoSCoW Priorities"]
        factor_values = [
            a.coverage_score * 0.3,
            confirmed_pct    * 0.3,
            answered_pct     * 0.2,
            moscow_pct       * 0.2,
        ]
        sorted_factors = sorted(zip(factor_values, factor_names))[:3]
        top3 = ", ".join(name for _, name in sorted_factors)
        st.warning(f"⚠️ Readiness Score is {readiness}%. Top contributing gaps: {top3}.")

    # ── Coverage Score tile ──────────────────────────────────────────
    st.metric("Coverage Score", f"{a.coverage_score}%")

    # ── Scope Stability Indicator ────────────────────────────────────
    if s.get("project_id"):
        try:
            _pair = latest_two(list_versions(s.project_id))
            if _pair:
                from core.schemas import Analysis as _Analysis
                _prev, _latest = (_Analysis.model_validate_json(v.analysis_json).requirements for v in _pair)
                _diff = diff_requirements(_prev, _latest)
                st.metric("Scope Stability", f"{stability_percent(_prev, _latest)}%",
                          help=f"Version {_pair[0].version_number} to {_pair[1].version_number}: "
                               f"{len(_diff['added'])} added, {len(_diff['modified'])} modified, "
                               f"{len(_diff['removed'])} removed")
        except PersistenceError as e:
            st.error(str(e))
        except Exception:
            pass

    # ── Clarification Progress ───────────────────────────────────────
    _answered_count   = len(s.answers)
    _pending_count    = len(s.base.clarification_questions) - _answered_count
    _unresolved_count = sum(1 for _qid, (_out, _) in s.answers.items() if _out == "unsure")
    _col_a, _col_b, _col_c = st.columns(3)
    _col_a.metric("Questions Answered",  _answered_count)
    _col_b.metric("Questions Pending",   max(_pending_count, 0))
    _col_c.metric("Unresolved (Unsure)", _unresolved_count)

    st.text(a.project_overview)
    overview(a, s.request)

    # ── Your projects (user-scoped, from the Persistence Layer only) ──
    st.divider()
    st.subheader("Your projects")
    dash_name_col, dash_create_col = st.columns([3, 1])
    with dash_name_col:
        dash_new_name = st.text_input("New project name", key="dash_new_project_name")
    with dash_create_col:
        st.write("")  # align the button with the input row
        if st.button("Create project", key="dash_create_project_btn"):
            candidate = dash_new_name.strip() if dash_new_name else ""
            if not (1 <= len(candidate) <= 100):
                st.error(
                    "Project name must be between 1 and 100 characters "
                    "(whitespace-only names are rejected)."
                )
            else:
                try:
                    created = create_project(candidate, user_id=s.get("user_id"))
                    s.project_id = created.id
                    s.version_id = None
                    st.success(f"Project '{created.name}' created (ID {created.id}).")
                    st.rerun()
                except PersistenceError as e:
                    st.error(str(e))
    try:
        dash_projects = list_projects(user_id=s.get("user_id"))
    except PersistenceError as e:
        dash_projects = []
        st.error(str(e))
    if dash_projects:
        for dp in dash_projects:
            last_version_at = None
            try:
                dp_versions = list_versions(dp.id)
                last_version_at = (
                    dp_versions[-1].created_at if dp_versions else None
                )
            except PersistenceError as e:
                st.error(str(e))
            if last_version_at is None:
                st.write(
                    f"**{dp.name}** · {dp.status} · "
                    f"Last version: {dp.created_at} (creation date — no versions yet)"
                )
            else:
                st.write(
                    f"**{dp.name}** · {dp.status} · Last version: {last_version_at}"
                )
        st.caption(
            "Projects shown are your own, loaded from the database — no demo "
            "or placeholder projects are displayed."
        )
    else:
        st.info("No projects yet. Create one above or from the Projects page.")
elif page == "Requirements":

    def _save_moscow(req_id, key):
        lists = [s.base.requirements] + ([s.impact.requirements] if s.get("impact") else [])
        set_moscow(lists, req_id, s[key], datetime.now().isoformat())

    statuses = ["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"]
    pick = st.multiselect("Status", statuses, statuses)
    cats = st.multiselect("Category", sorted({r.category for r in a.requirements}))
    q = st.text_input("Search").lower()
    MOSCOW_ORDER = {"Must": 0, "Should": 1, "Could": 2, "Won't": 3}
    order = st.selectbox("Sort by", ["id", "status", "category", "confidence", "MoSCoW priority"])
    filtered = [r for r in a.requirements
                if r.status in pick
                and (not cats or r.category in cats)
                and q in r.description.lower()]
    if order == "MoSCoW priority":
        filtered = sorted(filtered, key=lambda r: MOSCOW_ORDER.get(r.moscow, 99))
    else:
        filtered = sorted(filtered, key=lambda r: getattr(r, order))
    MOSCOW_OPTIONS = ["Must", "Should", "Could", "Won't"]
    for r in filtered:
        with st.expander(f"{r.id} · {r.status} · {r.description[:80]}"):
            card(r.status, r.description,
                 [(k.replace("_", " ").capitalize() + ":",
                   ", ".join(v) if isinstance(v, list) else v)
                  for k, v in [("id", r.id), ("category", r.category),
                                ("confidence", r.confidence), ("explanation", r.explanation),
                                ("moscow", r.moscow or "—"),
                                ("moscow justification", r.moscow_justification or "—")] if v])
            key = f"moscow_{s.get('run')}_{s.get('project_id')}_{s.get('version_id')}_{r.id}"
            st.selectbox(
                "MoSCoW priority",
                MOSCOW_OPTIONS,
                index=MOSCOW_OPTIONS.index(r.moscow) if r.moscow in MOSCOW_OPTIONS else None,
                placeholder="Not set",
                key=key,
                on_change=_save_moscow,
                args=(r.id, key),
            )
elif page == "Intelligence":
    SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    sorted_risks = sorted(a.scope_risks, key=lambda r: SEVERITY_ORDER.get(r.severity or "Low", 3))
    tabs = st.tabs(["Ambiguity", "Scope radar", "Risk Heatmap", "Contradictions", "Dependencies", "Questions"])
    with tabs[1]:
        radar(sorted_risks)
        for col, p in zip(st.columns(3), ["P1", "P2", "P3"]):
            col.metric(f"{p} scope risks", sum(x.priority == p for x in sorted_risks))
        rows(sorted_risks)
    with tabs[2]:
        risk_heatmap(sorted_risks)
    with tabs[0]:
        rows(a.ambiguities)
    with tabs[3]:
        rows(a.contradictions)
    with tabs[4]:
        dependency_graph_v2(a, s.verdicts)
        st.caption("Amber nodes are unresolved. Check the basis column: inferred links are AI suggestions.")
        for d in a.dependencies:
            rows([d])
            if d.basis == "inferred":
                c1, c2 = st.columns(2)
                for col, label, v in [(c1, "Validate", True), (c2, "Reject", False)]:
                    if col.button(label, key=f"{label}{d.source}{d.target}"):
                        s.verdicts[(d.source, d.target)] = v
                        st.rerun()
        if st.button("Reset dependency reviews"):
            s.verdicts = {}
            st.rerun()
    with tabs[5]:
        matrix(a.clarification_questions)
elif page == "Clarification Studio":
    st.caption("Answers here are simulated client responses. Nothing is sent to a client.")

    # --- Global Undo / Redo buttons ---
    undo_col, redo_col = st.columns(2)
    with undo_col:
        if st.button("⬅ Undo", disabled=not s.undo_stack):
            qid, prev_outcome, prev_ans = s.undo_stack.pop()
            # capture current state before restoring
            cur_outcome, cur_ans = s.answers.get(qid, ("unsure", ""))
            s.redo_stack.append((qid, cur_outcome, cur_ans))
            if prev_ans:
                s.answers[qid] = (prev_outcome, prev_ans)
            else:
                s.answers.pop(qid, None)
            s.history.append(f"[{datetime.now().isoformat()}] Undid {qid}")
            s.impact = None
            st.rerun()
    with redo_col:
        if st.button("➡ Redo", disabled=not s.redo_stack):
            qid, redo_outcome, redo_ans = s.redo_stack.pop()
            cur_outcome, cur_ans = s.answers.get(qid, ("unsure", ""))
            s.undo_stack.append((qid, cur_outcome, cur_ans))
            if redo_ans:
                s.answers[qid] = (redo_outcome, redo_ans)
            else:
                s.answers.pop(qid, None)
            s.history.append(f"[{datetime.now().isoformat()}] Redid {qid}")
            s.impact = None
            st.rerun()

    # --- Question loop ---
    for q in sorted(s.base.clarification_questions + scope_questions(s.base), key=lambda x: x.priority):
        with st.expander(f"{q.priority} · {q.id} · {'answered' if q.id in s.answers else 'open'}"):
            st.text(f"{q.question}\nWhy: {q.reason}\nImpact: {q.impact}")
            labels = {"yes": "Yes, include it", "no": "No, leave it out", "unsure": "Still unsure"}
            old = s.answers.get(q.id, ("unsure", ""))
            old_outcome, old_ans = old[0], old[1]
            outcome = st.radio("Client's decision", list(labels), list(labels).index(old_outcome), format_func=labels.get, key=f"o{s.run}{q.id}", horizontal=True)
            ans = st.text_input("Simulated answer", old_ans, key=f"in{s.run}{q.id}")

            # --- Answer impact preview ---
            if ans.strip():
                try:
                    preview = apply_answers(s.base, {q.id: (outcome, ans.strip())})
                    base_confirmed = sum(r.status == "CONFIRMED" for r in s.base.requirements)
                    base_unclear   = sum(r.status == "UNCLEAR"   for r in s.base.requirements)
                    base_missing   = sum(r.status == "MISSING"   for r in s.base.requirements)
                    prev_confirmed = sum(r.status == "CONFIRMED" for r in preview.requirements)
                    prev_unclear   = sum(r.status == "UNCLEAR"   for r in preview.requirements)
                    prev_missing   = sum(r.status == "MISSING"   for r in preview.requirements)
                    def _delta(before, after):
                        d = after - before
                        sign = "+" if d > 0 else ""
                        return f"{before} → {after} ({sign}{d})"
                    st.caption(
                        f"**Impact preview** — "
                        f"Confirmed: {_delta(base_confirmed, prev_confirmed)} · "
                        f"Unclear: {_delta(base_unclear, prev_unclear)} · "
                        f"Missing: {_delta(base_missing, prev_missing)}"
                    )
                except Exception:
                    pass

            if st.button("Save answer", key=f"save{q.id}") and ans.strip():
                # push previous state onto undo stack, clear redo stack
                s.undo_stack.append((q.id, old_outcome, old_ans))
                s.redo_stack.clear()
                s.answers[q.id] = (outcome, ans.strip())
                s.history.append(f"[{datetime.now().isoformat()}] Saved {q.id} ({outcome}): {ans.strip()}")
                s.impact, s.recalc = None, True
                st.rerun()

    # --- Recalculate ---
    clicked = bool(s.answers) and st.button("Recalculate analysis from answers", type="primary")
    auto = s.pop("recalc", False) and secret("GROQ_API_KEY")
    if s.answers and (clicked or auto):
        try:
            with st.spinner("Recalculating"):
                s.impact = impact(a, s.answers, Groq(api_key=secret("GROQ_API_KEY"), timeout=60, max_retries=5), secret("GROQ_MODEL", MODEL))
            st.success("Updated. See Intelligence.")
        except Exception as e:
            st.error(f"Could not recalculate ({type(e).__name__}). Earlier results are unchanged.")

    # --- Before-and-after table (shown when s.impact is set) ---
    if s.get("impact"):
        st.subheader("Before vs After")
        base_counts = {
            "Confirmed": sum(r.status == "CONFIRMED" for r in s.base.requirements),
            "Unclear":   sum(r.status == "UNCLEAR"   for r in s.base.requirements),
            "Missing":   sum(r.status == "MISSING"   for r in s.base.requirements),
        }
        after_counts = {
            "Confirmed": sum(r.status == "CONFIRMED" for r in a.requirements),
            "Unclear":   sum(r.status == "UNCLEAR"   for r in a.requirements),
            "Missing":   sum(r.status == "MISSING"   for r in a.requirements),
        }
        base_counts["Total"]  = sum(base_counts.values())
        after_counts["Total"] = sum(after_counts.values())
        col_b, col_a = st.columns(2)
        with col_b:
            st.markdown("**Before**")
            for label, val in base_counts.items():
                st.write(f"{label}: {val}")
        with col_a:
            st.markdown("**After**")
            for label, val in after_counts.items():
                st.write(f"{label}: {val}")

    # --- Clarification history ---
    st.subheader("Clarification history")
    st.text("\n".join(s.history) or "No answers yet.")

    # --- Unresolved Decisions ---
    st.subheader("Unresolved Decisions")
    unresolved = [q for q in s.base.clarification_questions if q.id not in s.answers]
    if unresolved:
        for q in unresolved:
            st.write(f"**{q.id}**: {q.question}")
    else:
        st.write("All questions have been answered.")
elif page == "Evidence":
    def _rtm_to_markdown(rtm_rows):
        lines = ["| Statement | Requirements | Questions | Deliverables |",
                 "|-----------|-------------|-----------|--------------|"]
        for row in rtm_rows:
            lines.append(
                f"| {row.statement} | {', '.join(row.requirement_ids)} | "
                f"{', '.join(row.question_ids)} | {', '.join(row.deliverable_ids)} |"
            )
        return "\n".join(lines)

    # a) Coverage bar chart
    evidence_coverage_bar(a.requirements)

    # Evidence highlight on requirement selection
    ev_highlight = st.selectbox(
        "Highlight requirement evidence",
        ["(none)"] + [r.id for r in a.requirements],
        key="ev_highlight_req",
    )
    if ev_highlight != "(none)":
        highlighted_req = next((r for r in a.requirements if r.id == ev_highlight), None)
        if highlighted_req:
            highlight(s.get("request", ""), [highlighted_req])

    # b) Unsupported Claims
    st.subheader("Unsupported Claims")
    unsupported = [r for r in a.requirements if r.evidence is not None and r.evidence.strength == "Inferred"]
    cards(unsupported)
    for r in unsupported:
        if st.button("Dismiss", key=f"dismiss_{r.id}"):
            s.base = dismiss_unsupported_claim(s.base, r.id)
            st.rerun()

    # c) Manual Evidence Correction
    with st.expander("Manual Evidence Correction"):
        req_ids = [r.id for r in a.requirements]
        selected_req_id = st.selectbox("Requirement ID", req_ids, key="ev_req_id")
        new_span = st.text_input("New evidence span", key="ev_span")
        new_strength = st.selectbox("Evidence strength", ["Exact", "Partial", "Inferred"], key="ev_strength")
        if st.button("Apply correction"):
            s.base = apply_manual_correction(s.base, selected_req_id, new_span or None, new_strength)
            a = apply_answers(s.base, s.answers)
            st.rerun()

    # d) Requirement Traceability Matrix
    st.subheader("Requirement Traceability Matrix")
    if a.rtm:
        st.dataframe([row.model_dump() for row in a.rtm])
        rtm_md = _rtm_to_markdown(a.rtm)
        st.download_button("Export RTM (Markdown)", rtm_md, "rtm.md")
    else:
        st.info("No traceability matrix available. Run analysis to generate.")
elif page == "Specification":
    import tempfile
    s.setdefault("srs", None)
    if st.button("Generate SRS", type="primary"):
        with st.spinner("Generating SRS…"):
            s.srs = generate_srs(a)
    if s.srs is not None:
        col1, col2 = st.columns(2)
        col1.metric("Coverage score", f"{s.srs.coverage_score}%")
        col2.caption(f"Generated at: {s.srs.generated_at}")
        st.code(s.srs.markdown, language="markdown")
        st.download_button("SRS.md", s.srs.markdown, "srs.md", mime="text/markdown")
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name
        export_pdf(s.srs, tmp_path)
        with open(tmp_path, "rb") as f:
            pdf_bytes = f.read()
        st.download_button("SRS.pdf", pdf_bytes, "srs.pdf", mime="application/pdf")
elif page == "Projects":
    st.header("Projects")

    # --- New project form ---
    st.subheader("Create new project")
    new_project_name = st.text_input("Project name", key="new_project_name")
    if st.button("Create", key="create_project_btn"):
        if new_project_name.strip():
            try:
                created = create_project(
                    new_project_name.strip(), user_id=s.get("user_id")
                )
                s.project_id = created.id
                s.version_id = None
                st.success(f"Project '{created.name}' created (ID {created.id}).")
            except PersistenceError as e:
                st.error(str(e))
        else:
            st.warning("Enter a project name first.")

    st.divider()

    mine = list_projects(user_id=s.get("user_id"))
    for col, label in zip(st.columns(4), ["Total", "Draft", "Under Review", "Completed"]):
        col.metric(label, len(mine) if label == "Total" else sum(p.status == label for p in mine))

    # --- Project list with filters ---
    st.subheader("All projects")
    fc1, fc2, fc3, fc4 = st.columns(4)
    with fc1:
        search_q = st.text_input("Search", key="proj_search")
    with fc2:
        status_options = ["All", "Draft", "Under Review", "Approved", "Completed"]
        status_filter = st.selectbox("Status filter", status_options, key="proj_status_filter")
    with fc3:
        date_from = st.date_input("From date", value=None, key="proj_date_from")
    with fc4:
        date_to = st.date_input("To date", value=None, key="proj_date_to")

    s.setdefault("confirm_delete_id", None)
    try:
        projects = list_projects(
            user_id=s.get("user_id"),
            search=search_q,
            status=None if status_filter == "All" else status_filter,
            date_from=date_from.isoformat() if date_from else None,
            date_to=date_to.isoformat() if date_to else None,
        )

        # --- Delete confirmation prompt (shown only when a Delete was clicked) ---
        if s.confirm_delete_id is not None:
            pending_proj = next(
                (p for p in projects if p.id == s.confirm_delete_id), None
            )
            if pending_proj is None:
                s.confirm_delete_id = None
            else:
                st.warning(
                    f"Delete project '{pending_proj.name}'? This permanently removes "
                    "the project and all its versions, change history, decision "
                    "records and change requests."
                )
                conf_col, cancel_col = st.columns(2)
                with conf_col:
                    if st.button("Confirm Delete", key="confirm_delete_btn"):
                        try:
                            delete_project(
                                s.confirm_delete_id, s.get("user_id")
                            )
                            if s.get("project_id") == s.confirm_delete_id:
                                s.project_id = None
                                s.version_id = None
                                s.review_doc = None
                                s.decisions = []
                            st.success(
                                f"Project '{pending_proj.name}' deleted."
                            )
                            s.confirm_delete_id = None
                            st.rerun()
                        except PersistenceError as e:
                            st.error(
                                f"Deletion failed; your project is unchanged. {e}"
                            )
                with cancel_col:
                    if st.button("Cancel", key="cancel_delete_btn"):
                        s.confirm_delete_id = None
                        st.rerun()

        extras.export_centre(projects, s.get("user_id"))
        view_col, sort_col = st.columns(2)
        view = view_col.radio("View", ["List", "Grid"], horizontal=True, key="proj_view")
        order = sort_col.selectbox("Sort by", ["Last updated", "Newest", "Name"], key="proj_sort")
        field = {"Last updated": "updated_at", "Newest": "created_at", "Name": "name"}[order]
        projects = sorted(projects, key=lambda p: getattr(p, field).lower(), reverse=order != "Name")
        if projects:
            cells = st.columns(3 if view == "Grid" else 1)
            for n, proj in enumerate(projects):
                with cells[n % len(cells)].expander(f"{proj.name} — {proj.status}"):
                    st.write(f"**Created:** {proj.created_at}")
                    st.write(f"**Updated:** {proj.updated_at}")
                    if st.button("Open", key=f"open_proj_{proj.id}"):
                        try:
                            vr = load_latest_version(
                                proj.id, user_id=s.get("user_id")
                            )
                        except PersistenceError as e:
                            vr = None
                            st.error(str(e))
                        if vr:
                            from core.schemas import Analysis
                            s.base = review_mode.restore(vr.id, proj.id, Analysis.model_validate_json(vr.analysis_json))
                            s.answers = {}
                            s.tasks = json.loads(vr.tasks_json)
                            s.project_id = proj.id
                            s.version_id = vr.id
                            s.request = account.project_data(proj.id).get("request", "")
                            s.run, s.impact = s.get("run", 0) + 1, None
                            s.pending_nav = "Project"
                            st.rerun()
                        else:
                            s.pop("base", None)
                            s.project_id, s.version_id, s.request = proj.id, None, ""
                            s.pending_nav = "Project"
                            st.rerun()

                    # --- Rename UI ---
                    rename_col, rename_btn_col = st.columns([3, 1])
                    with rename_col:
                        new_name = st.text_input(
                            "New name", key=f"rename_input_{proj.id}"
                        )
                    with rename_btn_col:
                        st.write("")  # align button with the input row
                        if st.button("Rename", key=f"rename_btn_{proj.id}"):
                            candidate = new_name.strip() if new_name else ""
                            if not (1 <= len(candidate) <= 100):
                                st.error(
                                    "Project name must be between 1 and 100 "
                                    "characters (whitespace-only names are rejected)."
                                )
                            else:
                                try:
                                    rename_project(
                                        proj.id, candidate, s.get("user_id")
                                    )
                                    st.success(
                                        f"Project renamed to '{candidate}'."
                                    )
                                    st.rerun()
                                except PersistenceError as e:
                                    st.error(str(e))

                    # --- Delete UI ---
                    if st.button("Delete", key=f"delete_btn_{proj.id}"):
                        s.confirm_delete_id = proj.id
                        st.rerun()
        else:
            st.info("No projects found.")
    except PersistenceError as e:
        st.error(str(e))

    st.divider()

    # --- Status update (only when a project is active) ---
    if s.get("project_id"):
        st.subheader("Update project status")
        new_status = st.selectbox(
            "Project status",
            ["Draft", "Under Review", "Approved", "Completed"],
            key="proj_status_update",
        )
        if st.button("Update status", key="update_proj_status_btn"):
            try:
                update_project_status(s.project_id, new_status)
                st.success(f"Status updated to '{new_status}'.")
            except PersistenceError as e:
                st.error(str(e))

        st.divider()

        # --- Version history ---
        st.subheader("Version history")
        try:
            versions = list_versions(s.project_id)
            if versions:
                for vr in versions:
                    with st.expander(f"v{vr.version_number} — {vr.created_at}"):
                        st.write(f"**Summary:** {vr.change_summary or '—'}")
                        if st.button("Load this version", key=f"load_ver_{vr.id}"):
                            from core.schemas import Analysis
                            s.base = Analysis.model_validate_json(vr.analysis_json)
                            s.answers = {}
                            s.tasks = json.loads(vr.tasks_json)
                            s.version_id = vr.id
                            st.rerun()
            else:
                st.info("No versions saved yet.")
        except PersistenceError as e:
            st.error(str(e))

        st.divider()

        # --- Change history ---
        st.subheader("Change history")
        try:
            history_rows = list_change_history(s.project_id)
            if history_rows:
                for row in history_rows:
                    st.write(
                        f"**v{row.version_number}** · {row.timestamp} · {row.summary} — "
                        f"{len(row.added)} added, {len(row.modified)} modified, {len(row.removed)} removed"
                    )
            else:
                st.info("No change history yet.")
        except PersistenceError as e:
            st.error(str(e))
elif page == "Review":
    st.header("Client Review")

    # Require an active project
    if not s.get("project_id"):
        st.info("Open or create a project first (Projects page) to use the Review workflow.")
        st.stop()

    # 1. Generate Review Document
    if st.button("Generate Review Document", type="primary"):
        s.review_doc = generate_review(a, s.project_id, s.version_id or 0)
        s.decisions = []
        st.rerun()

    if s.review_doc is None:
        st.info("Click 'Generate Review Document' to begin the review workflow.")
        st.stop()

    doc = s.review_doc

    # 2. Requirements table with Approve / Reject per row
    st.subheader("Requirements")
    confirmed_reqs = doc.requirements  # list of dicts: id, description, moscow, status, acceptance

    total_reqs = len(confirmed_reqs)

    # Build a lookup of existing decisions for this session
    decided_ids = {d.requirement_id: d.kind for d in s.decisions}

    for req in confirmed_reqs:
        req_id = req["id"]
        decision_status = decided_ids.get(req_id, "pending")
        status_label = {"approved": "✅ Approved", "rejected": "❌ Rejected"}.get(decision_status, "⏳ Pending")

        with st.expander(f"{req_id} · {req.get('moscow', '—')} · {req.get('description', '')[:80]} — {status_label}"):
            st.write(f"**Description:** {req.get('description', '')}")
            st.write(f"**MoSCoW:** {req.get('moscow', '—')}")
            st.write(f"**Status:** {req.get('status', '')}")
            st.write(f"**Acceptance Criteria:** {req.get('acceptance', '')}")

            if decision_status == "pending":
                col_a, col_r = st.columns(2)
                with col_a:
                    if st.button("Approve", key=f"approve_{req_id}"):
                        dec = DecisionRecord(
                            id=f"dec_{req_id}_approved",
                            kind="approved",
                            requirement_id=req_id,
                            analyst="analyst",
                            reason="",
                            timestamp=datetime.now().isoformat(),
                        )
                        try:
                            record_decision(s.project_id, dec)
                        except PersistenceError as e:
                            st.error(str(e))
                        else:
                            s.decisions.append(dec)
                            st.rerun()
                with col_r:
                    reject_reason = st.text_input("Rejection reason (required)", key=f"reason_{req_id}")
                    if st.button("Reject", key=f"reject_{req_id}"):
                        if not reject_reason.strip():
                            st.warning("Please provide a rejection reason before rejecting.")
                        else:
                            dec = DecisionRecord(
                                id=f"dec_{req_id}_rejected",
                                kind="rejected",
                                requirement_id=req_id,
                                analyst="analyst",
                                reason=reject_reason.strip(),
                                timestamp=datetime.now().isoformat(),
                            )
                            try:
                                record_decision(s.project_id, dec)
                            except PersistenceError as e:
                                st.error(str(e))
                            else:
                                s.decisions.append(dec)
                                st.rerun()
            else:
                st.write(f"**Decision:** {status_label}")
                if decision_status == "rejected":
                    matched = next((d for d in s.decisions if d.requirement_id == req_id), None)
                    if matched:
                        st.write(f"**Reason:** {matched.reason}")

    # 3. Approval Summary + Readiness Score
    st.divider()
    st.subheader("Approval Summary")
    summary = compute_approval_summary(s.decisions, total_reqs)
    c1, c2, c3 = st.columns(3)
    c1.metric("Approved", summary["approved"])
    c2.metric("Rejected", summary["rejected"])
    c3.metric("Pending", summary["pending"])

    # Readiness Score
    confirmed_count = sum(r.status == "CONFIRMED" for r in a.requirements)
    total_reqs_all = len(a.requirements)
    confirmed_pct = round(100 * confirmed_count / total_reqs_all) if total_reqs_all else 0
    answered_pct = round(100 * len(s.answers) / len(s.base.clarification_questions)) if s.base.clarification_questions else 100
    moscow_pct = round(100 * sum(1 for r in a.requirements if r.moscow) / total_reqs_all) if total_reqs_all else 0
    readiness = compute_readiness_score(a.coverage_score, confirmed_pct, answered_pct, moscow_pct)
    readiness_gauge(readiness)

    # 4. Scope Freeze
    st.divider()
    pending_count = summary["pending"]
    scope_frozen = doc.scope_frozen
    if not scope_frozen:
        if st.button("🔒 Scope Freeze", disabled=(pending_count > 0), key="scope_freeze_btn"):
            if s.get("version_id"):
                try:
                    set_scope_freeze(s.project_id, s.version_id)
                    update_project_status(s.project_id, "Approved")
                    doc.scope_frozen = True
                    st.success("Scope frozen and project status set to Approved.")
                    st.rerun()
                except PersistenceError as e:
                    st.error(str(e))
            else:
                st.warning("Save the analysis to a project version first (Project page → 'Save to project').")
        if pending_count > 0:
            st.caption(f"Scope Freeze is disabled until all {pending_count} pending requirement(s) have a decision.")
    else:
        st.success("Scope is frozen for this version.")

    # 5. Change Requests (visible after scope freeze)
    if scope_frozen and s.get("version_id"):
        st.divider()
        st.subheader("Change Requests")
        cr_description = st.text_input("Describe new requirement / change request", key="cr_description")
        cr_category = st.text_input("Category (optional)", key="cr_category")
        if st.button("Submit Change Request", key="submit_cr_btn"):
            if cr_description.strip():
                cr = ChangeRequest(
                    id="",
                    description=cr_description.strip(),
                    category=cr_category.strip(),
                    frozen_version_id=s.version_id,
                    timestamp=datetime.now().isoformat(),
                )
                try:
                    saved_cr = save_change_request(cr)
                    st.success(f"Change request submitted (ID {saved_cr.id}).")
                    st.rerun()
                except PersistenceError as e:
                    st.error(str(e))
            else:
                st.warning("Enter a description for the change request.")

        # List existing change requests
        try:
            existing_crs = list_change_requests(s.project_id)
            if existing_crs:
                st.markdown("**Submitted Change Requests:**")
                for cr in existing_crs:
                    st.write(f"- **{cr.id}** · {cr.timestamp} · _{cr.category}_ · {cr.description}")
            else:
                st.info("No change requests yet.")
        except PersistenceError as e:
            st.error(str(e))

    # 6. Decision Records log
    st.divider()
    st.subheader("Decision Records")
    try:
        all_decisions = list_decisions(s.project_id)
        if all_decisions:
            for d in all_decisions:
                st.write(f"**{d.id}** · {d.kind.capitalize()} · req `{d.requirement_id}` · {d.timestamp}" +
                         (f" · _{d.reason}_" if d.reason else ""))
        else:
            st.info("No decisions recorded yet.")
    except PersistenceError as e:
        st.error(str(e))

    # 7. Export Review Doc
    st.divider()
    st.download_button("Export review.md", doc.markdown, "review.md", mime="text/markdown")

else:
    generated = brief(a, s.answers)
    if s.get("generated") != generated:
        edited_by_user = s.get("draft") != s.get("generated") and s.get("task_run") == s.get("run")
        s.generated, s.draft = generated, (s.draft if edited_by_user else generated)
        fresh = [{"done": False, **t.model_dump()} for t in a.deliverables]
        same = s.get("task_run") == s.get("run")
        s.tasks = merge_tasks(fresh, s.gen_tasks, s.live) if same else fresh
        s.live, s.gen_tasks, s.task_run = s.tasks, fresh, s.get("run")
    st.caption("Saving or undoing an answer regenerates the brief and checklist, updating the brief. If you edited it, your text is kept until you choose to replace it. Checklist changes are kept.")
    if s.draft != generated and st.button("Replace my text with the latest generated brief"):
        s.draft = generated
    s.editor = s.draft  # restore after page changes
    st.text_area("Editable brief", key="editor", height=450, on_change=lambda: s.update(draft=s.editor))
    with st.expander("Copy brief (icon at top right)"):
        st.code(s.draft, language="markdown")
    _render_brief_exports(s.draft)
    if s.get("project_id"):
        st.divider()
        if st.button("Save to project", key="save_to_project_btn"):
            try:
                pid = s.project_id
                prev_vr = load_latest_version(pid, user_id=s.get("user_id"))
                if prev_vr:
                    from core.schemas import Analysis as _Analysis
                    prev_analysis = _Analysis.model_validate_json(prev_vr.analysis_json)
                else:
                    prev_analysis = None
                vr = save_version(
                    pid, a, s.live or [], user_id=s.get("user_id")
                )
                if s.get("request"):
                    account.save_project(pid, {"request": s.request})
                record_change_history(pid, vr, prev_analysis)
                s.version_id = vr.id
                st.toast("Saved!", icon="✅")
            except PersistenceError as e:
                st.error(str(e))
    cols = ["done", "title", "description", "requirement_id", "acceptance"]
    ek = f"ed{hash(generated)}"
    if ek not in s:  # returning to this page: start from the last edited rows
        s.tasks = s.live
    try:
        edited = st.data_editor(s.tasks or [dict.fromkeys(cols, "") | {"done": False}], num_rows="dynamic", key=ek)
        s.live = edited
        done = sum(bool(t.get("done")) for t in edited)
        st.progress(done / len(edited) if edited else 0.0, f"{done} of {len(edited)} tasks done")
    except ImportError:
        st.warning("Task checklist requires pandas/numpy. Install compatible versions to edit tasks.")
        edited = s.tasks or []
        done = sum(bool(t.get("done")) for t in edited)
        st.progress(done / len(edited) if edited else 0.0, f"{done} of {len(edited)} tasks done")
