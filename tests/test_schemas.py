"""
Unit tests for new and extended schema models in core/schemas.py
Covers: Requirements 1.3, 5.1, 6.1
"""
import pytest
from pydantic import ValidationError

from core.schemas import (
    # New models
    Evidence,
    RTMRow,
    DuplicatePair,
    SRS,
    DecisionRecord,
    ChangeRequest,
    ReviewDoc,
    ProjectRecord,
    VersionRecord,
    ChangeHistoryRow,
    # Extended existing models
    Analysis,
    Requirement,
    Risk,
    Question,
    # Type aliases (tested via model fields)
    EvidenceStrength,
    MoSCoWPriority,
    RiskSeverity,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_requirement(**overrides) -> dict:
    base = dict(id="R1", description="A requirement", category="functional", status="CONFIRMED")
    base.update(overrides)
    return base


def _minimal_analysis(**overrides) -> dict:
    base = dict(
        project_overview="A project",
        requirements=[_minimal_requirement()],
    )
    base.update(overrides)
    return base


# ===========================================================================
# Evidence
# ===========================================================================

class TestEvidence:
    def test_valid_exact(self):
        e = Evidence(requirement_id="R1", span="contact form", strength="Exact")
        assert e.requirement_id == "R1"
        assert e.span == "contact form"
        assert e.strength == "Exact"
        assert e.manual is False

    def test_valid_partial(self):
        e = Evidence(requirement_id="R2", span="form", strength="Partial")
        assert e.strength == "Partial"

    def test_valid_inferred_no_span(self):
        e = Evidence(requirement_id="R3", span=None, strength="Inferred")
        assert e.span is None
        assert e.strength == "Inferred"

    def test_manual_flag(self):
        e = Evidence(requirement_id="R1", span="x", strength="Exact", manual=True)
        assert e.manual is True

    def test_invalid_strength(self):
        with pytest.raises(ValidationError):
            Evidence(requirement_id="R1", span="x", strength="Unknown")

    def test_missing_strength(self):
        with pytest.raises(ValidationError):
            Evidence(requirement_id="R1", span="x")

    def test_missing_requirement_id(self):
        with pytest.raises(ValidationError):
            Evidence(span="x", strength="Exact")


# ===========================================================================
# RTMRow
# ===========================================================================

class TestRTMRow:
    def test_valid_minimal(self):
        row = RTMRow(statement="Build a contact form")
        assert row.statement == "Build a contact form"
        assert row.requirement_ids == []
        assert row.question_ids == []
        assert row.deliverable_ids == []

    def test_valid_with_ids(self):
        row = RTMRow(
            statement="Payment gateway by Friday",
            requirement_ids=["R1", "R2"],
            question_ids=["Q1"],
            deliverable_ids=["D1"],
        )
        assert row.requirement_ids == ["R1", "R2"]
        assert row.question_ids == ["Q1"]
        assert row.deliverable_ids == ["D1"]

    def test_missing_statement(self):
        with pytest.raises(ValidationError):
            RTMRow()


# ===========================================================================
# DuplicatePair
# ===========================================================================

class TestDuplicatePair:
    def test_valid(self):
        dp = DuplicatePair(req_id_a="R1", req_id_b="R2", explanation="Both describe login")
        assert dp.req_id_a == "R1"
        assert dp.req_id_b == "R2"
        assert dp.explanation == "Both describe login"

    def test_missing_explanation(self):
        with pytest.raises(ValidationError):
            DuplicatePair(req_id_a="R1", req_id_b="R2")

    def test_missing_req_id_a(self):
        with pytest.raises(ValidationError):
            DuplicatePair(req_id_b="R2", explanation="x")


# ===========================================================================
# SRS
# ===========================================================================

def _minimal_srs(**overrides) -> dict:
    base = dict(
        version="1.0",
        generated_at="2024-01-01T00:00:00",
        coverage_score=80,
        overview="Project overview",
        functional=["Login functionality"],
        non_functional=["Performance"],
        acceptance={"R1": ["User can log in"]},
        in_scope=["Login"],
        out_of_scope=["Admin panel"],
        assumptions=["User has internet"],
        assumptions_flags=[],
        constraints=["Budget £10k"],
        client_responsibilities=["Provide assets"],
        developer_responsibilities=["Implement features"],
        risk_register=[],
        dependency_register=[],
        deliverables=["Website"],
    )
    base.update(overrides)
    return base


class TestSRS:
    def test_valid_minimal(self):
        srs = SRS(**_minimal_srs())
        assert srs.version == "1.0"
        assert srs.coverage_score == 80
        assert srs.markdown == ""

    def test_with_markdown(self):
        srs = SRS(**_minimal_srs(markdown="# Title\n..."))
        assert srs.markdown.startswith("# Title")

    def test_missing_version(self):
        data = _minimal_srs()
        del data["version"]
        with pytest.raises(ValidationError):
            SRS(**data)

    def test_missing_overview(self):
        data = _minimal_srs()
        del data["overview"]
        with pytest.raises(ValidationError):
            SRS(**data)

    def test_missing_coverage_score(self):
        data = _minimal_srs()
        del data["coverage_score"]
        with pytest.raises(ValidationError):
            SRS(**data)

    def test_acceptance_dict_structure(self):
        srs = SRS(**_minimal_srs(acceptance={"R1": ["criterion a", "criterion b"]}))
        assert srs.acceptance["R1"] == ["criterion a", "criterion b"]


# ===========================================================================
# DecisionRecord
# ===========================================================================

class TestDecisionRecord:
    def test_valid_approved(self):
        dr = DecisionRecord(
            id="DR1", kind="approved", requirement_id="R1",
            analyst="Alice", timestamp="2024-01-01T10:00:00"
        )
        assert dr.kind == "approved"
        assert dr.reason == ""

    def test_valid_rejected(self):
        dr = DecisionRecord(
            id="DR2", kind="rejected", requirement_id="R2",
            analyst="Bob", reason="Out of scope", timestamp="2024-01-02T10:00:00"
        )
        assert dr.reason == "Out of scope"

    def test_valid_change_request(self):
        dr = DecisionRecord(
            id="DR3", kind="change_request", requirement_id="R3",
            analyst="Carol", timestamp="2024-01-03T10:00:00"
        )
        assert dr.kind == "change_request"

    def test_invalid_kind(self):
        with pytest.raises(ValidationError):
            DecisionRecord(
                id="DR4", kind="deferred", requirement_id="R1",
                analyst="Dave", timestamp="2024-01-04T10:00:00"
            )

    def test_missing_requirement_id(self):
        with pytest.raises(ValidationError):
            DecisionRecord(id="DR5", kind="approved", analyst="Eve", timestamp="2024-01-05T10:00:00")


# ===========================================================================
# ChangeRequest
# ===========================================================================

class TestChangeRequest:
    def test_valid(self):
        cr = ChangeRequest(
            id="CR1", description="Add dark mode", category="UI",
            frozen_version_id=3, timestamp="2024-02-01T09:00:00"
        )
        assert cr.id == "CR1"
        assert cr.frozen_version_id == 3

    def test_missing_description(self):
        with pytest.raises(ValidationError):
            ChangeRequest(id="CR2", category="UI", frozen_version_id=1, timestamp="2024-02-01T09:00:00")

    def test_invalid_frozen_version_id_type(self):
        with pytest.raises(ValidationError):
            ChangeRequest(
                id="CR3", description="x", category="UI",
                frozen_version_id="not-an-int", timestamp="2024-02-01T09:00:00"
            )


# ===========================================================================
# ReviewDoc
# ===========================================================================

class TestReviewDoc:
    def test_valid_minimal(self):
        doc = ReviewDoc(
            project_id=1, version_id=2,
            requirements=[], deliverables=[], open_questions=[]
        )
        assert doc.project_id == 1
        assert doc.scope_frozen is False
        assert doc.decisions == []
        assert doc.markdown == ""

    def test_with_decisions(self):
        dr = DecisionRecord(
            id="DR1", kind="approved", requirement_id="R1",
            analyst="Alice", timestamp="2024-01-01T10:00:00"
        )
        doc = ReviewDoc(
            project_id=1, version_id=2,
            requirements=[{"id": "R1", "description": "Login"}],
            deliverables=["Website"],
            open_questions=[{"id": "Q1", "question": "What is the budget?"}],
            decisions=[dr],
            scope_frozen=True,
        )
        assert len(doc.decisions) == 1
        assert doc.scope_frozen is True

    def test_missing_project_id(self):
        with pytest.raises(ValidationError):
            ReviewDoc(version_id=1, requirements=[], deliverables=[], open_questions=[])


# ===========================================================================
# ProjectRecord
# ===========================================================================

class TestProjectRecord:
    def test_valid_defaults(self):
        pr = ProjectRecord(name="My Project", created_at="2024-01-01T00:00:00", updated_at="2024-01-01T00:00:00")
        assert pr.id == 0
        assert pr.status == "Draft"

    def test_valid_all_statuses(self):
        for status in ("Draft", "Under Review", "Approved", "Completed"):
            pr = ProjectRecord(
                name="Project", status=status,
                created_at="2024-01-01T00:00:00", updated_at="2024-01-01T00:00:00"
            )
            assert pr.status == status

    def test_name_too_short(self):
        with pytest.raises(ValidationError):
            ProjectRecord(name="", created_at="2024-01-01T00:00:00", updated_at="2024-01-01T00:00:00")

    def test_name_too_long(self):
        with pytest.raises(ValidationError):
            ProjectRecord(name="x" * 101, created_at="2024-01-01T00:00:00", updated_at="2024-01-01T00:00:00")

    def test_invalid_status(self):
        with pytest.raises(ValidationError):
            ProjectRecord(
                name="Project", status="Pending",
                created_at="2024-01-01T00:00:00", updated_at="2024-01-01T00:00:00"
            )

    def test_missing_created_at(self):
        with pytest.raises(ValidationError):
            ProjectRecord(name="Project", updated_at="2024-01-01T00:00:00")


# ===========================================================================
# VersionRecord
# ===========================================================================

class TestVersionRecord:
    def test_valid(self):
        vr = VersionRecord(
            project_id=1, version_number=1,
            analysis_json='{"project_overview": "x"}',
            created_at="2024-01-01T00:00:00"
        )
        assert vr.id == 0
        assert vr.tasks_json == "[]"
        assert vr.change_summary == ""

    def test_with_all_fields(self):
        vr = VersionRecord(
            id=5, project_id=2, version_number=3,
            analysis_json='{}', tasks_json='[{"title": "t"}]',
            change_summary="Added login", created_at="2024-01-02T00:00:00"
        )
        assert vr.id == 5
        assert vr.change_summary == "Added login"

    def test_missing_project_id(self):
        with pytest.raises(ValidationError):
            VersionRecord(version_number=1, analysis_json="{}", created_at="2024-01-01T00:00:00")

    def test_missing_analysis_json(self):
        with pytest.raises(ValidationError):
            VersionRecord(project_id=1, version_number=1, created_at="2024-01-01T00:00:00")


# ===========================================================================
# ChangeHistoryRow
# ===========================================================================

class TestChangeHistoryRow:
    def test_valid_minimal(self):
        row = ChangeHistoryRow(
            project_id=1, version_id=2, version_number=1,
            summary="Initial version", timestamp="2024-01-01T00:00:00"
        )
        assert row.id == 0
        assert row.added == []
        assert row.modified == []
        assert row.removed == []

    def test_valid_with_diffs(self):
        row = ChangeHistoryRow(
            project_id=1, version_id=3, version_number=2,
            summary="Added login requirement",
            added=["R1"], modified=["R2"], removed=["R3"],
            timestamp="2024-01-02T00:00:00"
        )
        assert row.added == ["R1"]
        assert row.modified == ["R2"]
        assert row.removed == ["R3"]

    def test_missing_summary(self):
        with pytest.raises(ValidationError):
            ChangeHistoryRow(
                project_id=1, version_id=1, version_number=1,
                timestamp="2024-01-01T00:00:00"
            )

    def test_missing_timestamp(self):
        with pytest.raises(ValidationError):
            ChangeHistoryRow(
                project_id=1, version_id=1, version_number=1, summary="x"
            )


# ===========================================================================
# Type alias constraints (tested via Evidence / Requirement / Risk fields)
# ===========================================================================

class TestTypeAliasConstraints:
    # EvidenceStrength
    def test_evidence_strength_exact(self):
        Evidence(requirement_id="R1", strength="Exact")

    def test_evidence_strength_partial(self):
        Evidence(requirement_id="R1", strength="Partial")

    def test_evidence_strength_inferred(self):
        Evidence(requirement_id="R1", strength="Inferred")

    def test_evidence_strength_invalid(self):
        with pytest.raises(ValidationError):
            Evidence(requirement_id="R1", strength="Strong")

    def test_evidence_strength_case_sensitive(self):
        with pytest.raises(ValidationError):
            Evidence(requirement_id="R1", strength="exact")

    # MoSCoWPriority
    def test_moscow_must(self):
        r = Requirement(**_minimal_requirement(moscow="Must"))
        assert r.moscow == "Must"

    def test_moscow_should(self):
        r = Requirement(**_minimal_requirement(moscow="Should"))
        assert r.moscow == "Should"

    def test_moscow_could(self):
        r = Requirement(**_minimal_requirement(moscow="Could"))
        assert r.moscow == "Could"

    def test_moscow_wont(self):
        r = Requirement(**_minimal_requirement(moscow="Won't"))
        assert r.moscow == "Won't"

    def test_moscow_invalid(self):
        with pytest.raises(ValidationError):
            Requirement(**_minimal_requirement(moscow="Maybe"))

    def test_moscow_case_sensitive(self):
        with pytest.raises(ValidationError):
            Requirement(**_minimal_requirement(moscow="must"))

    # RiskSeverity
    def test_risk_severity_critical(self):
        r = Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="Critical")
        assert r.severity == "Critical"

    def test_risk_severity_high(self):
        r = Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="High")
        assert r.severity == "High"

    def test_risk_severity_medium(self):
        r = Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="Medium")
        assert r.severity == "Medium"

    def test_risk_severity_low(self):
        r = Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="Low")
        assert r.severity == "Low"

    def test_risk_severity_invalid(self):
        with pytest.raises(ValidationError):
            Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="Extreme")

    def test_risk_severity_case_sensitive(self):
        with pytest.raises(ValidationError):
            Risk(title="t", explanation="e", impact="i", question="q", priority="P1", severity="critical")


# ===========================================================================
# Backward compatibility — existing models without new fields
# ===========================================================================

class TestBackwardCompatibility:
    def test_requirement_without_new_fields(self):
        """Requirement constructed with only original fields must still validate."""
        r = Requirement(id="R1", description="Login page", category="functional", status="CONFIRMED")
        assert r.moscow is None
        assert r.moscow_justification == ""
        assert r.moscow_changed_at is None
        assert r.evidence is None

    def test_requirement_with_original_optional_fields(self):
        r = Requirement(
            id="R1", description="Login page", category="functional",
            status="UNCLEAR", quote="login", confidence="low", explanation="needs clarification"
        )
        assert r.confidence == "low"
        assert r.moscow is None

    def test_risk_without_new_fields(self):
        """Risk constructed without severity or probability must still validate."""
        risk = Risk(title="Scope creep", explanation="e", impact="i", question="q", priority="P2")
        assert risk.severity is None
        assert risk.probability == "Medium"

    def test_analysis_without_new_fields(self):
        """Analysis constructed with only original fields must still validate."""
        a = Analysis(
            project_overview="Build a website",
            requirements=[
                Requirement(id="R1", description="Contact form", category="functional", status="CONFIRMED")
            ]
        )
        assert a.evidence_items == []
        assert a.coverage_score == 0
        assert a.rtm == []
        assert a.duplicates == []

    def test_analysis_with_original_optional_lists(self):
        req = Requirement(id="R1", description="x", category="functional", status="CONFIRMED")
        a = Analysis(
            project_overview="x",
            requirements=[req],
            ambiguities=[],
            scope_risks=[],
            contradictions=[],
            dependencies=[],
            clarification_questions=[],
            deliverables=[],
        )
        assert a.coverage_score == 0
        assert a.rtm == []

    def test_question_without_new_fields(self):
        """Question constructed without category, parent_question_id, history must still validate."""
        q = Question(id="Q1", question="What is the budget?", reason="Cost planning",
                     requirement_id="R1", priority="P1", impact="High")
        assert q.category == "Functionality"
        assert q.parent_question_id is None
        assert q.history == []

    def test_question_with_original_optional_fields(self):
        q = Question(
            id="Q2", question="Timeline?", reason="Planning", priority="P2", impact="Medium",
            scope="In", timeline="4 weeks", cost="£5k", technical="-", risk="Low"
        )
        assert q.parent_question_id is None
        assert q.history == []


# ===========================================================================
# New fields on extended models
# ===========================================================================

class TestExtendedRequirement:
    def test_moscow_and_justification(self):
        r = Requirement(
            **_minimal_requirement(
                moscow="Must",
                moscow_justification="Core feature",
                moscow_changed_at="2024-01-01T12:00:00"
            )
        )
        assert r.moscow == "Must"
        assert r.moscow_justification == "Core feature"
        assert r.moscow_changed_at == "2024-01-01T12:00:00"

    def test_embedded_evidence(self):
        ev = Evidence(requirement_id="R1", span="contact form", strength="Exact")
        r = Requirement(**_minimal_requirement(evidence=ev))
        assert r.evidence.strength == "Exact"
        assert r.evidence.span == "contact form"


class TestExtendedRisk:
    def test_severity_and_probability(self):
        risk = Risk(
            title="Data breach", explanation="e", impact="i", question="q",
            priority="P1", severity="Critical", probability="High"
        )
        assert risk.severity == "Critical"
        assert risk.probability == "High"

    def test_probability_values(self):
        for prob in ("Low", "Medium", "High"):
            risk = Risk(title="t", explanation="e", impact="i", question="q",
                        priority="P1", probability=prob)
            assert risk.probability == prob

    def test_probability_invalid(self):
        with pytest.raises(ValidationError):
            Risk(title="t", explanation="e", impact="i", question="q",
                 priority="P1", probability="Extreme")


class TestExtendedAnalysis:
    def test_evidence_items(self):
        ev = Evidence(requirement_id="R1", span="form", strength="Exact")
        a = Analysis(**_minimal_analysis(evidence_items=[ev]))
        assert len(a.evidence_items) == 1
        assert a.evidence_items[0].strength == "Exact"

    def test_coverage_score(self):
        a = Analysis(**_minimal_analysis(coverage_score=75))
        assert a.coverage_score == 75

    def test_rtm(self):
        row = RTMRow(statement="Build a form", requirement_ids=["R1"])
        a = Analysis(**_minimal_analysis(rtm=[row]))
        assert len(a.rtm) == 1

    def test_duplicates(self):
        dp = DuplicatePair(req_id_a="R1", req_id_b="R2", explanation="same feature")
        a = Analysis(**_minimal_analysis(duplicates=[dp]))
        assert len(a.duplicates) == 1


class TestExtendedQuestion:
    def test_category_values(self):
        valid_categories = [
            "Functionality", "Design", "Security", "Budget",
            "Timeline", "Technical Constraints"
        ]
        for cat in valid_categories:
            q = Question(id="Q1", question="q", reason="r", priority="P1", impact="i", category=cat)
            assert q.category == cat

    def test_invalid_category(self):
        with pytest.raises(ValidationError):
            Question(id="Q1", question="q", reason="r", priority="P1", impact="i", category="Legal")

    def test_parent_question_id(self):
        q = Question(id="Q2", question="Follow-up?", reason="r", priority="P2",
                     impact="i", parent_question_id="Q1")
        assert q.parent_question_id == "Q1"

    def test_history(self):
        entry = {"outcome": "yes", "text": "confirmed", "timestamp": "2024-01-01T10:00:00"}
        q = Question(id="Q1", question="q", reason="r", priority="P1", impact="i", history=[entry])
        assert len(q.history) == 1
        assert q.history[0]["outcome"] == "yes"
