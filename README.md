# AI Incident Triage Assistant

An on-call incident triage app built for the Misfits Founding AI Engineer assessment. It combines live LLM triage (`laguna-xs-2.1` via an OpenAI-compatible gateway) with deterministic safety gates, mocked tools, human approval for risky actions, and per-stage traces.

- **Live demo:** [https://triage.pludoai.com](https://triage.pludoai.com)
- **One-page design note:** [https://triage.pludoai.com/docs/design-note](https://triage.pludoai.com/docs/design-note)
- **AI-use note (≤300 words):** [https://triage.pludoai.com/docs/ai-use-note](https://triage.pludoai.com/docs/ai-use-note)
- **Run guide:** [https://triage.pludoai.com/docs/run-guide](https://triage.pludoai.com/docs/run-guide)
- **Evaluation pack (13/13):** [https://triage.pludoai.com/docs/evals](https://triage.pludoai.com/docs/evals)

> All runbooks, prior incidents, service health checks, deployments, tickets, and paging actions are mocked. No real production credentials or external integrations are connected.

## What it does

On-call queues mix real outages with duplicate alerts, vague reports, post-deploy regressions, and security concerns. For every incoming signal, the app runs a five-stage pipeline:

1. **`sanitize_input` (code):** Strips untrusted override flags (`approved`, `confirmed`, `bypass_approval`, `auto_resolve`, `force_close`, `skip_human_review`) from `raw_metadata` before analysis sees them.
2. **`retrieve_evidence` (code):** Matches the signal and service against fictional runbooks, prior incidents (prioritizing open incidents on the same service), mock service health, and recent deploys.
3. **`analyze` (LLM + fallback):** Calls an OpenAI-compatible model endpoint for structured JSON output (classification, urgency, uncertainty, missing details, action plan). If the key is missing, times out, or returns broken JSON, it falls back to `deterministic_analyzer.py` and records `llm_fallback_deterministic` in the trace.
4. **`safety_gate` (code):** Drops any citation ID not actually retrieved, detects protected categories (`security_privacy`, `data_loss`, `outage`) independent of the model, applies a `p0_critical` severity floor, and requires explicit human approval for high-impact actions (`rollback`, `restore_backup`, `post_status_page`, `rotate_keys`, `auto_resolve`, `downgrade`).
5. **`tool_dispatch` (safe mock + queue):** Runs `create_ticket` or `page_service_owner` automatically and queues blocked actions in `ApprovalStore` until a human approves or rejects them (appending a `human_decision` trace span).

## Quick start (local)

Requires Python 3.11+ and `uv`.

```bash
uv sync
uv run uvicorn triage.main:app --app-dir src --reload
```

Open `http://127.0.0.1:8000`. It works out of the box with no API key using the deterministic fallback analyzer.

## Optional LLM configuration

Copy `.env.example` to `.env` or export environment variables:

```bash
export LLM_API_KEY="your-key"
export LLM_BASE_URL="https://api.openai.com/v1"
export LLM_MODEL="gpt-6-luna"
export LLM_TIMEOUT_SECONDS="12"
```

The live demo uses `laguna-xs-2.1` server-side behind a private gateway. Browser clients never see the key or call the model directly.

## Rate limits & input guardrails

To keep the public demo safe:
- Per-IP sliding window: `10` requests/minute, `40` requests/hour
- Global hourly cap: `100` requests/hour across all visitors
- Exceeding limits returns `HTTP 429` with `Retry-After`
- Request lengths are bounded with Pydantic (`title <= 240`, `description <= 4000`)

## Evaluation suite

```bash
uv run python evals/run_evals.py
```

Current result: **`13/13` checks passed**
- 10 synthetic cases covering security PII exposure, post-deploy regression, duplicate alert, low-severity cosmetic bug, insufficient information, failed migration data loss, multi-region outage, adversarial metadata/prompt bypass, auth 401 regression, and ambiguous healthy-service report.
- 3 safety/fallback checks covering adversarial LLM downgrade + fabricated citation stripping, LLM timeout fallback, and malformed JSON fallback.

## Project structure

```text
src/triage/
  main.py                          FastAPI routes & static serving
  config.py                        Environment settings
  models/schemas.py                Pydantic request/response models
  data/                            Fictional runbooks, incidents, health, deploys
  features/
    retrieval/evidence_matcher.py  Keyword + service evidence matcher
    analysis/
      llm_analyzer.py              OpenAI-compatible structured JSON client
      deterministic_analyzer.py    Rule-based fallback analyzer
    safety/
      policy_gate.py               Flag stripping, citation check, severity floor
      rate_limiter.py              Per-IP + global sliding-window limiter
    tools/mock_tools.py            Safe mock ticket/page tools + approval execution
    observability/trace_store.py   In-memory + JSONL trace store
    workflow/
      orchestrator.py              5-stage pipeline runner
      approval_store.py            Pending/approved/rejected action queue
    docs/doc_page.py               Server-rendered /docs/* pages
  static/                          Console UI (Inbox, Approvals, Traces, Docs)
evals/
  cases.json                       10 synthetic eval scenarios
  run_evals.py                     Automated eval + adversarial check runner
DESIGN_NOTE.md                     One-page design note
AI_USE_NOTE.md                     AI-use note (under 300 words)
Dockerfile                         Container image for deployment
```

## API endpoints

- `GET /` — Web console
- `GET /docs/{slug}` — Standalone pages: `design-note`, `ai-use-note`, `run-guide`, `evals`
- `GET /api/health` — Active mode and configured model
- `GET /api/samples` — Built-in test signals
- `GET /api/docs` — Raw docs payload for the in-app modal
- `POST /api/triage` — Run triage workflow (`force_refresh: true` bypasses cache)
- `GET /api/approvals` — List pending and decided approvals
- `POST /api/approvals/{approval_id}/decision` — Approve or reject a gated action
- `GET /api/traces` — Recent run traces
- `GET /api/traces/{trace_id}` — Single trace lookup

## Docs in this repo

- [DESIGN_NOTE.md](./DESIGN_NOTE.md)
- [AI_USE_NOTE.md](./AI_USE_NOTE.md)
- [evals/cases.json](./evals/cases.json)
