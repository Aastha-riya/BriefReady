# Feature: briefready-2.0, Property 12: SRS required sections present

"""
Property 12: SRS required sections present
Validates: Requirements 10.1, 10.5, 11.1, 11.2, 11.3

For any Analysis passed to generate_srs(), render_srs_markdown(srs) SHALL
return a string containing all 12 required section headings:
  "Functional Requirements", "Non-Functional Requirements",
  "Acceptance Criteria", "In-Scope", "Out-of-Scope", "Assumptions",
  "Constraints", "Client Responsibilities", "Developer Responsibilities",
  "Risk Register", "Dependency Register", "Deliverables".
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from core.schemas import (
    Analysis,
    Requirement,
    Risk,
    Dependency,
    Question,
    Task,
    Ambiguity,
    Contradiction,
)
from core.srs import generate_srs, render_srs_markdown

# ── Shared alphabet / text helpers ────────────────────────────────────

_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
        max_codepoint=0x2FFF,
    ),
    min_size=1,
    max_size=80,
)

_text_or_empty = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
        max_codepoint=0x2FFF,
    ),
    min_size=0,
    max_size=80,
)

# ── Requirement strategy ───────────────────────────────────────────────

_req_id = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    min_size=1,
    max_size=8,
).map(lambda s: f"R{s}")

_requirement_strategy = st.builds(
    Requirement,
    id=_req_id,
    description=_text,
    category=st.sampled_from([
        "functional", "non-functional", "technical", "performance",
        "security", "constraint",
    ]),
    status=st.sampled_from(["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"]),
    quote=st.one_of(st.none(), _text),
    confidence=st.sampled_from(["high", "medium", "low"]),
    explanation=_text_or_empty,
    moscow=st.one_of(
        st.none(),
        st.sampled_from(["Must", "Should", "Could", "Won't"]),
    ),
    moscow_justification=_text_or_empty,
)

# ── Risk strategy ─────────────────────────────────────────────────────

_risk_strategy = st.builds(
    Risk,
    title=_text,
    requirement_id=st.one_of(st.none(), _req_id),
    explanation=_text,
    impact=_text,
    question=_text,
    priority=st.sampled_from(["P1", "P2", "P3"]),
    cost_and_timeline=_text_or_empty,
    severity=st.one_of(st.none(), st.sampled_from(["Critical", "High", "Medium", "Low"])),
    probability=st.sampled_from(["Low", "Medium", "High"]),
)

# ── Dependency strategy ────────────────────────────────────────────────

_dep_strategy = st.builds(
    Dependency,
    source=_req_id,
    target=_req_id,
    category=st.sampled_from(["functional", "technical", "integration"]),
    basis=st.sampled_from(["stated", "inferred", "validated"]),
    reason=_text_or_empty,
)

# ── Task / deliverable strategy ────────────────────────────────────────

_task_strategy = st.builds(
    Task,
    title=_text,
    description=_text,
    requirement_id=_req_id,
    acceptance=_text_or_empty,
)

# ── Question strategy ──────────────────────────────────────────────────

_question_id = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
    min_size=1,
    max_size=6,
).map(lambda s: f"Q{s}")

_question_strategy = st.builds(
    Question,
    id=_question_id,
    question=_text,
    reason=_text,
    requirement_id=st.one_of(st.none(), _req_id),
    priority=st.sampled_from(["P1", "P2", "P3"]),
    impact=_text,
    scope=_text_or_empty,
    timeline=_text_or_empty,
    cost=_text_or_empty,
    technical=_text_or_empty,
    risk=_text_or_empty,
    category=st.sampled_from([
        "Functionality", "Design", "Security",
        "Budget", "Timeline", "Technical Constraints",
    ]),
)

# ── Ambiguity strategy ─────────────────────────────────────────────────

_ambiguity_strategy = st.builds(
    Ambiguity,
    phrase=_text,
    category=st.sampled_from(["functional", "technical", "constraint"]),
    explanation=_text,
    consequence=_text,
    question=_text,
    priority=st.sampled_from(["P1", "P2", "P3"]),
)

# ── Contradiction strategy ─────────────────────────────────────────────

_contradiction_strategy = st.builds(
    Contradiction,
    statement_a=_text,
    statement_b=_text,
    kind=st.sampled_from(["logical", "feasibility"]),
    explanation=_text,
    requirement_ids=st.lists(_req_id, min_size=2, max_size=4),
    impact=_text,
    question=_text,
)

# ── Full Analysis strategy ─────────────────────────────────────────────

_analysis_strategy = st.builds(
    Analysis,
    project_overview=_text,
    requirements=st.lists(_requirement_strategy, min_size=1, max_size=8),
    ambiguities=st.lists(_ambiguity_strategy, min_size=0, max_size=3),
    scope_risks=st.lists(_risk_strategy, min_size=0, max_size=4),
    contradictions=st.lists(_contradiction_strategy, min_size=0, max_size=2),
    dependencies=st.lists(_dep_strategy, min_size=0, max_size=4),
    clarification_questions=st.lists(_question_strategy, min_size=0, max_size=4),
    deliverables=st.lists(_task_strategy, min_size=0, max_size=4),
    coverage_score=st.integers(min_value=0, max_value=100),
)

# ── Required section headings ──────────────────────────────────────────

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

# ── Property 12 ────────────────────────────────────────────────────────


@given(analysis=_analysis_strategy)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    deadline=None,
)
def test_property_12_srs_required_sections_present(analysis: Analysis):
    """
    **Validates: Requirements 10.1, 10.5, 11.1, 11.2, 11.3**

    Property: For any Analysis passed to generate_srs(), the Markdown
    string returned by render_srs_markdown(srs) SHALL contain all 12
    required section headings.
    """
    srs = generate_srs(analysis)
    markdown = render_srs_markdown(srs)

    for heading in REQUIRED_HEADINGS:
        assert heading in markdown, (
            f"Required section heading {heading!r} is missing from the "
            f"SRS Markdown output.\n"
            f"First 500 chars of output:\n{markdown[:500]}"
        )


# ---------------------------------------------------------------------------
# Feature: briefready-2.0, Property 11: SRS functional requirements filter
# ---------------------------------------------------------------------------

# ── Property 11 ────────────────────────────────────────────────────────


@given(analysis=_analysis_strategy)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    deadline=None,
)
def test_property_11_srs_functional_requirements_filter(analysis: Analysis):
    """
    **Validates: Requirements 10.2**

    Property 11: SRS functional requirements filter

    For any Analysis passed to generate_srs():

    (a) Every description listed in srs.functional MUST correspond to a
        requirement in the source Analysis that has BOTH:
            status == "CONFIRMED"
            moscow in {"Must", "Should"}

    (b) Every requirement in the analysis with status == "CONFIRMED" and
        moscow in {"Must", "Should"} and a non-functional category excluded
        from functional requirements MUST appear in srs.functional.
        Specifically, every CONFIRMED Must/Should requirement that is NOT
        classified as non-functional MUST appear in srs.functional.
    """
    _QUALIFIED_MOSCOW = {"Must", "Should"}

    srs = generate_srs(analysis)

    # Build a lookup: description → Requirement for the source analysis
    desc_to_req: dict[str, Requirement] = {
        r.description: r for r in analysis.requirements
    }

    # (a) Forward direction: everything in srs.functional must be a
    #     CONFIRMED + Must/Should requirement in the source analysis.
    for desc in srs.functional:
        req = desc_to_req.get(desc)
        assert req is not None, (
            f"srs.functional contains description {desc!r} which does not "
            f"match any requirement in the source Analysis."
        )
        assert req.status == "CONFIRMED", (
            f"srs.functional contains {desc!r} whose source requirement has "
            f"status={req.status!r}, expected 'CONFIRMED'."
        )
        assert req.moscow in _QUALIFIED_MOSCOW, (
            f"srs.functional contains {desc!r} whose source requirement has "
            f"moscow={req.moscow!r}, expected one of {_QUALIFIED_MOSCOW!r}."
        )

    # (b) Inverse direction: every CONFIRMED + Must/Should non-NF requirement
    #     in the source analysis must appear in srs.functional.
    srs_functional_set = set(srs.functional)
    for req in analysis.requirements:
        if (
            req.status == "CONFIRMED"
            and req.moscow in _QUALIFIED_MOSCOW
            and not _is_non_functional_category(req.category)
        ):
            assert req.description in srs_functional_set, (
                f"Requirement {req.id!r} (status='CONFIRMED', moscow={req.moscow!r}) "
                f"is missing from srs.functional.\n"
                f"description: {req.description!r}"
            )


def _is_non_functional_category(category: str) -> bool:
    """Mirror the _is_non_functional helper from core/srs.py."""
    _NFR_CATEGORIES = {
        "non-functional",
        "non_functional",
        "technical",
        "performance",
        "security",
        "reliability",
        "scalability",
        "maintainability",
        "usability",
        "availability",
        "compliance",
        "nfr",
    }
    return category.lower().replace("-", "_") in _NFR_CATEGORIES


# ---------------------------------------------------------------------------
# Feature: briefready-2.0, Property 13: SRS metadata fields present
# ---------------------------------------------------------------------------

"""
Property 13: SRS metadata fields present
Validates: Requirements 10.7

For any SRS object, srs.version SHALL be a non-empty string,
srs.generated_at SHALL be a valid ISO-8601 timestamp string, and
srs.coverage_score SHALL be an integer in [0, 100].
"""

from datetime import datetime


@given(analysis=_analysis_strategy)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    deadline=None,
)
def test_property_13_srs_metadata_fields_present(analysis: Analysis):
    # Feature: briefready-2.0, Property 13: SRS metadata fields present
    """
    **Validates: Requirements 10.7**

    Property 13: SRS metadata fields present

    For any Analysis passed to generate_srs():
    - srs.version SHALL be a non-empty string (len > 0)
    - srs.generated_at SHALL be parseable as an ISO-8601 datetime
    - srs.coverage_score SHALL be an integer in [0, 100] inclusive
    """
    srs = generate_srs(analysis)

    # srs.version must be a non-empty string
    assert isinstance(srs.version, str), (
        f"srs.version must be a str, got {type(srs.version).__name__!r}."
    )
    assert len(srs.version) > 0, (
        "srs.version must be a non-empty string."
    )

    # srs.generated_at must parse as a valid ISO-8601 datetime
    assert isinstance(srs.generated_at, str), (
        f"srs.generated_at must be a str, got {type(srs.generated_at).__name__!r}."
    )
    try:
        datetime.fromisoformat(srs.generated_at)
    except ValueError as exc:
        raise AssertionError(
            f"srs.generated_at={srs.generated_at!r} is not a valid ISO-8601 "
            f"datetime string: {exc}"
        ) from exc

    # srs.coverage_score must be an integer in [0, 100]
    assert isinstance(srs.coverage_score, int), (
        f"srs.coverage_score must be an int, got "
        f"{type(srs.coverage_score).__name__!r} with value {srs.coverage_score!r}."
    )
    assert 0 <= srs.coverage_score <= 100, (
        f"srs.coverage_score={srs.coverage_score!r} is out of range [0, 100]."
    )


# ---------------------------------------------------------------------------
# Feature: briefready-2.0, Property 14: Markdown and PDF content equivalence
# ---------------------------------------------------------------------------

"""
Property 14: Markdown and PDF content equivalence
Validates: Requirements 10.6

For any SRS object, the Markdown string returned by render_srs_markdown(srs)
SHALL be semantically identical to the content embedded in the PDF produced
by export_pdf() — specifically, every required section heading present in
the Markdown SHALL also appear in the raw PDF bytes.
"""

import tempfile
import os


@given(analysis=_analysis_strategy)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    deadline=None,
)
def test_property_14_markdown_pdf_content_equivalence(analysis: Analysis):
    # Feature: briefready-2.0, Property 14: Markdown and PDF content equivalence
    """
    **Validates: Requirements 10.6**

    Property 14: Markdown and PDF content equivalence

    For any Analysis passed to generate_srs(), the PDF produced by
    export_pdf(srs, path) SHALL contain all 12 required section headings
    that appear in render_srs_markdown(srs).  The check is performed by
    reading the raw PDF bytes and looking for each heading string encoded
    as ASCII/Latin-1.
    """
    from core.srs import export_pdf

    srs = generate_srs(analysis)

    # Write PDF to a temporary file and read it back as raw bytes
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        export_pdf(srs, tmp_path)

        with open(tmp_path, "rb") as f:
            pdf_bytes = f.read()

        # Decode raw bytes as latin-1 so every byte maps to a character
        # (latin-1 is a lossless byte → str mapping for all 256 values)
        pdf_text = pdf_bytes.decode("latin-1")

        for heading in REQUIRED_HEADINGS:
            assert heading in pdf_text, (
                f"Section heading {heading!r} from the Markdown is not "
                f"present in the raw PDF bytes (latin-1 decoded).\n"
                f"This means the PDF and Markdown exports do not contain "
                f"equivalent content, violating Requirement 10.6."
            )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
