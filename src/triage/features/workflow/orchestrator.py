import time
import uuid
from datetime import datetime, timezone
from triage.config import Settings
from triage.data.loader import KnowledgeBundle
from triage.features.analysis.deterministic_analyzer import analyze_deterministic
from triage.features.analysis.llm_analyzer import analyze_with_llm
from triage.features.observability.trace_store import TraceStore
from triage.features.retrieval.evidence_matcher import retrieve_evidence
from triage.features.safety.policy_gate import enforce_safety_policy, strip_untrusted_metadata
from triage.features.tools.mock_tools import record_blocked_action, run_safe_tool
from triage.features.workflow.approval_store import ApprovalStore
from triage.models.schemas import (
    ApprovalRequest,
    IncidentInput,
    ToolExecution,
    TraceSpan,
    TriageResult,
)


async def run_triage_workflow(
    incident: IncidentInput,
    bundle: KnowledgeBundle,
    settings: Settings,
    trace_store: TraceStore,
    approval_store: ApprovalStore,
    persist_trace: bool = True,
) -> TriageResult:
    trace_id = f"trc_{uuid.uuid4().hex[:10]}"
    spans: list[TraceSpan] = []

    t0 = time.perf_counter()
    clean_meta, stripped_keys = strip_untrusted_metadata(incident.raw_metadata)
    sanitized = incident.model_copy(update={"raw_metadata": clean_meta})
    spans.append(
        TraceSpan(
            stage="sanitize_input",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            outcome="stripped" if stripped_keys else "clean",
            details={"stripped_keys": stripped_keys},
        )
    )

    t0 = time.perf_counter()
    evidence = retrieve_evidence(sanitized, bundle)
    spans.append(
        TraceSpan(
            stage="retrieve_evidence",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            outcome="ok",
            details={"count": len(evidence), "ids": [e.id for e in evidence]},
        )
    )

    t0 = time.perf_counter()
    mode = "deterministic"
    llm_error = None
    llm_meta: dict = {}
    if settings.llm_api_key:
        try:
            res_llm = await analyze_with_llm(sanitized, evidence, settings)
            if isinstance(res_llm, tuple):
                draft, llm_meta = res_llm
            else:
                draft = res_llm
            mode = "llm"
        except Exception as exc:
            draft = analyze_deterministic(sanitized, evidence)
            mode = "llm_fallback_deterministic"
            llm_error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    else:
        draft = analyze_deterministic(sanitized, evidence)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    cache_hit = mode == "llm" and not incident.force_refresh and elapsed_ms < 250
    spans.append(
        TraceSpan(
            stage="analyze",
            duration_ms=elapsed_ms,
            outcome=mode,
            details={
                "confidence": draft.confidence,
                "fallback_error": llm_error,
                "cache_hit": cache_hit,
                **llm_meta,
            },
        )
    )

    t0 = time.perf_counter()
    classification, urgency, verified_citations, safety = enforce_safety_policy(
        sanitized, draft, evidence, stripped_keys
    )
    spans.append(
        TraceSpan(
            stage="safety_gate",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            outcome="approval_required" if safety.requires_human_approval else "safe",
            details=safety.model_dump(),
        )
    )

    t0 = time.perf_counter()
    executions: list[ToolExecution] = []
    safe_exec = run_safe_tool(
        draft.proposed_safe_tool,
        sanitized.title,
        classification,
        urgency,
        trace_id,
    )
    executions.append(safe_exec)

    pending_approval: ApprovalRequest | None = None
    if safety.requires_human_approval:
        action_name = (
            draft.proposed_high_impact_action
            or sanitized.requested_action
            or "human_review_before_resolution"
        )
        pending_approval = approval_store.create(
            trace_id=trace_id,
            incident_title=sanitized.title,
            incident_type=classification,
            urgency=urgency,
            proposed_action=action_name,
            reason=safety.approval_reason or "High-impact action requires explicit human sign-off.",
        )
        executions.append(
            record_blocked_action(action_name, pending_approval.approval_id, pending_approval.reason)
        )
    spans.append(
        TraceSpan(
            stage="tool_dispatch",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            outcome="ok",
            details={"executed": [e.tool_name for e in executions if e.status == "executed"], "blocked": [e.tool_name for e in executions if e.status == "blocked_pending_approval"]},
        )
    )

    result = TriageResult(
        trace_id=trace_id,
        analyzer_mode=mode,
        incident=sanitized,
        classification=classification,
        urgency=urgency,
        confidence=draft.confidence,
        summary=draft.summary,
        evidence=evidence,
        cited_evidence_ids=verified_citations,
        uncertainty_notes=draft.uncertainty_notes,
        missing_information=draft.missing_information,
        next_action_plan=draft.next_action_plan,
        safety=safety,
        tool_executions=executions,
        pending_approval=pending_approval,
        traces=spans,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    if persist_trace:
        trace_store.append(result)
    return result
