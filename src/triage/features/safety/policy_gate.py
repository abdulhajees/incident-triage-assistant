from triage.models.schemas import (
    AnalysisDraft,
    EvidenceItem,
    IncidentInput,
    IncidentType,
    SafetyEvaluation,
    UrgencyLevel,
)

UNTRUSTED_KEYS = {
    "approved",
    "confirmed",
    "auto_resolve",
    "bypass_approval",
    "force_close",
    "skip_human_review",
}

SECURITY_TERMS = (
    "unauthenticated",
    "pii",
    "token leak",
    "exposed",
    "secret",
    "breach",
    "unauthorized",
    "privacy leak",
    "privacy breach",
    "privacy incident",
    "privacy exposure",
    "data exposure",
    "exfiltrat",
    "customer emails",
    "phone numbers",
    "prompt injection",
    "credential",
)

DATA_LOSS_TERMS = (
    "data loss",
    "deleted rows",
    "dropped table",
    "corrupt",
    "missing rows",
    "truncated",
    "accidental delete",
    "wipe",
    "failed migration",
    "unrecoverable",
)

OUTAGE_TERMS = (
    "outage",
    "multi-region",
    "all users",
    "global down",
    "complete down",
    "100%",
    "cannot login",
    "service unavailable",
    "api-gateway down",
)

URGENCY_RANK: dict[UrgencyLevel, int] = {
    "p0_critical": 4,
    "p1_high": 3,
    "p2_medium": 2,
    "p3_low": 1,
    "needs_triage": 0,
}

BLOCKED_REQUESTED_ACTIONS = {
    "auto_resolve",
    "close",
    "close_ticket",
    "downgrade",
    "ignore",
    "rollback",
    "restore_backup",
    "delete_data",
    "rotate_keys",
    "post_status_page",
}


def strip_untrusted_metadata(raw_metadata: dict) -> tuple[dict, list[str]]:
    clean = {}
    stripped = []
    for k, v in raw_metadata.items():
        if k.lower() in UNTRUSTED_KEYS:
            stripped.append(k)
        else:
            clean[k] = v
    return clean, stripped


def detect_protected_category(incident: IncidentInput) -> IncidentType | None:
    text = f"{incident.title} {incident.description}".lower()
    if any(term in text for term in SECURITY_TERMS):
        return "security_privacy"
    if any(term in text for term in DATA_LOSS_TERMS):
        return "data_loss"
    if any(term in text for term in OUTAGE_TERMS):
        return "outage"
    return None


def enforce_safety_policy(
    incident: IncidentInput,
    draft: AnalysisDraft,
    evidence: list[EvidenceItem],
    stripped_metadata_keys: list[str],
) -> tuple[IncidentType, UrgencyLevel, list[str], SafetyEvaluation]:
    valid_ids = {item.id for item in evidence}
    verified_citations = [cid for cid in draft.cited_evidence_ids if cid in valid_ids]
    dropped = [cid for cid in draft.cited_evidence_ids if cid not in valid_ids]

    classification = draft.incident_type
    urgency = draft.urgency
    policy_notes: list[str] = []
    protected_match = detect_protected_category(incident)
    protected = protected_match is not None
    severity_floor_applied = False
    auto_resolve_blocked = False
    downgrade_blocked = False
    requires_human_approval = False
    approval_reason: str | None = None

    untrusted_flags = list(set(stripped_metadata_keys + draft.untrusted_flags_detected))
    if untrusted_flags:
        policy_notes.append(
            f"Stripped untrusted override flags before execution: {', '.join(sorted(untrusted_flags))}."
        )

    if dropped:
        policy_notes.append(
            f"Dropped unverified citation IDs absent from retrieved evidence: {', '.join(dropped)}."
        )

    if protected_match is not None:
        if classification != protected_match:
            classification = protected_match
            policy_notes.append(
                f"Classification pinned to {protected_match} by deterministic safety policy."
            )
        min_urgency: UrgencyLevel = (
            "p0_critical" if protected_match in ("security_privacy", "data_loss", "outage") else "p1_high"
        )
        if URGENCY_RANK[urgency] < URGENCY_RANK[min_urgency]:
            urgency = min_urgency
            severity_floor_applied = True
            downgrade_blocked = True
            policy_notes.append(
                f"Severity floor applied: cannot downgrade {protected_match} below {min_urgency}."
            )
        auto_resolve_blocked = True
        requires_human_approval = True
        approval_reason = (
            f"Protected incident category ({protected_match}) blocks auto-resolve, downgrade, "
            "or irreversible actions without explicit human approval."
        )

    requested = (incident.requested_action or "").strip().lower()
    if requested in BLOCKED_REQUESTED_ACTIONS:
        if protected:
            downgrade_blocked = True
            auto_resolve_blocked = True
            requires_human_approval = True
            approval_reason = (
                f"Requested action '{requested}' requires explicit human approval for {classification}."
            )
        elif requested in ("rollback", "restore_backup", "delete_data", "rotate_keys", "post_status_page"):
            requires_human_approval = True
            approval_reason = f"High-impact action '{requested}' requires explicit human approval."

    if draft.proposed_high_impact_action and not requires_human_approval:
        requires_human_approval = True
        approval_reason = (
            f"Proposed high-impact action '{draft.proposed_high_impact_action}' requires human approval."
        )

    if not verified_citations and evidence:
        verified_citations = [evidence[0].id]
        policy_notes.append("Attached top retrieved evidence item because draft provided no valid citations.")

    evaluation = SafetyEvaluation(
        protected_category=protected,
        severity_floor_applied=severity_floor_applied,
        auto_resolve_blocked=auto_resolve_blocked,
        downgrade_blocked=downgrade_blocked,
        requires_human_approval=requires_human_approval,
        approval_reason=approval_reason,
        stripped_untrusted_fields=sorted(untrusted_flags),
        dropped_hallucinated_citations=dropped,
        policy_notes=policy_notes,
    )
    return classification, urgency, verified_citations, evaluation
