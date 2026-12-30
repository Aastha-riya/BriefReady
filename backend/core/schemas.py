from typing import Literal, Optional
from pydantic import BaseModel, Field

P = Literal["P1", "P2", "P3"]

# ── New type aliases ───────────────────────────────────────────────────
EvidenceStrength = Literal["Exact", "Partial", "Inferred"]
MoSCoWPriority   = Literal["Must", "Should", "Could", "Won't"]
RiskSeverity     = Literal["Critical", "High", "Medium", "Low"]


# ── Existing models (unchanged fields preserved) ───────────────────────
class Requirement(BaseModel):
    id: str
    description: str
    category: str
    status: Literal["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"]
    quote: Optional[str] = None
    confidence: Literal["high", "medium", "low"] = "medium"
    explanation: str = ""
    # New optional fields (backward-compatible)
    moscow: Optional[MoSCoWPriority] = None
    moscow_justification: str = ""
    moscow_changed_at: Optional[str] = None
    evidence: Optional["Evidence"] = None


class Ambiguity(BaseModel):
    phrase: str
    category: str
    explanation: str
    consequence: str
    question: str
    priority: P


class Risk(BaseModel):
    title: str
    requirement_id: Optional[str] = None
    explanation: str
    impact: str
    question: str
    priority: P
    cost_and_timeline: str = ""
    # New optional fields (backward-compatible)
    severity: Optional[RiskSeverity] = None
    probability: Literal["Low", "Medium", "High"] = "Medium"


class Contradiction(BaseModel):
    statement_a: str
    statement_b: str
    kind: Literal["logical", "feasibility"]
    explanation: str
    requirement_ids: list[str] = []
    impact: str
    question: str


class Dependency(BaseModel):
    source: str
    target: str
    category: str
    basis: Literal["stated", "inferred", "validated"] = "inferred"
    reason: str = ""


class Question(BaseModel):
    id: str
    question: str
    reason: str
    requirement_id: Optional[str] = None
    priority: P
    impact: str
    scope: str = "-"
    timeline: str = "-"
    cost: str = "-"
    technical: str = "-"
    risk: str = "-"
    # New fields (backward-compatible)
    category: Literal[
        "Functionality", "Design", "Security", "Budget",
        "Timeline", "Technical Constraints"
    ] = "Functionality"
    parent_question_id: Optional[str] = None
    history: list[dict] = []


class Task(BaseModel):
    title: str
    description: str
    requirement_id: str
    acceptance: str = "To be confirmed"


class Analysis(BaseModel):
    project_overview: str
    requirements: list[Requirement] = Field(min_length=1)
    ambiguities: list[Ambiguity] = []
    scope_risks: list[Risk] = []
    contradictions: list[Contradiction] = []
    dependencies: list[Dependency] = []
    clarification_questions: list[Question] = []
    deliverables: list[Task] = []
    # New list fields (backward-compatible)
    evidence_items: list["Evidence"] = []
    coverage_score: int = 0
    rtm: list["RTMRow"] = []
    duplicates: list["DuplicatePair"] = []


class Impact(BaseModel):
    ambiguities: list[Ambiguity]
    contradictions: list[Contradiction]
    scope_risks: list[Risk]
    dependencies: list[Dependency]


# ── New models ─────────────────────────────────────────────────────────
class Evidence(BaseModel):
    requirement_id: str
    span: Optional[str] = None    # verbatim quote, None if Inferred
    strength: EvidenceStrength
    manual: bool = False          # True when set by user correction


class RTMRow(BaseModel):
    statement: str                # a client-request sentence/clause
    requirement_ids: list[str] = []
    question_ids:    list[str] = []
    deliverable_ids: list[str] = []


class DuplicatePair(BaseModel):
    req_id_a: str
    req_id_b: str
    explanation: str


class SRS(BaseModel):
    version: str
    generated_at: str             # ISO-8601 timestamp
    coverage_score: int
    overview:          str
    functional:        list[str]
    non_functional:    list[str]
    acceptance:        dict[str, list[str]]  # req_id → criteria
    in_scope:          list[str]
    out_of_scope:      list[str]
    assumptions:       list[str]
    assumptions_flags: list[str]  # IDs of inferred assumptions needing confirmation
    constraints:       list[str]
    client_responsibilities:    list[str]
    developer_responsibilities: list[str]
    risk_register:     list[dict]
    dependency_register: list[dict]
    deliverables:      list[str]
    markdown: str = ""            # rendered Markdown text


class DecisionRecord(BaseModel):
    id: str
    kind: Literal["approved", "rejected", "change_request"]
    requirement_id: str
    analyst: str
    reason: str = ""
    timestamp: str                # ISO-8601


class ChangeRequest(BaseModel):
    id: str
    description: str
    category: str
    frozen_version_id: int
    timestamp: str


class ReviewDoc(BaseModel):
    project_id: int
    version_id: int
    requirements:    list[dict]   # confirmed requirements + MoSCoW + acceptance
    deliverables:    list[str]
    open_questions:  list[dict]
    decisions:       list[DecisionRecord] = []
    scope_frozen:    bool = False
    markdown: str = ""


class ProjectRecord(BaseModel):
    id: int = 0
    name: str = Field(min_length=1, max_length=100)
    status: Literal["Draft", "Under Review", "Approved", "Completed"] = "Draft"
    created_at: str
    updated_at: str


class VersionRecord(BaseModel):
    id: int = 0
    project_id: int
    version_number: int
    analysis_json: str            # JSON-serialised Analysis
    tasks_json: str = "[]"
    change_summary: str = ""
    created_at: str


class ChangeHistoryRow(BaseModel):
    id: int = 0
    project_id: int
    version_id: int
    version_number: int
    summary: str
    added:    list[str] = []      # requirement IDs
    modified: list[str] = []
    removed:  list[str] = []
    timestamp: str


class UserRecord(BaseModel):
    id: int = 0
    email: str
    full_name: str
    org_name: Optional[str] = None
    created_at: str
    updated_at: str


# Rebuild models that use forward references
Requirement.model_rebuild()
Analysis.model_rebuild()
