import re
import math
from html import escape

from core.changes import stability_percent
import plotly.graph_objects as go
import streamlit as st
import networkx as nx
COLORS = {"CONFIRMED": "#22c55e", "UNCLEAR": "#f59e0b", "MISSING": "#ef4444", "EXCLUDED": "#94a3b8",
          "P1": "#ef4444", "P2": "#f59e0b", "P3": "#38bdf8",
          "Critical": "#ef4444", "High": "#f59e0b", "Medium": "#3b82f6", "Low": "#22c55e"}
def card(tag, title, lines):
    body = "".join(f"<p><b>{escape(k)}</b> {escape(str(v))}</p>" for k, v in lines if v)
    st.html(f"<div class='card' style='--c:{COLORS.get(tag, '#8b5cf6')}'><span>{escape(tag)}</span>"
            f"<h4>{escape(title)}</h4>{body}</div>")
def cards(items):
    if not items:
        st.info("None found.")
    for i in items:
        d = i.model_dump()
        tag = d.pop("status", None) or d.pop("priority", None) or d.pop("kind", None) or d.pop("basis", None) or "note"
        title = next((d.pop(k) for k in ("description", "title", "phrase", "question", "statement_a", "source") if k in d), "")
        card(tag, title, [(k.replace("_", " ").capitalize() + ":", ", ".join(v) if isinstance(v, list) else v) for k, v in d.items()])
def highlight(source, reqs):
    spans = []
    for r in reqs:
        if r.quote:
            m = re.search(r"\s+".join(map(re.escape, r.quote.split())), source, re.I)
            if m and not any(m.start() < e and s < m.end() for s, e, _ in spans):
                spans.append((m.start(), m.end(), r))
    out, last = "", 0
    for s, e, r in sorted(spans, key=lambda x: x[0]):
        out += escape(source[last:s]) + f"<mark style='--c:{COLORS[r.status]}' title='{escape(r.id)}'>{escape(source[s:e])}<sup>{escape(r.id)}</sup></mark>"
        last = e
    st.html(f"<div class='source'>{out}{escape(source[last:])}</div>")
def overview(a, source):
    active = [r for r in a.requirements if r.status != "EXCLUDED"]
    score = round(100 * sum(r.status == "CONFIRMED" for r in active) / len(active)) if active else 0
    left, right = st.columns([1, 2])
    with left:
        names = ["CONFIRMED", "UNCLEAR", "MISSING"]
        fig = go.Figure(go.Pie(labels=names, values=[sum(r.status == n for r in active) for n in names], hole=.72,
                               marker_colors=[COLORS[n] for n in names], textinfo="none", sort=False))
        fig.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10), paper_bgcolor="rgba(0,0,0,0)",
                          annotations=[dict(text=f"{score}%<br>clear", showarrow=False, font=dict(size=30, color="#f1f5f9"))],
                          legend=dict(orientation="h", font=dict(color="#f1f5f9")))
        st.plotly_chart(fig)
    with right:
        st.subheader("Where each requirement came from")
        highlight(source, a.requirements)
        st.caption("Highlighted words are quoted evidence. The clarity score is the share of requirements that are confirmed.")
def tiles(stats):
    cells = "".join(f"<div class='tile' style='--c:{COLORS.get(l.upper(), '#3b82f6')}'><b>{n}</b>{escape(l)}</div>" for l, n in stats)
    st.html(f"<div class='tiles'>{cells}</div>")
def matrix(questions):
    if not questions:
        st.info("No open questions.")
        return
    heads = ["Question", "Scope", "Timeline", "Cost", "Technical", "Risk", "Priority"]
    tone = {"high": "#ff6b8a", "med": "#f59e0b", "low": "#34d399"}
    body = ""
    for q in sorted(questions, key=lambda x: x.priority):
        cells = "".join(f"<td style='color:{tone.get(v.lower(), '#cbd5e1')}'>{escape(v)}</td>"
                        for v in (q.scope, q.timeline, q.cost, q.technical, q.risk))
        body += f"<tr><td>{escape(q.question)}</td>{cells}<td style='color:{COLORS[q.priority]}'><b>{q.priority}</b></td></tr>"
    st.html("<div class='matrix'><table><tr>" + "".join(f"<th>{h}</th>" for h in heads) + f"</tr>{body}</table></div>")
    st.caption("Ratings are the model's estimates to support your decision.")
def radar(risks):
    if not risks:
        return
    fig = go.Figure(go.Scatterpolar(
        r=[0] + [int(x.priority[1]) for x in risks], theta=[0] + [i * 360 / len(risks) + 30 for i in range(len(risks))],
        mode="markers+text", text=["Core"] + [str(i) for i in range(1, len(risks) + 1)], textposition="top center",
        hovertext=["Requested scope"] + [x.title for x in risks], hoverinfo="text",
        marker=dict(size=22, color=["#34d399"] + [COLORS[x.priority] for x in risks])))
    fig.update_layout(height=380, paper_bgcolor="rgba(0,0,0,0)", font_color="#f1f5f9",
                      polar=dict(bgcolor="#171725", radialaxis=dict(range=[0, 3.5], showticklabels=False), angularaxis=dict(showticklabels=False)))
    st.plotly_chart(fig)
    st.caption("Closer to the centre means higher priority. " + "  ".join(f"{i}. {x.title}" for i, x in enumerate(risks, 1)))


# ── New visualisation functions ────────────────────────────────────────

def evidence_coverage_bar(requirements) -> None:
    """Renders a Plotly grouped bar chart showing counts and percentages of
    Exact, Partial, and Inferred requirements."""
    active = [r for r in requirements if r.status != "EXCLUDED"]
    total = len(active)
    counts = {s: 0 for s in ("Exact", "Partial", "Inferred")}
    for r in active:
        if r.evidence is not None and r.evidence.strength in counts:
            counts[r.evidence.strength] += 1
    color_map = {"Exact": COLORS["CONFIRMED"], "Partial": COLORS["UNCLEAR"], "Inferred": COLORS["MISSING"]}
    bars = []
    for strength, color in color_map.items():
        n = counts[strength]
        pct = round(100 * n / total, 1) if total else 0.0
        bars.append(go.Bar(
            name=strength,
            x=[strength],
            y=[n],
            marker_color=color,
            text=[f"{n} ({pct}%)"],
            textposition="outside",
            hovertemplate=f"<b>{strength}</b><br>Count: {n}<br>Percentage: {pct}%<extra></extra>",
        ))
    fig = go.Figure(data=bars)
    fig.update_layout(
        title="Evidence Coverage",
        yaxis_title="Count",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#f1f5f9",
        legend=dict(orientation="h"),
        margin=dict(t=50, b=30),
    )
    st.plotly_chart(fig, use_container_width=True)


def risk_heatmap(risks) -> None:
    """Renders a Plotly scatter/heatmap of probability × severity.
    Colour-coded using COLORS: Critical=red, High=amber, Medium=blue, Low=green.
    Hover shows risk title, severity, and consequence."""
    prob_map = {"Low": 1, "Medium": 2, "High": 3}
    sev_map = {"Low": 1, "Medium": 2, "High": 3, "Critical": 4}
    xs, ys, colors, texts = [], [], [], []
    for r in risks:
        xs.append(prob_map.get(r.probability, 2))
        sev = r.severity or "Medium"
        ys.append(sev_map.get(sev, 2))
        colors.append(COLORS.get(sev, "#94a3b8"))
        consequence = getattr(r, "consequence", r.impact)
        texts.append(f"{r.title} | {sev} | {consequence}")
    fig = go.Figure(go.Scatter(
        x=xs, y=ys,
        mode="markers",
        marker=dict(size=16, color=colors, line=dict(width=1, color="#1e293b")),
        text=texts,
        hovertemplate="<b>%{text}</b><extra></extra>",
    ))
    fig.update_layout(
        title="Risk Heatmap",
        xaxis=dict(title="Probability", tickvals=[1, 2, 3], ticktext=["Low", "Medium", "High"]),
        yaxis=dict(title="Severity", tickvals=[1, 2, 3, 4], ticktext=["Low", "Medium", "High", "Critical"]),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#f1f5f9",
        margin=dict(t=50, b=30),
    )
    st.plotly_chart(fig, use_container_width=True)


def dependency_graph_v2(a, verdicts: dict) -> None:
    """Extended dependency graph with:
    - node size proportional to degree
    - edge line style: dashed=inferred, solid=validated, dotted=stated
    - hover shows full Requirement description + in/out degree counts
    - filter widget for basis type"""
    basis_options = ["All", "inferred", "validated", "stated"]
    selected_basis = st.selectbox("Filter by basis type", basis_options, key="dep_graph_v2_basis")

    # Build a lookup from req id → description
    req_lookup = {r.id: r.description for r in a.requirements}

    # Filter dependencies
    deps = a.dependencies
    if selected_basis != "All":
        deps = [d for d in deps if d.basis == selected_basis]

    if not deps:
        st.info("No dependencies to display for the selected filter.")
        return

    G = nx.DiGraph()
    for d in deps:
        G.add_edge(d.source, d.target, basis=d.basis)

    try:
        pos = nx.spring_layout(G, seed=42)
    except Exception:
        # Fallback to circular layout when numpy is unavailable
        nodes = list(G.nodes())
        n = len(nodes)
        pos = {
            node: (math.cos(2 * math.pi * i / max(n, 1)),
                   math.sin(2 * math.pi * i / max(n, 1)))
            for i, node in enumerate(nodes)
        }

    edge_traces = []
    dash_map = {"inferred": "dash", "validated": "solid", "stated": "dot"}
    for d in deps:
        if d.source not in pos or d.target not in pos:
            continue
        x0, y0 = pos[d.source]
        x1, y1 = pos[d.target]
        dash = dash_map.get(d.basis, "solid")
        edge_traces.append(go.Scatter(
            x=[x0, x1, None], y=[y0, y1, None],
            mode="lines",
            line=dict(width=2, dash=dash, color="#94a3b8"),
            hoverinfo="none",
            showlegend=False,
        ))

    node_x, node_y, node_text, node_hover, node_sizes = [], [], [], [], []
    for node in G.nodes():
        x, y = pos[node]
        node_x.append(x)
        node_y.append(y)
        node_text.append(node)
        in_deg = G.in_degree(node)
        out_deg = G.out_degree(node)
        desc = req_lookup.get(node, node)
        node_hover.append(f"<b>{node}</b><br>{desc}<br>In: {in_deg} | Out: {out_deg}")
        total_deg = G.degree(node)
        node_sizes.append(max(12, 8 + total_deg * 5))

    node_trace = go.Scatter(
        x=node_x, y=node_y,
        mode="markers+text",
        text=node_text,
        textposition="top center",
        hovertext=node_hover,
        hoverinfo="text",
        marker=dict(
            size=node_sizes,
            color="#38bdf8",
            line=dict(width=1, color="#1e293b"),
        ),
    )

    fig = go.Figure(data=edge_traces + [node_trace])
    fig.update_layout(
        title="Dependency Graph",
        showlegend=False,
        hovermode="closest",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#f1f5f9",
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        margin=dict(t=50, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)


def change_impact_graph(root_id: str, direct: list, transitive: list, all_requirements) -> None:
    """Renders a Plotly graph showing the changed Requirement as root (green),
    direct affected items in amber, and transitive affected items in blue."""
    req_lookup = {r.id: r.description for r in all_requirements}

    node_ids = [root_id] + list(direct) + list(transitive)
    node_colors = (
        [COLORS["CONFIRMED"]]
        + ["#f59e0b"] * len(direct)
        + ["#3b82f6"] * len(transitive)
    )

    # Lay out nodes: root at centre, direct in inner ring, transitive in outer ring
    positions = {root_id: (0.0, 0.0)}
    for i, nid in enumerate(direct):
        angle = 2 * math.pi * i / max(len(direct), 1)
        positions[nid] = (math.cos(angle), math.sin(angle))
    for i, nid in enumerate(transitive):
        angle = 2 * math.pi * i / max(len(transitive), 1)
        positions[nid] = (2.0 * math.cos(angle), 2.0 * math.sin(angle))

    # Edges: root → direct, direct → transitive
    edge_x, edge_y = [], []
    for nid in direct:
        x0, y0 = positions[root_id]
        x1, y1 = positions[nid]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]
    for nid in transitive:
        # Connect from the nearest direct node (or root if no direct)
        src = direct[0] if direct else root_id
        x0, y0 = positions[src]
        x1, y1 = positions[nid]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]

    edge_trace = go.Scatter(
        x=edge_x, y=edge_y,
        mode="lines",
        line=dict(width=1.5, color="#94a3b8"),
        hoverinfo="none",
    )

    node_x = [positions[n][0] for n in node_ids]
    node_y = [positions[n][1] for n in node_ids]
    hover = [f"<b>{n}</b><br>{req_lookup.get(n, n)}" for n in node_ids]

    node_trace = go.Scatter(
        x=node_x, y=node_y,
        mode="markers+text",
        text=node_ids,
        textposition="top center",
        hovertext=hover,
        hoverinfo="text",
        marker=dict(size=16, color=node_colors, line=dict(width=1, color="#1e293b")),
    )

    fig = go.Figure(data=[edge_trace, node_trace])
    fig.update_layout(
        title="Change Impact Graph",
        showlegend=False,
        hovermode="closest",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#f1f5f9",
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        margin=dict(t=50, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)


def scope_stability_indicator(v1_reqs: list, v2_reqs: list) -> float:
    """Percentage of requirements unchanged from v1 to v2, counting additions and removals."""
    return stability_percent(v1_reqs, v2_reqs)


def readiness_gauge(score: int) -> None:
    """Renders a Plotly gauge for the Readiness_Score (0–100)."""
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=score,
        title={"text": "Readiness Score", "font": {"color": "#f1f5f9"}},
        number={"font": {"color": "#f1f5f9"}},
        gauge={
            "axis": {"range": [0, 100], "tickcolor": "#f1f5f9"},
            "bar": {"color": "#38bdf8"},
            "steps": [
                {"range": [0, 50],  "color": "#ef4444"},
                {"range": [50, 80], "color": "#f59e0b"},
                {"range": [80, 100], "color": "#22c55e"},
            ],
            "bgcolor": "#1e293b",
        },
    ))
    fig.update_layout(
        height=300,
        paper_bgcolor="rgba(0,0,0,0)",
        font_color="#f1f5f9",
        margin=dict(t=50, b=20),
    )
    st.plotly_chart(fig, use_container_width=True)


# ── Brief workspace panels ─────────────────────────────────────────────

def panel(title, color, rows, count=True) -> None:
    """One dashboard card. rows is a list of (main text, secondary text)."""
    body = "".join(f"<div class='row'><b>{i}</b><div>{escape(str(m))}<small>{escape(str(d))}</small></div></div>"
                   for i, (m, d) in enumerate(rows, 1)) or "<div class='row'>None found.</div>"
    n = f"<i>{len(rows)}</i>" if count else ""
    st.html(f"<div class='panel' style='--c:{color}'><h4>{escape(title)}{n}</h4>{body}</div>")


def brief_board(a, source, go_to) -> None:
    """Main column (brief) plus a right column (analysis and questions)."""
    main, side = st.columns([2.6, 1])
    active = [r for r in a.requirements if r.status != "EXCLUDED"]
    confirmed = [r for r in active if r.status == "CONFIRMED"]
    missing = [r for r in active if r.status == "MISSING"]
    with main:
        st.html("<div class='panel' style='--c:#8b5cf6'><h4>Original client request</h4>"
                f"<div class='quote'>{escape(source or 'The original request is not stored with saved projects.')}</div></div>")
        left, right = st.columns(2)
        with left:
            panel("Confirmed requirements", "#34d399", [(r.description, r.category) for r in confirmed])
            st.button("Edit requirements", on_click=go_to, args=("Requirements",), key="bb_req")
        with right:
            panel("Unclear wording", "#fbbf24",
                  [(f"“{x.phrase}”", getattr(x, "reason", "") or getattr(x, "explanation", "")) for x in a.ambiguities])
            st.button("Resolve wording", on_click=go_to, args=("Clarification Studio",), key="bb_amb")
        left, right = st.columns(2)
        with left:
            panel("Missing decisions", "#6366f1", [(r.description, r.explanation) for r in missing])
        with right:
            panel("Deliverables", "#a78bfa",
                  [(getattr(t, "title", "") or getattr(t, "description", ""), "") for t in a.deliverables])
    with side:
        score = round(100 * len(confirmed) / len(active)) if active else 0
        counts = [("Confirmed", len(confirmed)), ("Unclear wording", len(a.ambiguities)),
                  ("Missing decisions", len(missing)), ("Deliverables", len(a.deliverables)),
                  ("Questions", len(a.clarification_questions))]
        rows = "".join(f"<div class='row'><b>{n}</b><div>{l}</div></div>" for l, n in counts)
        st.html(f"<div class='panel' style='--c:#8b5cf6'><h4>AI analysis</h4><div class='score' style='--p:{score}'>"
                f"<span>{score}%</span></div><div class='row'>Share of requirements confirmed</div>{rows}</div>")
        st.button("Open final brief", type="primary", on_click=go_to, args=("Project",), key="bb_final")
        panel("Client questions", "#a78bfa", [(q.question, q.priority) for q in a.clarification_questions])
        if a.clarification_questions:
            with st.expander("Copy all questions"):
                st.code("\n".join(f"{i}. {q.question}" for i, q in enumerate(a.clarification_questions, 1)), language=None)
