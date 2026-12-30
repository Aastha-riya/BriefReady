from types import SimpleNamespace as NS
import pytest
from core.pipeline import *
from core.schemas import Analysis, Risk
SRC = "Build a website with a contact form by Friday."
def make():
    r = lambda i, q: dict(id=i, description=i, category="functional", status="CONFIRMED", quote=q)
    return Analysis(project_overview="x", requirements=[r("R1", "contact form"), r("R2", "payment gateway")],
        dependencies=[dict(source="R2", target="R1", category="x")],
        clarification_questions=[dict(id="Q1", question="q", reason="r", requirement_id="R2", priority="P1", impact="i")])
def test_evidence():
    a = check_evidence(make(), SRC)
    assert [r.status for r in a.requirements] == ["CONFIRMED", "UNCLEAR"]
def test_answer_and_undo():
    base = check_evidence(make(), SRC)
    for o, st in [("yes", "CONFIRMED"), ("no", "EXCLUDED"), ("unsure", "UNCLEAR")]:
        assert apply_answers(base, {"Q1": (o, "t")}).requirements[1].status == st
    assert apply_answers(base, {}) == base
def test_graph():
    assert list(graph(make()).edges) == [("R2", "R1")]
def test_empty():
    with pytest.raises(ValueError):
        validate_input(" ")
def test_malformed():
    out = NS(choices=[NS(message=NS(content="nope"))])
    client = NS(chat=NS(completions=NS(create=lambda **k: out)))
    with pytest.raises(RuntimeError):
        analyse(SRC, client)
def test_missing_question_is_added():
    a = make(); a.clarification_questions = []
    assert [q.requirement_id for q in check_evidence(a, SRC).clarification_questions] == ["R2"]
def test_review_and_impact():
    assert review(make(), {("R2", "R1"): False}).dependencies == []
    assert review(make(), {("R2", "R1"): True}).dependencies[0].basis == "validated"
    body = '{"ambiguities": [], "contradictions": [], "scope_risks": [], "dependencies": [{"source": "R9", "target": "R1", "category": "x"}]}'
    out = NS(choices=[NS(message=NS(content=body))])
    client = NS(chat=NS(completions=NS(create=lambda **k: out)))
    assert impact(make(), {}, client).dependencies == []
def test_merge_tasks():
    t = lambda rid, done=False: dict(done=done, title=rid or "mine", description="", requirement_id=rid, acceptance="")
    out = merge_tasks([t("R1"), t("R2"), t("R3")], [t("R1"), t("R2")], [t("R1", True), t("")|{"title": "mine"}])
    assert [(x["requirement_id"], x["done"]) for x in out] == [("R1", True), ("R3", False), ("", False)]
def test_scope_answer():
    a = make()
    a.scope_risks = [Risk(title="Admin dashboard", explanation="e", impact="i", question="q", priority="P1")]
    yes = apply_answers(a, {"SCOPE:Admin dashboard": ("yes", "needed")})
    assert yes.deliverables[-1].title == "Admin dashboard" and not yes.scope_risks
    no = apply_answers(a, {"SCOPE:Admin dashboard": ("no", "skip")})
    assert no.requirements[-1].status == "EXCLUDED" and not no.deliverables
