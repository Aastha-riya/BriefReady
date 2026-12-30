# Feature: briefready-2.0, Property 28: Staged pipeline output passes Pydantic validation

"""
Property 28: Staged pipeline output passes Pydantic validation
Validates: Requirements 23.3

For any valid client request text, the Analysis returned by the staged
analyse() function SHALL pass Analysis.model_validate(analysis.model_dump())
without raising an exception.

The Groq client is mocked to return deterministic, stage-appropriate JSON so
the pipeline runs end-to-end (extraction -> evidence -> risks -> questions)
for randomly generated request texts.
"""

import json
from types import SimpleNamespace as NS

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from core.pipeline import STAGE_ERRORS, analyse, review
from core.schemas import Analysis

# ── Deterministic per-stage LLM payloads ──────────────────────────────

EXTRACTION_PAYLOAD = {
    "project_overview": "Deterministic client request overview.",
    "requirements": [
        {
            "id": "R1",
            "description": "Public website with a contact form",
            "category": "functional",
            "status": "CONFIRMED",
            "explanation": "Stated directly in the request.",
        },
        {
            "id": "R2",
            "description": "Payment gateway integration",
            "category": "functional",
            "status": "CONFIRMED",
            "explanation": "Stated directly in the request.",
        },
    ],
    "clarification_questions": [
        {
            "id": "Q1",
            "question": "Which payment provider should be used?",
            "reason": "Provider is not specified.",
            "requirement_id": "R2",
            "priority": "P1",
            "impact": "Blocks delivery of the gateway.",
        }
    ],
}

RISKS_PAYLOAD = {
    "scope_risks": [
        {
            "title": "Deadline may be unrealistic",
            "requirement_id": "R1",
            "explanation": "The requested timeline is tight.",
            "impact": "Delivery may slip.",
            "question": "Can the deadline be extended?",
            "priority": "P1",
            "cost_and_timeline": "Two extra weeks of effort.",
            "severity": "High",
            "probability": "Medium",
        }
    ],
    "moscow": [
        {"id": "R1", "moscow": "Must", "moscow_justification": "Core deliverable."},
        {"id": "R2", "moscow": "Should", "moscow_justification": "Valuable but secondary."},
    ],
    "contradictions": [
        {
            "statement_a": "Public website with a contact form",
            "statement_b": "Payment gateway integration",
            "kind": "feasibility",
            "explanation": "The deadline conflicts with the integration effort.",
            "requirement_ids": ["R1", "R2"],
            "impact": "Timeline pressure.",
            "question": "Which comes first?",
        }
    ],
    "duplicates": [
        {"req_id_a": "R1", "req_id_b": "R2", "explanation": "Overlap in scope wording."}
    ],
    "dependencies": [
        {
            "source": "R2",
            "target": "R1",
            "category": "integration",
            "basis": "inferred",
            "reason": "The gateway depends on the site being live.",
        }
    ],
}

QUESTIONS_PAYLOAD = {
    "clarification_questions": [
        {
            "id": "Q1",
            "question": "Which payment provider should be used?",
            "reason": "Provider is not specified.",
            "requirement_id": "R2",
            "priority": "P1",
            "impact": "Blocks delivery of the gateway.",
            "scope": "High",
            "timeline": "Med",
            "cost": "Low",
            "technical": "High",
            "risk": "Med",
            "category": "Functionality",
            "parent_question_id": None,
        },
        {
            "id": "Q2",
            "question": "Is hosting included in the budget?",
            "reason": "Hosting is not addressed.",
            "requirement_id": "R1",
            "priority": "P2",
            "impact": "Affects total cost.",
            "category": "Budget",
        },
    ]
}

# System-prompt prefixes identifying each pipeline stage.
_EXTRACT_PREFIX = "You analyse client project requests."
_EVIDENCE_PREFIX = "You verify extracted requirements"
_RISK_PREFIX = "You classify requirement intelligence"
_QUESTION_PREFIX = "You write clarification questions"


class FakeGroqClient:
    """Deterministic stand-in for the Groq client used by core.pipeline."""

    def __init__(self, source: str):
        self._source = source
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        system = kwargs["messages"][0]["content"]
        payload = self._payload_for(system)
        return NS(choices=[NS(message=NS(content=json.dumps(payload)))])

    def _payload_for(self, system: str) -> dict:
        if system.startswith(_EXTRACT_PREFIX):
            # Re-quote each requirement with the full request text so the
            # deterministic extraction stays verbatim-verifiable.
            payload = json.loads(json.dumps(EXTRACTION_PAYLOAD))
            for r in payload["requirements"]:
                r["quote"] = self._source
            return payload
        if system.startswith(_EVIDENCE_PREFIX):
            return {
                "requirements": [
                    {"id": r["id"], "quote": self._source, "status": "CONFIRMED"}
                    for r in EXTRACTION_PAYLOAD["requirements"]
                ]
            }
        if system.startswith(_RISK_PREFIX):
            return RISKS_PAYLOAD
        if system.startswith(_QUESTION_PREFIX):
            return QUESTIONS_PAYLOAD
        raise AssertionError(f"Unexpected system prompt: {system[:60]!r}")


# ── Input text strategy ───────────────────────────────────────────────
# Wrap the random body in fixed framing so the text always satisfies
# validate_input() (15..8000 chars after stripping) even for empty bodies.

_body = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
        max_codepoint=0x2FFF,
    ),
    min_size=0,
    max_size=120,
)

_request_text = st.builds(
    lambda body: f"Client request: build a website with a contact form. {body} Deliver by Friday.",
    body=_body,
)


@given(text=_request_text)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property28_staged_pipeline_output_passes_pydantic_validation(text: str):
    """
    **Validates: Requirements 23.3**

    Property: For any valid client request text, analyse() with a mocked
    Groq client returning deterministic per-stage JSON returns an Analysis
    whose model_dump() round-trips through Analysis.model_validate()
    without raising.
    """
    result = analyse(text, FakeGroqClient(text))

    assert isinstance(result, Analysis)

    # The round-trip must never raise; pydantic ValidationError (a ValueError
    # subclass) would propagate and fail this test if the merged staged
    # output were ever invalid.
    revalidated = Analysis.model_validate(result.model_dump())

    assert isinstance(revalidated, Analysis)
    assert revalidated == result


# Feature: briefready-2.0, Property 29: Stage failure returns partial results

# ── Property 29: stage failure returns partial results ────────────────

_STAGE_PREFIXES = {
    "evidence": _EVIDENCE_PREFIX,
    "risks": _RISK_PREFIX,
    "questions": _QUESTION_PREFIX,
}


class FailingStageClient(FakeGroqClient):
    """Groq stand-in whose LLM call for one chosen stage always raises."""

    def __init__(self, source: str, fail_stage: str):
        super().__init__(source)
        self._fail_prefix = _STAGE_PREFIXES[fail_stage]

    def _payload_for(self, system: str) -> dict:
        if system.startswith(self._fail_prefix):
            raise RuntimeError("simulated stage failure")
        return super()._payload_for(system)


@given(text=_request_text, stage=st.sampled_from(["evidence", "risks", "questions"]))
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property29_stage_failure_returns_partial_results(text: str, stage: str):
    """
    **Validates: Requirements 23.2**

    Property: For any valid client request text and any single stage whose
    LLM call consistently raises RuntimeError, analyse() SHALL return an
    Analysis containing the results of all successfully completed prior
    stages, and the stage-specific error SHALL be recorded (in the module
    STAGE_ERRORS dict, which mirrors st.session_state['stage_errors'])
    rather than propagating the exception.
    """
    result = analyse(text, FailingStageClient(text, stage))

    # The stage failure must not propagate: a partial Analysis is returned.
    assert isinstance(result, Analysis)

    # Prior-stage data: the extraction stage succeeded, so its requirements
    # survive into the partial result with their identifiers intact.
    assert {r.id for r in result.requirements} == {"R1", "R2"}

    # Stage-specific prior-stage data checks.
    if stage == "evidence":
        # Extraction data present; later stages still ran on top of it, so
        # the merged output also carries risks/moscow/questions payloads.
        assert result.scope_risks, "later stages should still populate risks"
        assert all(r.moscow for r in result.requirements)
        assert result.clarification_questions
    elif stage == "risks":
        # Evidence stage succeeded: evidence items and coverage computed.
        assert result.evidence_items
        assert isinstance(result.coverage_score, int)
        # Risks stage never completed: extraction produced no scope risks.
        assert result.scope_risks == []
        assert result.duplicates == []
    else:  # questions stage failed
        # Extraction + evidence + risks stages all succeeded.
        assert result.scope_risks, "prior risks-stage data must survive"
        assert result.duplicates
        assert all(r.moscow for r in result.requirements)
        # Extraction-stage questions are kept as the partial question output.
        assert result.clarification_questions

    # The stage failure SHALL be recorded against the failing stage name.
    errors = dict(STAGE_ERRORS)
    assert stage in errors, f"expected recorded error for stage {stage!r}, got {errors!r}"
    assert f"Stage '{stage}' failed" in errors[stage]


# Feature: briefready-2.0, Property 6: Inferred dependency basis invariant

# ── Property 6: inferred dependency basis invariant ─────────────────────

from core.pipeline import check_evidence
from core.schemas import Dependency

_SOURCE_TEXT = (
    "Client request: build a public website with a contact form and a payment "
    "gateway. Deliver by Friday."
)

_BASE_REQUIREMENTS = [
    {
        "id": "R1",
        "description": "Public website with a contact form",
        "category": "functional",
        "status": "CONFIRMED",
        "quote": "build a public website with a contact form",
        "explanation": "Stated directly in the request.",
    },
    {
        "id": "R2",
        "description": "Payment gateway integration",
        "category": "functional",
        "status": "UNCLEAR",
        "quote": None,
        "explanation": "Implied but underspecified.",
    },
    {
        "id": "R3",
        "description": "Hosting and maintenance decision",
        "category": "technical",
        "status": "MISSING",
        "quote": None,
        "explanation": "Not addressed in the request.",
    },
]

_dep_ids = ["R1", "R2", "R3"]

# Random dependency lists drawn from the full basis domain, including the
# user-only "validated" value the pipeline must never produce on its own.
# review() keys verdicts by the (source, target) pair, so duplicate pairs
# (which the pipeline itself never emits) would make the input ambiguous —
# hence unique_by.
_random_dependencies = st.lists(
    st.fixed_dictionaries(
        {
            "source": st.sampled_from(_dep_ids),
            "target": st.sampled_from(_dep_ids),
            "category": st.sampled_from(["functional", "technical", "integration"]),
            "basis": st.sampled_from(["stated", "inferred", "validated"]),
            "reason": st.text(
                alphabet=st.characters(
                    whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
                    max_codepoint=0x2FFF,
                ),
                min_size=0,
                max_size=30,
            ),
        }
    ),
    min_size=0,
    max_size=8,
    unique_by=lambda d: (d["source"], d["target"]),
)


@given(deps=_random_dependencies)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property6_check_evidence_never_self_validates_dependencies(deps):
    """
    **Validates: Requirements 4.1**

    Property: For any Analysis passed through check_evidence(), every
    Dependency that entered with basis "inferred" SHALL leave with basis
    "inferred", and no Dependency SHALL end with basis "validated" —
    validation is an analyst-only action (Requirement 4.3).
    """
    a = Analysis(
        project_overview="Deterministic overview for the dependency invariant.",
        requirements=[dict(r) for r in _BASE_REQUIREMENTS],
        dependencies=[Dependency(**d) for d in deps],
    )
    before = [d.basis for d in a.dependencies]

    result = check_evidence(a, _SOURCE_TEXT)

    after = [d.basis for d in result.dependencies]
    assert len(after) == len(before)

    for was, now in zip(before, after):
        if was == "inferred":
            assert now == "inferred", (
                "an inferred dependency must stay inferred until the "
                "analyst explicitly validates it"
            )
        assert now != "validated", (
            "the pipeline must never mark a dependency as validated; "
            "only the analyst can (Requirement 4.3)"
            )

    # Repeated non-user passes must keep the invariant stable.
    again = [d.basis for d in check_evidence(result, _SOURCE_TEXT).dependencies]
    assert again == after


class SelfValidatingRiskClient(FakeGroqClient):
    """Groq stand-in whose risks stage tries to self-validate dependencies."""

    def _payload_for(self, system: str) -> dict:
        payload = json.loads(json.dumps(super()._payload_for(system)))
        if system.startswith(_RISK_PREFIX):
            payload["dependencies"] = [
                {
                    "source": "R2",
                    "target": "R1",
                    "category": "integration",
                    "basis": "validated",
                    "reason": "Attempted self-validation by the model.",
                },
                {
                    "source": "R1",
                    "target": "R3",
                    "category": "integration",
                    "basis": "bogus",
                    "reason": "Out-of-domain basis value.",
                },
            ]
        return payload


@given(text=_request_text)
@settings(
    max_examples=30,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property6_pipeline_inferred_basis_invariant(text: str):
    """
    **Validates: Requirements 4.1**

    Property: For any Analysis produced by the staged pipeline (whose
    _stage_risks() merges model-inferred dependencies and whose final
    check_evidence() pass runs last), every inferred Dependency SHALL
    retain basis "inferred" and no Dependency SHALL carry basis
    "validated" — even when the LLM attempts to emit validated or
    out-of-domain basis values.
    """
    result = analyse(text, SelfValidatingRiskClient(text))

    assert isinstance(result, Analysis)
    assert result.dependencies, "the risks stage must record inferred dependencies"

    for d in result.dependencies:
        assert d.basis in ("stated", "inferred"), (
            f"pipeline-produced dependency basis {d.basis!r} is outside the "
            "non-user domain {{stated, inferred}}"
        )
        assert d.basis != "validated"

    inferred = [d for d in result.dependencies if d.basis == "inferred"]
    assert inferred, "Requirement 4.1: inferred dependencies must be recorded"

    # The final check_evidence() pass ran inside analyse(); running it once
    # more must not change any dependency basis.
    bases = [(d.source, d.target, d.basis) for d in result.dependencies]
    rechecked = check_evidence(result, text)
    assert [(d.source, d.target, d.basis) for d in rechecked.dependencies] == bases


# Feature: briefready-2.0, Property 7: Dependency validate/reject state transitions

# ── Property 7: dependency validate/reject state transitions ───────────

# Verdict dicts keyed by (source, target) dependency pairs. Keys may or may
# not correspond to dependencies actually present in the Analysis, which
# mirrors real analyst input (verdicts for already-removed pairs, etc.).
_verdict_dicts = st.dictionaries(
    keys=st.tuples(st.sampled_from(_dep_ids), st.sampled_from(_dep_ids)),
    values=st.booleans(),
    max_size=8,
)


@given(deps=_random_dependencies, verdicts=_verdict_dicts)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property7_dependency_validate_reject_state_transitions(deps, verdicts):
    """
    **Validates: Requirements 4.2, 4.3, 4.4**

    Property: For any Analysis and verdicts dict, review(analysis, verdicts)
    SHALL (a) set basis = "validated" for every dependency whose
    (source, target) key appears in verdicts with value True, and (b)
    remove every dependency whose key appears in verdicts with value False.
    Dependencies with no verdict are retained with their original basis.
    """
    originals = [Dependency(**d) for d in deps]
    a = Analysis(
        project_overview="Deterministic overview for dependency verdict transitions.",
        requirements=[dict(r) for r in _BASE_REQUIREMENTS],
        dependencies=originals,
    )

    result = review(a, verdicts)

    assert isinstance(result, Analysis)
    after = result.dependencies
    after_by_key = {(d.source, d.target): d.basis for d in after}
    after_keys = set(after_by_key)

    expected_keys = set()
    for dep in originals:
        key = (dep.source, dep.target)
        verdict = verdicts.get(key)
        if verdict is False:
            # Clause (b): rejected dependencies are removed from the active
            # Analysis (Requirement 4.4).
            assert key not in after_keys, (
                f"dependency {key!r} was rejected but is still present"
            )
            continue
        expected_keys.add(key)
        if verdict is True:
            # Clause (a): validated dependencies get basis == "validated"
            # (Requirement 4.3).
            assert key in after_by_key, (
                f"validated dependency {key!r} must be retained"
            )
            assert after_by_key[key] == "validated", (
                f"dependency {key!r} has basis {after_by_key[key]!r} after "
                "validation; expected 'validated'"
            )
        else:
            # Untouched dependencies keep their original basis.
            assert key in after_by_key, (
                f"dependency {key!r} without a verdict must be retained"
            )
            assert after_by_key[key] == dep.basis, (
                f"dependency {key!r} changed basis from {dep.basis!r} to "
                f"{after_by_key[key]!r} without an analyst verdict"
            )

    # Exactly the non-rejected original dependencies survive — nothing is
    # dropped or duplicated beyond the validate/reject transitions.
    assert after_keys == expected_keys, (
        "review() must retain precisely the dependencies that were kept or "
        "validated, and remove only the rejected ones"
    )
    assert len(after) == len(after_keys), "no duplicate dependency pairs may remain"


# Feature: briefready-2.0, Property 8: Risk severity domain constraint

# ── Property 8: risk severity domain constraint ─────────────────────────

from core.pipeline import SEVERITY_VALUES
from core.schemas import Risk

_SEVERITY_DOMAIN = ("Critical", "High", "Medium", "Low")

# Arbitrary severity values an LLM might emit: canonical domain members,
# case/whitespace variants of them, and out-of-domain junk (strings, None,
# integers) that the pipeline must clamp into the domain.
_arbitrary_severities = st.one_of(
    st.sampled_from(list(_SEVERITY_DOMAIN)),
    st.sampled_from(["critical", "HIGH", "  medium  ", "low"]),
    st.none(),
    st.sampled_from(["Extreme", "catastrophic", "sev", ""]),
    st.integers(min_value=0, max_value=9),
)

_risk_items = st.lists(
    st.fixed_dictionaries(
        {
            "title": st.sampled_from(
                [
                    "Deadline may be unrealistic",
                    "Content supply is unowned",
                    "Hosting costs are undecided",
                    "Acceptance criteria are missing",
                ]
            ),
            "requirement_id": st.one_of(
                st.none(), st.sampled_from(["R1", "R2", "R9"])
            ),
            "explanation": st.just("The requested timeline is tight."),
            "impact": st.just("Delivery may slip."),
            "question": st.just("Can the deadline be extended?"),
            "priority": st.one_of(
                st.sampled_from(["P1", "P2", "P3"]),
                st.sampled_from(["urgent", None, 7]),
            ),
            "cost_and_timeline": st.just("Two extra weeks of effort."),
            "severity": _arbitrary_severities,
            "probability": st.one_of(
                st.sampled_from(["Low", "Medium", "High"]),
                st.sampled_from(["certain", None, 3]),
            ),
        }
    ),
    min_size=0,
    max_size=6,
)


class AdversarialSeverityClient(FakeGroqClient):
    """Groq stand-in whose stages emit arbitrary risk severity values.

    The extraction stage also returns a pre-existing scope risk whose
    severity is None (schema-legal, backward-compatible), which the final
    _finalise() pass must still normalise into the severity domain.
    """

    _EXTRACTION_RISK = {
        "title": "Extraction-stage risk with unset severity",
        "requirement_id": "R1",
        "explanation": "Suggested feature flagged during extraction.",
        "impact": "Scope may grow without agreement.",
        "question": "Is this feature in scope?",
        "priority": "P2",
        "cost_and_timeline": "Unknown until clarified.",
        "severity": None,
        "probability": "Medium",
    }

    def __init__(self, source: str, risks):
        super().__init__(source)
        self._risks = risks

    def _payload_for(self, system: str) -> dict:
        payload = json.loads(json.dumps(super()._payload_for(system)))
        if system.startswith(_EXTRACT_PREFIX):
            payload["scope_risks"] = [
                json.loads(json.dumps(self._EXTRACTION_RISK))
            ]
        elif system.startswith(_RISK_PREFIX):
            payload["scope_risks"] = json.loads(json.dumps(self._risks))
        return payload


@given(text=_request_text, risks=_risk_items)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property8_risk_severity_domain_constraint(text: str, risks):
    """
    **Validates: Requirements 5.1**

    Property: For any Analysis produced by the staged pipeline, every Risk
    SHALL have severity equal to exactly one of "Critical", "High",
    "Medium", or "Low" — even when the LLM emits missing, out-of-domain,
    or malformed severity values, and even for risks carried over from the
    extraction stage with an unset severity.
    """
    result = analyse(text, AdversarialSeverityClient(text, risks))

    assert isinstance(result, Analysis)

    # The extraction-stage risk guarantees at least one pipeline-produced
    # Risk exists in every example, so the loop below is never vacuous.
    assert result.scope_risks, "the pipeline must record scope risks"

    for risk in result.scope_risks:
        assert risk.severity in _SEVERITY_DOMAIN, (
            f"pipeline-produced risk {risk.title!r} has severity "
            f"{risk.severity!r} outside the domain {SEVERITY_VALUES}"
        )


def test_property8_directly_constructed_risk_may_omit_severity():
    """
    **Validates: Requirements 5.1**

    Backward-compatibility guard for the same property: a directly
    constructed Risk without a severity still validates with severity None
    (the domain constraint is enforced by pipeline post-processing, not by
    making the schema field mandatory).
    """
    risk = Risk(
        title="Manually built risk",
        explanation="Constructed directly in a test.",
        impact="None until analysed.",
        question="Should this risk be tracked?",
        priority="P2",
    )
    assert risk.severity is None
    assert Risk.model_validate(risk.model_dump()) == risk


# Feature: briefready-2.0, Property 9: Risks sorted by severity descending

# ── Property 9: risks sorted by severity descending ─────────────────────

from core.pipeline import sort_risks_by_severity

# Risks built directly from the severity domain (plus the schema-legal
# unset severity None, which must sort last rather than crash).
_pure_risks = st.lists(
    st.fixed_dictionaries(
        {
            "title": st.text(
                alphabet=st.characters(
                    whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
                    max_codepoint=0x2FFF,
                ),
                min_size=1,
                max_size=40,
            ),
            "requirement_id": st.one_of(st.none(), st.sampled_from(["R1", "R2"])),
            "explanation": st.just("Randomly generated risk explanation."),
            "impact": st.just("Delivery may slip."),
            "question": st.just("Can this risk be reduced?"),
            "priority": st.sampled_from(["P1", "P2", "P3"]),
            "cost_and_timeline": st.just("Two extra weeks of effort."),
            "severity": st.one_of(st.sampled_from(list(_SEVERITY_DOMAIN)), st.none()),
            "probability": st.sampled_from(["Low", "Medium", "High"]),
        }
    ),
    min_size=0,
    max_size=8,
)


def _rank_of(severity):
    """Critical=0 < High=1 < Medium=2 < Low=3; anything else sorts last."""
    return {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}.get(severity, 4)


@given(risks=_pure_risks)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property9_sort_risks_by_severity_descending(risks):
    """
    **Validates: Requirements 5.5**

    Property: For any list of Risk objects, sort_risks_by_severity() SHALL
    return a list whose severity ranks are non-decreasing in severity
    ordering — every Critical risk precedes every High risk, which precedes
    every Medium risk, which precedes every Low risk — and the returned
    list SHALL be a permutation of the input (same length, same multiset of
    risks). Risks with an unset severity sort after every domain severity.
    """
    originals = [Risk(**r) for r in risks]

    result = sort_risks_by_severity(originals)

    ranks = [_rank_of(r.severity) for r in result]
    assert ranks == sorted(ranks), (
        "sorted risk severities must be non-increasing: "
        f"{[r.severity for r in result]}"
    )

    # Rank isolation: every risk of a strictly greater (less severe) rank
    # appears after every risk of each preceding rank.
    for earlier, later in zip(ranks, ranks[1:]):
        assert earlier <= later

    # The output is a permutation of the input: same length and same
    # multiset of identifiable risks (idempotent identifier: title).
    assert len(result) == len(originals)
    assert sorted(r.title for r in result) == sorted(r.title for r in originals)
    assert sorted(
        (r.title, _rank_of(r.severity)) for r in result
    ) == sorted((r.title, _rank_of(r.severity)) for r in originals)

    # Purity: the helper must not mutate the caller's list ordering.
    assert [r.title for r in originals] == [Risk(**r).title for r in risks]


@given(text=_request_text, risks=_risk_items)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property9_pipeline_risks_sorted_by_severity_descending(text: str, risks):
    """
    **Validates: Requirements 5.5**

    Property: For any Analysis produced by the staged pipeline — including
    adversarial risk payloads with out-of-domain severity values that
    _finalise() clamps into the domain — the scope_risks list SHALL be
    ordered by severity descending: every Critical risk appears before any
    High risk, every High before any Medium, and every Medium before any
    Low. This is the ordering the Intelligence page renders.
    """
    result = analyse(text, AdversarialSeverityClient(text, risks))

    assert isinstance(result, Analysis)
    assert result.scope_risks, "the pipeline must record scope risks"

    ranks = [_rank_of(r.severity) for r in result.scope_risks]
    assert ranks == sorted(ranks), (
        "pipeline scope_risks must be sorted by severity descending "
        f"(Critical first); got {[r.severity for r in result.scope_risks]}"
    )


def test_property9_sort_helper_example():
    """
    **Validates: Requirements 5.5**

    Unit guard for the same property on a fixed example: a shuffled list of
    one risk per severity (plus one unset-severity risk) comes back
    ordered Critical, High, Medium, Low, then the unset-severity risk,
    with same-severity risks keeping their relative order.
    """
    def risk(title, severity):
        return Risk(
            title=title,
            explanation="Example risk.",
            impact="Delivery may slip.",
            question="Can this risk be reduced?",
            priority="P2",
            severity=severity,
        )

    shuffled = [risk("Low risk", "Low"), risk("Critical risk", "Critical"),
               risk("Unset risk", None), risk("High risk", "High"),
               risk("Medium risk", "Medium")]

    ordered = sort_risks_by_severity(shuffled)

    assert [r.title for r in ordered] == [
        "Critical risk", "High risk", "Medium risk", "Low risk", "Unset risk",
    ]
    # Equal severities keep their input order (stable sort).
    same = [risk("A", "High"), risk("B", "High")]
    assert [r.title for r in sort_risks_by_severity(same)] == ["A", "B"]


# Feature: briefready-2.0, Property 10: MoSCoW priority domain constraint

# ── Property 10: MoSCoW priority domain constraint ─────────────────────

from core.pipeline import MOSCOW_VALUES, _finalise
from core.schemas import Requirement

_MOSCOW_DOMAIN = ("Must", "Should", "Could", "Won't")

# Arbitrary MoSCoW values an LLM might emit: canonical domain members,
# case/whitespace variants of them (which _coerce canonicalises), and
# out-of-domain junk (strings, None, integers) that the pipeline must
# clamp into the domain or default.
_arbitrary_moscow = st.one_of(
    st.sampled_from(list(_MOSCOW_DOMAIN)),
    st.sampled_from(["must", " SHOULD ", "could", "wont"]),
    st.none(),
    st.sampled_from(["maybe", "MUST", "", "essential", "P1"]),
    st.integers(min_value=0, max_value=9),
)

_justification_text = st.builds(
    lambda body: "Model rationale: " + body,
    body=st.text(
        alphabet=st.characters(
            whitelist_categories=("Ll", "Lu", "Nd", "P", "Zs"),
            max_codepoint=0x2FFF,
        ),
        min_size=0,
        max_size=30,
    ),
)

# Entries the risks stage may return under the "moscow" list (and the
# embedded "requirements" form). Ids may match real requirements (R1, R2),
# reference unknown ids (R9) or be blank; descriptions may match a real
# requirement description (exercising description-keyed merging) or not.
_moscow_entries = st.lists(
    st.fixed_dictionaries(
        {
            "id": st.one_of(st.sampled_from(["R1", "R2", "R9"]), st.just("")),
            "moscow": _arbitrary_moscow,
            "moscow_justification": _justification_text,
            "description": st.sampled_from(
                [
                    "Public website with a contact form",
                    "Payment gateway integration",
                    "Unrelated generated description",
                ]
            ),
        }
    ),
    min_size=0,
    max_size=6,
)

# A canonical head entry: always the first "moscow" entry and always for
# R1 with a valid domain value, so canonical model output provably
# survives the merge untouched (no silent clamping of valid priorities).
_canonical_entry = st.fixed_dictionaries(
    {
        "id": st.just("R1"),
        "moscow": st.sampled_from(list(_MOSCOW_DOMAIN)),
        "moscow_justification": _justification_text,
        "description": st.just("Public website with a contact form"),
    }
)

# The id → priority map form: values may be bare priority-ish values or
# {"moscow": ..., "moscow_justification": ...} dicts, keyed by known or
# unknown requirement ids.
_moscow_maps = st.dictionaries(
    keys=st.sampled_from(["R1", "R2", "R9"]),
    values=st.one_of(
        _arbitrary_moscow,
        st.fixed_dictionaries(
            {
                "moscow": _arbitrary_moscow,
                "moscow_justification": _justification_text,
            }
        ),
    ),
    max_size=4,
)


class AdversarialMoSCoWClient(FakeGroqClient):
    """Groq stand-in whose risks stage emits arbitrary MoSCoW payloads.

    MoSCoW intelligence is delivered in every merge form the pipeline
    supports: the "moscow" list, the embedded "requirements" list, and the
    "moscow_map" id → priority map, all containing adversarial values.
    """

    def __init__(self, source, moscow_entries, embedded_entries, moscow_map):
        super().__init__(source)
        self._moscow_entries = moscow_entries
        self._embedded_entries = embedded_entries
        self._moscow_map = moscow_map

    def _payload_for(self, system: str) -> dict:
        payload = json.loads(json.dumps(super()._payload_for(system)))
        if system.startswith(_RISK_PREFIX):
            payload["moscow"] = json.loads(json.dumps(self._moscow_entries))
            payload["requirements"] = json.loads(json.dumps(self._embedded_entries))
            payload["moscow_map"] = json.loads(json.dumps(self._moscow_map))
        return payload


@given(
    head=_canonical_entry,
    entries=_moscow_entries,
    embedded=_moscow_entries,
    moscow_map=_moscow_maps,
    text=_request_text,
)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property10_pipeline_moscow_domain_constraint(
    head, entries, embedded, moscow_map, text
):
    """
    **Validates: Requirements 6.1**

    Property: For any Analysis produced by the staged pipeline, every
    Requirement SHALL carry a moscow value that is exactly one of "Must",
    "Should", "Could", or "Won't" — even when the LLM emits missing,
    out-of-domain, or malformed MoSCoW values in any of the merge forms
    (list, embedded requirements, id → priority map). Canonical model
    priorities survive the merge unchanged, and Requirements that arrive
    without a MoSCoW value receive a default domain priority rather than
    staying unset.
    """
    # The canonical head entry is always first so it wins the id-keyed
    # merge for R1 regardless of the adversarial entries behind it.
    payload_entries = [dict(head)] + [dict(e) for e in entries]

    result = analyse(
        text,
        AdversarialMoSCoWClient(text, payload_entries, embedded, moscow_map),
    )

    assert isinstance(result, Analysis)
    assert result.requirements, "the pipeline must extract requirements"

    for r in result.requirements:
        # Requirement 6.1: the intelligence stage assigns every requirement
        # exactly one MoSCoW priority from the domain (_finalise() fills
        # unset/invalid values with defaults).
        assert r.moscow in MOSCOW_VALUES, (
            f"pipeline-produced requirement {r.id!r} has moscow {r.moscow!r} "
            f"outside the domain {MOSCOW_VALUES}"
        )
        assert r.moscow is not None, (
            "Requirement 6.1: every pipeline requirement must carry a "
            "MoSCoW priority, not None"
        )
        # Requirement 6.2 (guarded alongside 6.1): a priority is always
        # recorded with a justification, model-supplied or defaulted.
        assert r.moscow_justification.strip(), (
            f"requirement {r.id!r} has moscow {r.moscow!r} without a "
            "recorded justification"
        )

    # Canonical model output survives the merge untouched: R1 keeps the
    # valid priority and justification the risks stage emitted for it.
    r1 = next(r for r in result.requirements if r.id == "R1")
    assert r1.moscow == head["moscow"], (
        f"a canonical moscow value for R1 must survive the merge; expected "
        f"{head['moscow']!r}, got {r1.moscow!r}"
    )
    assert r1.moscow_justification == head["moscow_justification"], (
        "the justification emitted alongside a canonical moscow value must "
        "be recorded alongside the requirement"
    )


def test_property10_defaulting_keeps_moscow_domain():
    """
    **Validates: Requirements 6.1**

    Domain-enforcement guard for the same property at the post-processing
    level: an Analysis whose Requirements carry no MoSCoW value (or none at
    all, the schema-legal state a directly constructed Requirement may be
    in) comes out of the pipeline's finalising pass with every Requirement
    holding exactly one domain priority — CONFIRMED requirements default to
    "Should" and open ones to "Could".
    """
    a = Analysis(
        project_overview="Deterministic overview for MoSCoW defaulting.",
        requirements=[dict(r) for r in _BASE_REQUIREMENTS],
    )
    for r in a.requirements:
        assert r.moscow is None

    finalised = _finalise(a)

    by_id = {r.id: r for r in finalised.requirements}
    assert set(by_id) == {"R1", "R2", "R3"}
    for r in finalised.requirements:
        assert r.moscow in MOSCOW_VALUES
        assert r.moscow is not None
        assert r.moscow_justification
    assert by_id["R1"].moscow == "Should"  # CONFIRMED default
    assert by_id["R2"].moscow == "Could"   # UNCLEAR default
    assert by_id["R3"].moscow == "Could"   # MISSING default

    # Domain enforcement is stable under repetition.
    again = _finalise(finalised)
    assert [(r.id, r.moscow) for r in again.requirements] == [
        (r.id, r.moscow) for r in finalised.requirements
    ]


# Feature: briefready-2.0, Property 5: Contradiction requirement IDs populated

# ── Property 5: contradiction requirement_ids populated ───────────────

from core.schemas import Contradiction

# Arbitrary requirement_ids values an LLM might emit for a contradiction:
# real ids, unknown ids, blank strings, non-strings, and {"id": ...} dicts —
# every form _contradiction_ids() must fold back onto real requirement ids.
_arbitrary_req_id_values = st.one_of(
    st.sampled_from(["R1", "R2", "R3"]),
    st.sampled_from(["R9", "", "req-1", "MISSING"]),
    st.none(),
    st.integers(min_value=0, max_value=9),
    st.fixed_dictionaries({"id": st.one_of(st.sampled_from(["R1", "R2", "R9"]), st.none())}),
)

_contradiction_items = st.lists(
    st.fixed_dictionaries(
        {
            "statement_a": st.sampled_from(
                [
                    "Public website with a contact form",
                    "Payment gateway integration",
                    "The deadline is immovable",
                    "R1",
                ]
            ),
            "statement_b": st.sampled_from(
                [
                    "Payment gateway integration",
                    "Hosting and maintenance decision",
                    "R2",
                    "The budget is flexible",
                ]
            ),
            "kind": st.one_of(
                st.sampled_from(["logical", "feasibility"]),
                st.sampled_from(["conflict", None, ""]),
            ),
            "explanation": st.just("The two statements cannot both hold."),
            "requirement_ids": st.lists(
                _arbitrary_req_id_values, min_size=0, max_size=4
            ),
            "impact": st.just("Scope cannot be agreed until resolved."),
            "question": st.just("Which statement takes precedence?"),
        }
    ),
    min_size=0,
    max_size=6,
)


class AdversarialContradictionClient(FakeGroqClient):
    """Groq stand-in whose stages emit arbitrary contradiction payloads.

    Contradictions arrive both from the extraction stage (where pydantic
    defaults leave requirement_ids unset when omitted) and from the risks
    stage, with adversarial requirement_ids lists containing unknown ids,
    blanks and non-string junk.
    """

    def __init__(self, source, extraction_contradictions, risks_contradictions):
        super().__init__(source)
        self._extraction_contradictions = extraction_contradictions
        self._risks_contradictions = risks_contradictions

    def _payload_for(self, system: str) -> dict:
        payload = json.loads(json.dumps(super()._payload_for(system)))
        if system.startswith(_EXTRACT_PREFIX):
            payload["contradictions"] = json.loads(
                json.dumps(self._extraction_contradictions)
            )
        elif system.startswith(_RISK_PREFIX):
            payload["contradictions"] = json.loads(
                json.dumps(self._risks_contradictions)
            )
        return payload


def _sanitised_contradictions(items):
    """Fold adversarial items into schema-legal contradiction dicts.

    Non-string requirement_ids entries and out-of-domain kind values would
    fail pydantic validation before post-processing ever runs, so they are
    dropped/coerced here; unknown ids, blank ids and empty lists survive.
    """
    out = []
    for c in items:
        out.append({
            "statement_a": c["statement_a"],
            "statement_b": c["statement_b"],
            "kind": c["kind"] if c["kind"] in ("logical", "feasibility") else "logical",
            "explanation": c["explanation"],
            "requirement_ids": [i for i in c["requirement_ids"] if isinstance(i, str)],
            "impact": c["impact"],
            "question": c["question"],
        })
    return out


def _assert_property5(result: Analysis) -> None:
    known = {r.id for r in result.requirements}
    for c in result.contradictions:
        assert len(c.requirement_ids) >= 2, (
            f"contradiction {c.statement_a!r} / {c.statement_b!r} lists only "
            f"{c.requirement_ids!r}; Requirement 3.5 demands both conflicting "
            "requirement ids"
        )
        assert len(set(c.requirement_ids)) >= 2, (
            "the listed requirement ids must be distinct so they reference "
            "two different conflicting Requirements"
        )
        for rid in c.requirement_ids:
            assert rid in known, (
                f"contradiction requirement id {rid!r} does not reference a "
                "Requirement recorded in the Analysis"
            )


@given(
    text=_request_text,
    extraction_contradictions=_contradiction_items,
    risks_contradictions=_contradiction_items,
)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property5_pipeline_contradiction_requirement_ids_populated(
    text, extraction_contradictions, risks_contradictions
):
    """
    **Validates: Requirements 3.5**

    Property: For any Analysis produced by the staged pipeline, every
    Contradiction SHALL list the requirement ids of both conflicting
    Requirements — len(contradiction.requirement_ids) >= 2 — and every
    listed id SHALL reference a Requirement present in the Analysis, even
    when the model omits requirement_ids, emits unknown ids, blanks or
    non-string junk, in either the extraction or the risks stage.
    """
    # A canonical head item with real ids keeps the pipeline from silently
    # dropping legitimate, well-formed contradictions.
    head = {
        "statement_a": "Public website with a contact form",
        "statement_b": "Payment gateway integration",
        "kind": "feasibility",
        "explanation": "The two requirements pull the deadline apart.",
        "requirement_ids": ["R1", "R2"],
        "impact": "Timeline pressure.",
        "question": "Which comes first?",
    }
    risks_payload = [dict(head)] + _sanitised_contradictions(risks_contradictions)

    result = analyse(
        text,
        AdversarialContradictionClient(
            text,
            _sanitised_contradictions(extraction_contradictions),
            risks_payload,
        ),
    )

    assert isinstance(result, Analysis)
    assert result.requirements, "the pipeline must extract requirements"

    # The canonical contradiction survives with its ids intact.
    assert any(
        c.statement_a == head["statement_a"] and c.requirement_ids == ["R1", "R2"]
        for c in result.contradictions
    ), "a well-formed contradiction with both real ids must be recorded"

    _assert_property5(result)


@given(
    contradictions=_contradiction_items,
    requirements=st.lists(
        st.fixed_dictionaries(
            {
                "id": st.sampled_from(["R1", "R2", "R3"]),
                "description": st.sampled_from(
                    [
                        "Public website with a contact form",
                        "Payment gateway integration",
                        "Hosting and maintenance decision",
                    ]
                ),
                "category": st.sampled_from(["functional", "technical"]),
                "status": st.sampled_from(["CONFIRMED", "UNCLEAR", "MISSING"]),
            }
        ),
        min_size=1,
        max_size=4,
    ),
)
@settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
    deadline=None,
)
def test_property5_finalise_populates_contradiction_requirement_ids(
    contradictions, requirements
):
    """
    **Validates: Requirements 3.5**

    Post-processing-level guard for the same property: any Analysis with
    arbitrary extraction-stage contradictions (unset, junk or unknown
    requirement ids) comes out of the pipeline's _finalise() pass with
    every retained Contradiction listing at least two distinct ids that
    reference Requirements recorded in that Analysis.
    """
    a = Analysis(
        project_overview="Deterministic overview for contradiction attribution.",
        requirements=[dict(r) for r in requirements],
        contradictions=[
            Contradiction(**c) for c in _sanitised_contradictions(contradictions)
        ],
    )

    finalised = _finalise(a)

    assert isinstance(finalised, Analysis)
    _assert_property5(finalised)

    # Idempotence: re-running the finalising pass keeps the invariant stable.
    again = _finalise(finalised.model_copy(deep=True))
    assert [
        (c.statement_a, c.statement_b, list(c.requirement_ids))
        for c in again.contradictions
    ] == [
        (c.statement_a, c.statement_b, list(c.requirement_ids))
        for c in finalised.contradictions
    ]
