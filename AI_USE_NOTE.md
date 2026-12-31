# AI-Use Note

Instead of using Cursor, Codex, or Claude Code, I built this project directly with my own AI browser workspace, **Pludo Browser** ([browser.pludoai.com](https://browser.pludoai.com)), using its built-in agent and tools to scaffold the app, inspect requests, test flows, and check the live UI. I decided what should stay in code, what the model should handle, and what needs a human to sign off.

## What runs where
- **Plain code (deterministic):** Strips override flags from raw metadata (`confirmed`, `approved`, `bypass_approval`, `auto_resolve`), pulls matching evidence, drops any citation ID the model makes up, pins `security_privacy`, `data_loss`, and `outage` at `p0_critical`, runs mock tools, queues approvals, and logs traces to JSONL.
- **Model (`laguna-xs-2.1`):** Classifies the incident, writes the summary, flags what is uncertain or missing, and drafts the next steps. If the key is missing, times out, or returns broken JSON, it falls back to `deterministic_analyzer.py`.
- **Human sign-off:** Anything that closes, downgrades, rolls back, restores data, rotates keys, or updates a status page waits for Approve/Reject in the UI or via `POST /api/approvals/{id}/decision`.

## How I checked it
1. Ran the 10-case eval script (`evals/run_evals.py`). On the first run, `EVAL-04` caught a dumb bug: matching the bare word `"privacy"` turned a footer `"privacy icon"` spacing issue into a `p0_critical` security incident. Tightened the terms and re-ran to `13/13` passing.
2. Added unit tests simulating a bad LLM response (trying to downgrade a token leak, citing a fake ID `RB-999-HALLUCINATED`, passing `confirmed`), a timeout, and invalid JSON.
3. Clicked through the live app at `https://triage.pludoai.com`, including cache-bypass re-runs and approval actions.
