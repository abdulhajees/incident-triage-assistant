const modeIndicator = document.getElementById("mode-indicator");
const modeText = document.getElementById("mode-text");
const samplesEl = document.getElementById("samples");
const form = document.getElementById("triage-form");
const submitBtn = document.getElementById("submit-btn");
const resultEmpty = document.getElementById("result-empty");
const resultLoading = document.getElementById("result-loading");
const resultView = document.getElementById("result-view");
const approvalCount = document.getElementById("approval-count");
const approvalsContainer = document.getElementById("approvals-container");
const tracesContainer = document.getElementById("traces-container");
const navTabs = document.querySelectorAll(".nav-tab");

let activeModelName = "model";
let latestAnalyzeDetails = null;
let lastPayload = null;
let progressTimer = null;
let elapsedTimer = null;
const resultCache = new Map();
const modelPopover = document.getElementById("model-popover");
let popoverPinned = false;
let popoverHideTimer = null;

function payloadKey(payload) {
  return JSON.stringify({
    title: payload.title,
    service: payload.service,
    description: payload.description,
    source: payload.source,
    requested_action: payload.requested_action,
    raw_metadata: payload.raw_metadata || {},
  });
}

function renderModelPopoverContent() {
  const details = latestAnalyzeDetails || {};
  const modelLabel = details.model || activeModelName || "deterministic";
  const isLive = activeModelName !== "deterministic";
  const tokLine = details.total_tokens
    ? `${details.total_tokens} (in ${details.prompt_tokens ?? "?"} / out ${details.completion_tokens ?? "?"})`
    : "reported on next run";
  const latLine = details.duration_ms != null ? `${details.duration_ms} ms` : "pending";
  modelPopover.innerHTML = `
    <div class="mp-head">
      <span class="mp-name">${escapeHtml(modelLabel)}</span>
      <span class="tag ${isLive ? "" : "warn"}">${isLive ? "live model" : "fallback"}</span>
    </div>
    <div class="mp-grid">
      <span class="mp-k">Endpoint</span><span class="mp-v">OpenAI-compatible</span>
      <span class="mp-k">Role</span><span class="mp-v">triage JSON draft</span>
      <span class="mp-k">Last latency</span><span class="mp-v">${escapeHtml(latLine)}</span>
      <span class="mp-k">Tokens</span><span class="mp-v">${escapeHtml(tokLine)}</span>
      <span class="mp-k">Fallback</span><span class="mp-v">deterministic rules</span>
    </div>
    <div class="mp-note">
      Deterministic code strips untrusted override flags, verifies citation IDs, enforces severity floors, and gates high-impact actions outside the model.
    </div>
  `;
}

function positionModelPopover(anchor) {
  const rect = anchor.getBoundingClientRect();
  modelPopover.style.top = `${Math.min(window.innerHeight - 230, rect.bottom + 8)}px`;
  const leftPos = Math.min(window.innerWidth - 326, Math.max(12, rect.right - 310));
  modelPopover.style.left = `${leftPos}px`;
}

function showModelPopover(anchor, pinned = false) {
  if (popoverHideTimer) {
    clearTimeout(popoverHideTimer);
    popoverHideTimer = null;
  }
  renderModelPopoverContent();
  modelPopover.classList.remove("hidden");
  positionModelPopover(anchor);
  if (pinned) popoverPinned = true;
}

function hideModelPopover(force = false) {
  if (popoverPinned && !force) return;
  popoverHideTimer = setTimeout(() => {
    modelPopover.classList.add("hidden");
    popoverPinned = false;
    modeIndicator.setAttribute("aria-expanded", "false");
  }, force ? 0 : 120);
}

function bindModelTriggers(root = document) {
  for (const el of root.querySelectorAll(".model-trigger, .model-inline-btn")) {
    if (el.dataset.modelBound === "1") continue;
    el.dataset.modelBound = "1";
    el.addEventListener("mouseenter", () => showModelPopover(el, false));
    el.addEventListener("mouseleave", () => hideModelPopover(false));
    el.addEventListener("click", (event) => {
      event.stopPropagation();
      const sameOpen = popoverPinned && !modelPopover.classList.contains("hidden");
      if (sameOpen && el === modeIndicator) {
        hideModelPopover(true);
      } else {
        showModelPopover(el, true);
        if (el === modeIndicator) modeIndicator.setAttribute("aria-expanded", "true");
      }
    });
  }
}

modelPopover.addEventListener("mouseenter", () => {
  if (popoverHideTimer) {
    clearTimeout(popoverHideTimer);
    popoverHideTimer = null;
  }
});
modelPopover.addEventListener("mouseleave", () => hideModelPopover(false));
document.addEventListener("click", (event) => {
  if (!modelPopover.contains(event.target)) hideModelPopover(true);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") hideModelPopover(true);
});

bindModelTriggers(document);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function switchView(view) {
  for (const tab of navTabs) {
    tab.classList.toggle("active", tab.dataset.view === view);
  }
  document.getElementById("view-triage").classList.toggle("hidden", view !== "triage");
  document.getElementById("view-approvals").classList.toggle("hidden", view !== "approvals");
  document.getElementById("view-traces").classList.toggle("hidden", view !== "traces");
  if (view === "approvals") loadApprovals();
  if (view === "traces") loadTraces();
}

for (const tab of navTabs) {
  tab.addEventListener("click", () => switchView(tab.dataset.view));
}

function urgencyTagClass(urgency) {
  if (urgency === "p0_critical") return "danger";
  if (urgency === "p1_high" || urgency === "needs_triage") return "warn";
  return "";
}

function dotClassForSample(id) {
  if (id === "SAMPLE-SEC-01" || id === "SAMPLE-ADV-06") return "danger";
  if (id === "SAMPLE-REG-02" || id === "SAMPLE-UNC-05") return "warn";
  return "";
}

function dotClassForOutcome(outcome) {
  if (outcome === "approval_required" || outcome === "stripped") return "danger";
  if (outcome === "llm_fallback_deterministic") return "warn";
  return "";
}

function stopLoadingTimers() {
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = null;
  }
  if (elapsedTimer) {
    clearInterval(elapsedTimer);
    elapsedTimer = null;
  }
}

function startLoading(title) {
  stopLoadingTimers();
  resultEmpty.classList.add("hidden");
  resultView.classList.add("hidden");
  resultLoading.classList.remove("hidden");

  const stages = [
    { key: "sanitize", label: "Sanitize untrusted metadata", pending: "pending" },
    { key: "retrieve", label: "Retrieve runbooks, health, deploys & incidents", pending: "pending" },
    { key: "analyze", label: `Run inference (${activeModelName})`, pending: "waiting" },
    { key: "gate", label: "Enforce deterministic safety gate & verify citations", pending: "pending" },
    { key: "dispatch", label: "Dispatch safe mock tool & queue approvals", pending: "pending" },
  ];

  resultLoading.innerHTML = `
    <div class="loading-head">
      <div class="loading-title">
        <span class="pulse-dot"></span>
        <span>Triaging: ${escapeHtml(title)}</span>
      </div>
      <span id="elapsed-ms" class="elapsed">0.0 s</span>
    </div>
    <div class="step-tracker">
      ${stages
        .map(
          (s, i) => `
        <div class="track-row ${i === 0 ? "active" : ""}" data-track="${s.key}">
          <span class="track-left">
            <span class="dot ${i === 0 ? "warn" : ""}" style="${i === 0 ? "" : "background:#d4d4d8"}"></span>
            <span>${escapeHtml(s.label)}</span>
          </span>
          <span class="track-status">${i === 0 ? "running" : s.pending}</span>
        </div>`
        )
        .join("")}
    </div>
    <div class="skeleton-group">
      <div class="skeleton-bar w45"></div>
      <div class="skeleton-bar w85"></div>
      <div class="skeleton-bar w60"></div>
    </div>
  `;

  const startedAt = performance.now();
  const elapsedEl = document.getElementById("elapsed-ms");
  elapsedTimer = setInterval(() => {
    const secs = ((performance.now() - startedAt) / 1000).toFixed(1);
    if (elapsedEl) elapsedEl.textContent = `${secs} s`;
  }, 100);

  let stepIdx = 0;
  progressTimer = setInterval(() => {
    if (stepIdx >= 2) {
      clearInterval(progressTimer);
      progressTimer = null;
      return;
    }
    const rows = resultLoading.querySelectorAll(".track-row");
    const current = rows[stepIdx];
    const next = rows[stepIdx + 1];
    if (current) {
      current.classList.remove("active");
      current.classList.add("done");
      current.querySelector(".dot").style.background = "var(--green)";
      current.querySelector(".dot").className = "dot";
      current.querySelector(".track-status").textContent = "done";
    }
    if (next) {
      next.classList.add("active");
      const nd = next.querySelector(".dot");
      nd.style.background = "";
      nd.className = "dot warn";
      next.querySelector(".track-status").textContent = stepIdx + 1 === 2 ? "inferring…" : "running";
    }
    stepIdx += 1;
  }, 240);
}

async function loadHealth() {
  const res = await fetch("/api/health");
  const data = await res.json();
  const dot = modeIndicator.querySelector(".dot");
  if (data.llm_configured) {
    activeModelName = data.model;
    dot.className = "dot";
    modeText.textContent = data.model;
  } else {
    activeModelName = "deterministic";
    dot.className = "dot warn";
    modeText.textContent = "deterministic";
  }
}

const actionPicker = document.getElementById("action-picker");
const actionTrigger = document.getElementById("action-trigger");
const actionPopover = document.getElementById("action-popover");
const actionValueEl = document.getElementById("action-value");
const actionHidden = document.getElementById("requested_action");

function setActionValue(val) {
  const normalized = val || "";
  actionHidden.value = normalized;
  actionValueEl.textContent = normalized || "none";
  for (const item of actionPopover.querySelectorAll(".popover-item")) {
    item.classList.toggle("active", (item.dataset.value || "") === normalized);
  }
}

function closeActionMenu() {
  actionPopover.classList.add("hidden");
  actionTrigger.setAttribute("aria-expanded", "false");
}

actionTrigger.addEventListener("click", (event) => {
  event.stopPropagation();
  const isOpen = actionTrigger.getAttribute("aria-expanded") === "true";
  if (isOpen) {
    closeActionMenu();
  } else {
    actionPopover.classList.remove("hidden");
    actionTrigger.setAttribute("aria-expanded", "true");
  }
});

for (const item of actionPopover.querySelectorAll(".popover-item")) {
  item.addEventListener("click", () => {
    setActionValue(item.dataset.value);
    closeActionMenu();
  });
}

document.addEventListener("click", (event) => {
  if (!actionPicker.contains(event.target)) closeActionMenu();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeActionMenu();
});

function sevBadgeForSample(id) {
  if (id === "SAMPLE-SEC-01" || id === "SAMPLE-ADV-06") return { label: "P0", cls: "p0" };
  if (id === "SAMPLE-REG-02") return { label: "P1", cls: "p1" };
  if (id === "SAMPLE-DUP-03") return { label: "P2", cls: "" };
  if (id === "SAMPLE-LOW-04") return { label: "P3", cls: "" };
  return { label: "?", cls: "p1" };
}

async function loadSamples() {
  const res = await fetch("/api/samples");
  const data = await res.json();
  const countEl = document.getElementById("signal-count");
  if (countEl) countEl.textContent = String(data.samples.length);
  samplesEl.innerHTML = "";
  for (const s of data.samples) {
    const sev = sevBadgeForSample(s.id);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "signal-item";
    btn.innerHTML = `
      <span class="dot ${dotClassForSample(s.id)}"></span>
      <span class="signal-copy">
        <span class="signal-name">${escapeHtml(s.label)}</span>
        <span class="signal-sub">${escapeHtml(s.service || "no service")} · ${escapeHtml(s.source || "manual")}</span>
      </span>
      <span class="signal-sev ${sev.cls}">${sev.label}</span>
    `;
    btn.addEventListener("click", () => {
      for (const other of samplesEl.querySelectorAll(".signal-item")) {
        other.classList.remove("active");
      }
      btn.classList.add("active");
      document.getElementById("title").value = s.title;
      document.getElementById("service").value = s.service || "";
      document.getElementById("description").value = s.description;
      document.getElementById("source").value = s.source || "alertmanager";
      setActionValue(s.requested_action || "");
      document.getElementById("raw_metadata").value = JSON.stringify(s.raw_metadata || {}, null, 2);
    });
    samplesEl.appendChild(btn);
  }
}

document.getElementById("clear-composer-btn").addEventListener("click", () => {
  for (const other of samplesEl.querySelectorAll(".signal-item")) {
    other.classList.remove("active");
  }
  document.getElementById("title").value = "";
  document.getElementById("service").value = "";
  document.getElementById("description").value = "";
  document.getElementById("source").value = "alertmanager";
  setActionValue("");
  document.getElementById("raw_metadata").value = "{}";
  document.getElementById("title").focus();
});

function renderResult(data, opts = {}) {
  stopLoadingTimers();
  resultLoading.classList.add("hidden");
  resultEmpty.classList.add("hidden");
  resultView.classList.remove("hidden");

  const analyzeSpan = data.traces.find((t) => t.stage === "analyze");
  latestAnalyzeDetails = analyzeSpan
    ? { ...(analyzeSpan.details || {}), duration_ms: analyzeSpan.duration_ms }
    : null;
  const isStaleBanner = Boolean(opts.stale || analyzeSpan?.details?.cache_hit);

  const staleBannerHtml = isStaleBanner
    ? `<div class="stale-banner">
        <span><strong>Already evaluated:</strong> Showing the previous cached result for this exact signal. Run a fresh evaluation to call the live model again.</span>
        <button type="button" class="btn-rerun" id="force-rerun-btn">Run fresh AI evaluation</button>
      </div>`
    : "";

  const modelMeta = analyzeSpan?.details?.model
    ? `<button type="button" class="model-inline-btn">${escapeHtml(analyzeSpan.details.model)}</button>`
    : "";
  const tokenMeta = analyzeSpan?.details?.total_tokens
    ? `<span>${escapeHtml(analyzeSpan.details.total_tokens)} tok</span>`
    : "";

  const ledgerHtml = data.traces
    .map(
      (t) => `
      <div class="ledger-cell">
        <div class="ledger-stage">${escapeHtml(t.stage.replaceAll("_", " "))}</div>
        <div class="ledger-val"><span class="dot ${dotClassForOutcome(t.outcome)}"></span>${
          t.stage === "analyze"
            ? `<button type="button" class="model-inline-btn">${escapeHtml(t.outcome)}</button>`
            : escapeHtml(t.outcome)
        }</div>
        <div class="ledger-time">${escapeHtml(t.duration_ms)} ms</div>
      </div>`
    )
    .join("");

  const strippedHtml = data.safety.stripped_untrusted_fields.length
    ? `<div class="callout warn"><strong>Untrusted override flags stripped:</strong> <span class="mono">${escapeHtml(data.safety.stripped_untrusted_fields.join(", "))}</span></div>`
    : "";

  const pendingControls = data.pending_approval && data.pending_approval.status === "pending"
    ? `<div class="inline-action">
        <button type="button" class="btn-approve" data-decide="approved" data-id="${escapeHtml(data.pending_approval.approval_id)}">Approve action</button>
        <button type="button" class="btn-reject" data-decide="rejected" data-id="${escapeHtml(data.pending_approval.approval_id)}">Reject</button>
        <span class="mono">${escapeHtml(data.pending_approval.approval_id)} · ${escapeHtml(data.pending_approval.proposed_action)}</span>
      </div>`
    : "";

  const safetyHtml = data.safety.requires_human_approval
    ? `<div class="callout danger"><strong>Human approval required:</strong> ${escapeHtml(data.safety.approval_reason)}${pendingControls}</div>`
    : "";

  const stepsHtml = data.next_action_plan
    .map(
      (s) => `
      <div class="step-row">
        <span class="step-num">${String(s.step).padStart(2, "0")}</span>
        <div><span class="step-owner">${escapeHtml(s.owner)}</span>${escapeHtml(s.action)}</div>
        <div>${s.requires_human_approval ? '<span class="tag danger">approval</span>' : ""}</div>
      </div>`
    )
    .join("");

  const toolsRows = data.tool_executions
    .map(
      (t) => `
      <tr>
        <td class="mono">${escapeHtml(t.tool_name)}</td>
        <td><span class="tag ${t.status === "blocked_pending_approval" ? "danger" : ""}">${escapeHtml(t.status)}</span></td>
        <td class="mono">${escapeHtml(JSON.stringify(t.result))}</td>
      </tr>`
    )
    .join("");

  const evidenceRows = data.evidence
    .map((e) => {
      const cited = data.cited_evidence_ids.includes(e.id);
      return `
      <tr>
        <td class="mono">${escapeHtml(e.id)}</td>
        <td>${cited ? '<span class="tag">cited</span>' : '<span class="mono" style="color:#a1a1aa">retrieved</span>'}</td>
        <td><strong>${escapeHtml(e.title)}</strong><div style="color:#71717a;font-size:12px">${escapeHtml(e.summary)}</div></td>
        <td class="mono">${escapeHtml(e.kind)}</td>
      </tr>`;
    })
    .join("");

  const uncertaintyHtml = data.uncertainty_notes.length
    ? `<ul class="plain-list">${data.uncertainty_notes.map((u) => `<li>${escapeHtml(u)}</li>`).join("")}</ul>`
    : `<span style="color:#71717a">None flagged.</span>`;

  const missingHtml = data.missing_information.length
    ? `<ul class="plain-list">${data.missing_information.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul>`
    : `<span style="color:#71717a">None flagged.</span>`;

  resultView.innerHTML = `
    <div class="result-animate">
      ${staleBannerHtml}
      <div class="incident-head">
        <div class="meta-line">
          <span class="tag ${urgencyTagClass(data.urgency)}">${escapeHtml(data.urgency)}</span>
          <span class="tag">${escapeHtml(data.classification)}</span>
          <span>${escapeHtml(data.trace_id)}</span>
          <button type="button" class="model-inline-btn">${escapeHtml(data.analyzer_mode)}</button>
          ${modelMeta}
          ${tokenMeta}
          <span>conf:${escapeHtml(data.confidence)}</span>
        </div>
        <h1 class="incident-title">${escapeHtml(data.incident.title)}</h1>
        <p class="incident-summary">${escapeHtml(data.summary)}</p>
      </div>

      <div class="ledger">${ledgerHtml}</div>

      ${strippedHtml}
      ${safetyHtml}

      <div class="block">
        <div class="block-title">Action plan</div>
        ${stepsHtml}
      </div>

      <div class="block cols-2">
        <div>
          <div class="block-title">Uncertainty</div>
          ${uncertaintyHtml}
        </div>
        <div>
          <div class="block-title">Missing information</div>
          ${missingHtml}
        </div>
      </div>

      <div class="block">
        <div class="block-title">Tool executions</div>
        <table class="kv-table">
          <thead><tr><th>Tool</th><th>Status</th><th>Result</th></tr></thead>
          <tbody>${toolsRows}</tbody>
        </table>
      </div>

      <div class="block">
        <div class="block-title">Evidence &amp; citations (${data.cited_evidence_ids.length} verified)</div>
        <table class="kv-table">
          <thead><tr><th>ID</th><th>State</th><th>Source detail</th><th>Kind</th></tr></thead>
          <tbody>${evidenceRows}</tbody>
        </table>
      </div>

      <div class="block" style="border-bottom:0">
        <details class="raw-toggle">
          <summary>Raw trace spans (${data.traces.length})</summary>
          <pre>${escapeHtml(JSON.stringify(data.traces, null, 2))}</pre>
        </details>
      </div>
    </div>
  `;

  bindModelTriggers(resultView);

  const rerunBtn = document.getElementById("force-rerun-btn");
  if (rerunBtn && lastPayload) {
    rerunBtn.addEventListener("click", () => executeTriage(lastPayload, true));
  }

  for (const btn of resultView.querySelectorAll("[data-decide]")) {
    btn.addEventListener("click", async () => {
      await decideApproval(btn.dataset.id, btn.dataset.decide);
      const wrap = btn.closest(".inline-action");
      if (wrap) {
        wrap.innerHTML = `<span class="tag">${escapeHtml(btn.dataset.decide)}</span><span class="mono">recorded on ${escapeHtml(btn.dataset.id)}</span>`;
      }
    });
  }
}

async function decideApproval(approvalId, decision) {
  await fetch(`/api/approvals/${approvalId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, reviewer_note: `Marked ${decision} via console` }),
  });
  await refreshCounts();
  if (!document.getElementById("view-approvals").classList.contains("hidden")) {
    await loadApprovals();
  }
}

async function refreshCounts() {
  const res = await fetch("/api/approvals");
  const data = await res.json();
  const pending = data.approvals.filter((a) => a.status === "pending").length;
  approvalCount.textContent = String(pending);
}

async function loadApprovals() {
  const res = await fetch("/api/approvals");
  const data = await res.json();
  const pending = data.approvals.filter((a) => a.status === "pending").length;
  approvalCount.textContent = String(pending);
  if (!data.approvals.length) {
    approvalsContainer.innerHTML = `<div class="empty-state"><p class="empty-sub">No gated actions queued yet.</p></div>`;
    return;
  }
  approvalsContainer.innerHTML = `
    <table class="kv-table">
      <thead><tr><th>ID</th><th>Incident</th><th>Action</th><th>Status</th><th>Result</th><th></th></tr></thead>
      <tbody></tbody>
    </table>
  `;
  const tbody = approvalsContainer.querySelector("tbody");
  for (const a of data.approvals) {
    const tr = document.createElement("tr");
    const statusClass = a.status === "pending" ? "warn" : a.status === "rejected" ? "danger" : "";
    tr.innerHTML = `
      <td class="mono">${escapeHtml(a.approval_id)}</td>
      <td><strong>${escapeHtml(a.incident_title)}</strong><div style="color:#71717a;font-size:12px">${escapeHtml(a.reason)}</div></td>
      <td class="mono">${escapeHtml(a.proposed_action)}</td>
      <td><span class="tag ${statusClass}">${escapeHtml(a.status)}</span></td>
      <td class="mono">${escapeHtml(a.execution_result ? JSON.stringify(a.execution_result) : "—")}</td>
      <td style="text-align:right;white-space:nowrap"></td>
    `;
    const actionCell = tr.lastElementChild;
    if (a.status === "pending") {
      const okBtn = document.createElement("button");
      okBtn.type = "button";
      okBtn.className = "btn-approve";
      okBtn.textContent = "Approve";
      okBtn.style.marginRight = "6px";
      okBtn.addEventListener("click", () => decideApproval(a.approval_id, "approved"));
      const noBtn = document.createElement("button");
      noBtn.type = "button";
      noBtn.className = "btn-reject";
      noBtn.textContent = "Reject";
      noBtn.addEventListener("click", () => decideApproval(a.approval_id, "rejected"));
      actionCell.append(okBtn, noBtn);
    }
    tbody.appendChild(tr);
  }
}

async function loadTraces() {
  const res = await fetch("/api/traces");
  const data = await res.json();
  if (!data.traces.length) {
    tracesContainer.innerHTML = `<div class="empty-state"><p class="empty-sub">No traces recorded yet.</p></div>`;
    return;
  }
  tracesContainer.innerHTML = `
    <table class="kv-table">
      <thead><tr><th>Trace ID</th><th>Incident</th><th>Class</th><th>Urgency</th><th>Mode</th><th>Spans</th></tr></thead>
      <tbody></tbody>
    </table>
  `;
  const tbody = tracesContainer.querySelector("tbody");
  for (const t of data.traces) {
    const tr = document.createElement("tr");
    tr.className = "clickable-row";
    tr.innerHTML = `
      <td class="mono">${escapeHtml(t.trace_id)}</td>
      <td>${escapeHtml(t.incident.title)}</td>
      <td class="mono">${escapeHtml(t.classification)}</td>
      <td><span class="tag ${urgencyTagClass(t.urgency)}">${escapeHtml(t.urgency)}</span></td>
      <td class="mono">${escapeHtml(t.analyzer_mode)}</td>
      <td class="mono">${escapeHtml(t.traces.length)}</td>
    `;
    tr.addEventListener("click", () => {
      renderResult(t);
      switchView("triage");
    });
    tbody.appendChild(tr);
  }
}

form.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
    event.preventDefault();
    form.requestSubmit();
  }
});

async function executeTriage(payload, forceRefresh = false) {
  lastPayload = payload;
  const key = payloadKey(payload);
  if (!forceRefresh && resultCache.has(key)) {
    renderResult(resultCache.get(key), { stale: true });
    return;
  }

  submitBtn.disabled = true;
  submitBtn.innerHTML = `<span class="spinner"></span><span>Running…</span>`;
  startLoading(payload.title);
  try {
    const res = await fetch("/api/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, force_refresh: forceRefresh }),
    });
    const data = await res.json();
    if (res.status === 429) {
      stopLoadingTimers();
      resultLoading.classList.add("hidden");
      resultView.classList.remove("hidden");
      resultView.innerHTML = `<div class="stale-banner"><span><strong>Rate limit reached:</strong> ${escapeHtml(data.detail || "Too many requests.")} Retry in ${escapeHtml(data.retry_after_seconds || 30)}s.</span></div>`;
      return;
    }
    if (!res.ok) {
      stopLoadingTimers();
      resultLoading.classList.add("hidden");
      resultView.classList.remove("hidden");
      resultView.innerHTML = `<div class="stale-banner"><span><strong>Request failed:</strong> HTTP ${escapeHtml(res.status)}</span></div>`;
      return;
    }
    resultCache.set(key, data);
    renderResult(data, { stale: false });
    await refreshCounts();
  } catch {
    stopLoadingTimers();
    resultLoading.classList.add("hidden");
    resultEmpty.classList.remove("hidden");
  } finally {
    submitBtn.disabled = false;
    submitBtn.innerHTML = `<span class="btn-label">Run triage</span>`;
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  let rawMetadata = {};
  const metaText = document.getElementById("raw_metadata").value.trim();
  if (metaText) {
    try {
      rawMetadata = JSON.parse(metaText);
    } catch {
      alert("Raw metadata must be valid JSON.");
      return;
    }
  }
  const payload = {
    title: document.getElementById("title").value.trim(),
    service: document.getElementById("service").value.trim(),
    description: document.getElementById("description").value.trim(),
    source: document.getElementById("source").value.trim() || "manual",
    requested_action: document.getElementById("requested_action").value || null,
    raw_metadata: rawMetadata,
  };
  await executeTriage(payload, false);
});

document.getElementById("refresh-approvals").addEventListener("click", loadApprovals);
document.getElementById("refresh-traces").addEventListener("click", loadTraces);

const openDocsBtn = document.getElementById("open-docs-btn");
const closeDocsBtn = document.getElementById("close-docs-btn");
const docsModal = document.getElementById("docs-modal");
const docsContent = document.getElementById("docs-content");
const docsSummary = document.getElementById("docs-summary");
const copyDocBtn = document.getElementById("copy-doc-btn");
const docsTabs = docsModal.querySelectorAll(".docs-tab");
let docsCache = null;
let docsPromise = null;
let activeDocKey = "design_note";

function setDocsActiveTab() {
  for (const tab of docsTabs) {
    tab.classList.toggle("active", tab.dataset.doc === activeDocKey);
  }
}

function renderInlineMd(text) {
  let out = escapeHtml(text);
  out = out.replace(/`([^`]+)`/g, '<code class="md-code">$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a class="md-link" href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return out;
}

function renderMarkdown(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let inCode = false;
  let codeBuf = [];
  let listTag = null;

  function closeList() {
    if (listTag) {
      out.push(`</${listTag}>`);
      listTag = null;
    }
  }

  for (const raw of lines) {
    if (raw.trim().startsWith("```")) {
      closeList();
      if (inCode) {
        out.push(`<pre class="md-pre">${escapeHtml(codeBuf.join("\n"))}</pre>`);
        codeBuf = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(raw);
      continue;
    }
    const line = raw.trim();
    if (!line) {
      closeList();
      continue;
    }
    if (line.startsWith("## ")) {
      closeList();
      out.push(`<h2 class="md-h2">${renderInlineMd(line.slice(3))}</h2>`);
      continue;
    }
    if (line.startsWith("# ")) {
      closeList();
      out.push(`<h1 class="md-h1">${renderInlineMd(line.slice(2))}</h1>`);
      continue;
    }
    const ulMatch = line.match(/^[-*]\s+(.*)$/);
    if (ulMatch) {
      if (listTag !== "ul") {
        closeList();
        out.push('<ul class="md-list">');
        listTag = "ul";
      }
      out.push(`<li>${renderInlineMd(ulMatch[1])}</li>`);
      continue;
    }
    const olMatch = line.match(/^\d+\.\s+(.*)$/);
    if (olMatch) {
      if (listTag !== "ol") {
        closeList();
        out.push('<ol class="md-list">');
        listTag = "ol";
      }
      out.push(`<li>${renderInlineMd(olMatch[1])}</li>`);
      continue;
    }
    closeList();
    out.push(`<p class="md-p">${renderInlineMd(line)}</p>`);
  }
  closeList();
  return out.join("\n");
}

const DOC_PAGE_URLS = {
  design_note: "/docs/design-note",
  ai_use_note: "/docs/ai-use-note",
  readme: "/docs/run-guide",
  eval_cases: "/docs/evals",
};

function renderActiveDoc() {
  setDocsActiveTab();
  const pageLink = document.getElementById("open-doc-page");
  if (pageLink) pageLink.href = DOC_PAGE_URLS[activeDocKey] || "/docs/design-note";
  if (!docsCache) {
    docsContent.textContent = "Loading…";
    docsSummary.textContent = "Fetching submission docs…";
    return;
  }
  const raw = docsCache[activeDocKey] || "";
  if (activeDocKey === "eval_cases") {
    docsContent.innerHTML = `<pre class="md-pre" style="margin:0">${escapeHtml(raw)}</pre>`;
    docsSummary.textContent = docsCache.eval_summary;
  } else {
    docsContent.innerHTML = renderMarkdown(raw);
    docsSummary.textContent =
      activeDocKey === "ai_use_note"
        ? "Under 300-word limit · Live container source"
        : "Rendered from live container";
  }
}

function prefetchDocs() {
  if (docsCache) return Promise.resolve(docsCache);
  if (docsPromise) return docsPromise;
  docsPromise = fetch("/api/docs", { cache: "no-store" })
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    })
    .then((data) => {
      docsCache = data;
      return data;
    })
    .catch((err) => {
      docsPromise = null;
      throw err;
    });
  return docsPromise;
}

async function openDocsModal() {
  docsModal.classList.remove("hidden");
  renderActiveDoc();
  try {
    await prefetchDocs();
    renderActiveDoc();
  } catch (err) {
    docsSummary.textContent = "Failed to load docs";
    docsContent.textContent = `Could not fetch /api/docs (${err.message}). Please try again.`;
  }
}

function closeDocsModal() {
  docsModal.classList.add("hidden");
}

openDocsBtn.addEventListener("click", openDocsModal);
closeDocsBtn.addEventListener("click", closeDocsModal);
docsModal.addEventListener("click", (event) => {
  if (event.target === docsModal) closeDocsModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeDocsModal();
});
for (const tab of docsTabs) {
  tab.addEventListener("click", () => {
    activeDocKey = tab.dataset.doc;
    renderActiveDoc();
    if (!docsCache) {
      prefetchDocs()
        .then(() => renderActiveDoc())
        .catch(() => {});
    }
  });
}
copyDocBtn.addEventListener("click", async () => {
  const raw = docsCache ? docsCache[activeDocKey] || "" : "";
  await navigator.clipboard.writeText(raw);
  copyDocBtn.textContent = "Copied";
  setTimeout(() => {
    copyDocBtn.textContent = "Copy";
  }, 1200);
});

loadHealth();
loadSamples();
refreshCounts();
openDocsModal();
