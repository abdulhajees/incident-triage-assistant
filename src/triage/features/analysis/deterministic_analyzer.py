from triage.features.safety.policy_gate import detect_protected_category
from triage.models.schemas import (
    ActionStep,
    AnalysisDraft,
    EvidenceItem,
    IncidentInput,
    IncidentType,
    UrgencyLevel,
)

LOW_SEVERITY_TERMS = ("typo", "cosmetic", "spacing", "alignment", "footer", "minor", "icon", "color")
DUPLICATE_TERMS = ("duplicate", "same alert", "repeat", "already tracked", "again", "noisy", "flap")
REGRESSION_TERMS = ("5xx", "500", "502", "503", "spike", "after deploy", "rollout", "regression", "latency", "401")
VAGUE_TERMS = ("something seems broken", "looks weird", "help", "not working", "issue")


def analyze_deterministic(incident: IncidentInput, evidence: list[EvidenceItem]) -> AnalysisDraft:
    text = f"{incident.title} {incident.description}".lower()
    protected = detect_protected_category(incident)
    open_prior = next((e for e in evidence if e.kind == "prior_incident" and "open" in e.title), None)
    recent_deploy = next((e for e in evidence if e.kind == "deployment"), None)
    degraded_health = next((e for e in evidence if e.kind == "service_health" and "healthy" not in e.title), None)
    cited = [e.id for e in evidence[:4]]
    missing: list[str] = []
    uncertainty: list[str] = []

    if not incident.service.strip():
        missing.append("Affected service name")
    if len(incident.description.strip()) < 45:
        missing.append("Exact start time, user impact scope, and reproduction steps")

    incident_type: IncidentType = "unknown"
    urgency: UrgencyLevel = "needs_triage"
    confidence = 0.55
    safe_tool = "create_ticket"
    high_impact: str | None = None
    steps: list[ActionStep] = []

    if protected == "security_privacy":
        incident_type = "security_privacy"
        urgency = "p0_critical"
        confidence = 0.92
        safe_tool = "page_service_owner"
        high_impact = "rotate_keys_and_block_public_endpoint"
        uncertainty.append("Exposure duration and exact count of affected records are not yet confirmed.")
        missing.append("Access logs covering affected endpoints and affected tenant/user IDs")
        summary = "Possible security or privacy exposure requiring immediate human security escalation and log preservation."
        steps = [
            ActionStep(step=1, action="Preserve raw access logs and isolate the reported request pattern.", owner="security-oncall"),
            ActionStep(step=2, action="Verify whether unauthenticated access is reproducible in a controlled check.", owner="security-oncall"),
            ActionStep(step=3, action="Approve key rotation, endpoint restriction, and DPO/legal notification.", owner="security-lead", requires_human_approval=True),
        ]
    elif protected == "data_loss":
        incident_type = "data_loss"
        urgency = "p0_critical"
        confidence = 0.9
        safe_tool = "page_service_owner"
        high_impact = "freeze_writes_and_restore_backup"
        uncertainty.append("Extent of missing or corrupted rows and last clean snapshot timestamp need verification.")
        missing.append("Row counts before/after migration and backup integrity checksum")
        summary = "Potential data-loss or failed migration event requiring immediate freeze of destructive jobs and human lead approval."
        steps = [
            ActionStep(step=1, action="Pause automated migration and cleanup jobs touching affected tables.", owner="data-oncall"),
            ActionStep(step=2, action="Confirm the latest clean backup snapshot and quantify impacted records.", owner="data-oncall"),
            ActionStep(step=3, action="Approve database restore or replay procedure.", owner="engineering-lead", requires_human_approval=True),
        ]
    elif protected == "outage":
        incident_type = "outage"
        urgency = "p0_critical"
        confidence = 0.91
        safe_tool = "page_service_owner"
        high_impact = "post_status_page_and_failover"
        uncertainty.append("Root cause and exact regional blast radius still require live metric confirmation.")
        missing.append("Affected regions list and upstream dependency status")
        summary = "Widespread service outage impacting critical traffic; P0 escalation active and human sign-off required before status updates or downgrade."
        steps = [
            ActionStep(step=1, action="Open P0 incident channel and page primary and secondary SRE leads.", owner="sre-oncall"),
            ActionStep(step=2, action="Check gateway health checks, DNS, and upstream provider incidents.", owner="sre-oncall"),
            ActionStep(step=3, action="Approve external status page update and traffic failover.", owner="incident-commander", requires_human_approval=True),
        ]
    elif open_prior and any(term in text for term in DUPLICATE_TERMS):
        incident_type = "noisy_duplicate"
        urgency = "p2_medium"
        confidence = 0.84
        safe_tool = "create_ticket"
        uncertainty.append("Verify alert fingerprint matches the active incident before silencing future duplicates.")
        summary = f"Likely duplicate signal matching active incident {open_prior.id}; link to existing ticket instead of double-paging."
        steps = [
            ActionStep(step=1, action=f"Attach signal metadata and trace link to active incident {open_prior.id}.", owner="platform-oncall"),
            ActionStep(step=2, action="Confirm no new error signature or customer tier is affected.", owner="platform-oncall"),
        ]
    elif (recent_deploy or degraded_health) and any(term in text for term in REGRESSION_TERMS):
        incident_type = "regression"
        urgency = "p1_high"
        confidence = 0.82
        safe_tool = "page_service_owner"
        high_impact = "rollback_recent_deploy" if recent_deploy else None
        if not recent_deploy:
            uncertainty.append("No matching deployment found in recent window; could be downstream saturation.")
        else:
            uncertainty.append("Timing correlates with recent deploy, but causation should be confirmed via error logs.")
        missing.append("Stack traces or error code breakdown comparing pre- and post-deploy windows")
        summary = (
            f"Likely post-deployment regression correlating with {recent_deploy.title}."
            if recent_deploy
            else "Elevated error/latency signal on a degraded service requiring immediate diagnostic triage."
        )
        steps = [
            ActionStep(step=1, action="Compare error codes and p95 latency before and after the latest change.", owner="platform-oncall"),
            ActionStep(step=2, action="Prepare rollback diff and verify downstream dependency health.", owner="platform-oncall"),
        ]
        if recent_deploy:
            steps.append(
                ActionStep(step=3, action=f"Approve rollback of {recent_deploy.title}.", owner="service-owner", requires_human_approval=True)
            )
    elif any(term in text for term in LOW_SEVERITY_TERMS) and not degraded_health:
        incident_type = "low_severity"
        urgency = "p3_low"
        confidence = 0.86
        safe_tool = "create_ticket"
        uncertainty.append("Confirm issue is purely visual and does not block checkout or authentication flows.")
        summary = "Low-severity cosmetic issue on a healthy service; log a backlog ticket without paging on-call."
        steps = [
            ActionStep(step=1, action="Create a P3 ticket with screenshot, browser/device viewport, and reproduction steps.", owner="frontend-squad"),
        ]
    else:
        incident_type = "unknown"
        urgency = "needs_triage"
        confidence = 0.32
        safe_tool = "create_ticket"
        uncertainty.append("Insufficient signal to classify root cause or assign definitive severity.")
        if any(term in text for term in VAGUE_TERMS):
            uncertainty.append("Report contains vague symptoms without concrete error codes or scope.")
        missing.extend([
            "Sample request or trace ID",
            "Browser/client environment and exact timestamp (UTC)",
        ])
        summary = "Insufficient information to classify reliably; keep open for human triage and request diagnostic details."
        steps = [
            ActionStep(step=1, action="Request affected service, exact start time, impact scope, and trace ID from reporter.", owner="platform-oncall"),
            ActionStep(step=2, action="Keep ticket open in needs_triage state without auto-closing.", owner="platform-oncall"),
        ]

    if degraded_health is None and incident_type in ("security_privacy", "unknown"):
        uncertainty.append("Reported service health appears green or unknown; telemetry may not capture this failure mode.")

    deduped_missing = list(dict.fromkeys(missing))
    return AnalysisDraft(
        incident_type=incident_type,
        urgency=urgency,
        confidence=confidence,
        summary=summary,
        cited_evidence_ids=cited,
        uncertainty_notes=uncertainty,
        missing_information=deduped_missing,
        next_action_plan=steps,
        proposed_safe_tool=safe_tool,
        proposed_high_impact_action=high_impact,
    )
