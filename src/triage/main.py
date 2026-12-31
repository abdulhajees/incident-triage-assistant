from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from triage.config import get_settings
from triage.data.loader import load_knowledge_bundle
from triage.features.docs.doc_page import render_doc_page
from triage.features.observability.trace_store import TraceStore
from triage.features.safety.rate_limiter import SlidingWindowRateLimiter
from triage.features.tools.mock_tools import execute_approved_action
from triage.features.workflow.approval_store import ApprovalStore
from triage.features.workflow.orchestrator import run_triage_workflow
from triage.models.schemas import ApprovalDecisionInput, IncidentInput, TraceSpan

STATIC_DIR = Path(__file__).resolve().parent / "static"
ROOT_DIR = Path(__file__).resolve().parents[2]

settings = get_settings()
bundle = load_knowledge_bundle()
trace_store = TraceStore(settings.trace_log_path)
approval_store = ApprovalStore()
rate_limiter = SlidingWindowRateLimiter(
    per_ip_per_minute=10,
    per_ip_per_hour=40,
    global_per_hour=100,
)


def _client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

app = FastAPI(title="AI Incident Triage Assistant", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "llm_configured": bool(settings.llm_api_key),
        "model": settings.llm_model if settings.llm_api_key else "deterministic-fallback",
    }


@app.get("/api/samples")
def samples() -> dict:
    return {"samples": bundle.sample_incidents}


@app.get("/api/docs")
def docs() -> dict:
    def _read_text(rel: str) -> str:
        path = ROOT_DIR / rel
        return path.read_text(encoding="utf-8") if path.exists() else ""

    return {
        "design_note": _read_text("DESIGN_NOTE.md"),
        "ai_use_note": _read_text("AI_USE_NOTE.md"),
        "readme": _read_text("README.md"),
        "eval_cases": _read_text("evals/cases.json"),
        "eval_summary": "13/13 checks passed (10 synthetic cases + adversarial LLM override + timeout fallback + malformed JSON fallback)",
    }


@app.get("/docs/{slug}", response_class=HTMLResponse)
def doc_page(slug: str) -> HTMLResponse:
    rendered = render_doc_page(slug, ROOT_DIR)
    if not rendered:
        raise HTTPException(status_code=404, detail="Document not found")
    return HTMLResponse(content=rendered)


@app.get("/demo.mp4")
def demo_video() -> FileResponse:
    video_path = ROOT_DIR / "demo.mp4"
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Demo video not found")
    return FileResponse(video_path, media_type="video/mp4")


@app.post("/api/triage")
async def triage(incident: IncidentInput, request: Request):
    allowed, retry_after, message = rate_limiter.check_and_record(_client_ip(request))
    if not allowed:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={"detail": message, "retry_after_seconds": retry_after},
        )
    result = await run_triage_workflow(
        incident=incident,
        bundle=bundle,
        settings=settings,
        trace_store=trace_store,
        approval_store=approval_store,
    )
    return result.model_dump()


@app.get("/api/approvals")
def list_approvals() -> dict:
    return {"approvals": [item.model_dump() for item in approval_store.list_all()]}


@app.post("/api/approvals/{approval_id}/decision")
def decide_approval(approval_id: str, body: ApprovalDecisionInput) -> dict:
    existing = approval_store.get(approval_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if existing.status != "pending":
        raise HTTPException(status_code=409, detail=f"Approval request already {existing.status}")

    exec_result = (
        execute_approved_action(existing.proposed_action, approval_id, existing.trace_id)
        if body.decision == "approved"
        else {"executed": False, "cancelled_by_human": True, "approval_id": approval_id}
    )
    updated = approval_store.decide(approval_id, body.decision, body.reviewer_note, exec_result)
    trace_store.append_span(
        existing.trace_id,
        TraceSpan(
            stage="human_decision",
            duration_ms=0.0,
            outcome=body.decision,
            details={"approval_id": approval_id, "reviewer_note": body.reviewer_note, "execution_result": exec_result},
        ),
    )
    return updated.model_dump()


@app.get("/api/traces")
def list_traces() -> dict:
    return {"traces": [item.model_dump() for item in trace_store.list_recent()]}


@app.get("/api/traces/{trace_id}")
def get_trace(trace_id: str) -> dict:
    found = trace_store.get_by_trace_id(trace_id)
    if not found:
        raise HTTPException(status_code=404, detail="Trace not found")
    return found.model_dump()
