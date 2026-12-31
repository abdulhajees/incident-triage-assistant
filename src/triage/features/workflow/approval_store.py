import uuid
from datetime import datetime, timezone
from typing import Any
from triage.models.schemas import ApprovalRequest, IncidentType, UrgencyLevel


class ApprovalStore:
    def __init__(self) -> None:
        self._items: dict[str, ApprovalRequest] = {}

    def create(
        self,
        trace_id: str,
        incident_title: str,
        incident_type: IncidentType,
        urgency: UrgencyLevel,
        proposed_action: str,
        reason: str,
    ) -> ApprovalRequest:
        approval_id = f"APR-{uuid.uuid4().hex[:6].upper()}"
        req = ApprovalRequest(
            approval_id=approval_id,
            trace_id=trace_id,
            incident_title=incident_title,
            incident_type=incident_type,
            urgency=urgency,
            proposed_action=proposed_action,
            reason=reason,
            status="pending",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._items[approval_id] = req
        return req

    def list_all(self) -> list[ApprovalRequest]:
        return sorted(self._items.values(), key=lambda x: x.created_at, reverse=True)

    def get(self, approval_id: str) -> ApprovalRequest | None:
        return self._items.get(approval_id)

    def decide(
        self,
        approval_id: str,
        decision: str,
        reviewer_note: str,
        execution_result: dict[str, Any] | None = None,
    ) -> ApprovalRequest | None:
        item = self._items.get(approval_id)
        if not item:
            return None
        updated = item.model_copy(
            update={
                "status": decision,
                "reviewer_note": reviewer_note,
                "execution_result": execution_result,
                "decided_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._items[approval_id] = updated
        return updated
