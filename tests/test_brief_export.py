"""
tests/test_brief_export.py — Brief export (Requirement 31)

Unit tests for the pure export helpers in core/srs.py (file naming, section
splitting, brief PDF rendering) and AppTest-based UI tests for the
clipboard / Markdown / PDF / single-section export controls on the Project
(brief) page.
"""

import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from streamlit.testing.v1 import AppTest

from core.pipeline import brief, check_evidence
from core.schemas import UserRecord
from core.srs import export_brief_pdf, export_file_stem, split_brief_sections
from test_core import make, SRC

APP = str(Path(__file__).parents[1] / "app.py")

USER = UserRecord(
    id=1,
    email="analyst@example.com",
    full_name="Analyst",
    org_name=None,
    created_at="2024-01-01T00:00:00",
    updated_at="2024-01-01T00:00:00",
)

STEM_RE = re.compile(r"^[A-Za-z0-9_-]+_\d{8}_\d{6}$")
FIXED_TS = datetime(2024, 1, 2, 3, 4, 5)


@pytest.fixture
def authed(monkeypatch):
    """Make app.py treat the AppTest session as authenticated."""
    monkeypatch.setattr("core.auth.get_current_user", lambda *a, **k: USER)


@pytest.fixture
def sample_brief():
    return brief(check_evidence(make(), SRC), {})


# ── Unit tests: file naming (Requirement 31.6) ──────────────────────────

def test_export_file_stem_uses_project_name_and_timestamp():
    stem = export_file_stem("Acme Bakery Site")
    assert STEM_RE.fullmatch(stem)
    assert stem.startswith("Acme_Bakery_Site_")


def test_export_file_stem_substitutes_underscores_for_spaces_and_unsafe_chars():
    stem = export_file_stem("a b/c\\d:e*?", FIXED_TS)
    assert STEM_RE.fullmatch(stem)
    assert stem.endswith("_20240102_030405")
    for ch in " /\\:*?":
        assert ch not in stem


def test_export_file_stem_falls_back_to_brief_without_project():
    assert export_file_stem(None, FIXED_TS) == "brief_20240102_030405"
    assert export_file_stem("   ", FIXED_TS) == "brief_20240102_030405"


@given(st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126), max_size=48))
@settings(max_examples=50, deadline=None)
def test_property_export_file_stem_always_safe_and_timestamped(project_name):
    """Validates: Requirement 31.6"""
    stem = export_file_stem(project_name, FIXED_TS)
    assert STEM_RE.fullmatch(stem)
    assert stem.endswith("_20240102_030405")
    assert " " not in stem and "/" not in stem and "\\" not in stem
    assert stem.split("_20240102")[0]  # non-empty sanitized project part


# ── Unit tests: single-section splitting (Requirement 31.4) ─────────────

def test_split_brief_sections_titles_match_markdown_headings(sample_brief):
    sections = split_brief_sections(sample_brief)
    headings = [l[3:].strip() for l in sample_brief.splitlines() if l.startswith("## ")]
    assert [t for t, _ in sections] == headings
    assert "Project overview" in headings
    assert "Confirmed requirements" in headings


def test_section_export_contains_only_that_section(sample_brief):
    sections = dict(split_brief_sections(sample_brief))
    body = sections["Confirmed requirements"]
    assert body.startswith("## Confirmed requirements")
    assert set(body.splitlines()) <= set(sample_brief.splitlines())
    # Other sections' headings are not part of this section's export.
    assert "## Project overview" not in body.splitlines()


@given(st.lists(st.text(alphabet=st.sampled_from(list("abcXYZ019 -#")), max_size=20), max_size=8))
@settings(max_examples=50, deadline=None)
def test_property_split_sections_heads_and_lines_come_from_input(lines):
    """Validates: Requirement 31.4"""
    markdown = "\n".join(lines)
    sections = split_brief_sections(markdown)
    headings = [l[3:].strip() for l in markdown.splitlines() if l.startswith("## ")]
    assert [t for t, _ in sections] == headings
    source_lines = set(markdown.splitlines())
    for _title, body in sections:
        assert set(body.splitlines()) <= source_lines


# ── Unit tests: brief PDF rendering (Requirement 31.3) ─────────────────

def _pdf_text_norm(text):
    """Drop whitespace and characters fpdf2 escapes inside PDF strings."""
    return re.sub(r"[\s()\\]+", "", text)


def test_export_brief_pdf_contains_every_markdown_heading(sample_brief):
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        path = tmp.name
    try:
        export_brief_pdf(sample_brief, path)
        with open(path, "rb") as f:
            raw = _pdf_text_norm(f.read().decode("latin-1"))
        for title, _body in split_brief_sections(sample_brief):
            assert _pdf_text_norm(title) in raw
    finally:
        os.unlink(path)


def test_export_brief_pdf_failure_propagates(monkeypatch, sample_brief):
    def boom(markdown, path):
        raise RuntimeError("render exploded")

    monkeypatch.setattr("core.srs._render_markdown_pdf", boom)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        path = tmp.name
    try:
        with pytest.raises(RuntimeError):
            export_brief_pdf(sample_brief, path)
    finally:
        os.unlink(path)


# ── UI tests: Project (brief) page export controls ──────────────────────

def _open_project_page():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state.base = check_evidence(make(), SRC)
    at.session_state.request = SRC
    at.session_state.answers, at.session_state.run = {}, 1
    at.sidebar.radio[0].set_value("Project").run()
    return at


def test_project_page_renders_enabled_export_controls(authed, sample_brief):
    """Validates: Requirements 31.1, 31.2, 31.3"""
    at = _open_project_page()
    assert not at.exception
    button_labels = [b.label for b in at.button]
    assert "Copy to Clipboard" in button_labels
    copy_btn = next(b for b in at.button if b.label == "Copy to Clipboard")
    assert not copy_btn.proto.disabled
    download_labels = [d.label for d in at.download_button]
    assert "Download Markdown" in download_labels
    assert "Download PDF" in download_labels
    # Single-section export buttons exist (Requirement 31.4).
    assert "Project overview" in download_labels
    assert "Confirmed requirements" in download_labels
    # The Markdown export offers the complete generated brief (Req 31.2).
    assert at.text_area[0].value.startswith("# Project brief")


def test_project_page_without_analysis_disables_exports(authed):
    """Validates: Requirement 31.5"""
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("Project").run()
    assert not at.exception
    assert any("Generate an analysis first" in (i.value or "") for i in at.info)
    copy_btn = next(b for b in at.button if b.label == "Copy to Clipboard")
    assert copy_btn.proto.disabled
    for label in ("Download Markdown", "Download PDF"):
        dl = next(d for d in at.download_button if d.label == label)
        assert dl.proto.disabled


def test_copy_action_is_pure_read_of_session_state(authed):
    """Validates: Requirement 31.4 (no unrelated session-state mutation)."""
    at = _open_project_page()
    watched_keys = [
        "base", "request", "answers", "run", "verdicts", "history",
        "undo_stack", "redo_stack", "project_id", "version_id",
        "review_doc", "decisions", "user_id", "tasks",
    ]
    before = {
        k: (at.session_state[k].model_dump_json()
            if hasattr(at.session_state[k], "model_dump_json") else at.session_state[k])
        for k in watched_keys if k in at.session_state
    }
    next(b for b in at.button if b.label == "Copy to Clipboard").click().run()
    assert any("Copied to clipboard" in (s.value or "") for s in at.success)
    assert any(t.label == "Select all and copy" for t in at.text_area)
    after = {
        k: (at.session_state[k].model_dump_json()
            if hasattr(at.session_state[k], "model_dump_json") else at.session_state[k])
        for k in watched_keys if k in at.session_state
    }
    assert before == after


def test_pdf_export_failure_shows_error_without_download(authed, monkeypatch):
    """Validates: Requirement 31.7"""
    def failing_render(markdown, path):
        raise RuntimeError("fpdf2 unavailable")

    monkeypatch.setattr("core.srs.export_brief_pdf", failing_render)
    at = _open_project_page()
    assert not at.exception
    assert any("PDF export failed" in (e.value or "") for e in at.error)
    assert not any(d.label == "Download PDF" for d in at.download_button)
