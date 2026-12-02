const $ = (id) => document.getElementById(id);
const sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

const state = {
  scenarioId: null,
  scenarios: [],
  injection: null,
  run: null,
  plan: null,
  drill: null,
  agentProgress: null,
  busy: false,
};

const scenarioHints = {
  "app-release-regression": ["CPU / 内存增长", "OOM 重启", "调用超时"],
  "rds-slow-query": ["慢 SQL", "连接池", "HTTP 503"],
};

const agentDefinitions = [
  ["master-control-agent", "主控", "任务路由与证据仲裁"],
  ["metrics-agent", "指标 Agent", "CES 指标聚合"],
  ["log-agent", "日志 Agent", "LTS 错误模式"],
  ["topology-agent", "拓扑 Agent", "AOM 失败依赖边"],
  ["change-agent", "变更 Agent", "CTS 发布窗口"],
  ["sop-agent", "SOP Agent", "本地知识检索"],
];

const evidenceDefinitions = [
  ["CES_METRIC", "CES", "指标与时序异常"],
  ["LTS_LOG", "LTS", "错误码与日志样本"],
  ["AOM_TRACE", "AOM", "调用链与失败依赖"],
  ["CTS_CHANGE", "CTS", "变更窗口与版本"],
];

let agentPollTimer = null;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  })[char]);
}

function formatStatus(value) {
  return String(value || "—").replaceAll("_", " ").toUpperCase();
}

function formatPercent(value) {
  return Number.isFinite(Number(value)) ? `${Math.round(Number(value) * 100)}%` : "—";
}

function statusClass(status) {
  if (["resolved", "verified", "executed", "approved", "dry_run_passed", "completed"].includes(status)) {
    return "ok";
  }
  if (["rolled_back", "rejected", "failed", "dry_run_failed", "cancelled", "expired"].includes(status)) {
    return "bad";
  }
  if (["running", "pending_approval", "awaiting_approval", "awaiting_manual_review"].includes(status)) {
    return "warn";
  }
  return "";
}

function setChip(id, value) {
  const element = $(id);
  element.textContent = formatStatus(value);
  element.className = `status-chip ${statusClass(value)}`;
}

async function jsonFetch(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Accept": "application/json",
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  return payload;
}

function setBusy(busy, message = "") {
  state.busy = busy;
  document.querySelectorAll("button").forEach((button) => {
    button.disabled = busy;
  });
  $("busy-indicator").textContent = busy ? "RUNNING" : "IDLE";
  if (message) setNotice(message);
  renderApproval();
}

function setNotice(message, isError = false) {
  $("notice").textContent = message;
  $("notice").className = `notice ${isError ? "error" : ""}`;
}

async function loadHealth() {
  try {
    const health = await jsonFetch("/api/health");
    const healthy = health.status === "healthy";
    const cloudStorage =
      health.runtime.database_driver === "mysql" &&
      health.runtime.cache_driver === "redis";
    $("overall-status").textContent = healthy
      ? (cloudStorage ? "华为云闭环正常" : "本地闭环正常")
      : "部分降级";
    $("pulse").className = `pulse ${healthy ? "healthy" : ""}`;
    $("checked-at").textContent = new Date(health.timestamp).toLocaleString("zh-CN");
    $("environment").textContent =
      `${health.runtime.database_driver.toUpperCase()} + ${health.runtime.cache_driver.toUpperCase()} · MaaS OFF`;
    $("mode-pill").textContent = cloudStorage ? "S0 CLOUD DEMO" : "S0 OFFLINE";
    $("brand-subtitle").textContent = cloudStorage
      ? "YUNMAI / HUAWEI CLOUD DEMO"
      : "YUNMAI / OFFLINE INCIDENT COCKPIT";
    $("control-plane-label").textContent = cloudStorage
      ? "HUAWEI CLOUD CONTROL PLANE"
      : "LOCAL CONTROL PLANE";
    $("deployment-label").textContent = cloudStorage
      ? "云脉 / step 09 / Huawei Cloud Demo"
      : "云脉 / step 05 / S0-offline";
    $("simulation-description").textContent = cloudStorage
      ? "故障、证据和恢复结果为合成数据；业务记录已连接真实 RDS MySQL 与 DCS Redis，恢复动作仍为模拟，未调用 MaaS。"
      : "故障、证据和恢复结果均为本地合成数据；未连接真实云资源，未调用 MaaS。";
    document.title = cloudStorage
      ? "云脉 · S0 华为云演示驾驶舱"
      : "云脉 · S0 离线故障驾驶舱";
  } catch (error) {
    $("overall-status").textContent = "无法连接";
    $("pulse").className = "pulse";
    $("checked-at").textContent = error.message;
  }
}

async function loadScenarios() {
  try {
    const data = await jsonFetch("/api/diagnostics/scenarios");
    state.scenarios = data.items;
    $("scenario-grid").innerHTML = data.items.map((item) => `
      <button class="scenario-card" data-scenario="${escapeHtml(item.id)}" type="button">
        <span class="scenario-index">${escapeHtml(item.severity)} / SIMULATED</span>
        <h3>${escapeHtml(item.title)}</h3>
        <p>${escapeHtml(item.summary)}</p>
        <div class="scenario-tags">
          ${(scenarioHints[item.id] || ["CES", "LTS", "AOM", "CTS"])
            .map((tag) => `<span>${escapeHtml(tag)}</span>`)
            .join("")}
        </div>
        <span class="scenario-service">${escapeHtml(item.service_name)}</span>
      </button>
    `).join("");
    document.querySelectorAll(".scenario-card").forEach((card) => {
      card.addEventListener("click", () => selectScenario(card.dataset.scenario));
    });
    if (data.items.length) selectScenario(data.items[0].id);
  } catch (error) {
    $("scenario-grid").innerHTML = `<div class="empty-state">${escapeHtml(error.message)}</div>`;
  }
}

function selectScenario(scenarioId) {
  if (state.busy) return;
  stopAgentPolling();
  state.scenarioId = scenarioId;
  state.injection = null;
  state.run = null;
  state.plan = null;
  state.drill = null;
  state.agentProgress = null;
  document.querySelectorAll(".scenario-card").forEach((card) => {
    card.classList.toggle("active", card.dataset.scenario === scenarioId);
  });
  renderAll();
  const scenario = state.scenarios.find((item) => item.id === scenarioId);
  setNotice(`已选择「${scenario?.title || scenarioId}」；所有证据均为合成数据。`);
}

function clearView() {
  if (state.busy) return;
  stopAgentPolling();
  state.injection = null;
  state.run = null;
  state.plan = null;
  state.drill = null;
  state.agentProgress = null;
  renderAll();
  setNotice("当前视图已清空；已持久化的历史事件不会被删除。");
}

function renderAll() {
  renderMeta();
  renderStages();
  renderAgents();
  renderEvidence();
  renderDiagnosis();
  renderPlan();
  renderApproval();
  renderRecovery();
  renderTimeline();
}

function renderMeta() {
  const scenario = state.scenarios.find((item) => item.id === state.scenarioId);
  $("metric-scenario").textContent = scenario?.service_name || "等待选择";
  $("metric-evidence").textContent = state.run
    ? `${state.run.evidence?.length || 0} / 4 READY`
    : state.injection
      ? "INJECTED"
      : "尚未注入";
  $("metric-agents").textContent = state.agentProgress
    ? `${state.agentProgress.progress || 0}% · ${formatStatus(state.agentProgress.status)}`
    : "IDLE";
  $("metric-incident").textContent = state.plan?.incident
    ? formatStatus(state.plan.incident.status)
    : "NO INCIDENT";
}

function renderStages() {
  const drillList = state.plan?.drills || [];
  const stages = {
    injected: Boolean(state.injection),
    diagnosed: Boolean(state.run),
    proposed: Boolean(state.plan),
    approved: state.plan?.approval?.status === "approved",
    dryrun: drillList.some((drill) => drill.dry_run),
    recovered: drillList.some((drill) => !drill.dry_run),
  };
  let reachedActive = false;
  document.querySelectorAll("#stage-track [data-stage]").forEach((element) => {
    const complete = stages[element.dataset.stage];
    element.className = complete ? "done" : (!reachedActive ? "active" : "");
    if (!complete) reachedActive = true;
  });
}

function agentSteps() {
  if (state.agentProgress?.steps?.length) return state.agentProgress.steps;
  const trace = state.plan?.assessment_json?.agent_trace;
  if (trace?.length) {
    return trace.map((item) => ({
      agent_id: item.agent_id,
      role: item.role,
      adapter: item.adapter,
      status: item.status || "completed",
      summary: item.summary || "",
    }));
  }
  return agentDefinitions.map(([agentId, label, description]) => ({
    agent_id: agentId,
    role: label,
    adapter: description,
    status: "queued",
    summary: "",
  }));
}

function renderAgents() {
  const steps = agentSteps();
  const byId = Object.fromEntries(steps.map((step) => [step.agent_id, step]));
  $("agent-grid").innerHTML = agentDefinitions.map(([agentId, label, description], index) => {
    const step = byId[agentId] || {};
    const status = step.status || "queued";
    const summary = step.summary || (status === "queued" ? description : "已返回结构化研判");
    return `
      <article class="agent-node ${escapeHtml(status)}" data-agent="${escapeHtml(agentId)}">
        <span>0${index + 1} · ${escapeHtml(label)}</span>
        <strong>${escapeHtml(summary)}</strong>
        <small>${escapeHtml(step.role || description)} · ${formatStatus(status)}</small>
      </article>
    `;
  }).join("");

  const progress = state.agentProgress?.progress || 0;
  $("agent-progress-bar").style.width = `${Math.max(0, Math.min(100, progress))}%`;
  $("agent-progress").setAttribute("aria-valuenow", String(progress));
  $("agent-progress-label").textContent = state.agentProgress
    ? `${formatStatus(state.agentProgress.status)} · ${progress}%`
    : "等待 Agent 任务";
}

function describeEvidenceMetadata(kind, metadata = {}) {
  if (kind === "CES_METRIC") {
    const metrics = (metadata.correlations || []).slice(0, 3)
      .map((item) => `${item.metric_name}: ${item.incident_max ?? "—"}${item.unit || ""}`);
    return metrics.join(" · ") || `${metadata.record_count || 0} 条聚合记录`;
  }
  if (kind === "LTS_LOG") {
    return (metadata.error_codes || []).join(" · ") || "日志错误模式已聚合";
  }
  if (kind === "AOM_TRACE") {
    return (metadata.failed_operations || []).slice(0, 3).join(" · ") || "错误调用链已关联";
  }
  if (kind === "CTS_CHANGE") {
    return `${metadata.ticket || "变更单"} · ${metadata.operator || "operator"}`;
  }
  return "";
}

function renderEvidence() {
  const evidenceByKind = Object.fromEntries(
    (state.run?.evidence || []).map((item) => [item.kind, item]),
  );
  $("evidence-grid").innerHTML = evidenceDefinitions.map(([kind, label, description]) => {
    const item = evidenceByKind[kind];
    if (!item) {
      return `
        <article class="evidence-card empty" data-kind="${escapeHtml(kind)}">
          <div class="evidence-head"><strong>${escapeHtml(label)}</strong><span>WAITING</span></div>
          <h4>${escapeHtml(description)}</h4>
          <p>等待诊断运行后载入模拟证据。</p>
        </article>
      `;
    }
    return `
      <article class="evidence-card ready" data-kind="${escapeHtml(kind)}">
        <div class="evidence-head"><strong>${escapeHtml(label)}</strong><span>SYNTHETIC</span></div>
        <h4>${escapeHtml(description)}</h4>
        <p>${escapeHtml(item.summary)}</p>
        <div class="evidence-detail">${escapeHtml(describeEvidenceMetadata(kind, item.metadata))}</div>
        <details>
          <summary>查看摘要与校验</summary>
          <time>${escapeHtml(item.observed_at)}</time>
          <code>${escapeHtml(item.checksum_sha256)}</code>
        </details>
      </article>
    `;
  }).join("");
}

function renderDiagnosis() {
  const run = state.run;
  $("confidence").textContent = run ? formatPercent(run.confidence) : "—";
  if (!run) {
    $("diagnosis-content").className = "empty-state";
    $("diagnosis-content").textContent = "运行诊断后显示 Top-3 根因、匹配信号和反证。";
    return;
  }
  $("diagnosis-content").className = "";
  const candidates = run.root_cause_candidates || [];
  const primary = candidates[0];
  $("diagnosis-content").innerHTML = `
    <div class="primary-cause">
      <span class="rank-mark">#${escapeHtml(primary?.rank || 1)}</span>
      <div>
        <small>PRIMARY HYPOTHESIS · SIMULATED</small>
        <h4>${escapeHtml(primary?.title || "根因候选")}</h4>
        <p>${escapeHtml(run.root_cause)}</p>
      </div>
      <strong>${formatPercent(primary?.confidence ?? run.confidence)}</strong>
    </div>
    <div class="candidate-list">
      ${candidates.map((candidate) => `
        <article class="candidate ${candidate.rank === 1 ? "primary" : ""}">
          <div class="candidate-head">
            <span>TOP ${escapeHtml(candidate.rank)}</span>
            <strong>${escapeHtml(candidate.title)}</strong>
            <b>${formatPercent(candidate.confidence)}</b>
          </div>
          <p>${escapeHtml(candidate.hypothesis)}</p>
          <div class="candidate-signals">
            ${(candidate.supporting_signals || []).map((signal) => `<span class="support">+ ${escapeHtml(signal)}</span>`).join("")}
            ${(candidate.contradicting_signals || []).map((signal) => `<span class="contradict">− ${escapeHtml(signal)}</span>`).join("")}
          </div>
        </article>
      `).join("")}
    </div>
    <details class="root-checks">
      <summary>查看根因匹配矩阵</summary>
      <div class="check-grid">
        ${(run.root_cause_checks || []).map((item) => `
          <span class="${item.matched ? "matched" : "missing"}">${item.matched ? "✓" : "×"} ${escapeHtml(item.signal)}</span>
        `).join("")}
      </div>
    </details>
  `;
}

function riskBadge(level) {
  return `<span class="risk-badge ${escapeHtml(level || "low")}">${escapeHtml(String(level || "low").toUpperCase())}</span>`;
}

function renderPlan() {
  const plan = state.plan;
  setChip("plan-status", plan?.status || "no plan");
  if (!plan) {
    $("plan-content").className = "empty-state";
    $("plan-content").textContent = "生成处置后显示建议动作、执行风险和回滚方法。";
    return;
  }
  $("plan-content").className = "";
  const actions = (plan.actions_json || []).map((item) => `
    <li>
      <b>${String(item.sequence).padStart(2, "0")}</b>
      <div>
        <strong>${escapeHtml(item.operation)}</strong>
        <small>${escapeHtml(item.target)} · ${escapeHtml(item.mode)} · ${riskBadge(item.risk_level)}</small>
        <p>${escapeHtml(item.risk)}</p>
      </div>
    </li>
  `).join("");
  const scope = plan.affected_scope_json || {};
  const risks = plan.assessment_json?.risk_assessment || state.run?.remediation_risks || [];
  $("plan-content").innerHTML = `
    <div class="impact-strip">
      <span><small>服务</small><strong>${escapeHtml((scope.services || []).join(" / "))}</strong></span>
      <span><small>爆炸半径</small><strong>${escapeHtml(scope.blast_radius || "—")}</strong></span>
    </div>
    <p class="impact-copy">${escapeHtml(scope.customer_impact)}</p>
    <ol class="action-list">${actions}</ol>
    <div class="risk-list">
      <h4>风险与缓解</h4>
      ${risks.map((risk) => `
        <article class="risk-item">
          ${riskBadge(risk.level)}
          <div>
            <strong>${escapeHtml(risk.title)}</strong>
            <p>${escapeHtml(risk.detail)}</p>
            <small>缓解：${escapeHtml(risk.mitigation)}</small>
          </div>
        </article>
      `).join("")}
    </div>
    <div class="rollback-box">
      <small>ROLLBACK</small>
      <strong>${escapeHtml(plan.rollback_json?.strategy || "—")}</strong>
      <p>${escapeHtml(plan.rollback_json?.snapshot || "")}</p>
    </div>
  `;
}

function renderApproval() {
  const approval = state.plan?.approval;
  const status = approval?.status || (state.plan?.manual_review_required ? "manual_review" : "—");
  setChip("approval-status", status);
  const expiryButton = $("expire-approval");
  expiryButton.hidden = !(approval?.status === "pending" && state.plan?.status === "pending_approval");
  expiryButton.disabled = state.busy;

  if (!approval) {
    $("approval-content").className = "empty-state";
    $("approval-content").textContent = state.plan?.manual_review_required
      ? "Agent 置信度低于门槛，必须先由非申请人复核。"
      : "尚无审批。";
    return;
  }
  $("approval-content").className = "";
  const selfApprovalBlocked = approval.requested_by && approval.approved_by
    ? approval.requested_by !== approval.approved_by
    : null;
  $("approval-content").innerHTML = `
    <div class="sod-diagram">
      <div><small>APPLICANT</small><strong>${escapeHtml(approval.requested_by)}</strong></div>
      <span>≠</span>
      <div><small>APPROVER</small><strong>${escapeHtml(approval.approved_by || "等待独立审批")}</strong></div>
      <span>≠</span>
      <div><small>OPERATOR</small><strong>${escapeHtml($("operator").value || "recovery-operator")}</strong></div>
    </div>
    <div class="approval-facts">
      <span><small>状态</small><strong>${formatStatus(approval.status)}</strong></span>
      <span><small>变更单</small><strong>${escapeHtml(approval.change_ticket)}</strong></span>
      <span><small>有效期至</small><strong>${escapeHtml(approval.expires_at)}</strong></span>
    </div>
    <p class="approval-note">${escapeHtml(approval.decision_note || "离线模拟恢复；真实资源门禁关闭。")}</p>
    ${selfApprovalBlocked === false
      ? '<p class="inline-warning">检测到申请人等同审批人，服务端应拒绝此操作。</p>'
      : '<p class="inline-safe">职责分离约束由后端再次校验，前端不能绕过。</p>'}
  `;
}

function renderRecovery() {
  const drill = state.drill || state.plan?.drills?.at(-1);
  setChip("drill-status", drill?.status || "no drill");
  if (!drill) {
    $("recovery-content").className = "empty-state";
    $("recovery-content").textContent = "执行 dry-run 或模拟恢复后显示验证矩阵。";
    return;
  }
  $("recovery-content").className = "";
  const values = drill.synthetic_metrics_json?.checks?.[0]?.values || {};
  const metrics = Object.entries(values).slice(0, 6).map(([name, value]) => `
    <div class="metric"><small>${escapeHtml(name)}</small><strong>${escapeHtml(value)}</strong></div>
  `).join("");
  const checks = (drill.verification_json?.details || []).map((item) => `
    <li class="${item.passed ? "pass" : "fail"}">
      <b>${item.passed ? "PASS" : "FAIL"}</b>
      <div>
        <strong>${escapeHtml(item.condition)} ${escapeHtml(item.operator)} ${escapeHtml(item.target)}</strong>
        <small>actual=${escapeHtml(JSON.stringify(item.actual))}</small>
      </div>
    </li>
  `).join("");
  $("recovery-content").innerHTML = `
    <div class="meta-row">
      <span class="tag">${drill.dry_run ? "DRY-RUN · STATE UNCHANGED" : "SIMULATED EXECUTION"}</span>
      <span class="tag">2 checks / 15 min</span>
      <span class="tag">real actions 0</span>
    </div>
    <div class="metric-grid">${metrics}</div>
    <ul class="verification-list">${checks}</ul>
    <div class="verification-proof ${drill.verification_json?.passed ? "pass" : "fail"}">
      <small>INDEPENDENT VERIFIER</small>
      <strong>${escapeHtml(drill.verification_json?.evaluated_by || "—")}</strong>
      <p>${drill.verification_json?.passed
        ? "全部恢复条件通过。"
        : "存在失败条件，已要求恢复演练前模拟快照。"}</p>
      <span>rollback: ${drill.rollback_json?.executed ? "EXECUTED · SIMULATION ONLY" : "NOT REQUIRED"}</span>
    </div>
  `;
}

function describeEvent(event) {
  const payload = event.payload || {};
  if (event.event_type === "incident.transition") {
    return `${payload.from || "?"} → ${payload.to || "?"} · ${payload.reason || ""}`;
  }
  if (event.event_type === "incident.created") return payload.title || "事件建立";
  if (event.event_type === "diagnosis.recorded") return `诊断置信度 ${payload.confidence ?? "—"}`;
  if (event.event_type === "evidence.collected") return `${payload.kind || "evidence"} 证据已固化`;
  if (event.event_type === "approval.requested") return `审批请求 ${payload.action_type || ""}`;
  if (event.event_type.startsWith("approval.")) return `审批 ${event.event_type.split(".")[1]}`;
  if (event.event_type.startsWith("remediation.")) return `处置 ${event.event_type.split(".").at(-1)}`;
  if (event.event_type === "recovery.verified") return "独立验证通过";
  return JSON.stringify(payload).slice(0, 180);
}

function timelineClass(event) {
  if (event.event_type.includes("expired") || event.event_type.includes("rejected")) return "bad";
  if (event.event_type.includes("approved") || event.event_type.includes("verified")) return "ok";
  return "";
}

function renderTimeline() {
  const incident = state.plan?.incident;
  $("incident-ref").textContent = incident
    ? `${incident.incident_code} · ${formatStatus(incident.status)}`
    : "INCIDENT —";
  if (!incident) {
    $("timeline").className = "timeline panel";
    $("timeline").innerHTML = '<div class="empty-state">事件建立后显示状态转换、审批、演练和验证事件。</div>';
    return;
  }
  $("timeline").innerHTML = (incident.events || []).map((event, index) => `
    <article class="timeline-item ${timelineClass(event)}">
      <span class="timeline-dot">${String(index + 1).padStart(2, "0")}</span>
      <time>${escapeHtml(event.created_at)}</time>
      <div class="timeline-body">
        <strong>${escapeHtml(event.event_type)}</strong>
        <span>${escapeHtml(event.actor_id)}</span>
        <p>${escapeHtml(describeEvent(event))}</p>
      </div>
    </article>
  `).join("");
}

function stopAgentPolling() {
  if (agentPollTimer) {
    clearInterval(agentPollTimer);
    agentPollTimer = null;
  }
}

function startAgentPolling(runId) {
  stopAgentPolling();
  const poll = async () => {
    try {
      const progress = await jsonFetch(`/api/agents/runs/${runId}`);
      if (progress.steps?.length) {
        state.agentProgress = progress;
        renderAgents();
        renderMeta();
      }
    } catch {
      // The final remediation response remains authoritative if polling races startup.
    }
  };
  poll();
  agentPollTimer = setInterval(poll, 120);
}

async function revealAgentTrace(progress) {
  const steps = progress.steps || [];
  if (!steps.length) return;
  for (let index = 0; index < steps.length; index += 1) {
    const visible = steps.slice(0, index + 1).map((step, itemIndex) => ({
      ...step,
      status: itemIndex === index ? "running" : "completed",
    }));
    state.agentProgress = {
      ...progress,
      status: "running",
      progress: Math.round(((index + 0.5) / steps.length) * 100),
      steps: visible,
    };
    renderAgents();
    renderMeta();
    await sleep(90);
  }
  state.agentProgress = progress;
  renderAgents();
  renderMeta();
}

async function injectFault() {
  if (!state.scenarioId) throw new Error("请先选择故障场景。");
  const injectionId = `UI-SIM-${state.scenarioId.toUpperCase()}-${Date.now()}`;
  state.injection = await jsonFetch("/api/simulations/inject", {
    method: "POST",
    body: JSON.stringify({
      scenario_id: state.scenarioId,
      injection_id: injectionId,
      reset_first: true,
    }),
  });
  state.run = null;
  state.plan = null;
  state.drill = null;
  state.agentProgress = null;
  renderAll();
  setNotice(
    `已注入模拟故障：清洗后 ${state.injection.data_quality.clean_count} 条记录，` +
    `丢弃 ${state.injection.data_quality.dropped_count} 条异常/重复样本，费用 ¥0。`,
  );
}

async function diagnose() {
  if (!state.injection) throw new Error("请先注入模拟故障。");
  state.run = await jsonFetch("/api/diagnostics/runs", {
    method: "POST",
    body: JSON.stringify({
      scenario_id: state.scenarioId,
      injection_id: state.injection.injection_id,
      actor_id: "offline-diagnostic-engine",
    }),
  });
  renderAll();
  setNotice(
    `诊断完成：置信度 ${formatPercent(state.run.confidence)}，` +
    `${state.run.evidence.length} 类证据已持久化，Top-3 根因已生成。`,
  );
}

async function propose() {
  if (!state.run) throw new Error("请先完成诊断。");
  state.agentProgress = null;
  startAgentPolling(state.run.run_id);
  state.plan = await jsonFetch("/api/remediations", {
    method: "POST",
    body: JSON.stringify({
      run_id: state.run.run_id,
      actor_id: $("applicant").value.trim(),
      change_ticket: $("change-ticket").value.trim(),
    }),
  });
  let progress = null;
  try {
    progress = await jsonFetch(`/api/agents/runs/${state.run.run_id}`);
  } catch {
    progress = null;
  }
  stopAgentPolling();
  if (progress?.steps?.length) await revealAgentTrace(progress);
  renderAll();
  setNotice(
    state.plan.manual_review_required
      ? "Agent 置信度低于门槛，已转非申请人复核。"
      : "六节点 Agent 轨迹已完成，处置方案和独立审批请求已生成。",
  );
}

async function approve() {
  if (!state.plan) throw new Error("请先生成处置方案。");
  if (state.plan.status === "awaiting_manual_review") {
    state.plan = await jsonFetch(`/api/remediations/${state.plan.id}/review`, {
      method: "POST",
      body: JSON.stringify({
        reviewer_id: "independent-manual-reviewer",
        decision: "confirmed",
        change_ticket: $("change-ticket").value.trim(),
        note: "非申请人完成独立证据复核",
      }),
    });
  }
  if (state.plan.approval?.status === "pending") {
    const result = await jsonFetch(`/api/approvals/${state.plan.approval_id}/decision`, {
      method: "POST",
      body: JSON.stringify({
        decision: "approved",
        approved_by: $("approver").value.trim(),
        note: "批准仅限本地模拟恢复演练",
      }),
    });
    state.plan = result.plan;
  }
  renderAll();
  setNotice("独立审批已通过；申请人、审批人与执行人的职责分离由后端强制校验。");
}

async function expireApproval() {
  if (!state.plan) return;
  setBusy(true, "正在模拟审批过期，不接触任何真实审批系统…");
  try {
    state.plan = await jsonFetch(`/api/remediations/${state.plan.id}/simulate-expiry`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    renderAll();
    setNotice("审批已过期且事件已取消；dry-run 与恢复执行均被后端拒绝。");
  } catch (error) {
    setNotice(error.message, true);
  } finally {
    setBusy(false);
    renderAll();
  }
}

async function runDrill(dryRun) {
  if (!state.plan) throw new Error("请先生成并审批处置方案。");
  const key = `${dryRun ? "DRY" : "RUN"}-${state.plan.id}-${Date.now()}`;
  state.drill = await jsonFetch("/api/recovery-drills", {
    method: "POST",
    body: JSON.stringify({
      plan_id: state.plan.id,
      operator_id: $("operator").value.trim(),
      idempotency_key: key,
      dry_run: dryRun,
      verification_profile: $("verification-profile").value,
    }),
  });
  state.plan = await jsonFetch(`/api/remediations/${state.plan.id}`);
  renderAll();
  const passed = state.drill.verification_json?.passed;
  setNotice(
    dryRun
      ? `Dry-run ${passed ? "通过" : "失败"}；模拟状态未改变。`
      : passed
        ? "模拟恢复完成，独立验证全部通过，事件已 resolved。"
        : "独立验证失败，已恢复演练前模拟快照，事件已 rolled_back。",
  );
}

async function runAll() {
  setNotice("01 / 正在注入合成故障与 CES、LTS、AOM、CTS 证据…");
  await injectFault();
  setNotice("02 / 正在清洗、去重并关联四类证据…");
  await diagnose();
  setNotice("03 / 正在运行主控与五类专家 Agent…");
  await propose();
  setNotice("04 / 正在执行独立审批与职责分离校验…");
  await approve();
  setNotice("05 / 正在执行恢复 dry-run…");
  await runDrill(true);
  setNotice("06 / 正在执行模拟恢复和独立验证…");
  await runDrill(false);
}

async function executeAction(action) {
  if (state.busy) return;
  const labels = {
    inject: "正在注入离线故障…",
    diagnose: "正在关联四类合成证据…",
    propose: "正在运行六节点离线 Agent…",
    approve: "正在执行独立审批…",
    "dry-run": "正在执行 dry-run…",
    execute: "正在执行模拟恢复与独立验证…",
  };
  setBusy(true, labels[action]);
  try {
    if (action === "inject") await injectFault();
    if (action === "diagnose") await diagnose();
    if (action === "propose") await propose();
    if (action === "approve") await approve();
    if (action === "dry-run") await runDrill(true);
    if (action === "execute") await runDrill(false);
  } catch (error) {
    setNotice(error.message, true);
  } finally {
    setBusy(false);
    renderAll();
  }
}

document.querySelectorAll("[data-action]").forEach((button) => {
  button.addEventListener("click", () => executeAction(button.dataset.action));
});

$("run-all").addEventListener("click", async () => {
  if (state.busy) return;
  setBusy(true, "正在自动完成完整演示…");
  try {
    await runAll();
  } catch (error) {
    setNotice(error.message, true);
  } finally {
    setBusy(false);
    renderAll();
  }
});

$("expire-approval").addEventListener("click", expireApproval);
$("clear-view").addEventListener("click", clearView);

loadHealth();
loadScenarios();
renderAll();
setInterval(loadHealth, 15000);
