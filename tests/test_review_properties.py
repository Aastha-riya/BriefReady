# Feature: briefready-2.0, Property 26: Approval summary counts

"""
Property 26: Approval summary counts
Validates: Requirements 16.4

For any list of DecisionRecords and any total count,
compute_approval_summary(decisions, total) SHALL return a dict where
  approved + rejected + pending == total.
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from core.schemas import DecisionRecord
from core.review import compute_approval_summary

# ── Shared helpers ─────────────────────────────────────────────────────

_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd", "Zs"),
        max_codepoint=0x2FFF,
    ),
    min_size=1,
    max_size=40,
)

_iso_timestamp = st.just("2024-01-01T00:00:00")

# ── DecisionRecord strategy ────────────────────────────────────────────

_decision_kind = st.sampled_from(["approved", "rejected", "change_request"])


@st.composite
def decision_records(draw: st.DrawFn) -> DecisionRecord:
    """Generate a random DecisionRecord with a valid kind."""
    return DecisionRecord(
        id=draw(_text),
        kind=draw(_decision_kind),
        requirement_id=draw(_text),
        analyst=draw(_text),
        reason=draw(st.text(min_size=0, max_size=40)),
        timestamp=draw(_iso_timestamp),
    )


# ── Property 26 ────────────────────────────────────────────────────────

@given(
    decisions=st.lists(decision_records(), min_size=0, max_size=50),
    total=st.integers(min_value=0, max_value=200),
)
@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
def test_property_26_approval_summary_counts(
    decisions: list[DecisionRecord],
    total: int,
) -> None:
    """
    **Validates: Requirements 16.4**

    Property: approved + rejected + pending == total, for any input list of
    DecisionRecords and any non-negative total.
    """
    summary = compute_approval_summary(decisions, total)

    assert "approved" in summary
    assert "rejected" in summary
    assert "pending" in summary

    assert summary["approved"] + summary["rejected"] + summary["pending"] == total


# Feature: briefready-2.0, Property 25: Readiness score formula

"""
Property 25: Readiness score formula
Validates: Requirements 21.1

For any four float inputs in [0, 100],
compute_readiness_score(coverage, confirmed_pct, answered_pct, moscow_pct) SHALL:
  1. Equal round(0.3 * coverage + 0.3 * confirmed_pct + 0.2 * answered_pct + 0.2 * moscow_pct)
  2. Return a value in [0, 100]
"""

from core.review import compute_readiness_score


@given(
    coverage_score=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    confirmed_pct=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    answered_pct=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    moscow_pct=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=500, suppress_health_check=[HealthCheck.too_slow])
def test_property_25_readiness_score_formula(
    coverage_score: float,
    confirmed_pct: float,
    answered_pct: float,
    moscow_pct: float,
) -> None:
    """
    **Validates: Requirements 21.1**

    Property: for any four float inputs in [0, 100],
      - the result equals round(0.3*coverage + 0.3*confirmed_pct + 0.2*answered_pct + 0.2*moscow_pct)
      - the result is in [0, 100]
    """
    result = compute_readiness_score(coverage_score, confirmed_pct, answered_pct, moscow_pct)

    expected = round(
        0.3 * coverage_score
        + 0.3 * confirmed_pct
        + 0.2 * answered_pct
        + 0.2 * moscow_pct
    )

    assert result == expected, (
        f"Formula mismatch: got {result}, expected {expected} "
        f"for inputs ({coverage_score}, {confirmed_pct}, {answered_pct}, {moscow_pct})"
    )
    assert 0 <= result <= 100, (
        f"Result {result} is out of range [0, 100] "
        f"for inputs ({coverage_score}, {confirmed_pct}, {answered_pct}, {moscow_pct})"
    )
