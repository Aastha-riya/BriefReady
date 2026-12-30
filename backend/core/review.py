"""
core/review.py — Client Review Workflow
Builds ReviewDoc objects, renders Markdown, and provides pure arithmetic helpers.
"""

from __future__ import annotations

from core.schemas import Analysis, DecisionRecord, ReviewDoc


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_review(
    analysis: Analysis,
    project_id: int,
    version_id: int,
) -> ReviewDoc:
    """
    Builds a ReviewDoc from a completed Analysis.

    Collects:
    - All CONFIRMED requirements with their MoSCoW priority and acceptance criteria.
    - All deliverable titles.
    - All clarification questions as open questions.

    Sets review_doc.markdown via render_review_markdown().
    """
    # Build requirements list — confirmed requirements only
    requirements: list[dict] = []
    for r in analysis.requirements:
        if r.status != "CONFIRMED":
            continue
        # Derive a single acceptance criterion from explanation, mirroring srs.py
        if r.explanation and r.explanation.strip():
            acceptance = r.explanation.strip()
        else:
            acceptance = f"Acceptance criterion for: {r.description}"
        requirements.append(
            {
                "id": r.id,
                "description": r.description,
                "moscow": r.moscow or "—",
                "status": r.status,
                "acceptance": acceptance,
            }
        )

    # Deliverables
    deliverables: list[str] = [t.title for t in analysis.deliverables]

    # Open questions — all clarification questions are treated as open
    open_questions: list[dict] = [
        {
            "id": q.id,
            "question": q.question,
            "reason": q.reason,
            "priority": q.priority,
            "category": q.category,
            "requirement_id": q.requirement_id or "—",
        }
        for q in analysis.clarification_questions
    ]

    doc = ReviewDoc(
        project_id=project_id,
        version_id=version_id,
        requirements=requirements,
        deliverables=deliverables,
        open_questions=open_questions,
        decisions=[],
        scope_frozen=False,
        markdown="",
    )

    doc.markdown = render_review_markdown(doc)
    return doc


def render_review_markdown(doc: ReviewDoc) -> str:
    """
    Pure function. Renders a ReviewDoc to Markdown.

    Sections in order:
      1. Title
      2. Requirements table (ID | Description | MoSCoW | Status | Acceptance Criteria)
      3. Deliverables
      4. Open Questions
      5. Decision Log
    """
    lines: list[str] = []

    # 1. Title
    lines.append("# Client Review Document")
    lines.append("")
    lines.append(f"**Project ID:** {doc.project_id}  ")
    lines.append(f"**Version ID:** {doc.version_id}  ")
    lines.append(f"**Scope Frozen:** {'Yes' if doc.scope_frozen else 'No'}  ")
    lines.append("")

    # 2. Requirements table
    lines.append("## Requirements")
    lines.append("")
    if doc.requirements:
        lines.append("| ID | Description | MoSCoW | Status | Acceptance Criteria |")
        lines.append("|----|-------------|--------|--------|---------------------|")
        for r in doc.requirements:
            req_id      = str(r.get("id", "")).replace("|", "\\|")
            description = str(r.get("description", "")).replace("|", "\\|")
            moscow      = str(r.get("moscow", "—")).replace("|", "\\|")
            status      = str(r.get("status", "")).replace("|", "\\|")
            acceptance  = str(r.get("acceptance", "")).replace("|", "\\|")
            lines.append(f"| {req_id} | {description} | {moscow} | {status} | {acceptance} |")
    else:
        lines.append("_No confirmed requirements._")
    lines.append("")

    # 3. Deliverables
    lines.append("## Deliverables")
    lines.append("")
    if doc.deliverables:
        for item in doc.deliverables:
            lines.append(f"- {item}")
    else:
        lines.append("_No deliverables defined._")
    lines.append("")

    # 4. Open Questions
    lines.append("## Open Questions")
    lines.append("")
    if doc.open_questions:
        for q in doc.open_questions:
            q_id      = q.get("id", "")
            question  = q.get("question", "")
            priority  = q.get("priority", "")
            category  = q.get("category", "")
            req_id    = q.get("requirement_id", "—")
            lines.append(f"**{q_id}** [{priority}] _{category}_")
            lines.append(f"> {question}")
            lines.append(f"_Linked requirement: {req_id}_")
            lines.append("")
    else:
        lines.append("_No open questions._")
    lines.append("")

    # 5. Decision Log
    lines.append("## Decision Log")
    lines.append("")
    if doc.decisions:
        lines.append("| Decision ID | Kind | Requirement | Analyst | Reason | Timestamp |")
        lines.append("|-------------|------|-------------|---------|--------|-----------|")
        for d in doc.decisions:
            d_id    = str(d.id).replace("|", "\\|")
            kind    = str(d.kind).replace("|", "\\|")
            req_id  = str(d.requirement_id).replace("|", "\\|")
            analyst = str(d.analyst).replace("|", "\\|")
            reason  = str(d.reason).replace("|", "\\|")
            ts      = str(d.timestamp).replace("|", "\\|")
            lines.append(f"| {d_id} | {kind} | {req_id} | {analyst} | {reason} | {ts} |")
    else:
        lines.append("_No decisions recorded._")
    lines.append("")

    return "\n".join(lines)


def compute_approval_summary(
    decisions: list[DecisionRecord],
    total: int,
) -> dict:
    """
    Pure function. Returns {approved: int, rejected: int, pending: int}.
    pending = total - approved - rejected.
    """
    approved = sum(1 for d in decisions if d.kind == "approved")
    rejected = sum(1 for d in decisions if d.kind == "rejected")
    pending  = total - approved - rejected
    return {"approved": approved, "rejected": rejected, "pending": pending}


def compute_readiness_score(
    coverage_score: int,
    confirmed_pct: float,
    answered_pct: float,
    moscow_pct: float,
) -> int:
    """
    Pure function.
    = round(0.3 * coverage_score + 0.3 * confirmed_pct
            + 0.2 * answered_pct + 0.2 * moscow_pct)
    All inputs are percentages 0–100. Returns int 0–100.
    """
    raw = (
        0.3 * coverage_score
        + 0.3 * confirmed_pct
        + 0.2 * answered_pct
        + 0.2 * moscow_pct
    )
    return round(raw)
