import re
from triage.data.loader import KnowledgeBundle
from triage.models.schemas import EvidenceItem, IncidentInput


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_-]{3,}", text.lower())}


def _combined_text(incident: IncidentInput) -> str:
    return f"{incident.title} {incident.description} {incident.service}".lower()


def retrieve_evidence(incident: IncidentInput, bundle: KnowledgeBundle) -> list[EvidenceItem]:
    text = _combined_text(incident)
    tokens = _tokenize(text)
    service_norm = incident.service.strip().lower()
    items: list[EvidenceItem] = []

    for rb in bundle.runbooks:
        hits = [tag for tag in rb["tags"] if tag.lower() in text]
        if hits:
            items.append(
                EvidenceItem(
                    id=rb["id"],
                    kind="runbook",
                    title=rb["title"],
                    summary=rb["summary"],
                    reason=f"Matched keywords: {', '.join(hits[:5])}",
                    relevance_score=len(hits) * 10,
                )
            )

    for inc in bundle.prior_incidents:
        same_service = bool(service_norm) and inc["service"].lower() == service_norm
        overlap = tokens.intersection(_tokenize(f"{inc['service']} {inc['symptom']}"))
        score = (15 if same_service else 0) + len(overlap) * 4
        if same_service and inc["status"] == "open":
            score += 12
        if score >= 8:
            reasons = []
            if same_service:
                reasons.append(f"Same service ({inc['service']})")
            if inc["status"] == "open":
                reasons.append("Currently open incident")
            if overlap:
                reasons.append(f"Overlap: {', '.join(sorted(overlap)[:5])}")
            items.append(
                EvidenceItem(
                    id=inc["id"],
                    kind="prior_incident",
                    title=f"{inc['id']} ({inc['status']}, {inc['service']})",
                    summary=inc["summary"],
                    reason="; ".join(reasons),
                    relevance_score=score,
                )
            )

    for sh in bundle.service_health:
        svc = sh["service"].lower()
        if (service_norm and svc == service_norm) or svc in text:
            items.append(
                EvidenceItem(
                    id=f"HEALTH-{svc}",
                    kind="service_health",
                    title=f"Service health: {sh['service']} ({sh['status']})",
                    summary=(
                        f"error_rate={sh['error_rate_pct']}%, "
                        f"p95_latency_ms={sh['p95_latency_ms']}, region={sh['region']}"
                    ),
                    reason=f"Matched service {sh['service']}",
                    relevance_score=20 if sh["status"] != "healthy" else 12,
                )
            )

    for dep in bundle.deployments:
        svc = dep["service"].lower()
        if (service_norm and svc == service_norm) or svc in text:
            items.append(
                EvidenceItem(
                    id=dep["id"],
                    kind="deployment",
                    title=f"Deploy {dep['version']} on {dep['service']}",
                    summary=f"{dep['deployed_at']} by {dep['author']}: {dep['summary']}",
                    reason=f"Recent deployment on {dep['service']}",
                    relevance_score=18,
                )
            )

    if not items:
        fallback = next((rb for rb in bundle.runbooks if rb["id"] == "RB-107"), None)
        if fallback:
            items.append(
                EvidenceItem(
                    id=fallback["id"],
                    kind="runbook",
                    title=fallback["title"],
                    summary=fallback["summary"],
                    reason="No matching service, deploy, or keyword evidence found",
                    relevance_score=5,
                )
            )

    items.sort(key=lambda item: item.relevance_score, reverse=True)
    return items[:8]
