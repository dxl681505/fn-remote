/* ============================================================
   飞牛NAS 远程控制 v1.1 - 前端逻辑
   ============================================================ */

// ---- 工具函数 ----
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);
const api = async (url, opts = {}) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (r.status === 401) { window.location.href = "/login"; return null; }
  return r.json();
};

function toast(msg, isError = false) {
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.textContent = typeof msg === "string" ? msg : msg.message || JSON.stringify(msg);
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 2500);
}

function readableSize(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, s = bytes;
  while (s >= 1024 && i < units.length - 1) { s /= 1024; i++; }
  return s.toFixed(i > 0 ? 1 : 0) + " " + units[i];
}

function readableSpeed(bps) {
  if (!bps) return "0 B/s";
  return readableSize(bps) + "/s";
}

function formatEta(sec) {
  if (sec < 0) return "--";
  if (sec < 60) return sec + "s";
  if (sec < 3600) return Math.floor(sec / 60) + "m";
  return Math.floor(sec / 3600) + "h " + Math.floor((sec % 3600) / 60) + "m";
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.style.display = "none";
}

// ---- 标签切换 ----
$$(".tab-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".tab-item").forEach((b) => b.classList.remove("active"));
    $$(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.getElementById("panel-" + btn.dataset.tab);
    if (panel) panel.classList.add("active");
    // 进入 Tab 自动加载
    switch (btn.dataset.tab) {
      case "docker": loadDocker(); loadDockerImages(); break;
      case "files": loadFileList(currentFilePath); break;
      case "system": loadNetwork(); loadProcesses(); loadLogs(); loadDiskHealth(); loadMediaServers(); loadSSLInfo(); break;
      case "downloads": loadDownloads(); break;
    }
  });
});

// ============================================================
// 仪表盘
// ============================================================
async function loadDashboard() {
  const [usage, sysInfo, services, nas] = await Promise.all([
    api("/api/system/usage"),
    api("/api/system/info"),
    api("/api/system/services"),
    api("/api/nas/info"),
  ]);
  if (!usage || !sysInfo) return;

  const cpuPct = usage.cpu.percent;
  $("#cpuValue").textContent = cpuPct.toFixed(1) + "%";
  $("#cpuBar").style.width = cpuPct + "%";
  if (cpuPct > 80) $("#cpuBar").className = "bar-fill bar-danger";
  else if (cpuPct > 60) $("#cpuBar").className = "bar-fill bar-warn";
  else $("#cpuBar").className = "bar-fill";

  const memPct = usage.memory.percent;
  $("#memValue").textContent = memPct.toFixed(1) + "%";
  $("#memBar").style.width = memPct + "%";

  if (usage.load_avg && usage.load_avg.length === 3) {
    $("#loadValue").textContent = usage.load_avg[0].toFixed(2);
    $("#load1").textContent = "1m: " + usage.load_avg[0].toFixed(2);
    $("#load5").textContent = "5m: " + usage.load_avg[1].toFixed(2);
    $("#load15").textContent = "15m: " + usage.load_avg[2].toFixed(2);
  }

  if (sysInfo.cpu_temp) $("#tempValue").textContent = sysInfo.cpu_temp + "°C";
  $("#uptimeValue").textContent = sysInfo.uptime;
  $("#dashTime").textContent = usage.time;
  $("#headerHostname").textContent = sysInfo.hostname;

  // 网络实时速率
  if (usage.network) {
    $("#netDownSpeed").textContent = readableSpeed(usage.network.down_speed);
    $("#netUpSpeed").textContent = readableSpeed(usage.network.up_speed);
  }

  // 磁盘 I/O
  if (usage.disk_io) {
    $("#diskReadSpeed").textContent = readableSpeed(usage.disk_io.read_speed);
    $("#diskWriteSpeed").textContent = readableSpeed(usage.disk_io.write_speed);
  }

  // 历史数据 (sparkline)
  pushHistory(cpuPct, memPct);

  // 磁盘
  const diskHtml = (usage.disks || []).map((d) => {
    const pct = d.percent;
    let cls = "bar-fill";
    if (pct > 85) cls += " bar-danger";
    else if (pct > 70) cls += " bar-warn";
    return `<div class="disk-item">
      <div class="disk-header">
        <span class="disk-path">${d.mount}</span>
        <span class="disk-percent">${pct.toFixed(1)}%</span>
      </div>
      <div class="disk-bar"><div class="${cls}" style="width:${pct}%"></div></div>
      <div class="disk-details">
        <span>${d.device}</span>
        <span>${d.fstype}</span>
        <span>${readableSize(d.used)} / ${readableSize(d.total)}</span>
      </div>
    </div>`;
  }).join("");
  $("#diskList").innerHTML = diskHtml || '<div class="loading">无磁盘信息</div>';

  // 服务
  const svcHtml = (services.services || []).map((s) =>
    `<div class="service-item" onclick="toggleService('${s.name}')">
      <span class="service-dot ${s.active ? 'active' : 'inactive'}"></span>
      <span class="service-name">${s.name}</span>
    </div>`
  ).join("");
  $("#serviceList").innerHTML = svcHtml;

  // NAS 信息
  const nasItems = [];
  if (nas.fnos_version) nasItems.push({ l: "版本", v: nas.fnos_version });
  if (nas.load) nasItems.push({ l: "系统负载", v: `${nas.load["1min"]} / ${nas.load["5min"]} / ${nas.load["15min"]}` });
  nasItems.push({ l: "运行时间", v: sysInfo.uptime });
  nasItems.push({ l: "上次重启", v: sysInfo.boot_time });
  if (sysInfo.cpu_temp) nasItems.push({ l: "CPU 温度", v: sysInfo.cpu_temp + "°C" });
  nasItems.push({ l: "CPU 频率", v: usage.cpu.freq ? usage.cpu.freq + " MHz" : "-" });
  if (nas.nas_address) nasItems.push({ l: "Web 访问", v: nas.nas_address + ":" + nas.web_port });
  $("#nasInfo").innerHTML = nasItems.map((item) =>
    `<div class="info-item"><div class="info-label">${item.l}</div><div class="info-value">${item.v}</div></div>`
  ).join("");
}

async function toggleService(name) {
  const r = await api("/api/system/service/action", {
    method: "POST", body: { name, action: "restart" },
  });
  if (r.error) toast(r.error, true);
  else { toast(r.message); loadDashboard(); }
}

loadDashboard();
setInterval(loadDashboard, 5000);

// ============================================================
// 文件管理
// ============================================================
let currentFilePath = "/";
let searchActive = false;

async function loadFileList(path) {
  currentFilePath = path || "/";
  $("#filePathTitle").textContent = "文件: " + currentFilePath;

  if (searchActive) return;

  $("#fileList").innerHTML = '<div class="loading">加载中...</div>';
  const r = await api("/api/files/list?path=" + encodeURIComponent(currentFilePath));
  if (!r) return;

  if (r.error) {
    $("#fileList").innerHTML = `<div class="loading" style="color:var(--red)">${r.error}</div>`;
    return;
  }

  // 面包屑
  const parts = r.path.split("/").filter(Boolean);
  let bHtml = '<span onclick="loadFileList(\'/\')">/</span>';
  let cum = "";
  parts.forEach((p) => {
    cum += "/" + p;
    bHtml += `<span class="sep">/</span><span onclick="loadFileList('${cum}')">${p}</span>`;
  });
  if (r.parent) {
    bHtml = `<span onclick="loadFileList('${r.parent}')">↩ 上级</span><span class="sep">|</span>` + bHtml;
  }
  $("#fileBreadcrumb").innerHTML = bHtml;

  // 文件列表
  const textExts = ["txt","md","py","js","ts","html","css","json","xml","yaml","yml","conf","cfg","ini","log","sh","bash","env","sql","csv","toml"];

  const html = (r.entries || []).map((e) => {
    const icon = e.is_dir ? "📁" : "📄";
    const size = e.is_dir ? "" : readableSize(e.size);
    const ext = e.name.includes(".") ? e.name.split(".").pop().toLowerCase() : "";
    const canPreview = !e.is_dir && textExts.includes(ext);
    const actions = e.is_dir ? "" :
      `<span class="file-actions">
        ${canPreview ? `<button onclick="event.stopPropagation();previewFile('${e.path}')">预览</button>` : ""}
        <button onclick="event.stopPropagation();downloadFile('${e.path}')">下载</button>
        <button onclick="event.stopPropagation();deleteFile('${e.path}')">删</button>
      </span>`;
    return `<div class="file-item" onclick="${e.is_dir ? `loadFileList('${e.path}')` : ''}">
      <span class="file-icon ${e.is_dir ? 'dir' : 'file'}">${icon}</span>
      <span class="file-name">${e.name}</span>
      <span class="file-meta">${size}</span>
      ${actions}
    </div>`;
  }).join("");
  $("#fileList").innerHTML = html || '<div class="loading">空目录</div>';
}

async function searchFiles() {
  const q = $("#fileSearchInput").value.trim();
  if (!q) return;
  searchActive = true;
  $("#searchCancelBtn").style.display = "inline-flex";
  $("#fileList").innerHTML = '<div class="loading">搜索中...</div>';
  const r = await api("/api/files/search?q=" + encodeURIComponent(q) + "&path=" + encodeURIComponent(currentFilePath));
  if (!r) return;
  const html = (r.results || []).map((e) => {
    const icon = e.is_dir ? "📁" : "📄";
    return `<div class="file-item" onclick="${e.is_dir ? `loadFileList('${e.path}')` : ''}">
      <span class="file-icon ${e.is_dir ? 'dir' : 'file'}">${icon}</span>
      <span class="file-name">${e.name}</span>
      <span class="file-meta">${e.is_dir ? "" : readableSize(e.size)}</span>
    </div>`;
  }).join("");
  $("#fileList").innerHTML = html || '<div class="loading">未找到匹配文件</div>';
}

function cancelSearch() {
  searchActive = false;
  $("#searchCancelBtn").style.display = "none";
  $("#fileSearchInput").value = "";
  loadFileList(currentFilePath);
}

async function deleteFile(path) {
  if (!confirm("确定删除该文件吗？")) return;
  const r = await api("/api/files/delete", { method: "POST", body: { path } });
  if (r.error) toast(r.error, true);
  else { toast(r.message); loadFileList(currentFilePath); }
}

function downloadFile(path) {
  window.open("/api/files/download?path=" + encodeURIComponent(path), "_blank");
}

function showUploadModal() { $("#uploadModal").style.display = "flex"; }
async function uploadFile(e) {
  e.preventDefault();
  const file = $("#uploadFileInput").files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  fd.append("path", currentFilePath);
  try {
    const r = await fetch("/api/files/upload", { method: "POST", body: fd, credentials: "same-origin" });
    const d = await r.json();
    if (d.error) toast(d.error, true);
    else { toast(d.message); closeModal("uploadModal"); loadFileList(currentFilePath); }
  } catch (err) { toast("上传失败", true); }
}

function showMkdirModal() { $("#mkdirModal").style.display = "flex"; }
async function mkdirDir(e) {
  e.preventDefault();
  const name = $("#mkdirNameInput").value.trim();
  if (!name) return;
  const r = await api("/api/files/mkdir", { method: "POST", body: { path: currentFilePath, name } });
  if (r.error) toast(r.error, true);
  else { toast(r.message); closeModal("mkdirModal"); $("#mkdirNameInput").value = ""; loadFileList(currentFilePath); }
}

// ============================================================
// 下载管理
// ============================================================
async function loadDownloads() {
  const r = await api("/api/downloads");
  if (!r) return;

  // 服务状态
  const svcHtml = (r.services || []).map((s) =>
    `<div class="service-item">
      <span class="service-dot ${s.active ? 'active' : 'inactive'}"></span>
      <span class="service-name">${s.name}</span>
    </div>`
  ).join("");
  $("#dlServiceList").innerHTML = svcHtml;

  // Torrent 列表
  const tHtml = (r.torrents || []).map((t) => {
    const pct = t.progress || 0;
    const isSeeding = t.status === "做种" || t.state === "uploading" || pct >= 100;
    return `<div class="torrent-item">
      <div class="torrent-name">${t.name}</div>
      <div class="torrent-progress">
        <div class="torrent-bar"><div class="torrent-fill ${isSeeding ? 'seeding' : ''}" style="width:${Math.min(pct,100)}%"></div></div>
      </div>
      <div class="torrent-details">
        <span class="torrent-status">${t.status || t.state || ""}</span>
        <span>${pct.toFixed(1)}%</span>
        <span>↓ ${readableSpeed(t.downSpeed)}</span>
        <span>↑ ${readableSpeed(t.upSpeed)}</span>
        <span>${readableSize(t.downloaded)} / ${readableSize(t.totalSize)}</span>
        <span>${formatEta(t.eta)}</span>
      </div>
    </div>`;
  }).join("");
  $("#torrentList").innerHTML = tHtml || '<div class="loading">无活动下载</div>';
}

function showAddTorrentModal() { $("#addTorrentModal").style.display = "flex"; }
async function addTorrent(e) {
  e.preventDefault();
  const url = $("#torrentUrlInput").value.trim();
  if (!url) return;
  const r = await api("/api/downloads/tr/add", { method: "POST", body: { url } });
  if (r.error) toast(r.error, true);
  else { toast(r.message); closeModal("addTorrentModal"); $("#torrentUrlInput").value = ""; loadDownloads(); }
}

// 下载页自动刷新
setInterval(() => {
  if ($("#panel-downloads").classList.contains("active")) loadDownloads();
}, 8000);

// ============================================================
// Docker
// ============================================================
async function loadDocker() {
  const [containers, stats] = await Promise.all([
    api("/api/docker/containers"),
    api("/api/docker/stats"),
  ]);
  if (!containers) return;

  if (containers.error) {
    $("#dockerList").innerHTML = `<div class="loading" style="color:var(--text-muted)">${containers.error}</div>`;
    return;
  }

  const html = (containers.containers || []).map((c) => {
    const state = c.state || "unknown";
    const sc = state === "running" ? "running" : state === "exited" ? "exited" : "paused";
    return `<div class="docker-item">
      <span class="docker-status ${sc}"></span>
      <span class="docker-name">${c.name}</span>
      <span class="docker-state">${c.status || state}</span>
      <span class="docker-actions">
        <button onclick="dockerAction('${c.id}','start')">▶</button>
        <button onclick="dockerAction('${c.id}','stop')">⏹</button>
        <button onclick="dockerAction('${c.id}','restart')">🔄</button>
      </span>
    </div>`;
  }).join("");
  $("#dockerList").innerHTML = html || '<div class="loading">无容器</div>';

  if (stats && stats.stats && stats.stats.length) {
    const sh = stats.stats.map((s) =>
      `<div class="docker-item">
        <span class="docker-name">${s.name}</span>
        <span style="color:var(--accent);font-size:11px">CPU: ${s.cpu}</span>
        <span style="color:var(--green);font-size:11px">MEM: ${s.mem}</span>
      </div>`
    ).join("");
    $("#dockerStats").innerHTML = sh;
  } else {
    $("#dockerStats").innerHTML = '<div class="loading">等待统计...</div>';
  }
}

async function dockerAction(id, action) {
  const r = await api("/api/docker/container/action", { method: "POST", body: { id, action } });
  if (r.error) toast(r.error, true);
  else { toast(r.message); loadDocker(); }
}

async function loadDockerImages() {
  const r = await api("/api/docker/images");
  if (!r) return;
  const html = (r.images || []).map((img) =>
    `<div class="docker-item">
      <span style="color:var(--purple);font-size:14px">📦</span>
      <span class="docker-name">${img.repo}:${img.tag}</span>
      <span style="color:var(--text-muted);font-size:11px">${img.size}</span>
    </div>`
  ).join("");
  $("#dockerImages").innerHTML = html || '<div class="loading">无镜像</div>';
}

async function loadDockerLog(cid) {
  if (!cid) { $("#dockerLogView").innerHTML = '<div class="loading">选择容器查看日志</div>'; return; }
  $("#dockerLogView").innerHTML = '<div class="loading">加载日志...</div>';
  const r = await api("/api/docker/logs?id=" + cid + "&tail=50");
  if (!r) return;
  const html = (r.logs || []).map((line) =>
    `<div class="log-line">${line || " "}</div>`
  ).join("");
  $("#dockerLogView").innerHTML = html || '<div class="loading">(无日志)</div>';
}

// 在 loadDocker 中填充日志选择器
const origLoadDocker = loadDocker;
loadDocker = async function() {
  await origLoadDocker();
  const r = await api("/api/docker/containers");
  if (!r || !r.containers) return;
  const sel = $("#dockerLogSelector");
  const currentVal = sel.value;
  sel.innerHTML = '<option value="">选择容器...</option>';
  r.containers.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c.id;
    opt.textContent = c.name + " (" + c.id.slice(0, 8) + ")";
    if (c.id === currentVal) opt.selected = true;
    sel.appendChild(opt);
  });
};

// ============================================================
// 系统
// ============================================================
async function sysAction(action) {
  if (!confirm(`确定${action === 'reboot' ? '重启' : '关机'}系统吗？`)) return;
  const r = await api("/api/system/action", { method: "POST", body: { action } });
  toast(r.message || "操作已执行");
}

async function loadNetwork() {
  const r = await api("/api/network/interfaces");
  if (!r) return;
  const html = (r.interfaces || []).map((iface) => {
    const addrs = (iface.addrs || []).filter((a) => a.family === "2" || a.family.includes("AF_INET") || a.address.includes("."));
    const addrText = addrs.map((a) => a.address).join(", ") || "-";
    const speed = iface.speed ? iface.speed + " Mbps" : "";
    return `<div class="info-item">
      <div class="info-label">${iface.name} ${iface.isup ? "🟢" : "⚪"} ${speed}</div>
      <div class="info-value" style="font-size:12px">${addrText}</div>
    </div>`;
  }).join("");
  $("#netInfo").innerHTML = html;
}

async function loadProcesses() {
  const r = await api("/api/system/processes");
  if (!r) return;
  const html = (r.processes || []).slice(0, 20).map((p) =>
    `<div class="proc-item">
      <span class="proc-pid">${p.pid}</span>
      <span class="proc-name">${p.name}</span>
      <span class="proc-cpu">${(p.cpu_percent || 0).toFixed(1)}%</span>
      <span class="proc-mem">${(p.memory_percent || 0).toFixed(1)}%</span>
    </div>`
  ).join("");
  $("#processList").innerHTML = html || '<div class="loading">无法获取进程</div>';
}

async function checkUpdates() {
  const btn = $("#checkUpdateBtn");
  btn.disabled = true; btn.textContent = "检查中...";
  const r = await api("/api/system/updates");
  btn.disabled = false; btn.textContent = "检查";
  if (!r) return;
  if (r.count > 0) {
    let html = `<div class="update-count">📦 ${r.count} 个可用更新</div>`;
    html += r.updates.slice(0, 30).map((u) =>
      `<div class="update-item"><span>${u.package}</span><span style="color:var(--text-muted);font-size:11px">${u.version}</span></div>`
    ).join("");
    $("#updateInfo").innerHTML = html;
  } else {
    $("#updateInfo").innerHTML = '<div class="loading">系统已是最新 ✓</div>';
  }
}

async function loadLogs() {
  const source = $("#logSource").value;
  $("#logList").innerHTML = '<div class="loading">加载日志...</div>';
  const r = await api("/api/system/logs?source=" + source + "&lines=40");
  if (!r) return;
  const html = (r.logs || []).map((line) =>
    `<div class="log-line">${line || "&nbsp;"}</div>`
  ).join("");
  $("#logList").innerHTML = html || '<div class="loading">无日志</div>';
}

// ---- 退出 ----
async function loadDiskHealth() {
  const r = await api("/api/storage/smart");
  if (!r) return;
  const html = (r.disks || []).map((d) => {
    const ok = d.healthy === true;
    const unknown = d.healthy === null;
    return `<div class="info-item">
      <div class="info-label">${d.device}</div>
      <div class="info-value">
        ${unknown ? "⚪ 未知" : ok ? "🟢 正常" : "🔴 异常"}
        ${d.temp !== null ? " | " + d.temp + "°C" : ""}
      </div>
    </div>`;
  }).join("");
  $("#diskHealth").innerHTML = html || '<div class="loading">无法获取磁盘健康信息（需要安装 smartmontools）</div>';
}

async function loadMediaServers() {
  const r = await api("/api/media/servers");
  if (!r) return;
  const html = (r.servers || []).map((s) =>
    `<div class="service-item" style="cursor:default">
      <span class="service-dot active"></span>
      <span class="service-name">${s.name}</span>
      <span style="font-size:10px;color:var(--text-muted)">端口 ${s.port}</span>
    </div>`
  ).join("");
  $("#mediaServers").innerHTML = html || '<div class="service-item" style="cursor:default"><span style="color:var(--text-muted)">未检测到媒体服务器</span></div>';
}

async function loadSSLInfo() {
  const r = await api("/api/system/ssl/status");
  if (!r) return;
  const items = [];
  items.push({ l: "状态", v: r.enabled ? "🟢 已启用" : "⚪ 未启用" });
  if (r.cert_exists) {
    items.push({ l: "过期时间", v: r.expires || "未知" });
    items.push({ l: "类型", v: r.selfsigned ? "自签名" : "CA签发" });
  }
  const btnHtml = !r.enabled ? `<button class="btn btn-sm" onclick="generateSSL()" style="margin:8px 14px">生成自签名证书</button>` : "";
  $("#sslInfo").innerHTML = items.map((item) =>
    `<div class="info-item"><div class="info-label">${item.l}</div><div class="info-value">${item.v}</div></div>`
  ).join("") + btnHtml;
}

async function generateSSL() {
  if (!confirm("将生成10年有效期的自签名SSL证书并替代当前配置，继续？")) return;
  const r = await api("/api/system/ssl/generate", { method: "POST" });
  if (r.error) toast(r.error, true);
  else { toast(r.message + " — 请重启应用以启用HTTPS"); loadSSLInfo(); }
}

function logout() {
  if (confirm("确定退出登录？")) window.location.href = "/logout";
}

// ============================================================
// CPU/RAM Sparkline 历史图表
// ============================================================
const MAX_HISTORY = 60;
let cpuHistory = [];
let memHistory = [];

function pushHistory(cpu, mem) {
  cpuHistory.push(cpu);
  memHistory.push(mem);
  if (cpuHistory.length > MAX_HISTORY) cpuHistory.shift();
  if (memHistory.length > MAX_HISTORY) memHistory.shift();
  drawSparkline();
}

function drawSparkline() {
  const canvas = document.getElementById("historyChart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  const p = { top: 8, bottom: 16, left: 4, right: 4 };
  const cw = w - p.left - p.right;
  const ch = h - p.top - p.bottom;

  ctx.clearRect(0, 0, w, h);
  const isDark = document.documentElement.getAttribute("data-theme") !== "light";
  const grid = isDark ? "rgba(48,54,61,0.3)" : "rgba(200,200,200,0.3)";
  const cpuC = "#58a6ff", memC = "#3fb950";

  ctx.strokeStyle = grid; ctx.lineWidth = 0.5;
  for (let i = 0; i <= 4; i++) {
    const y = p.top + (ch / 4) * i;
    ctx.beginPath(); ctx.moveTo(p.left, y); ctx.lineTo(w - p.right, y); ctx.stroke();
    ctx.fillStyle = isDark ? "#6e7681" : "#888";
    ctx.font = "8px sans-serif"; ctx.textAlign = "right";
    ctx.fillText((100 - i * 25) + "%", p.left - 2, y + 3);
  }
  ctx.fillStyle = isDark ? "#6e7681" : "#888";
  ctx.font = "8px sans-serif"; ctx.textAlign = "center";
  ctx.fillText("-60s", p.left + 4, h - 2);
  ctx.fillText("现在", w - p.right - 4, h - 2);

  function drawLine(data, color) {
    if (data.length < 2) return;
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = "round";
    ctx.beginPath();
    for (let i = 0; i < data.length; i++) {
      const x = p.left + (i / (MAX_HISTORY - 1)) * cw;
      const y = p.top + ch - (data[i] / 100) * ch;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    }
    ctx.stroke();
    const grad = ctx.createLinearGradient(0, p.top, 0, p.top + ch);
    grad.addColorStop(0, color + "40");
    grad.addColorStop(1, color + "05");
    ctx.lineTo(p.left + cw, p.top + ch);
    ctx.lineTo(p.left, p.top + ch);
    ctx.closePath();
    ctx.fillStyle = grad; ctx.fill();
  }

  drawLine(cpuHistory, cpuC);
  drawLine(memHistory, memC);

  ctx.font = "9px sans-serif"; ctx.textAlign = "left";
  ctx.fillStyle = cpuC;
  ctx.fillRect(w - 80, 6, 8, 8);
  ctx.fillText("CPU", w - 68, 14);
  ctx.fillStyle = memC;
  ctx.fillRect(w - 40, 6, 8, 8);
  ctx.fillText("RAM", w - 28, 14);
}

// ============================================================
// 主题切换
// ============================================================
function toggleTheme() {
  const html = document.documentElement;
  const cur = html.getAttribute("data-theme") || "dark";
  const next = cur === "dark" ? "light" : "dark";
  html.setAttribute("data-theme", next);
  localStorage.setItem("fn-theme", next);
  setTimeout(drawSparkline, 50);
}

function loadTheme() {
  const saved = localStorage.getItem("fn-theme");
  if (saved) document.documentElement.setAttribute("data-theme", saved);
}
loadTheme();

// ============================================================
// 局域网扫描
// ============================================================
async function scanLAN() {
  const el = $("#lanDevices");
  el.innerHTML = '<div class="loading">扫描中... (约1-2分钟)</div>';
  const r = await api("/api/network/scan");
  if (!r) return;
  if (r.count === 0) {
    el.innerHTML = '<div class="loading">未发现其他设备</div>';
    return;
  }
  const html = r.devices.map((d) =>
    `<div class="docker-item">
      <span style="color:var(--green)">🖥</span>
      <span class="docker-name">${d.hostname}</span>
      <span style="color:var(--text-muted);font-size:11px">${d.ip}</span>
    </div>`
  ).join("");
  el.innerHTML = `<div style="padding:4px 14px;font-size:11px;color:var(--text-muted)">发现 ${r.count} 台设备</div>${html}`;
}

// ============================================================
// 修改密码
// ============================================================
function showPasswordModal() { $("#passwordModal").style.display = "flex"; }

async function changePassword(e) {
  e.preventDefault();
  const oldPwd = $("#oldPwdInput").value;
  const newPwd = $("#newPwdInput").value;
  if (!oldPwd || !newPwd) { toast("请填写完整", true); return; }
  if (newPwd.length < 4) { toast("新密码至少4个字符", true); return; }
  const r = await api("/api/system/password", { method: "POST", body: { old_password: oldPwd, new_password: newPwd } });
  if (r.error) { toast(r.error, true); return; }
  toast(r.message);
  closeModal("passwordModal");
  $("#oldPwdInput").value = "";
  $("#newPwdInput").value = "";
}

// ============================================================
// 文件预览
// ============================================================
async function previewFile(path) {
  const el = $("#previewContent");
  const title = $("#previewTitle");
  el.textContent = "加载中...";
  title.textContent = path.split("/").pop();
  $("#previewModal").style.display = "flex";
  const r = await api("/api/files/preview?path=" + encodeURIComponent(path));
  if (!r) return;
  if (r.error) { el.textContent = r.error; return; }
  title.textContent = r.name + " (" + r.lines + "行, " + readableSize(r.size) + ")";
  el.textContent = r.content;
}

// ---- ESC 关闭 Modal/Toast ----
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    $$(".toast").forEach((t) => t.remove());
    $$(".modal-overlay").forEach((m) => m.style.display = "none");
  }
});