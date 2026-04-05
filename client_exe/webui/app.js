let lastTs = 0;

function el(id) {
  return document.getElementById(id);
}

function addLog(item) {
  const box = el("logView");
  const div = document.createElement("div");
  div.className = `log-line log-${item.level || "info"}`;
  const t = new Date(item.ts || Date.now()).toLocaleTimeString();
  div.textContent = `[${t}] ${item.message || ""}`;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function applyAuthSessionUI(loggedIn) {
  const auth = el("authSection");
  const sess = el("sessionSection");
  if (loggedIn) {
    auth.classList.add("is-hidden");
    sess.classList.remove("is-hidden");
  } else {
    auth.classList.remove("is-hidden");
    sess.classList.add("is-hidden");
  }
}

function renderStatus(s) {
  const loggedIn = Boolean(s.loggedIn);
  el("statusLine").textContent = loggedIn
    ? `Token: ${s.tokenBalance} | 本机IP: ${s.localIp || "-"}`
    : "请填写授权码并登录";
  applyAuthSessionUI(loggedIn);

  const panel = el("statusPanel");
  panel.innerHTML = "";
  const rows = loggedIn
    ? [
        ["控端地址", s.base || "-"],
        ["授权UUID", s.licenseId || "-"],
        ["Token余额", String(s.tokenBalance || 0)],
        ["本机IP", s.localIp || "-"],
      ]
    : [
        ["控端地址", "—"],
        ["授权UUID", "—"],
        ["Token余额", "—"],
        ["本机IP", s.localIp || "-"],
      ];
  for (const [k, v] of rows) {
    const row = document.createElement("div");
    row.className = "kv-row";
    row.innerHTML = `<div class="kv-key">${k}</div><div>${v}</div>`;
    panel.appendChild(row);
  }

  updateCtxMeter(s);
}

function updateCtxMeter(s) {
  const pct = Number(s.ctxPct || 0);
  const fill = el("ctxFill");
  const label = el("ctxLabel");
  if (!fill || !label) return;
  fill.style.width = Math.min(pct, 100) + "%";
  fill.classList.remove("ctx-warn", "ctx-danger");
  if (pct >= 70) fill.classList.add("ctx-danger");
  else if (pct >= 45) fill.classList.add("ctx-warn");
  const used = s.ctxUsedTokens || 0;
  const budget = s.ctxBudgetTokens || 1;
  label.textContent = `上下文 ${pct}%`;
  label.title = `${used.toLocaleString()} / ${budget.toLocaleString()} tokens`;
}

function openLogoutModal() {
  const m = el("logoutModal");
  m.classList.remove("is-hidden");
  m.setAttribute("aria-hidden", "false");
}

function closeLogoutModal() {
  const m = el("logoutModal");
  m.classList.add("is-hidden");
  m.setAttribute("aria-hidden", "true");
}

/* ── Session sidebar ──────────────────────────────── */

function renderSessionList(activeId, sessions) {
  const box = el("sessionListSidebar");
  if (!box) return;
  box.innerHTML = "";
  if (!sessions || sessions.length === 0) {
    box.innerHTML = '<div style="color:var(--muted);font-size:12px;padding:6px">无会话</div>';
    return;
  }
  for (const s of sessions) {
    const item = document.createElement("div");
    item.className = "sess-item" + (s.id === activeId ? " active" : "");
    item.dataset.sid = s.id;

    const nameSpan = document.createElement("span");
    nameSpan.className = "sess-item-name";
    nameSpan.textContent = s.name || `会话 ${s.id}`;
    nameSpan.title = `${s.name} (${s.msgCount || 0} 条消息)`;

    const delBtn = document.createElement("button");
    delBtn.className = "sess-item-del";
    delBtn.textContent = "×";
    delBtn.title = "删除会话";
    delBtn.dataset.sid = s.id;

    item.appendChild(nameSpan);
    item.appendChild(delBtn);
    box.appendChild(item);

    item.addEventListener("click", (e) => {
      if (e.target === delBtn) return;
      switchSession(s.id);
    });
    delBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      deleteSession(s.id);
    });
  }
}

async function refreshSessions() {
  const res = await window.pywebview.api.session_list();
  if (res && res.ok) {
    renderSessionList(res.activeId, res.sessions || []);
  }
}

function reloadLogView() {
  el("logView").innerHTML = "";
  lastTs = 0;
}

async function createNewSession() {
  const res = await window.pywebview.api.session_new();
  if (res && res.ok) {
    renderSessionList(res.activeId, res.sessions || []);
    reloadLogView();
    await refreshLogs();
    await refreshStatus();
  }
}

async function switchSession(sid) {
  const res = await window.pywebview.api.session_switch(sid);
  if (res && res.ok) {
    renderSessionList(res.activeId, res.sessions || []);
    reloadLogView();
    await refreshLogs();
    await refreshStatus();
  }
}

async function deleteSession(sid) {
  const res = await window.pywebview.api.session_delete(sid);
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "删除失败" });
    return;
  }
  renderSessionList(res.activeId, res.sessions || []);
  if (res.switched) {
    reloadLogView();
    await refreshLogs();
  }
  await refreshStatus();
}

/* ── Cluster rendering ────────────────────────────── */

function renderClusters(items) {
  const box = el("clusterList");
  const target = el("sshTarget");
  target.innerHTML = "";
  const defaultOpt = document.createElement("option");
  defaultOpt.value = "";
  defaultOpt.textContent = "选择SSH目标主机";
  target.appendChild(defaultOpt);
  box.innerHTML = "";
  if (!items || items.length === 0) {
    box.textContent = "暂无主机";
    return;
  }
  for (const c of items) {
    const opt = document.createElement("option");
    opt.value = String(c.rid);
    opt.textContent = `${c.alias} (${c.username}@${c.host}:${c.port})`;
    target.appendChild(opt);

    const item = document.createElement("div");
    item.className = "cluster-item";
    const stateCls = c.online ? "online" : "offline";
    const stateTxt = c.online ? "在线" : "离线";
    item.innerHTML = `
      <div class="cluster-item-top">
        <div><strong>${c.alias}</strong> <span class="${stateCls}">${stateTxt}</span></div>
        <button data-rid="${c.rid}" class="btn-ghost btn-del">删除</button>
      </div>
      <div class="cluster-sub">${c.username}@${c.host}:${c.port}</div>
      <div class="cluster-sub">${c.statusTip || ""}</div>
    `;
    box.appendChild(item);
  }
  for (const btn of box.querySelectorAll(".btn-del")) {
    btn.addEventListener("click", async () => {
      const rid = Number(btn.getAttribute("data-rid"));
      const res = await window.pywebview.api.cluster_remove(rid);
      if (!res.ok) {
        addLog({ ts: Date.now(), level: "error", message: res.message || "删除失败" });
      }
      await refreshClusters();
    });
  }
}

/* ── Refresh helpers ──────────────────────────────── */

async function refreshLogs() {
  const res = await window.pywebview.api.poll_logs(lastTs);
  if (!res || !res.ok) return;
  for (const item of res.items || []) {
    addLog(item);
    lastTs = Math.max(lastTs, item.ts || 0);
  }
}

async function refreshStatus() {
  const s = await window.pywebview.api.status();
  renderStatus(s);
}

async function refreshClusters() {
  const res = await window.pywebview.api.clusters_list();
  if (res && res.ok) renderClusters(res.items || []);
}

/* ── Actions ──────────────────────────────────────── */

async function doLogin() {
  const pack = el("authPack").value.trim();
  const res = await window.pywebview.api.login(pack);
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "登录失败" });
    return;
  }
  el("authPack").value = "";
  addLog({ ts: Date.now(), level: "success", message: "登录完成" });
  renderStatus(res.status || {});
  await refreshSessions();
}

async function doLogoutConfirmed() {
  closeLogoutModal();
  await window.pywebview.api.logout();
  el("authPack").value = "";
  reloadLogView();
  addLog({ ts: Date.now(), level: "info", message: "已退出会话" });
  await refreshStatus();
  await refreshSessions();
}

async function doSend() {
  const text = el("chatInput").value.trim();
  if (!text) return;
  el("chatInput").value = "";
  const res = await window.pywebview.api.send_chat(text);
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "发送失败" });
    return;
  }
  if (res.reply) addLog({ ts: Date.now(), level: "assistant", message: res.reply });
  if (res.status) renderStatus(res.status);
  await refreshSessions();
}

async function addCluster() {
  const payload = {
    alias: el("clusterAlias").value.trim(),
    host: el("clusterHost").value.trim(),
    port: Number(el("clusterPort").value || 22),
    username: el("clusterUser").value.trim() || "root",
    password: el("clusterPass").value,
  };
  const res = await window.pywebview.api.cluster_add(
    payload.alias,
    payload.host,
    payload.port,
    payload.username,
    payload.password
  );
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "添加失败" });
    return;
  }
  el("clusterPass").value = "";
  await refreshClusters();
  await refreshStatus();
}

async function testClusters() {
  await window.pywebview.api.cluster_test();
  setTimeout(refreshClusters, 1200);
}

async function mcpTestClusters() {
  const res = await window.pywebview.api.cluster_mcp_test();
  if (!res.ok) addLog({ ts: Date.now(), level: "error", message: res.message || "执行失败" });
}

async function execClusters() {
  const cmd = el("clusterCmd").value.trim();
  if (!cmd) return;
  const res = await window.pywebview.api.cluster_exec(cmd);
  if (!res.ok) addLog({ ts: Date.now(), level: "error", message: res.message || "执行失败" });
}

async function runSshLive() {
  const rid = Number(el("sshTarget").value || 0);
  const cmd = el("sshCmd").value.trim();
  if (!rid || !cmd) return;
  const res = await window.pywebview.api.ssh_live_start(rid, cmd);
  if (!res.ok) addLog({ ts: Date.now(), level: "error", message: res.message || "SSH执行失败" });
}

async function stopSshLive() {
  await window.pywebview.api.ssh_live_interrupt();
}

async function captureScreen() {
  const res = await window.pywebview.api.capture_screen();
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "截图失败" });
    return;
  }
  const img = el("screenPreview");
  img.src = res.imageDataUrl || "";
  img.style.display = res.imageDataUrl ? "block" : "none";
}

async function analyzeScreen() {
  const res = await window.pywebview.api.analyze_screen();
  if (!res.ok) {
    addLog({ ts: Date.now(), level: "error", message: res.message || "分析失败" });
    return;
  }
  if (res.content) addLog({ ts: Date.now(), level: "assistant", message: res.content });
  if (res.status) renderStatus(res.status);
}

/* ── Init ─────────────────────────────────────────── */

async function init() {
  const b = await window.pywebview.api.bootstrap();
  if (b && b.status) renderStatus(b.status);

  el("btnWinMin").addEventListener("click", () => window.pywebview.api.win_minimize());
  el("btnWinMax").addEventListener("click", () => window.pywebview.api.win_toggle_maximize());
  el("btnWinClose").addEventListener("click", () => window.pywebview.api.win_close());
  el("titlebarBrand").addEventListener("dblclick", () => window.pywebview.api.win_toggle_maximize());

  el("btnLogin").addEventListener("click", doLogin);
  el("btnLogout").addEventListener("click", openLogoutModal);
  el("btnLogoutCancel").addEventListener("click", closeLogoutModal);
  el("btnLogoutConfirm").addEventListener("click", () => doLogoutConfirmed());
  el("logoutModal").addEventListener("click", (e) => {
    if (e.target === el("logoutModal")) closeLogoutModal();
  });

  el("btnSend").addEventListener("click", doSend);
  el("btnNewSession").addEventListener("click", createNewSession);

  el("btnClusterAdd").addEventListener("click", addCluster);
  el("btnClusterTest").addEventListener("click", testClusters);
  el("btnMcpTest").addEventListener("click", mcpTestClusters);
  el("btnClusterExec").addEventListener("click", execClusters);
  el("btnSshRun").addEventListener("click", runSshLive);
  el("btnSshStop").addEventListener("click", stopSshLive);
  el("btnCapture").addEventListener("click", captureScreen);
  el("btnAnalyze").addEventListener("click", analyzeScreen);

  el("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") doSend();
  });
  el("sshCmd").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runSshLive();
  });
  el("clusterCmd").addEventListener("keydown", (e) => {
    if (e.key === "Enter") execClusters();
  });

  await refreshSessions();

  setInterval(async () => {
    await refreshLogs();
    await refreshStatus();
    await refreshClusters();
  }, 1000);
}

window.addEventListener("pywebviewready", init);
