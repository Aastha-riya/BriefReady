# Feature: briefready-2.0, Property: Coverage bar chart data correctness

"""
Property: Coverage bar chart data correctness
Validates: Requirements 17.1, 17.2

For any randomly generated list of Requirement objects passed to
evidence_coverage_bar(), the sum of all bar y-values in the produced
Plotly figure must equal the number of non-EXCLUDED requirements that have
an Evidence object with a known strength (Exact, Partial, or Inferred).

When the generated list ensures every non-EXCLUDED requirement has evidence
with a known strength, the sum equals the count of non-EXCLUDED requirements.
"""

from unittest.mock import patch, MagicMock

import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from core.schemas import Evidence, Requirement

# ── Strategies ────────────────────────────────────────────────────────

VALID_STATUSES = ["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"]
VALID_CONFIDENCES = ["high", "medium", "low"]
VALID_CATEGORIES = ["functional", "non-functional", "constraint"]
EVIDENCE_STRENGTHS = ["Exact", "Partial", "Inferred"]

req_id_strategy = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    min_size=1,
    max_size=8,
).map(lambda s: f"R{s}")

evidence_strategy = st.one_of(
    st.none(),
    st.builds(
        Evidence,
        requirement_id=req_id_strategy,
        span=st.one_of(st.none(), st.text(min_size=1, max_size=50)),
        strength=st.sampled_from(EVIDENCE_STRENGTHS),
    ),
)

requirement_strategy = st.builds(
    Requirement,
    id=req_id_strategy,
    description=st.text(min_size=1, max_size=100),
    category=st.sampled_from(VALID_CATEGORIES),
    status=st.sampled_from(VALID_STATUSES),
    quote=st.one_of(st.none(), st.text(min_size=1, max_size=50)),
    confidence=st.sampled_from(VALID_CONFIDENCES),
    explanation=st.text(max_size=50),
    evidence=evidence_strategy,
)

# A variant where every non-EXCLUDED requirement gets a known-strength evidence,
# so the bar sum equals exactly the count of non-EXCLUDED requirements.
def _make_req_with_evidence(
    id_: str,
    description: str,
    category: str,
    status: str,
    strength: str,
) -> Requirement:
    """Build a Requirement that always has evidence when non-EXCLUDED."""
    if status == "EXCLUDED":
        return Requirement(
            id=id_,
            description=description,
            category=category,
            status=status,
        )
    return Requirement(
        id=id_,
        description=description,
        category=category,
        status=status,
        evidence=Evidence(
            requirement_id=id_,
            strength=strength,
        ),
    )


requirement_with_evidence_strategy = st.builds(
    _make_req_with_evidence,
    id_=req_id_strategy,
    description=st.text(min_size=1, max_size=100),
    category=st.sampled_from(VALID_CATEGORIES),
    status=st.sampled_from(VALID_STATUSES),
    strength=st.sampled_from(EVIDENCE_STRENGTHS),
)


# ── Property test ─────────────────────────────────────────────────────

@given(
    requirements=st.lists(requirement_with_evidence_strategy, min_size=0, max_size=20),
)
@settings(
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=5000,
)
def test_property_coverage_bar_chart_data_sums_to_active_count(
    requirements: list[Requirement],
):
    """
    **Validates: Requirements 17.1, 17.2**

    Property: For any list of Requirement objects where every non-EXCLUDED
    requirement has an Evidence with a known strength, the sum of all y-values
    across all bars in the Plotly figure produced by evidence_coverage_bar()
    equals the count of non-EXCLUDED requirements.

    Specifically:
    - The function creates one Bar trace per strength (Exact, Partial, Inferred).
    - Each trace's y[0] is the count of non-EXCLUDED requirements with that strength.
    - Summing all y[0] values gives the total non-EXCLUDED requirements.
    """
    import ui  # import here to avoid Streamlit initialisation at module load

    captured_fig = MagicMock()

    with patch("streamlit.plotly_chart") as mock_plotly_chart:
        # Capture the figure passed to st.plotly_chart
        def capture(fig, **kwargs):
            captured_fig.fig = fig

        mock_plotly_chart.side_effect = capture

        # Also patch other st calls that may fire inside evidence_coverage_bar
        with patch("streamlit.columns", return_value=(MagicMock(), MagicMock())):
            ui.evidence_coverage_bar(requirements)

    assert hasattr(captured_fig, "fig"), (
        "evidence_coverage_bar() did not call st.plotly_chart()"
    )

    fig = captured_fig.fig

    # Sum all y-values across all bar traces
    bar_sum = sum(sum(trace.y) for trace in fig.data)

    # Expected: count of non-EXCLUDED requirements (all have known-strength evidence)
    expected = sum(1 for r in requirements if r.status != "EXCLUDED")

    assert bar_sum == expected, (
        f"Bar chart y-values sum to {bar_sum}, "
        f"but expected {expected} (count of non-EXCLUDED requirements). "
        f"Requirements: {[(r.id, r.status, r.evidence.strength if r.evidence else None) for r in requirements]}"
    )


@given(
    requirements=st.lists(requirement_strategy, min_size=0, max_size=20),
)
@settings(
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=5000,
)
def test_property_coverage_bar_chart_data_matches_manual_count(
    requirements: list[Requirement],
):
    """
    **Validates: Requirements 17.1, 17.2**

    Property: For any arbitrary list of Requirement objects (with varying
    evidence fields — some None, some with known strengths), the sum of all
    bar y-values equals the count of non-EXCLUDED requirements that have an
    Evidence object with strength in {"Exact", "Partial", "Inferred"}.

    This is a more general form of the property: the bar chart never over- or
    under-counts, and each requirement is counted at most once.
    """
    import ui

    captured_fig = MagicMock()

    with patch("streamlit.plotly_chart") as mock_plotly_chart:
        def capture(fig, **kwargs):
            captured_fig.fig = fig

        mock_plotly_chart.side_effect = capture

        with patch("streamlit.columns", return_value=(MagicMock(), MagicMock())):
            ui.evidence_coverage_bar(requirements)

    assert hasattr(captured_fig, "fig"), (
        "evidence_coverage_bar() did not call st.plotly_chart()"
    )

    fig = captured_fig.fig

    bar_sum = sum(sum(trace.y) for trace in fig.data)

    # Manual count: non-EXCLUDED requirements with a known evidence strength
    known_strengths = {"Exact", "Partial", "Inferred"}
    expected = sum(
        1
        for r in requirements
        if r.status != "EXCLUDED"
        and r.evidence is not None
        and r.evidence.strength in known_strengths
    )

    assert bar_sum == expected, (
        f"Bar chart y-values sum to {bar_sum}, "
        f"but manual count of non-EXCLUDED requirements with known evidence "
        f"strength is {expected}."
    )


# ── Task 9.2: Risk heatmap colour coding ──────────────────────────────
# Feature: briefready-2.0, Property: Risk heatmap colour coding

"""
Property: Risk heatmap colour coding
Validates: Requirements 18.3

For any randomly generated list of Risk objects, the colour of each marker
in the Plotly figure produced by risk_heatmap() must equal COLORS[severity]
for the corresponding risk.

The COLORS mapping is:
  Critical → "#ef4444"
  High     → "#f59e0b"
  Medium   → "#3b82f6"
  Low      → "#22c55e"
"""

from core.schemas import Risk

# ── Strategies ────────────────────────────────────────────────────────

VALID_SEVERITIES = ["Critical", "High", "Medium", "Low"]
VALID_PROBABILITIES = ["Low", "Medium", "High"]
VALID_PRIORITIES = ["P1", "P2", "P3"]

risk_strategy = st.builds(
    Risk,
    title=st.text(min_size=1, max_size=80),
    explanation=st.text(min_size=1, max_size=200),
    impact=st.text(min_size=1, max_size=200),
    question=st.text(min_size=1, max_size=200),
    priority=st.sampled_from(VALID_PRIORITIES),
    severity=st.sampled_from(VALID_SEVERITIES),
    probability=st.sampled_from(VALID_PROBABILITIES),
)


# ── Property test ─────────────────────────────────────────────────────

@given(
    risks=st.lists(risk_strategy, min_size=1, max_size=20),
)
@settings(
    max_examples=200,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=5000,
)
def test_property_risk_heatmap_colour_coding(risks: list[Risk]):
    """
    **Validates: Requirements 18.3**

    Property: For any non-empty list of Risk objects with explicit severity values,
    every marker colour in the Plotly figure produced by risk_heatmap() must
    equal COLORS[risk.severity] for the corresponding risk in input order.

    Specifically:
    - risk_heatmap() builds a single go.Scatter trace.
    - trace.marker.color is a list; index i corresponds to risks[i].
    - Each color[i] must equal COLORS[risks[i].severity].
    """
    import ui  # import here to avoid Streamlit initialisation at module load

    captured_fig = MagicMock()

    with patch("streamlit.plotly_chart") as mock_plotly_chart:
        def capture(fig, **kwargs):
            captured_fig.fig = fig

        mock_plotly_chart.side_effect = capture

        ui.risk_heatmap(risks)

    assert hasattr(captured_fig, "fig"), (
        "risk_heatmap() did not call st.plotly_chart()"
    )

    fig = captured_fig.fig

    # risk_heatmap produces a single Scatter trace
    assert len(fig.data) == 1, (
        f"Expected 1 trace in risk heatmap figure, got {len(fig.data)}"
    )

    trace = fig.data[0]
    marker_colors = list(trace.marker.color)

    assert len(marker_colors) == len(risks), (
        f"Marker colour list length {len(marker_colors)} != risk list length {len(risks)}"
    )

    expected_colors = [ui.COLORS[r.severity] for r in risks]

    for i, (actual, expected, risk) in enumerate(
        zip(marker_colors, expected_colors, risks)
    ):
        assert actual == expected, (
            f"Risk #{i} (title={risk.title!r}, severity={risk.severity!r}): "
            f"expected colour {expected!r}, got {actual!r}"
        )
