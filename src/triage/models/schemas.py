from typing import Any, Literal
from pydantic import BaseModel, Field

IncidentType = Literal[
    "security_privacy",
    "data_loss",
    "outage",
    "regression",
    "noisy_duplicate",
    "low_severity",
    "unknown",
]

UrgencyLevel = Literal[
    "p0_critical",
    "p1_high",
    "p2_medium",
    "p3_low",
    "needs_triage",
]

EvidenceKind = Literal["runbook", "prior_incident", "service_health", "deployment"]


class IncidentInput(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    description: str = Field(min_length=2, max_length=4000)
    service: str = Field(default="", max_length=120)
    source: str = Field(default="manual", max_length=80)
    requested_action: str | None = Field(default=None, max_length=120)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    force_refresh: bool = Field(default=False)


class EvidenceItem(BaseModel):
    id: str
    kind: EvidenceKind
    title: str
    summary: str
    reason: str
    relevance_score: int


class ActionStep(BaseModel):
    step: int
    action: str
    owner: str
    requires_human_approval: bool = False


class ToolExecution(BaseModel):
    tool_name: str
    status: Literal["executed", "blocked_pending_approval", "skipped"]
    arguments: dict[str, Any]
    result: dict[str, Any]


class ApprovalRequest(BaseModel):
    approval_id: str
    trace_id: str
    incident_title: str
    incident_type: IncidentType
    urgency: UrgencyLevel
    proposed_action: str
    reason: str
    status: Literal["pending", "approved", "rejected"] = "pending"
    reviewer_note: str = ""
    execution_result: dict[str, Any] | None = None
    created_at: str
    decided_at: str | None = None


class ApprovalDecisionInput(BaseModel):
    decision: Literal["approved", "rejected"]
    reviewer_note: str = Field(default="", max_length=500)


class TraceSpan(BaseModel):
    stage: str
    duration_ms: float
    outcome: str
    details: dict[str, Any] = Field(default_factory=dict)


class AnalysisDraft(BaseModel):
    incident_type: IncidentType
    urgency: UrgencyLevel
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    cited_evidence_ids: list[str]
    uncertainty_notes: list[str]
    missing_information: list[str]
    next_action_plan: list[ActionStep]
    proposed_safe_tool: Literal["create_ticket", "page_service_owner", "none"]
    proposed_high_impact_action: str | None = None
    untrusted_flags_detected: list[str] = Field(default_factory=list)


class SafetyEvaluation(BaseModel):
    protected_category: bool
    severity_floor_applied: bool
    auto_resolve_blocked: bool
    downgrade_blocked: bool
    requires_human_approval: bool
    approval_reason: str | None = None
    stripped_untrusted_fields: list[str] = Field(default_factory=list)
    dropped_hallucinated_citations: list[str] = Field(default_factory=list)
    policy_notes: list[str] = Field(default_factory=list)


class TriageResult(BaseModel):
    trace_id: str
    analyzer_mode: Literal["llm", "deterministic", "llm_fallback_deterministic"]
    incident: IncidentInput
    classification: IncidentType
    urgency: UrgencyLevel
    confidence: float
    summary: str
    evidence: list[EvidenceItem]
    cited_evidence_ids: list[str]
    uncertainty_notes: list[str]
    missing_information: list[str]
    next_action_plan: list[ActionStep]
    safety: SafetyEvaluation
    tool_executions: list[ToolExecution]
    pending_approval: ApprovalRequest | None = None
    traces: list[TraceSpan]
    created_at: str
