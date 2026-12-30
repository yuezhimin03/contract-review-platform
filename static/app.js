"use strict";
const state = { contracts: [], currentId: null, detail: null, severityFilter: "all" };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SEV = { critical: "严重", high: "高", medium: "中", low: "低" };

function toast(msg) {
  const el = $("toast"); el.textContent = msg; el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2600);
}
function headers(extra = {}) {
  return { "X-User": $("userInput").value || "demo-user", "X-Role": $("roleSelect").value, ...extra };
}
async function api(path, options = {}) {
  const resp = await fetch(path, { ...options, headers: headers(options.headers) });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || `请求失败 ${resp.status}`);
  return data;
}

async function loadHealth() {
  try {
    const h = await api("/api/health");
    $("llmMode").textContent = h.llm_mode === "deepseek" ? "LLM：DeepSeek 已接入" : "LLM：离线 mock（未配置 Key）";
  } catch { $("llmMode").textContent = "服务连接异常"; }
}

async function loadContracts() {
  const { contracts } = await api("/api/contracts");
  state.contracts = contracts;
  renderList();
  if (!state.currentId && contracts.length) selectContract(contracts[0].id);
}
function renderList() {
  const keyword = $("searchInput").value.trim();
  $("contractList").innerHTML = state.contracts
    .filter((c) => !keyword || c.title.includes(keyword))
    .map((c) => `<li data-id="${c.id}" class="${c.id === state.currentId ? "active" : ""}">
      <strong>${esc(c.title)}</strong>
      <div class="meta">${esc(c.contract_type || "未分类")} · ${c.version_count} 个版本 ·
      待处理风险 ${c.open_risks}（高/严重 ${c.high_risks}）</div></li>`).join("")
    || '<li class="empty">暂无合同</li>';
  document.querySelectorAll("#contractList li[data-id]").forEach((li) =>
    li.addEventListener("click", () => selectContract(Number(li.dataset.id))));
}

async function selectContract(id, versionId) {
  state.currentId = id;
  renderList();
  state.detail = await api(`/api/contracts/${id}${versionId ? `?version_id=${versionId}` : ""}`);
  renderDetail();
}

/* 在条款原文中高亮风险证据片段（证据含省略号时取中间核心串匹配） */
function highlight(text, risks) {
  let html = esc(text);
  for (const r of risks) {
    const core = (r.evidence || "").replace(/…/g, "").trim();
    if (core.length < 4) continue;
    const needle = esc(core.slice(0, 40));
    if (html.includes(needle)) html = html.replace(needle, `<mark title="${esc(r.title)}">${needle}</mark>`);
  }
  return html;
}

function riskHtml(r) {
  const statusLabel = { open: "待处理", confirmed: "已确认", dismissed: "已驳回" }[r.status] || r.status;
  return `<div class="risk ${r.severity} ${r.status}">
    <span class="badge ${r.severity}">${SEV[r.severity] || r.severity}</span>
    <strong>${esc(r.title)}</strong> <span class="badge gray">${esc(r.category)}</span>
    <span class="badge gray">${esc(r.source)}</span> <span class="badge open">${statusLabel}</span>
    <div>证据：${esc(r.evidence)}</div>
    <div class="basis">依据：${esc(r.basis)}</div>
    <div>建议：${esc(r.suggestion)}</div>
    <div class="toolbar">
      <button class="small" data-risk="${r.id}" data-action="confirm">确认</button>
      <button class="small" data-risk="${r.id}" data-action="dismiss">驳回</button>
      <button class="small" data-risk="${r.id}" data-action="reopen">重开</button>
      <label>改级 <select data-severity="${r.id}">
        ${Object.keys(SEV).map((s) => `<option value="${s}" ${s === r.severity ? "selected" : ""}>${SEV[s]}</option>`).join("")}
      </select></label>
    </div></div>`;
}

function annotationHtml(a) {
  return `<div class="annotation ${a.parent_id ? "reply" : ""} ${a.status}">
    <div>${esc(a.body)}</div>
    <div class="meta">${esc(a.author)}（${esc(a.role)}）· ${esc(a.created_at)} ·
    ${a.status === "resolved" ? "已解决" : "待处理"}${a.mentions.length ? " · 提及 " + a.mentions.map((m) => "@" + esc(m)).join(" ") : ""}</div>
    <div class="toolbar">
      <button class="small" data-reply="${a.id}" data-clause="${a.clause_idx ?? ""}">回复</button>
      <button class="small" data-resolve="${a.id}" data-status="${a.status === "resolved" ? "open" : "resolved"}">
        ${a.status === "resolved" ? "重开" : "标记解决"}</button>
    </div></div>`;
}

function renderDetail() {
  const d = state.detail, c = d.contract, s = d.summary;
  const versionOptions = d.versions.map((v) =>
    `<option value="${v.id}" ${v.id === d.version.id ? "selected" : ""}>v${v.version_no} ${esc(v.label)}</option>`).join("");
  const risksByClause = {};
  d.risks.filter((r) => state.severityFilter === "all" || r.severity === state.severityFilter)
    .forEach((r) => { (risksByClause[r.clause_idx ?? "global"] ||= []).push(r); });
  const annByClause = {};
  d.annotations.forEach((a) => { (annByClause[a.clause_idx ?? "global"] ||= []).push(a); });

  $("detail").innerHTML = `
    <h2>${esc(c.title)}</h2>
    <p class="hint">${esc(c.contract_type || "")} · 甲方 ${esc(c.party_a || "未填写")} / 乙方 ${esc(c.party_b || "未填写")}
    · 金额检出：${d.entities.amounts_yuan.map((a) => a.toLocaleString() + " 元").join("、") || "无"}</p>
    <div class="stats">
      <div class="stat"><b>${s.health_score}</b><span>健康分（启发式）</span></div>
      <div class="stat"><b>${s.total}</b><span>风险总数</span></div>
      <div class="stat"><b>${s.by_severity.critical + s.by_severity.high}</b><span>严重+高</span></div>
      <div class="stat"><b>${d.clauses.length}</b><span>条款数</span></div>
      <div class="stat"><b>${d.annotations.filter((a) => a.status === "open").length}</b><span>待处理批注</span></div>
    </div>
    <div class="toolbar">
      <label>版本 <select id="versionSelect">${versionOptions}</select></label>
      <button id="reviewBtn" class="primary">重新审查（规则+LLM/mock）</button>
      <button id="exportMd">导出 Markdown 报告</button>
      <button id="exportHtml">导出 HTML 报告</button>
      <button id="deleteBtn">删除合同（owner）</button>
    </div>
    <div class="filters">${["all", "critical", "high", "medium", "low"].map((f) =>
      `<button data-filter="${f}" class="${state.severityFilter === f ? "active" : ""}">${f === "all" ? "全部等级" : SEV[f]}</button>`).join("")}
    </div>
    ${(risksByClause.global || []).length ? `<h3>全文级风险</h3>${risksByClause.global.map(riskHtml).join("")}` : ""}
    <h3>条款与风险标注</h3>
    ${d.clauses.map((clause) => `<div class="clause">
      <h4>${esc(clause.heading)}</h4>
      <p>${highlight(clause.text, risksByClause[clause.idx] || [])}</p>
      ${(risksByClause[clause.idx] || []).map(riskHtml).join("")}
      ${(annByClause[clause.idx] || []).map(annotationHtml).join("")}
      <div class="toolbar">
        <input placeholder="对本条款批注，可 @提及…" data-ann-input="${clause.idx}" style="flex:1;margin:0">
        <button class="small" data-ann-btn="${clause.idx}">发表批注</button>
      </div></div>`).join("")}
    <h3>上传新版本</h3>
    <textarea id="newVersionText" rows="5" placeholder="粘贴修订后的合同全文，保存后自动重新审查…"></textarea>
    <button id="addVersionBtn">保存为新版本</button>
    <h3>版本对比（条款级 diff）</h3>
    <div class="toolbar">
      <label>从 <select id="diffFrom">${versionOptions}</select></label>
      <label>到 <select id="diffTo">${versionOptions}</select></label>
      <button id="diffBtn">对比</button>
    </div>
    <div id="diffResult"><p class="hint">示例合同 1 已内置 v1→v2，可直接对比。</p></div>
    <h3>审计日志</h3>
    <div class="audit">${d.audit.map((a) =>
      `<div>${esc(a.created_at)} · ${esc(a.actor)}（${esc(a.role)}）· ${esc(a.action)} ${esc(a.detail || "")}</div>`).join("")}</div>`;
  bindDetailEvents();
}

function bindDetailEvents() {
  const id = state.currentId;
  $("versionSelect").addEventListener("change", (e) => selectContract(id, Number(e.target.value)));
  document.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => {
    state.severityFilter = b.dataset.filter; renderDetail();
  }));
  $("reviewBtn").addEventListener("click", async () => {
    try { state.detail = await api(`/api/contracts/${id}/review`, { method: "POST", body: "{}" });
      toast(`审查完成（LLM 模式：${state.detail.llm_mode}）`); renderDetail(); loadContracts(); }
    catch (e) { toast(e.message); }
  });
  const exportReport = async (fmt) => {
    try {
      const resp = await fetch(`/api/contracts/${id}/report?format=${fmt}`, { headers: headers() });
      if (!resp.ok) throw new Error((await resp.json()).error || "导出失败");
      const url = URL.createObjectURL(await resp.blob());
      const a = document.createElement("a"); a.href = url;
      a.download = `contract-${id}-report.${fmt}`; a.click(); URL.revokeObjectURL(url);
    } catch (e) { toast(e.message); }
  };
  $("exportMd").addEventListener("click", () => exportReport("md"));
  $("exportHtml").addEventListener("click", () => exportReport("html"));
  $("deleteBtn").addEventListener("click", async () => {
    if (!confirm("确定删除该合同？")) return;
    try { await api(`/api/contracts/${id}`, { method: "DELETE" });
      state.currentId = null; $("detail").innerHTML = '<p class="empty">已删除。</p>'; loadContracts(); }
    catch (e) { toast(e.message); }
  });
  document.querySelectorAll("[data-risk]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/risks/${b.dataset.risk}/review`,
      { method: "POST", body: JSON.stringify({ action: b.dataset.action }) });
      selectContract(id, state.detail.version.id); }
    catch (e) { toast(e.message); }
  }));
  document.querySelectorAll("[data-severity]").forEach((sel) => sel.addEventListener("change", async () => {
    try { await api(`/api/risks/${sel.dataset.severity}/review`,
      { method: "POST", body: JSON.stringify({ action: "set_severity", severity: sel.value }) });
      toast("已改级"); selectContract(id, state.detail.version.id); }
    catch (e) { toast(e.message); }
  }));
  document.querySelectorAll("[data-ann-btn]").forEach((b) => b.addEventListener("click", async () => {
    const input = document.querySelector(`[data-ann-input="${b.dataset.annBtn}"]`);
    try { await api(`/api/contracts/${id}/annotations`, { method: "POST",
      body: JSON.stringify({ body: input.value, clause_idx: Number(b.dataset.annBtn) }) });
      selectContract(id, state.detail.version.id); }
    catch (e) { toast(e.message); }
  }));
  document.querySelectorAll("[data-reply]").forEach((b) => b.addEventListener("click", async () => {
    const body = prompt("回复内容（可 @提及）：");
    if (!body) return;
    try { await api(`/api/contracts/${id}/annotations`, { method: "POST",
      body: JSON.stringify({ body, parent_id: Number(b.dataset.reply),
        clause_idx: b.dataset.clause ? Number(b.dataset.clause) : null }) });
      selectContract(id, state.detail.version.id); }
    catch (e) { toast(e.message); }
  }));
  document.querySelectorAll("[data-resolve]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/annotations/${b.dataset.resolve}/status`,
      { method: "POST", body: JSON.stringify({ status: b.dataset.status }) });
      selectContract(id, state.detail.version.id); }
    catch (e) { toast(e.message); }
  }));
  $("addVersionBtn").addEventListener("click", async () => {
    try { state.detail = await api(`/api/contracts/${id}/versions`, { method: "POST",
      body: JSON.stringify({ text: $("newVersionText").value, label: "手动上传" }) });
      toast("新版本已保存并完成审查"); renderDetail(); loadContracts(); }
    catch (e) { toast(e.message); }
  });
  // diff 默认选首版 -> 末版
  const versions = state.detail.versions;
  if (versions.length > 1) { $("diffFrom").value = versions[0].id; $("diffTo").value = versions[versions.length - 1].id; }
  $("diffBtn").addEventListener("click", async () => {
    try {
      const diff = await api(`/api/contracts/${id}/diff?from=${$("diffFrom").value}&to=${$("diffTo").value}`);
      const label = { added: "新增", removed: "删除", modified: "修改", unchanged: "未变" };
      $("diffResult").innerHTML =
        `<p class="hint">汇总：新增 ${diff.summary.added} · 删除 ${diff.summary.removed} ·
         修改 ${diff.summary.modified} · 未变 ${diff.summary.unchanged}</p>` +
        diff.entries.filter((e) => e.type !== "unchanged").map((e) => `<div class="diff-entry">
          <span class="badge ${e.type === "removed" ? "critical" : e.type === "added" ? "low" : "medium"}">${label[e.type]}</span>
          <strong>${esc(e.heading)}</strong>（相似度 ${e.similarity}）<br>
          ${e.segments.length ? e.segments.map((seg) =>
            seg.type === "equal" ? esc(seg.text)
            : `<span class="diff-${seg.type === "insert" ? "add" : "del"}">${esc(seg.text)}</span>`).join("")
            : esc(e.new_text || e.old_text)}</div>`).join("");
    } catch (e) { toast(e.message); }
  });
}

$("searchInput").addEventListener("input", renderList);
$("roleSelect").addEventListener("change", () => {
  $("userInput").value = { owner: "demo-owner", reviewer: "demo-reviewer", viewer: "demo-viewer" }[$("roleSelect").value];
  toast(`已切换为 ${$("roleSelect").value} 角色`);
});
$("createBtn").addEventListener("click", async () => {
  try {
    const file = $("fileInput").files[0];
    let detail;
    if (file) {
      const title = encodeURIComponent($("newTitle").value || file.name);
      detail = await api(`/api/contracts/upload?filename=${encodeURIComponent(file.name)}&title=${title}`,
        { method: "POST", body: await file.arrayBuffer() });
    } else {
      detail = await api("/api/contracts", { method: "POST", body: JSON.stringify({
        title: $("newTitle").value, text: $("newText").value }) });
    }
    toast("合同已创建并完成审查");
    await loadContracts();
    selectContract(detail.contract.id);
  } catch (e) { toast(e.message); }
});

loadHealth();
loadContracts().catch((e) => toast(e.message));
