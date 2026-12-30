"""Onboarding, search, shortcuts, notifications, timeline and export centre."""
import csv
import io
import json

import streamlit as st
import streamlit.components.v1 as components

import account
import review_mode
from core.db import list_change_history, list_projects, list_versions, load_latest_version
from core.schemas import Analysis

SHORTCUTS = """<script>
const d = window.parent.document;
if (!d.getElementById('br-keys')) {
  const s = d.createElement('script'); s.id = 'br-keys';
  s.textContent = `document.addEventListener('keydown', e => {
    const find = (q, t) => [...document.querySelectorAll(q)].find(x => x.innerText.includes(t));
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault(); document.querySelector('input[aria-label="Search projects"]')?.focus(); }
    else if (e.altKey && e.code === 'KeyN') find('button', 'New brief')?.click();
    else if (e.altKey && e.code === 'KeyP') find('[data-testid="stSidebar"] label', 'Projects')?.click();
  }, true);`;
  d.head.appendChild(s);
}
</script>"""


def latest(project_id, user_id):
    """Latest saved analysis, including autosaved review changes. None if never saved."""
    v = load_latest_version(project_id, user_id=user_id)
    if not v:
        return None, None
    return v, review_mode.restore(v.id, project_id, Analysis.model_validate_json(v.analysis_json))


def open_project(project_id):
    s = st.session_state
    v, analysis = latest(project_id, s.get("user_id"))
    s.project_id, s.version_id, s.impact, s.answers = project_id, v.id if v else None, None, {}
    s.run = s.get("run", 0) + 1
    s.request = account.project_data(project_id).get("request", "")
    if v:
        s.base, s.tasks = analysis, json.loads(v.tasks_json)
    else:
        s.pop("base", None)
    s.nav, s.search_box = "Project", ""


def sidebar(user_id):
    query = st.sidebar.text_input("Search projects", key="search_box", placeholder="Ctrl+K",
                                  help="Searches project names and saved requirements").strip().lower()
    projects = list_projects(user_id=user_id)
    if query:
        hits = []
        for p in projects:
            _, a = latest(p.id, user_id)
            text = p.name + " " + " ".join(r.description for r in a.requirements if a) if a else p.name
            if query in text.lower():
                hits.append(p)
        for p in hits[:8]:
            st.sidebar.button(p.name, key=f"hit_{p.id}", on_click=open_project, args=(p.id,))
        if not hits:
            st.sidebar.caption("No matching projects.")
    notes = [p for p in projects if p.status in ("Draft", "Under Review")]
    with st.sidebar.popover(f"Notifications ({len(notes)})"):
        for p in notes[:8]:
            what = "is waiting for review" if p.status == "Under Review" else "is still a draft"
            st.button(f"{p.name} {what}", key=f"note_{p.id}", on_click=open_project, args=(p.id,))
        if not notes:
            st.caption("You're all caught up.")
    st.sidebar.caption("Shortcuts: Ctrl+K search, Alt+N new brief, Alt+P projects")
    components.html(SHORTCUTS, height=0)


def onboarding(user_id):
    if account.load(user_id).get("onboarded"):
        return
    with st.container(border=True):
        st.markdown("**Welcome to BriefReady**\n\n1. Paste a client request and analyse it.\n"
                    "2. Turn on Review mode to confirm or question each requirement.\n"
                    "3. Save the project, then export the brief.")
        st.button("Got it", key="onboard_done", on_click=account.save, args=(user_id, {"onboarded": True}))


def timeline(project_id):
    st.subheader("Activity")
    events = [(v.created_at, f"Version {v.version_number} saved") for v in list_versions(project_id)]
    events += [(h.timestamp, h.summary) for h in list_change_history(project_id)]
    for when, what in sorted(events, reverse=True):
        st.markdown(f"**{when[:16].replace('T', ' ')}**  {what}")
    if not events:
        st.info("No activity yet. Save a version to start the timeline.")


def export_centre(projects, user_id):
    with st.expander("Export centre"):
        if not projects:
            st.caption("Create a project to export its brief.")
            return
        p = st.selectbox("Project to export", projects, format_func=lambda x: x.name, key="exp_project")
        _, a = latest(p.id, user_id)
        if not a:
            st.info("This project has no saved version to export.")
            return
        md = f"# {p.name}\n"
        for title, status in (("Confirmed requirements", "CONFIRMED"), ("Needs clarification (not approved)", "UNCLEAR"),
                              ("Missing decisions", "MISSING")):
            md += f"\n## {title}\n" + "".join(f"- {r.description}\n" for r in a.requirements if r.status == status)
        md += "\n## Client questions\n" + "".join(f"- {q.question}\n" for q in a.clarification_questions)
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["ID", "Requirement", "Status", "Client quote"])
        for r in a.requirements:
            # Prefix cells that a spreadsheet would run as a formula.
            w.writerow(["'" + c if c[:1] in "=+-@" else c for c in (r.id, r.description, r.status, r.quote or "")])
        one, two = st.columns(2)
        one.download_button("Download Markdown", md, f"brief-{p.id}.md", key="exp_md")
        two.download_button("Download CSV", out.getvalue(), f"requirements-{p.id}.csv", key="exp_csv")
