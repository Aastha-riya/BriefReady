"""
core/srs.py — Specification Generator
Builds SRS objects, renders Markdown, and exports to PDF or Markdown files.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from core.schemas import Analysis, SRS, Requirement


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_NON_FUNCTIONAL_CATEGORIES = {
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


def _is_non_functional(r: Requirement) -> bool:
    return r.category.lower().replace("-", "_") in _NON_FUNCTIONAL_CATEGORIES


def _is_inferred(r: Requirement) -> bool:
    """Return True when the requirement has no source span (Inferred evidence)."""
    if r.evidence is None:
        return False
    return r.evidence.strength == "Inferred" or r.evidence.span is None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_srs(analysis: Analysis, version: str = "1.0") -> SRS:
    """
    Builds a structured SRS object from a completed Analysis.

    Filtering rules
    ---------------
    - functional   : CONFIRMED + moscow in {Must, Should}
    - non_functional: CONFIRMED + non-functional/technical category
    - in_scope     : all CONFIRMED requirement descriptions
    - out_of_scope : all MISSING requirement descriptions
    """
    confirmed = [r for r in analysis.requirements if r.status == "CONFIRMED"]
    missing   = [r for r in analysis.requirements if r.status == "MISSING"]

    # Functional requirements
    functional_reqs = [
        r for r in confirmed
        if r.moscow in ("Must", "Should") and not _is_non_functional(r)
    ]

    # Non-functional requirements
    nfr_reqs = [r for r in confirmed if _is_non_functional(r)]

    # Acceptance criteria  — one list entry per confirmed functional req
    acceptance: dict[str, list[str]] = {}
    for r in functional_reqs:
        if r.explanation and r.explanation.strip():
            criterion = r.explanation.strip()
        else:
            criterion = f"Acceptance criterion for: {r.description}"
        acceptance[r.id] = [criterion]

    # Assumptions — extracted from explanation fields of all confirmed reqs
    assumptions: list[str] = []
    assumptions_flags: list[str] = []
    for r in confirmed:
        if r.explanation and r.explanation.strip():
            assumptions.append(r.explanation.strip())
            if _is_inferred(r):
                assumptions_flags.append(r.id)

    # Scope
    in_scope    = [r.description for r in confirmed]
    out_of_scope = [r.description for r in missing]

    # Risk & dependency registers — copied as plain dicts
    risk_register: list[dict] = [
        risk.model_dump() for risk in analysis.scope_risks
    ]
    dependency_register: list[dict] = [
        dep.model_dump() for dep in analysis.dependencies
    ]

    # Deliverables
    deliverables: list[str] = [t.title for t in analysis.deliverables]

    # Build the SRS (markdown populated below)
    srs = SRS(
        version=version,
        generated_at=datetime.utcnow().isoformat(),
        coverage_score=analysis.coverage_score,
        overview=analysis.project_overview,
        functional=[r.description for r in functional_reqs],
        non_functional=[r.description for r in nfr_reqs],
        acceptance=acceptance,
        in_scope=in_scope,
        out_of_scope=out_of_scope,
        assumptions=assumptions,
        assumptions_flags=assumptions_flags,
        constraints=[],
        client_responsibilities=[],
        developer_responsibilities=[],
        risk_register=risk_register,
        dependency_register=dependency_register,
        deliverables=deliverables,
        markdown="",
    )

    # Render markdown and attach
    srs.markdown = render_srs_markdown(srs)
    return srs


def render_srs_markdown(srs: SRS) -> str:
    """
    Pure function. Renders an SRS object to a complete Markdown string.

    Required sections (in order):
      1.  Functional Requirements
      2.  Non-Functional Requirements
      3.  Acceptance Criteria
      4.  In-Scope
      5.  Out-of-Scope
      6.  Assumptions
      7.  Constraints
      8.  Client Responsibilities
      9.  Developer Responsibilities
      10. Risk Register
      11. Dependency Register
      12. Deliverables
    """
    lines: list[str] = []

    # Title and metadata
    lines.append("# Software Requirements Specification")
    lines.append("")
    lines.append(f"**Version:** {srs.version}  ")
    lines.append(f"**Generated at:** {srs.generated_at}  ")
    lines.append(f"**Coverage score:** {srs.coverage_score}%  ")
    lines.append("")

    # Overview
    if srs.overview:
        lines.append("## Overview")
        lines.append("")
        lines.append(srs.overview)
        lines.append("")

    # 1. Functional Requirements
    lines.append("## Functional Requirements")
    lines.append("")
    if srs.functional:
        for item in srs.functional:
            lines.append(f"- {item}")
    else:
        lines.append("_No functional requirements identified._")
    lines.append("")

    # 2. Non-Functional Requirements
    lines.append("## Non-Functional Requirements")
    lines.append("")
    if srs.non_functional:
        for item in srs.non_functional:
            lines.append(f"- {item}")
    else:
        lines.append("_No non-functional requirements identified._")
    lines.append("")

    # 3. Acceptance Criteria
    lines.append("## Acceptance Criteria")
    lines.append("")
    if srs.acceptance:
        for req_id, criteria in srs.acceptance.items():
            lines.append(f"**{req_id}**")
            for criterion in criteria:
                lines.append(f"- {criterion}")
    else:
        lines.append("_No acceptance criteria defined._")
    lines.append("")

    # 4. In-Scope
    lines.append("## In-Scope")
    lines.append("")
    if srs.in_scope:
        for item in srs.in_scope:
            lines.append(f"- {item}")
    else:
        lines.append("_Nothing defined as in-scope._")
    lines.append("")

    # 5. Out-of-Scope
    lines.append("## Out-of-Scope")
    lines.append("")
    if srs.out_of_scope:
        for item in srs.out_of_scope:
            lines.append(f"- {item}")
    else:
        lines.append("_Nothing defined as out-of-scope._")
    lines.append("")

    # 6. Assumptions
    lines.append("## Assumptions")
    lines.append("")
    if srs.assumptions:
        for item in srs.assumptions:
            lines.append(f"- {item}")
        if srs.assumptions_flags:
            lines.append("")
            lines.append(
                f"_Inferred assumptions requiring confirmation: "
                f"{', '.join(srs.assumptions_flags)}_"
            )
    else:
        lines.append("_No assumptions recorded._")
    lines.append("")

    # 7. Constraints
    lines.append("## Constraints")
    lines.append("")
    if srs.constraints:
        for item in srs.constraints:
            lines.append(f"- {item}")
    else:
        lines.append("_No constraints defined._")
    lines.append("")

    # 8. Client Responsibilities
    lines.append("## Client Responsibilities")
    lines.append("")
    if srs.client_responsibilities:
        for item in srs.client_responsibilities:
            lines.append(f"- {item}")
    else:
        lines.append("_No client responsibilities defined._")
    lines.append("")

    # 9. Developer Responsibilities
    lines.append("## Developer Responsibilities")
    lines.append("")
    if srs.developer_responsibilities:
        for item in srs.developer_responsibilities:
            lines.append(f"- {item}")
    else:
        lines.append("_No developer responsibilities defined._")
    lines.append("")

    # 10. Risk Register
    lines.append("## Risk Register")
    lines.append("")
    if srs.risk_register:
        for risk in srs.risk_register:
            title = risk.get("title", "Unnamed Risk")
            explanation = risk.get("explanation", "")
            severity = risk.get("severity", risk.get("priority", ""))
            lines.append(f"**{title}**")
            if severity:
                lines.append(f"  - Severity: {severity}")
            if explanation:
                lines.append(f"  - {explanation}")
    else:
        lines.append("_No risks recorded._")
    lines.append("")

    # 11. Dependency Register
    lines.append("## Dependency Register")
    lines.append("")
    if srs.dependency_register:
        for dep in srs.dependency_register:
            source   = dep.get("source", "")
            target   = dep.get("target", "")
            basis    = dep.get("basis", "")
            reason   = dep.get("reason", "")
            lines.append(f"- **{source}** → **{target}**")
            if basis:
                lines.append(f"  - Basis: {basis}")
            if reason:
                lines.append(f"  - {reason}")
    else:
        lines.append("_No dependencies recorded._")
    lines.append("")

    # 12. Deliverables
    lines.append("## Deliverables")
    lines.append("")
    if srs.deliverables:
        for item in srs.deliverables:
            lines.append(f"- {item}")
    else:
        lines.append("_No deliverables defined._")
    lines.append("")

    return "\n".join(lines)


def _to_latin1(text: str) -> str:
    """
    Encode *text* to Latin-1, replacing any character that cannot be
    represented in that encoding with an ASCII close-equivalent or '?'.
    This keeps fpdf2 happy when using core Type-1 fonts (Helvetica).
    """
    import unicodedata

    result: list[str] = []
    for ch in text:
        try:
            ch.encode("latin-1")
            result.append(ch)
        except UnicodeEncodeError:
            # Try NFKD decomposition — often turns accented chars into ASCII
            normalized = unicodedata.normalize("NFKD", ch)
            ascii_fallback = normalized.encode("ascii", errors="ignore").decode("ascii")
            result.append(ascii_fallback if ascii_fallback else "?")
    return "".join(result)


def export_pdf(srs: SRS, path: str) -> None:
    """
    Renders srs.markdown to PDF via fpdf2 and writes the result to `path`.
    Delegates to _render_markdown_pdf(); see that helper for details.
    """
    _render_markdown_pdf(srs.markdown, path)


def export_brief_pdf(brief_markdown: str, path: str) -> None:
    """
    Brief-specific PDF export (Requirement 31.3).

    Renders a free-form Markdown string (the generated brief, which is not an
    SRS object) to PDF using exactly the same fpdf2 rules as export_pdf():
    Markdown headings bold, body normal, no stream compression so exported
    content can be compared with the Markdown export.
    """
    _render_markdown_pdf(brief_markdown, path)


def _render_markdown_pdf(markdown: str, path: str) -> None:
    """
    Renders a Markdown string to PDF via fpdf2 and writes the result to `path`.
    Markdown headings (lines starting with #) are rendered in bold;
    all other lines use normal weight. Multi-cell wrapping is handled
    by FPDF.multi_cell().

    Compression is disabled so that the PDF text streams are readable as
    plain Latin-1 bytes, ensuring content equivalence with the Markdown
    export can be verified without an external PDF-parsing library.
    """
    from fpdf import FPDF  # deferred import — fpdf2 may not be installed everywhere

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    # Disable FlateDecode stream compression so text is stored as plain bytes
    pdf.set_compression(compress=False)
    pdf.add_page()
    pdf.set_margins(left=20, top=20, right=20)

    # Page width inside margins
    page_w = pdf.w - pdf.l_margin - pdf.r_margin

    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()

        if line.startswith("### "):
            pdf.set_font("Helvetica", style="B", size=12)
            text = _to_latin1(line.lstrip("# ").strip())
            pdf.multi_cell(page_w, 7, text)
            pdf.ln(1)

        elif line.startswith("## "):
            pdf.set_font("Helvetica", style="B", size=14)
            text = _to_latin1(line.lstrip("# ").strip())
            pdf.multi_cell(page_w, 8, text)
            pdf.ln(2)

        elif line.startswith("# "):
            pdf.set_font("Helvetica", style="B", size=16)
            text = _to_latin1(line.lstrip("# ").strip())
            pdf.multi_cell(page_w, 10, text)
            pdf.ln(3)

        elif line == "":
            pdf.ln(3)

        else:
            # Strip simple markdown inline markers (* * ** **) for plain text
            text = line
            for marker in ("**", "*", "_"):
                text = text.replace(marker, "")
            text = _to_latin1(text)
            pdf.set_font("Helvetica", size=11)
            pdf.multi_cell(page_w, 6, text)

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)


def export_markdown(srs: SRS, path: str) -> None:
    """Writes srs.markdown to `path`."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(srs.markdown)


def export_file_stem(project_name, timestamp=None):
    """
    Pure function (Requirement 31.6). Builds the export file-name stem
    `{project_name}_{YYYYMMDD_HHMMSS}` from a project name and generation
    timestamp.

    Spaces and any other filesystem-unsafe characters in the project name are
    substituted with underscores; an empty/missing name falls back to
    "brief".
    """
    name = (project_name or "").strip()
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    stamp = (timestamp or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"{safe or 'brief'}_{stamp}"


def split_brief_sections(brief_markdown):
    """
    Pure function (Requirement 31.4). Splits a generated brief into its
    `## `-headed sections.

    Returns a list of (title, markdown) tuples. Each markdown chunk contains
    the section heading plus that section's body lines only — plain Markdown
    suitable for a single-section export. The input string is never mutated
    and no other section's content is altered.
    """
    sections: list[tuple[str, str]] = []
    title = None
    lines: list[str] = []
    for raw_line in (brief_markdown or "").splitlines():
        if raw_line.startswith("## "):
            if title is not None:
                sections.append((title, "\n".join(lines) + "\n"))
            title, lines = raw_line[3:].strip(), [raw_line]
        elif title is not None:
            lines.append(raw_line)
    if title is not None:
        sections.append((title, "\n".join(lines) + "\n"))
    return sections
