# Design Note: Incident Triage Assistant

## What I built (and what I left out)
On-call queues get noisy fast: repeat alerts, half-written Slack messages, bugs right after a deploy, the occasional security leak, and real outages. This tool helps an engineer read the signal and pick the next step without letting an AI close or change anything risky on its own.

It classifies urgency and type, pulls matching runbooks/incidents/health/deploys, tells you what it does not know yet, drafts a short plan, runs one safe mock tool (`create_ticket` or `page_service_owner`), holds risky actions for a human, and keeps a trace of every step.

It does not auto-close incidents, run rollbacks, touch real production systems, or trust approval flags coming from an alert payload or model output.

## How a signal flows
Every run goes through five steps in `orchestrator.py`:

1. **`sanitize_input` (code):** Drops untrusted keys (`approved`, `confirmed`, `bypass_approval`, `auto_resolve`, `force_close`, `skip_human_review`) from `raw_metadata` before anything else sees them.
2. **`retrieve_evidence` (code):** Matches the signal and service name against fictional runbooks, prior incidents (favoring open ones on the same service), mock service health, and recent deploys.
3. **`analyze` (model + fallback):** Calls an OpenAI-compatible model (`laguna-xs-2.1`) for structured JSON output. If there is no key, a timeout, or bad JSON, it drops straight to rule-based analysis (`deterministic_analyzer.py`) and logs why in the trace.
4. **`safety_gate` (code):** Removes any citation ID that was not actually retrieved, checks protected categories (`security_privacy`, `data_loss`, `outage`) independent of the model, applies a `p0_critical` floor, and flags high-impact actions (`rollback`, `restore_backup`, `post_status_page`, `rotate_keys`, `auto_resolve`, `downgrade`) for human approval.
5. **`tool_dispatch` (safe mock + queue):** Runs `create_ticket` or `page_service_owner` right away, and puts blocked actions into `ApprovalStore` until someone clicks Approve or Reject (which executes the mock or records the rejection and appends a `human_decision` span).

## Traces
Each run gets a `trace_id` with stage timings, stripped keys, dropped citations, model/token usage when live, tool results, and policy notes. Traces stay in memory for the UI and append to `traces/triage_traces.jsonl`.

## What I'd change for production
- Retrieval is simple keyword + service matching for a 2-hour build. At real scale I'd pair BM25 with vector search while keeping the citation-ID check in code.
- Approvals and traces live in memory + JSONL here; in production both go into Postgres with auth and an immutable audit trail.
- All external integrations (Slack, PagerDuty, Jira, DB) are mocked in `mock_tools.py`.
