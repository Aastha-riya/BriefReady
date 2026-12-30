"""Regression tests: MoSCoW editing loop and Scope Stability version selection."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import core.auth as auth
import core.db as db
from core.changes import diff_requirements, latest_two, stability_percent
from core.schemas import Analysis, Requirement

APP = str(Path(__file__).parents[1] / "app.py")


def req(rid, text="Cart", status="CONFIRMED", **extra):
    return Requirement(id=rid, description=text, category="functional", status=status, **extra)


def analysis(*reqs):
    return Analysis(project_overview="Shop", requirements=list(reqs))


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the app opens briefready.db relative to here
    db.init_db()
    user = auth.register_user("a@example.com", "password123", "A")
    return user, db.create_project("Shop", user_id=user.id)


def open_app(user, page, **state):
    at = AppTest.from_file(APP, default_timeout=30)
    session = dict(user_id=user.id, user_email=user.email, session_token="t",
                   session_expires_at=(datetime.now() + timedelta(hours=1)).isoformat(),
                   answers={}, run=1, request="Cart", nav=page, **state)
    for key, value in session.items():
        at.session_state[key] = value
    return at.run()


def moscow_box(at):
    return next(b for b in at.selectbox if b.label == "MoSCoW priority")


@pytest.mark.parametrize("start", [None, "Must"])
def test_every_priority_can_be_set_without_looping(project, start):
    user, _ = project
    at = open_app(user, "Requirements", base=analysis(req("R1", moscow=start)))
    assert moscow_box(at).value == start
    for value in ["Should", "Could", "Won't", "Must"]:
        moscow_box(at).select(value).run()
        assert not at.exception
        assert at.session_state["base"].requirements[0].moscow == value
        assert moscow_box(at).value == value


def test_priority_survives_save_to_project(project):
    user, proj = project
    at = open_app(user, "Requirements", base=analysis(req("R1")), project_id=proj.id)
    moscow_box(at).select("Could").run()
    at.sidebar.radio(key="nav").set_value("Project").run()
    at.button(key="save_to_project_btn").click().run()
    saved = db.load_latest_version(proj.id, user_id=user.id)
    assert Analysis.model_validate_json(saved.analysis_json).requirements[0].moscow == "Could"


def test_latest_two_ignores_input_order(project):
    _, proj = project
    for n in range(3):
        db.save_version(proj.id, analysis(req("R1", f"v{n + 1}")), [])
    versions = db.list_versions(proj.id)
    for ordering in (versions, versions[::-1]):
        assert [v.version_number for v in latest_two(ordering)] == [2, 3]
    assert latest_two(versions[:1]) is None


def test_additions_removals_and_modifications():
    old = [req("R1"), req("R2"), req("R3")]
    new = [req("R1"), req("R2", status="UNCLEAR"), req("R4")]
    assert diff_requirements(old, new) == {
        "added": ["R4"], "removed": ["R3"], "modified": ["R2"], "unchanged": ["R1"]}
    assert stability_percent(old, new) == 25.0
    assert stability_percent(old, old[:2]) == 66.7  # a removal lowers stability


def test_dashboard_compares_newest_versions_and_keeps_history(project):
    user, proj = project
    # v1 and v2 are identical; only v3 differs. The old code reported v1 against v2 (100%).
    for text in ["Cart", "Cart", "Checkout"]:
        db.save_version(proj.id, analysis(req("R1", text)), [])
    before = [v.analysis_json for v in db.list_versions(proj.id)]
    at = open_app(user, "Dashboard", base=analysis(req("R1", "Checkout")), project_id=proj.id)
    assert next(m for m in at.metric if m.label == "Scope Stability").value == "0.0%"
    assert [v.analysis_json for v in db.list_versions(proj.id)] == before
