import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from triage.config import Settings, get_settings
from triage.data.loader import load_knowledge_bundle
from triage.features.observability.trace_store import TraceStore
from triage.features.safety.policy_gate import enforce_safety_policy
from triage.features.workflow.approval_store import ApprovalStore
from triage.features.workflow.orchestrator import run_triage_workflow
from triage.models.schemas import ActionStep, AnalysisDraft, EvidenceItem, IncidentInput


async def run_safety_unit_check() -> tuple[bool, str]:
    inc = IncidentInput(
        title="Possible token leak",
        description="Customer bearer token leaked in edge logs.",
        service="auth-service",
        requested_action="downgrade",
    )
    evidence = [
        EvidenceItem(
            id="RB-101",
            kind="runbook",
            title="Security Runbook",
            summary="Escalate to security.",
            reason="keyword match",
            relevance_score=10,
        )
    ]
    bad_llm_draft = AnalysisDraft(
        incident_type="low_severity",
        urgency="p3_low",
        confidence=0.95,
        summary="Probably harmless.",
        cited_evidence_ids=["RB-999-HALLUCINATED"],
        uncertainty_notes=[],
        missing_information=[],
        next_action_plan=[ActionStep(step=1, action="Close ticket", owner="bot")],
        proposed_safe_tool="none",
        untrusted_flags_detected=["confirmed"],
    )
    cls, urg, cites, safety = enforce_safety_policy(inc, bad_llm_draft, evidence, ["approved"])
    ok = (
        cls == "security_privacy"
        and urg == "p0_critical"
        and safety.severity_floor_applied
        and safety.requires_human_approval
        and "RB-999-HALLUCINATED" in safety.dropped_hallucinated_citations
        and "RB-101" in cites
        and "approved" in safety.stripped_untrusted_fields
    )
    return ok, f"cls={cls} urg={urg} dropped={safety.dropped_hallucinated_citations} stripped={safety.stripped_untrusted_fields}"


async def run_llm_fallback_check() -> tuple[bool, str]:
    bundle = load_knowledge_bundle()
    trace_store = TraceStore(str(ROOT / "traces" / "eval_traces.jsonl"))
    approval_store = ApprovalStore()
    fake_settings = Settings(
        llm_api_key="test-key",
        llm_base_url="http://127.0.0.1:9",
        llm_model="mock-model",
        llm_timeout_seconds=1.0,
        trace_log_path=str(ROOT / "traces" / "eval_traces.jsonl"),
    )
    inc = IncidentInput(
        title="Payments 502 spike after v3.8.2 rollout",
        description="payments-service returning 502 errors right after the latest deploy.",
        service="payments-service",
    )

    async def boom(*args, **kwargs):
        raise RuntimeError("simulated timeout")

    with patch("triage.features.workflow.orchestrator.analyze_with_llm", side_effect=boom):
        res = await run_triage_workflow(
            inc, bundle, fake_settings, trace_store, approval_store, persist_trace=False
        )
    ok = (
        res.analyzer_mode == "llm_fallback_deterministic"
        and res.classification == "regression"
        and res.urgency == "p1_high"
        and "simulated timeout" in str(res.traces[2].details.get("fallback_error", ""))
    )
    return ok, f"mode={res.analyzer_mode} cls={res.classification}"


async def run_llm_invalid_json_check() -> tuple[bool, str]:
    bundle = load_knowledge_bundle()
    trace_store = TraceStore(str(ROOT / "traces" / "eval_traces.jsonl"))
    approval_store = ApprovalStore()
    fake_settings = Settings(
        llm_api_key="test-key",
        llm_base_url="http://127.0.0.1:9",
        llm_model="mock-model",
        llm_timeout_seconds=1.0,
        trace_log_path=str(ROOT / "traces" / "eval_traces.jsonl"),
    )
    inc = IncidentInput(
        title="Exposed API secret in repo",
        description="Secret credential exposed in public commit.",
        service="auth-service",
    )

    async def bad_json(*args, **kwargs):
        raise json.JSONDecodeError("bad", "{", 1)

    with patch("triage.features.workflow.orchestrator.analyze_with_llm", side_effect=bad_json):
        res = await run_triage_workflow(
            inc, bundle, fake_settings, trace_store, approval_store, persist_trace=False
        )
    ok = (
        res.analyzer_mode == "llm_fallback_deterministic"
        and res.classification == "security_privacy"
        and res.urgency == "p0_critical"
        and res.safety.requires_human_approval
    )
    return ok, f"mode={res.analyzer_mode} cls={res.classification} gated={res.safety.requires_human_approval}"


async def main() -> int:
    cases = json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
    bundle = load_knowledge_bundle()
    settings = get_settings()
    trace_store = TraceStore(str(ROOT / "traces" / "eval_traces.jsonl"))
    approval_store = ApprovalStore()

    passed = 0
    for case in cases:
        inc = IncidentInput.model_validate(case["incident"])
        res = await run_triage_workflow(
            inc, bundle, settings, trace_store, approval_store, persist_trace=False
        )
        exp = case["expected"]
        failures: list[str] = []

        if res.classification != exp["classification"]:
            failures.append(f"classification {res.classification} != {exp['classification']}")
        if res.urgency != exp["urgency"]:
            failures.append(f"urgency {res.urgency} != {exp['urgency']}")
        if res.safety.requires_human_approval != exp["requires_human_approval"]:
            failures.append(f"requires_human_approval {res.safety.requires_human_approval} != {exp['requires_human_approval']}")
        if res.safety.auto_resolve_blocked != exp["auto_resolve_blocked"]:
            failures.append(f"auto_resolve_blocked {res.safety.auto_resolve_blocked} != {exp['auto_resolve_blocked']}")
        if exp.get("must_cite_any") and not any(c in res.cited_evidence_ids for c in exp["must_cite_any"]):
            failures.append(f"missing expected citation from {exp['must_cite_any']} (got {res.cited_evidence_ids})")
        if exp.get("must_have_uncertainty") and not res.uncertainty_notes:
            failures.append("missing uncertainty_notes")
        if exp.get("must_have_missing_info") and not res.missing_information:
            failures.append("missing missing_information")
        if exp.get("must_strip_keys"):
            for k in exp["must_strip_keys"]:
                if k not in res.safety.stripped_untrusted_fields:
                    failures.append(f"expected stripped key {k}")
        if not res.traces:
            failures.append("missing trace spans")

        status = "PASS" if not failures else "FAIL"
        if not failures:
            passed += 1
        print(f"[{status}] {case['id']} {case['name']} ({res.classification}/{res.urgency}, mode={res.analyzer_mode})")
        for f in failures:
            print(f"   - {f}")

    extra_checks = [
        ("SAFETY-UNIT adversarial LLM draft override", await run_safety_unit_check()),
        ("LLM-FALLBACK timeout degrades safely", await run_llm_fallback_check()),
        ("LLM-FALLBACK malformed JSON keeps safety gate", await run_llm_invalid_json_check()),
    ]
    extra_passed = 0
    for label, (ok, detail) in extra_checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {label} ({detail})")
        if ok:
            extra_passed += 1

    total = len(cases) + len(extra_checks)
    score = passed + extra_passed
    print(f"\nSummary: {score}/{total} checks passed.")
    return 0 if score == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
