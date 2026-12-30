"""
core/evidence.py — Evidence Engine for BriefReady 2.0

Provides: attach_evidence, compute_coverage, build_rtm,
          apply_manual_correction, dismiss_unsupported_claim
"""

from __future__ import annotations

import re
from typing import Optional

from .schemas import (
    Analysis,
    Evidence,
    EvidenceStrength,
    RTMRow,
    Requirement,
)


# ── normalisation (same as pipeline._norm) ────────────────────────────

def _norm(s: str) -> str:
    """Collapse whitespace and lowercase."""
    return " ".join(s.lower().split())


# ── helpers ────────────────────────────────────────────────────────────

def _find_span(quote: str, source: str) -> Optional[str]:
    """
    Return the verbatim text span from *source* that matches the
    normalised *quote*, or None if no match is found.

    Uses word-boundary–aware search on normalised text; returns the
    matched slice from the *original* source string so the span is
    human-readable.
    """
    norm_quote = _norm(quote)
    norm_src = _norm(source)
    # escape for regex; allow interior whitespace variation
    pattern = r"(?<![a-z0-9])" + re.escape(norm_quote) + r"(?![a-z0-9])"
    m = re.search(pattern, norm_src)
    if m:
        # return the original-case version of the matched span
        return source[m.start(): m.start() + len(norm_quote)]
    return None


def _classify(r: Requirement, source: str) -> Evidence:
    """
    Determine Evidence strength for *r* against *source*.

    Rules (from design doc):
      Exact   – r.quote exists AND normalised quote appears verbatim in
                normalised source AND quote length >= 60% of description length.
      Partial – r.quote exists AND normalised quote appears in normalised
                source BUT quote length < 60% of description length.
      Inferred – r.quote is None OR no match found in source.
    """
    if r.quote is None:
        return Evidence(requirement_id=r.id, span=None, strength="Inferred")

    span = _find_span(r.quote, source)
    if span is None:
        return Evidence(requirement_id=r.id, span=None, strength="Inferred")

    # 60% threshold: quote length vs description length
    norm_quote_len = len(_norm(r.quote))
    norm_desc_len = len(_norm(r.description))
    threshold = 0.6 * norm_desc_len if norm_desc_len > 0 else 0

    if norm_quote_len >= threshold:
        return Evidence(requirement_id=r.id, span=span, strength="Exact")
    else:
        return Evidence(requirement_id=r.id, span=span, strength="Partial")


# ── public API ─────────────────────────────────────────────────────────

def compute_coverage(requirements: list[Requirement]) -> int:
    """
    Pure function.

    Formula:
        non_excluded = [r for r in requirements if r.status != "EXCLUDED"]
        exact_or_partial = [r for r in non_excluded
                            if r.evidence and r.evidence.strength in ("Exact", "Partial")]
        return round(100 * len(exact_or_partial) / len(non_excluded)) if non_excluded else 0
    """
    non_excluded = [r for r in requirements if r.status != "EXCLUDED"]
    if not non_excluded:
        return 0
    exact_or_partial = [
        r for r in non_excluded
        if r.evidence and r.evidence.strength in ("Exact", "Partial")
    ]
    return round(100 * len(exact_or_partial) / len(non_excluded))


def attach_evidence(analysis: Analysis, source: str) -> Analysis:
    """
    For each non-MISSING Requirement, find the longest matching span in
    *source*, classify as Exact / Partial / Inferred, attach the Evidence
    object, and set confidence = "low" for Inferred requirements.

    For MISSING requirements, set Evidence(span=None, strength="Inferred").
    For EXCLUDED requirements, skip entirely.

    Recalculates analysis.coverage_score via compute_coverage().
    Returns a new Analysis (does not mutate input).
    """
    a = analysis.model_copy(deep=True)
    evidence_items: list[Evidence] = []

    for r in a.requirements:
        if r.status == "EXCLUDED":
            # skip — do not attach evidence
            continue

        if r.status == "MISSING":
            ev = Evidence(requirement_id=r.id, span=None, strength="Inferred")
        else:
            # CONFIRMED or UNCLEAR
            ev = _classify(r, source)

        # Inferred → low confidence
        if ev.strength == "Inferred":
            r.confidence = "low"

        r.evidence = ev
        evidence_items.append(ev)

    a.evidence_items = evidence_items
    a.coverage_score = compute_coverage(a.requirements)
    return a


def build_rtm(analysis: Analysis, source: str) -> list[RTMRow]:
    """
    Split *source* into sentences (split on ". " and trailing ".").
    For each sentence find:
      - requirement_ids whose evidence span overlaps the sentence
      - question_ids where question.requirement_id matches a requirement in the sentence
      - deliverable_ids (task.requirement_id) that fall in the sentence

    Returns list[RTMRow].
    """
    # Split into sentences
    raw_sentences = re.split(r"\.\s+", source)
    sentences = []
    for s in raw_sentences:
        s = s.strip().rstrip(".")
        if s:
            sentences.append(s)

    # Build lookup: requirement_id → evidence span (normalised)
    span_to_req: dict[str, str] = {}  # norm_span → req_id
    for r in analysis.requirements:
        if r.evidence and r.evidence.span:
            span_to_req[_norm(r.evidence.span)] = r.id

    # question_id → requirement_id mapping
    q_to_req: dict[str, str] = {
        q.id: q.requirement_id
        for q in analysis.clarification_questions
        if q.requirement_id
    }

    # deliverable requirement_ids
    deliverable_req_ids = {t.requirement_id for t in analysis.deliverables}

    rows: list[RTMRow] = []
    for sentence in sentences:
        norm_sent = _norm(sentence)
        req_ids: list[str] = []
        q_ids: list[str] = []
        deliv_ids: list[str] = []

        # find requirements whose evidence span appears in this sentence
        for norm_span, req_id in span_to_req.items():
            if norm_span and norm_span in norm_sent:
                if req_id not in req_ids:
                    req_ids.append(req_id)

        # find questions linked to those requirements
        for q_id, r_id in q_to_req.items():
            if r_id in req_ids:
                q_ids.append(q_id)

        # find deliverables linked to those requirements
        for t in analysis.deliverables:
            if t.requirement_id in req_ids and t.requirement_id not in deliv_ids:
                deliv_ids.append(t.requirement_id)

        rows.append(RTMRow(
            statement=sentence,
            requirement_ids=req_ids,
            question_ids=q_ids,
            deliverable_ids=deliv_ids,
        ))

    return rows


def apply_manual_correction(
    analysis: Analysis,
    requirement_id: str,
    new_span: Optional[str],
    new_strength: EvidenceStrength,
) -> Analysis:
    """
    Pure function. Replaces the Evidence for *requirement_id* with
    user-supplied values (manual=True). Recalculates coverage_score.
    Returns new Analysis.
    """
    a = analysis.model_copy(deep=True)

    for r in a.requirements:
        if r.id == requirement_id:
            r.evidence = Evidence(
                requirement_id=requirement_id,
                span=new_span,
                strength=new_strength,
                manual=True,
            )
            # update confidence if now Inferred
            if new_strength == "Inferred":
                r.confidence = "low"
            break

    # sync evidence_items list
    a.evidence_items = [
        r.evidence for r in a.requirements if r.evidence is not None
    ]
    a.coverage_score = compute_coverage(a.requirements)
    return a


def dismiss_unsupported_claim(analysis: Analysis, requirement_id: str) -> Analysis:
    """
    Pure function. Removes the Requirement with *requirement_id* from the
    active Analysis. Also removes any associated deliverables,
    scope_risks, clarification_questions, and evidence_items.
    Recalculates coverage_score. Returns new Analysis.
    """
    a = analysis.model_copy(deep=True)

    # remove requirement
    a.requirements = [r for r in a.requirements if r.id != requirement_id]

    # remove associated records
    a.deliverables = [
        t for t in a.deliverables if t.requirement_id != requirement_id
    ]
    a.scope_risks = [
        risk for risk in a.scope_risks if risk.requirement_id != requirement_id
    ]
    a.clarification_questions = [
        q for q in a.clarification_questions if q.requirement_id != requirement_id
    ]
    a.evidence_items = [
        ev for ev in a.evidence_items if ev.requirement_id != requirement_id
    ]

    a.coverage_score = compute_coverage(a.requirements)
    return a
