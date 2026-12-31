import uuid
from datetime import datetime, timezone
from triage.models.schemas import IncidentType, ToolExecution, UrgencyLevel

OWNER_MAP: dict[IncidentType, str] = {
    "security_privacy": "security-oncall",
    "data_loss": "data-oncall",
    "outage": "sre-oncall",
    "regression": "platform-oncall",
    "noisy_duplicate": "platform-oncall",
    "low_severity": "frontend-squad",
    "unknown": "platform-oncall",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_safe_tool(
    tool_name: str,
    title: str,
    incident_type: IncidentType,
    urgency: UrgencyLevel,
    trace_id: str,
) -> ToolExecution:
    owner = OWNER_MAP[incident_type]
    if tool_name == "page_service_owner":
        page_id = f"PAGE-{uuid.uuid4().hex[:6].upper()}"
        args = {"owner": owner, "urgency": urgency, "title": title, "trace_id": trace_id}
        result = {"page_id": page_id, "notified": owner, "mocked": True, "at": _now_iso()}
        return ToolExecution(tool_name=tool_name, status="executed", arguments=args, result=result)

    if tool_name == "create_ticket":
        ticket_id = f"TICK-{uuid.uuid4().hex[:5].upper()}"
        args = {"queue": owner, "priority": urgency, "title": title, "trace_id": trace_id}
        result = {"ticket_id": ticket_id, "queue": owner, "mocked": True, "at": _now_iso()}
        return ToolExecution(tool_name=tool_name, status="executed", arguments=args, result=result)

    return ToolExecution(
        tool_name="none",
        status="skipped",
        arguments={},
        result={"reason": "No safe tool selected"},
    )


def record_blocked_action(action_name: str, approval_id: str, reason: str) -> ToolExecution:
    return ToolExecution(
        tool_name=action_name,
        status="blocked_pending_approval",
        arguments={"approval_id": approval_id},
        result={"blocked": True, "reason": reason},
    )


def execute_approved_action(action_name: str, approval_id: str, trace_id: str) -> dict:
    exec_id = f"EXEC-{uuid.uuid4().hex[:6].upper()}"
    return {
        "execution_id": exec_id,
        "action": action_name,
        "approval_id": approval_id,
        "trace_id": trace_id,
        "executed": True,
        "mocked": True,
        "at": _now_iso(),
    }
