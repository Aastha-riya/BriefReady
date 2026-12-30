"""
tests/test_integration.py — End-to-end integration test for BriefReady 2.0.

Covers the five-step pipeline described in Task 18:
  1. Create a temporary SQLite DB.
  2. Call analyse() with a mocked LLM client returning deterministic JSON.
  3. Call attach_evidence() on the returned Analysis.
  4. Call generate_srs() and assert all 12 required section headings are present.
  5. Call create_project(), save_version(), load_latest_version(), and assert the
     round-trip is consistent (deserialized Analysis equals what was saved).
"""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import MagicMock

import pytest

from core.db import create_project, init_db, load_latest_version, save_version
from core.evidence import attach_evidence
from core.pipeline import analyse
from core.schemas import Analysis, Requirement, Task
from core.srs import generate_srs, render_srs_markdown

# ---------------------------------------------------------------------------
# Required SRS headings (Property 12)
# ---------------------------------------------------------------------------

REQUIRED_HEADINGS = [
    "Functional Requirements",
    "Non-Functional Requirements",
    "Acceptance Criteria",
    "In-Scope",
    "Out-of-Scope",
    "Assumptions",
    "Constraints",
    "Client Responsibilities",
    "Developer Responsibilities",
    "Risk Register",
    "Dependency Register",
    "Deliverables",
]

# ---------------------------------------------------------------------------
# Sample data
# ---------------------------------------------------------------------------

SAMPLE_TEXT = "Build a website with a login page and a dashboard. Budget is $5000."

SAMPLE_ANALYSIS = Analysis(
    project_overview="A website with login and dashboard.",
    requirements=[
        Requirement(
            id="R1",
            description="Login page",
            category="functional",
            status="CONFIRMED",
            quote="login page",
            moscow="Must",
            moscow_justification="Core feature.",
        ),
        Requirement(
            id="R2",
            description="Dashboard",
            category="functional",
            status="CONFIRMED",
            quote="dashboard",
            moscow="Should",
            moscow_justification="Important feature.",
        ),
    ],
    deliverables=[
        Task(title="Login page", description="Implement login", requirement_id="R1"),
    ],
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_client(analysis: Analysis) -> MagicMock:
    """
    Build a MagicMock that emulates client.chat.completions.create(...).
    The first call returns a full Analysis JSON (stage 1 extraction); all
    subsequent calls return minimal JSON that keeps the pipeline moving
    without raising StageError.
    """
    # Stage 1 — full Analysis payload
    extraction_response = MagicMock()
    extraction_response.choices = [MagicMock()]
    extraction_response.choices[0].message.content = analysis.model_dump_json()

    # Stage 2 — evidence update (re-quotes each requirement)
    evidence_payload = json.dumps({
        "requirements": [
            {"id": r.id, "quote": r.quote, "status": r.status}
            for r in analysis.requirements
        ]
    })
    evidence_response = MagicMock()
    evidence_response.choices = [MagicMock()]
    evidence_response.choices[0].message.content = evidence_payload

    # Stage 3 — risks / intelligence (empty lists keep _merge_intelligence happy)
    risk_payload = json.dumps({
        "scope_risks": [],
        "moscow": [
            {"id": r.id, "moscow": r.moscow, "moscow_justification": r.moscow_justification}
            for r in analysis.requirements
        ],
        "contradictions": [],
        "duplicates": [],
        "dependencies": [],
    })
    risk_response = MagicMock()
    risk_response.choices = [MagicMock()]
    risk_response.choices[0].message.content = risk_payload

    # Stage 4 — clarification questions (empty list)
    question_payload = json.dumps({"clarification_questions": []})
    question_response = MagicMock()
    question_response.choices = [MagicMock()]
    question_response.choices[0].message.content = question_payload

    # Return responses in order; fall back to question_response for any extra calls.
    side_effects = [
        extraction_response,
        evidence_response,
        risk_response,
        question_response,
    ]
    client = MagicMock()
    client.chat.completions.create.side_effect = side_effects
    return client


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def temp_db():
    """Create a temporary SQLite DB file, yield its path, then delete it."""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        yield db_path
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Integration test
# ---------------------------------------------------------------------------

class TestEndToEndIntegration:
    """Five-step end-to-end integration test."""

    # ------------------------------------------------------------------
    # Step 2: analyse() with mocked client returns a valid Analysis
    # ------------------------------------------------------------------

    def test_analyse_with_mock_client(self):
        """analyse() returns an Analysis when the LLM client is mocked."""
        client = _make_mock_client(SAMPLE_ANALYSIS)
        result = analyse(SAMPLE_TEXT, client)
        assert isinstance(result, Analysis)
        assert result.project_overview
        assert len(result.requirements) >= 1

    # ------------------------------------------------------------------
    # Step 3: attach_evidence() attaches evidence items
    # ------------------------------------------------------------------

    def test_attach_evidence_populates_items(self):
        """attach_evidence() assigns an Evidence object to every non-EXCLUDED requirement."""
        analysis = attach_evidence(SAMPLE_ANALYSIS, SAMPLE_TEXT)
        for req in analysis.requirements:
            if req.status != "EXCLUDED":
                assert req.evidence is not None, (
                    f"Requirement {req.id} has no evidence after attach_evidence()"
                )
        assert analysis.coverage_score >= 0

    # ------------------------------------------------------------------
    # Step 4: generate_srs() produces all 12 required headings
    # ------------------------------------------------------------------

    def test_generate_srs_contains_all_required_headings(self):
        """The rendered Markdown from generate_srs() must contain all 12 headings."""
        analysis_with_evidence = attach_evidence(SAMPLE_ANALYSIS, SAMPLE_TEXT)
        srs = generate_srs(analysis_with_evidence)
        markdown = srs.markdown

        missing = [h for h in REQUIRED_HEADINGS if f"## {h}" not in markdown]
        assert not missing, (
            f"SRS Markdown is missing these required headings: {missing}\n\n"
            f"Rendered Markdown:\n{markdown}"
        )

    def test_render_srs_markdown_standalone(self):
        """render_srs_markdown() standalone also contains all 12 required headings."""
        analysis_with_evidence = attach_evidence(SAMPLE_ANALYSIS, SAMPLE_TEXT)
        srs = generate_srs(analysis_with_evidence)
        # Re-render from the SRS object (pure function)
        markdown = render_srs_markdown(srs)
        for heading in REQUIRED_HEADINGS:
            assert f"## {heading}" in markdown, (
                f"Heading '## {heading}' not found in re-rendered Markdown"
            )

    # ------------------------------------------------------------------
    # Step 5: DB round-trip — create_project / save_version /
    #         load_latest_version
    # ------------------------------------------------------------------

    def test_db_round_trip_analysis_consistency(self, temp_db):
        """
        create_project → save_version → load_latest_version must yield an
        Analysis whose model_dump() equals the original analysis's model_dump().
        """
        analysis_with_evidence = attach_evidence(SAMPLE_ANALYSIS, SAMPLE_TEXT)

        # Create project
        project = create_project("integration-test-project", db_path=temp_db)
        assert project.id > 0

        # Save version
        tasks: list[dict] = [t.model_dump() for t in analysis_with_evidence.deliverables]
        version = save_version(
            project.id,
            analysis_with_evidence,
            tasks,
            change_summary="Initial version",
            db_path=temp_db,
        )
        assert version.id > 0
        assert version.version_number == 1

        # Load latest version
        loaded = load_latest_version(project.id, db_path=temp_db)
        assert loaded is not None
        assert loaded.version_number == 1

        # Deserialize and compare
        deserialized = Analysis.model_validate_json(loaded.analysis_json)
        assert deserialized.model_dump() == analysis_with_evidence.model_dump(), (
            "Deserialized Analysis does not match what was saved."
        )

    def test_db_round_trip_tasks_consistency(self, temp_db):
        """tasks_json round-trip: saved tasks_json deserializes back to the same list."""
        analysis_with_evidence = attach_evidence(SAMPLE_ANALYSIS, SAMPLE_TEXT)
        tasks: list[dict] = [t.model_dump() for t in analysis_with_evidence.deliverables]

        project = create_project("tasks-round-trip", db_path=temp_db)
        save_version(project.id, analysis_with_evidence, tasks, db_path=temp_db)

        loaded = load_latest_version(project.id, db_path=temp_db)
        assert loaded is not None
        deserialized_tasks = json.loads(loaded.tasks_json)
        assert deserialized_tasks == tasks

    # ------------------------------------------------------------------
    # Combined: all five steps in one test
    # ------------------------------------------------------------------

    def test_full_five_step_pipeline(self, temp_db):
        """
        Runs all five steps in sequence:
          1. Init DB (done by temp_db fixture)
          2. analyse() with mocked client
          3. attach_evidence()
          4. generate_srs() — 12 headings
          5. create_project / save_version / load_latest_version round-trip
        """
        # Step 2 — analyse with mock
        client = _make_mock_client(SAMPLE_ANALYSIS)
        analysis = analyse(SAMPLE_TEXT, client)
        assert isinstance(analysis, Analysis)

        # Step 3 — attach evidence
        analysis_with_evidence = attach_evidence(analysis, SAMPLE_TEXT)
        for req in analysis_with_evidence.requirements:
            if req.status != "EXCLUDED":
                assert req.evidence is not None

        # Step 4 — SRS with all 12 headings
        srs = generate_srs(analysis_with_evidence)
        for heading in REQUIRED_HEADINGS:
            assert f"## {heading}" in srs.markdown, (
                f"'## {heading}' missing from SRS Markdown"
            )

        # Step 5 — DB round-trip
        project = create_project("full-pipeline-test", db_path=temp_db)
        tasks = [t.model_dump() for t in analysis_with_evidence.deliverables]
        save_version(
            project.id,
            analysis_with_evidence,
            tasks,
            change_summary="Pipeline test",
            db_path=temp_db,
        )
        loaded_version = load_latest_version(project.id, db_path=temp_db)
        assert loaded_version is not None

        deserialized = Analysis.model_validate_json(loaded_version.analysis_json)
        assert deserialized.model_dump() == analysis_with_evidence.model_dump()
