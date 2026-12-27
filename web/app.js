const state = {
  view: "live",
  gridMode: 1,
  cameras: [],
  focusCamId: null,
  roiEditing: false,
  roiPoints: [],
  eventTab: "alerts",
  categoryTab: "all",
  eventsCache: [],
  knownCache: [],
  activeEvent: null,
};

const VIEW_TITLES = {
  live: "Trung tâm Giám sát Trực tiếp",
  events: "Sự kiện & Bằng chứng An ninh",
  identities: "Hồ sơ Định danh Khuôn mặt",
  analytics: "Thống kê & Báo cáo Hệ sinh thái",
  settings: "Cấu hình Hệ sinh thái ICTC",
};

// ================= CLOCK & TOAST =================
setInterval(() => {
  const now = new Date();
  document.getElementById("liveClock").textContent =
    now.toLocaleTimeString("vi-VN") + " · " + now.toLocaleDateString("vi-VN");
}, 1000);

function showToast(msg, type = "info") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  stack.prepend(el);
  setTimeout(() => el.remove(), 4800);
}

// ================= NAVIGATION & MODALS =================
function switchView(view) {
  state.view = view;
  document.querySelectorAll(".view-section").forEach((s) => s.classList.remove("active"));
  document.getElementById(`view-${view}`).classList.add("active");
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === view);
  });
  document.getElementById("pageTitle").textContent = VIEW_TITLES[view] || "ICTC Guard";

  if (view === "events") loadEvents();
  if (view === "identities") loadKnownPersons();
  if (view === "analytics") loadAnalytics();
  if (view === "settings") {
    loadSettings();
    loadCameras();
  }
}

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}
function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}

// ================= WEBSOCKET REAL-TIME =================
function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/events`);
  const dot = document.getElementById("wsDot");
  const lbl = document.getElementById("wsLabel");

  ws.onopen = () => {
    dot.className = "status-dot online";
    lbl.textContent = "Real-time Connected";
  };
  ws.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === "security_event" && msg.data) {
        const ev = msg.data;
        state.eventsCache.unshift(ev);
        if (state.eventsCache.length > 100) state.eventsCache.pop();
        renderLiveTicker();
        if (ev.is_stranger) {
          showToast(`CẢNH BÁO: ${ev.person_name} tại ${ev.camera_name}`, "danger");
        }
        loadStatus();
        if (state.view === "events") loadEvents();
      } else if (msg.type === "event_updated" && msg.data) {
        const hit = state.eventsCache.find((x) => x.id === msg.data.id);
        if (hit) hit.ai_summary = msg.data.ai_summary;
        if (state.activeEvent && state.activeEvent.id === msg.data.id) {
          state.activeEvent.ai_summary = msg.data.ai_summary;
          document.getElementById("evModalAiSummary").textContent = msg.data.ai_summary;
        }
        if (state.view === "events") renderEventsGrid(state.eventsCache);
      }
    } catch (_) {}
  };
  ws.onclose = () => {
    dot.className = "status-dot offline";
    lbl.textContent = "Đang kết nối lại...";
    setTimeout(connectWebSocket, 3000);
  };
}

// ================= STATUS & CAMERAS =================
async function loadStatus() {
  try {
    const res = await fetch("/api/status");
    const d = await res.json();
    document.getElementById("kpiCams").textContent = `${d.cameras_online}/${d.cameras_total}`;
    document.getElementById("kpiAlerts").textContent = d.today_strangers;
    document.getElementById("kpiKnown").textContent = d.known_total;
    if (d.version) {
      const vb = document.getElementById("appVersionBadge");
      if (vb) vb.textContent = `AI Surveillance v${d.version}`;
    }
    document.getElementById("engineMeta").textContent =
      `${d.engine_mode.toUpperCase()} (${d.execution_provider}) · ${d.fps} FPS · Liveness: ${d.liveness_enabled ? "ON" : "OFF"}`;

    const badge = document.getElementById("navUnreadBadge");
    if (d.unread_alerts > 0) {
      badge.textContent = d.unread_alerts;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  } catch (_) {}
}

async function loadCameras() {
  const res = await fetch("/api/cameras");
  state.cameras = await res.json();
  if (!state.focusCamId && state.cameras.length) {
    state.focusCamId = state.cameras[0].id;
  }

  const sel = document.getElementById("activeCamSelect");
  sel.innerHTML = state.cameras
    .map((c) => `<option value="${c.id}" ${c.id === state.focusCamId ? "selected" : ""}>${c.name} (#${c.id})</option>`)
    .join("");

  renderCameraGrid();
  renderCamerasSettings();
}

function setGridMode(mode) {
  state.gridMode = mode;
  document.querySelectorAll("[data-grid]").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.grid) === mode);
  });
  if (mode !== 1 && state.roiEditing) toggleRoiEditor(false);
  renderCameraGrid();
}

function selectFocusCamera(id) {
  state.focusCamId = Number(id);
  const cam = state.cameras.find((c) => c.id === state.focusCamId);
  state.roiPoints = cam && Array.isArray(cam.roi_polygon) ? [...cam.roi_polygon] : [];
  renderCameraGrid();
}

function renderCameraGrid() {
  const grid = document.getElementById("cameraGrid");
  grid.className = `camera-grid grid-${state.gridMode}`;

  const camsToShow =
    state.gridMode === 1
      ? state.cameras.filter((c) => c.id === state.focusCamId).slice(0, 1)
      : state.cameras.slice(0, 4);

  if (!camsToShow.length && state.cameras.length) {
    camsToShow.push(state.cameras[0]);
  }

  grid.innerHTML = camsToShow
    .map((c) => {
      const isFocus = c.id === state.focusCamId && state.gridMode === 1;
      const overlayHtml =
        isFocus && state.roiEditing
          ? `<svg id="roiSvg" class="roi-overlay" viewBox="0 0 1000 562" preserveAspectRatio="none" onclick="onRoiClick(event)"></svg>`
          : "";
      return `
        <div class="cam-tile">
          <div class="cam-tile-head">
            <div class="cam-tile-title">
              <span class="status-dot ${c.connected ? "online" : "offline"}"></span>
              <span>${c.name}</span>
              ${c.snoozed ? '<span class="pill pill-warn">Đang tạm ngưng</span>' : ""}
              ${c.roi_polygon && c.roi_polygon.length >= 3 ? '<span class="pill pill-info">ROI Active</span>' : ""}
            </div>
            <div class="cam-tile-meta">
              <span>${c.fps} FPS</span>
              <button class="btn-sm" onclick="toggleCamHud(${c.id}, ${!c.hud_enabled})">HUD: ${c.hud_enabled ? "ON" : "OFF"}</button>
            </div>
          </div>
          <div class="stream-stage">
            <img src="/api/cameras/${c.id}/stream" alt="${c.name}" />
            ${overlayHtml}
          </div>
        </div>
      `;
    })
    .join("");

  if (state.roiEditing) drawRoiSvg();
}

async function toggleCamHud(camId, enabled) {
  await fetch(`/api/cameras/${camId}/hud`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  loadCameras();
}

// ================= ROI VIRTUAL FENCE EDITOR =================
function toggleRoiEditor(force) {
  const next = typeof force === "boolean" ? force : !state.roiEditing;
  if (next && state.gridMode !== 1) setGridMode(1);
  state.roiEditing = next;
  document.getElementById("roiBar").classList.toggle("hidden", !next);

  const cam = state.cameras.find((c) => c.id === state.focusCamId);
  state.roiPoints = cam && Array.isArray(cam.roi_polygon) ? cam.roi_polygon.map((p) => [...p]) : [];
  renderCameraGrid();
}

function onRoiClick(ev) {
  const svg = ev.currentTarget;
  const rect = svg.getBoundingClientRect();
  const nx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
  const ny = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
  state.roiPoints.push([Number(nx.toFixed(4)), Number(ny.toFixed(4))]);
  drawRoiSvg();
}

function undoRoiPoint() {
  state.roiPoints.pop();
  drawRoiSvg();
}

function clearRoiPoints() {
  state.roiPoints = [];
  drawRoiSvg();
}

function drawRoiSvg() {
  const svg = document.getElementById("roiSvg");
  if (!svg) return;
  const pts = state.roiPoints.map(([x, y]) => `${(x * 1000).toFixed(1)},${(y * 562).toFixed(1)}`).join(" ");
  const circles = state.roiPoints
    .map(([x, y], idx) => `<circle cx="${(x * 1000).toFixed(1)}" cy="${(y * 562).toFixed(1)}" r="7" fill="#38bdf8" stroke="#0f172a" stroke-width="2"><title>Điểm ${idx + 1}</title></circle>`)
    .join("");
  svg.innerHTML = `
    ${state.roiPoints.length >= 2 ? `<polygon points="${pts}" fill="rgba(239,68,68,0.22)" stroke="#ef4444" stroke-width="3" />` : ""}
    ${circles}
  `;
}

async function saveRoiPolygon() {
  if (!state.focusCamId) return;
  if (state.roiPoints.length > 0 && state.roiPoints.length < 3) {
    showToast("Vùng cấm cần ít nhất 3 đỉnh (hoặc Xóa trắng để quét toàn khung hình).", "danger");
    return;
  }
  await fetch(`/api/cameras/${state.focusCamId}/roi`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ roi_polygon: state.roiPoints }),
  });
  showToast("Đã lưu Vùng Cấm (ROI) cho camera!", "safe");
  toggleRoiEditor(false);
  loadCameras();
}

// ================= EVENTS, TIMELINE & LIGHTBOX =================
function setEventTab(tab) {
  state.eventTab = tab;
  document.querySelectorAll("[data-evtab]").forEach((b) => b.classList.toggle("active", b.dataset.evtab === tab));
  loadEvents();
}

async function loadEvents() {
  const q = encodeURIComponent(document.getElementById("evSearch")?.value || "");
  const st = document.getElementById("evStatusFilter")?.value || "all";
  const res = await fetch(`/api/events?limit=60&event_type=${state.eventTab}&status=${st}&q=${q}`);
  const list = await res.json();
  state.eventsCache = list;
  renderLiveTicker();
  renderEventsGrid(list);
}

function _eventBadge(ev) {
  if (ev.event_type === "fire_smoke") return `<span class="pill pill-danger">CHÁY / KHÓI</span>`;
  if (ev.event_type === "loitering") return `<span class="pill pill-danger">LẢNG VẢNG (${ev.dwell_seconds || 0}s)</span>`;
  if (ev.event_type === "person_no_face") return `<span class="pill pill-warn">CHƯA LỘ MẶT</span>`;
  if (ev.event_type === "spoofing") return `<span class="pill pill-warn">GIẢ MẠO (SPOOF)</span>`;
  if (ev.event_type === "blacklist") return `<span class="pill pill-danger">BLACKLIST</span>`;
  if (ev.is_stranger) return `<span class="pill pill-danger">NGƯỜI LẠ</span>`;
  return `<span class="pill pill-safe">${ev.person_name}</span>`;
}

function renderLiveTicker() {
  const box = document.getElementById("liveTicker");
  const top = state.eventsCache.slice(0, 14);
  if (!top.length) {
    box.innerHTML = `<p class="muted-text">Chưa có sự kiện nào được ghi nhận.</p>`;
    return;
  }
  box.innerHTML = top
    .map(
      (ev) => `
      <div class="ticker-item ${ev.event_type || (ev.is_stranger ? "stranger" : "known")}" onclick="openEvidence(${ev.id})">
        <img src="/snapshots/${ev.face_crop_file || ev.snapshot_file}" alt="Face" />
        <div class="ticker-info">
          <strong>${ev.person_name} · ${ev.camera_name}</strong>
          <span>${ev.created_at} · Khớp ${ev.similarity}%</span>
        </div>
      </div>`
    )
    .join("");
}

function renderEventsGrid(list) {
  const grid = document.getElementById("eventsGrid");
  if (!list.length) {
    grid.innerHTML = `<p class="muted-text">Không có sự kiện phù hợp bộ lọc.</p>`;
    return;
  }
  grid.innerHTML = list
    .map(
      (ev) => `
      <div class="event-card ${ev.event_type || (ev.is_stranger ? "stranger" : "known")}" onclick="openEvidence(${ev.id})">
        <div class="event-top">
          ${_eventBadge(ev)}
          <span class="pill pill-muted">${ev.status}</span>
        </div>
        <div class="event-imgs">
          <img class="snap" src="/snapshots/${ev.snapshot_file}" alt="Snapshot" loading="lazy" />
          <img class="crop" src="/snapshots/${ev.face_crop_file || ev.snapshot_file}" alt="Crop" loading="lazy" />
        </div>
        ${ev.ai_summary ? `<div class="event-ai-snippet">${ev.ai_summary}</div>` : ""}
        <div class="event-meta">
          <span>${ev.camera_name} (#${ev.id})</span>
          <span>${ev.created_at}</span>
        </div>
      </div>`
    )
    .join("");
}

function openEvidence(eventId) {
  const ev = state.eventsCache.find((x) => x.id === eventId);
  if (!ev) return;
  state.activeEvent = ev;
  document.getElementById("evModalTitle").textContent = `Bằng chứng Sự kiện #${ev.id} — ${ev.camera_name}`;
  document.getElementById("evModalSnap").src = `/snapshots/${ev.snapshot_file}`;
  document.getElementById("evModalCrop").src = `/snapshots/${ev.face_crop_file || ev.snapshot_file}`;
  document.getElementById("evModalDetails").innerHTML = `
    <div><strong>Đối tượng:</strong> ${ev.person_name}</div>
    <div><strong>Loại sự kiện:</strong> ${ev.event_type}</div>
    <div><strong>Thời gian:</strong> ${ev.created_at}</div>
    <div><strong>Độ khớp khuôn mặt:</strong> ${ev.similarity}%</div>
    <div><strong>Liveness Score:</strong> ${ev.liveness_score ?? 100}%</div>
    <div><strong>Thời gian dừng:</strong> ${ev.dwell_seconds ?? 0} giây</div>
    <div><strong>Trạng thái:</strong> ${ev.status}</div>
  `;
  document.getElementById("evModalAiSummary").textContent =
    ev.ai_summary || "Chưa có mô tả AI Vision. Bấm nút bên trên để phân tích ngữ cảnh ảnh này.";
  document.getElementById("evQuickEnrollBox").classList.toggle("hidden", !ev.is_stranger);
  document.getElementById("qeName").value = "";
  openModal("evidenceModal");
}

async function analyzeActiveEvent() {
  if (!state.activeEvent) return;
  const btn = document.getElementById("btnAnalyzeVlm");
  const box = document.getElementById("evModalAiSummary");
  btn.disabled = true;
  box.textContent = "Đang gửi ảnh lên AI Vision (VLM) để phân tích ngữ cảnh...";
  try {
    const res = await fetch(`/api/events/${state.activeEvent.id}/analyze`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) {
      box.textContent = data.detail || "Không thể phân tích (kiểm tra cấu hình VLM API Key/Endpoint).";
      showToast(data.detail || "Lỗi phân tích AI Vision", "danger");
    } else {
      box.textContent = data.ai_summary;
      state.activeEvent.ai_summary = data.ai_summary;
      showToast("Đã hoàn tất phân tích ngữ cảnh bằng AI Vision!", "safe");
      loadEvents();
    }
  } finally {
    btn.disabled = false;
  }
}

async function markEventStatus(status) {
  if (!state.activeEvent) return;
  await fetch(`/api/events/${state.activeEvent.id}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  showToast(`Đã cập nhật trạng thái sự kiện #${state.activeEvent.id}: ${status}`, "safe");
  closeModal("evidenceModal");
  loadEvents();
  loadStatus();
}

async function submitQuickEnroll() {
  if (!state.activeEvent) return;
  const name = document.getElementById("qeName").value.trim();
  const role = document.getElementById("qeRole").value.trim();
  const category = document.getElementById("qeCategory").value;
  if (!name) {
    showToast("Vui lòng nhập họ tên để định danh!", "danger");
    return;
  }
  const res = await fetch(`/api/events/${state.activeEvent.id}/enroll`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, role, category }),
  });
  const data = await res.json();
  if (!res.ok) {
    showToast(data.detail || "Không trích xuất được khuôn mặt từ ảnh sự kiện!", "danger");
    return;
  }
  showToast(`Đã định danh "${name}" vào hệ thống nhận diện!`, "safe");
  closeModal("evidenceModal");
  loadEvents();
  loadKnownPersons();
  loadStatus();
}

// ================= IDENTITIES (MULTI-EMBEDDING) =================
function setCategoryTab(cat) {
  state.categoryTab = cat;
  document.querySelectorAll("[data-cattab]").forEach((b) => b.classList.toggle("active", b.dataset.cattab === cat));
  renderIdentities();
}

async function loadKnownPersons() {
  const res = await fetch("/api/known");
  state.knownCache = await res.json();
  renderIdentities();
}

function renderIdentities() {
  const box = document.getElementById("identitiesGrid");
  const filtered =
    state.categoryTab === "all"
      ? state.knownCache
      : state.knownCache.filter((p) => (p.category || "staff") === state.categoryTab);

  if (!filtered.length) {
    box.innerHTML = `<p class="muted-text">Chưa có hồ sơ khuôn mặt trong nhóm này.</p>`;
    return;
  }
  box.innerHTML = filtered
    .map(
      (p) => `
      <div class="person-card ${p.category || "staff"}">
        <img src="/known_faces/${p.image_path}" alt="${p.name}" />
        <div class="person-info">
          <strong>${p.name}</strong>
          <span>${p.role}</span>
          <span class="pill pill-muted mt-6" style="display:inline-block;">${(p.category || "staff").toUpperCase()} · ${p.sample_count || 1} góc mặt</span>
        </div>
        <div class="person-actions">
          <button class="btn-sm" onclick="captureExtraSample(${p.id}, '${p.name.replace(/'/g, "")}')" title="Chụp thêm góc mặt từ Camera">+ Góc mặt</button>
          <button class="btn-sm" style="color:#fca5a5;" onclick="removePerson(${p.id})">Xóa</button>
        </div>
      </div>`
    )
    .join("");
}

async function submitEnroll() {
  const name = document.getElementById("personName").value.trim();
  const role = document.getElementById("personRole").value.trim();
  const category = document.getElementById("personCategory").value;
  const fileInput = document.getElementById("personPhoto");
  if (!name) {
    showToast("Vui lòng nhập họ tên!", "danger");
    return;
  }
  const fd = new FormData();
  fd.append("name", name);
  fd.append("role", role || "Nhân sự");
  fd.append("category", category);
  if (state.focusCamId) fd.append("camera_id", state.focusCamId);
  if (fileInput.files.length > 0) fd.append("photo", fileInput.files[0]);

  const res = await fetch("/api/enroll", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) {
    showToast(data.detail || "Không tìm thấy khuôn mặt rõ nét!", "danger");
    return;
  }
  document.getElementById("personName").value = "";
  fileInput.value = "";
  closeModal("enrollModal");
  showToast(`Đã lưu hồ sơ "${name}" thành công!`, "safe");
  loadKnownPersons();
  loadStatus();
}

async function captureExtraSample(personId, name) {
  const fd = new FormData();
  if (state.focusCamId) fd.append("camera_id", state.focusCamId);
  const res = await fetch(`/api/known/${personId}/samples`, { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) {
    showToast(data.detail || "Không thấy khuôn mặt trên camera để chụp thêm mẫu!", "danger");
    return;
  }
  showToast(`Đã bổ sung thêm 1 góc mặt cho "${name}"!`, "safe");
  loadKnownPersons();
}

async function removePerson(id) {
  if (!confirm("Xóa hồ sơ khuôn mặt này khỏi hệ thống?")) return;
  await fetch(`/api/known/${id}`, { method: "DELETE" });
  loadKnownPersons();
  loadStatus();
}

// ================= ANALYTICS & TIMELINE =================
async function loadAnalytics() {
  const res = await fetch("/api/analytics/summary?days=7");
  const d = await res.json();
  document.getElementById("anTotal").textContent = d.total_events;
  document.getElementById("anStrangers").textContent = d.today_strangers;
  document.getElementById("anKnown").textContent = d.today_known;
  document.getElementById("anSpoof").textContent = d.spoof_count;

  const maxVal = Math.max(1, ...d.hourly.map((h) => h.alerts + h.known));

  // Render timeline bars on Events page
  const tBox = document.getElementById("timelineBars");
  if (tBox) {
    tBox.innerHTML = d.hourly
      .map((h) => {
        const pct = Math.max(8, Math.round(((h.alerts + h.known) / maxVal) * 100));
        const cls = h.alerts > 0 ? "has-alert" : h.known > 0 ? "has-known" : "";
        return `<div class="t-bar ${cls}" style="height:${pct}%" title="${h.hour}:00 — Cảnh báo: ${h.alerts}, Người quen: ${h.known}"></div>`;
      })
      .join("");
  }

  // Render hourly chart on Analytics page
  const chart = document.getElementById("hourlyChart");
  if (chart) {
    chart.innerHTML = d.hourly
      .map((h) => {
        const aPct = Math.round((h.alerts / maxVal) * 100);
        const kPct = Math.round((h.known / maxVal) * 100);
        return `
          <div class="h-col" title="${h.hour}:00 — Cảnh báo: ${h.alerts}, Người quen: ${h.known}">
            <div class="h-stack">
              ${h.alerts ? `<div class="h-alert" style="height:${aPct}%"></div>` : ""}
              ${h.known ? `<div class="h-known" style="height:${kPct}%"></div>` : ""}
            </div>
            <span class="h-lbl">${String(h.hour).padStart(2, "0")}</span>
          </div>`;
      })
      .join("");
  }

  const tbody = document.getElementById("camAnalyticsBody");
  if (tbody) {
    tbody.innerHTML = d.by_camera.length
      ? d.by_camera
          .map(
            (c) => `<tr><td>${c.camera_name}</td><td style="color:var(--danger);font-family:var(--font-mono)">${c.alerts}</td><td style="color:var(--accent);font-family:var(--font-mono)">${c.known}</td><td style="font-family:var(--font-mono)">${c.total}</td></tr>`
          )
          .join("")
      : `<tr><td colspan="4" class="muted-text">Chưa có dữ liệu thống kê.</td></tr>`;
  }
}

// ================= SETTINGS & ACTIONS =================
function renderCamerasSettings() {
  const box = document.getElementById("camerasList");
  if (!box) return;
  box.innerHTML = state.cameras
    .map(
      (c) => `
      <div class="cam-row">
        <div class="cam-row-info">
          <strong>${c.name} ${c.is_primary ? "(Chính)" : ""}</strong>
          <span>Main: ${c.source}${c.sub_source ? " · Sub: " + c.sub_source : ""}</span>
        </div>
        <div class="toolbar-group">
          <span class="pill ${c.connected ? "pill-safe" : "pill-danger"}">${c.connected ? "ONLINE" : "OFFLINE"}</span>
          ${state.cameras.length > 1 ? `<button class="btn-sm" style="color:#fca5a5" onclick="deleteCam(${c.id})">Xóa</button>` : ""}
        </div>
      </div>`
    )
    .join("");
}

async function addNewCamera() {
  const name = document.getElementById("newCamName").value.trim();
  const source = document.getElementById("newCamSrc").value.trim();
  const sub_source = document.getElementById("newCamSub").value.trim();
  if (!name || !source) {
    showToast("Vui lòng nhập tên khu vực và nguồn Camera!", "danger");
    return;
  }
  const res = await fetch("/api/cameras", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, source, sub_source }),
  });
  if (res.ok) {
    document.getElementById("newCamName").value = "";
    document.getElementById("newCamSrc").value = "";
    document.getElementById("newCamSub").value = "";
    showToast(`Đã thêm camera "${name}"!`, "safe");
    loadCameras();
  }
}

async function deleteCam(id) {
  if (!confirm("Xóa camera này khỏi danh sách giám sát?")) return;
  await fetch(`/api/cameras/${id}`, { method: "DELETE" });
  loadCameras();
}

async function loadSettings() {
  const res = await fetch("/api/settings");
  const s = await res.json();
  document.getElementById("cfgThreshold").value = s.FACE_MATCH_THRESHOLD;
  document.getElementById("cfgCooldown").value = s.ALERT_COOLDOWN_SECONDS;
  document.getElementById("cfgConfirmFrames").value = s.STRANGER_CONFIRM_FRAMES;
  document.getElementById("cfgAiProvider").value = s.AI_PROVIDER;
  document.getElementById("cfgLiveness").checked = s.LIVENESS_ENABLED;
  document.getElementById("cfgPersonNoFace").checked = s.PERSON_NO_FACE_ENABLED;
  document.getElementById("cfgFireSmoke").checked = s.FIRE_SMOKE_ENABLED;
  document.getElementById("cfgLoitering").checked = s.LOITERING_ENABLED;
  document.getElementById("cfgLoiteringSec").value = s.LOITERING_SECONDS;
  document.getElementById("cfgVlmEnabled").checked = s.VLM_ENABLED;
  document.getElementById("cfgVlmProvider").value = s.VLM_PROVIDER;
  document.getElementById("cfgVlmModel").value = s.VLM_MODEL;
  document.getElementById("cfgVlmApiKey").value = s.VLM_API_KEY;
  document.getElementById("cfgVlmEndpoint").value = s.VLM_ENDPOINT;
  document.getElementById("cfgSound").checked = s.SOUND_ALERT_ENABLED;
  document.getElementById("cfgTts").checked = s.TTS_ENABLED;
  document.getElementById("cfgPopup").checked = s.DESKTOP_POPUP_ENABLED;

  document.getElementById("cfgZaloEnabled").checked = s.ZALO_ENABLED;
  document.getElementById("cfgZaloUrl").value = s.ZALO_BOT_WEBHOOK_URL;
  document.getElementById("cfgZaloToken").value = s.ZALO_ACCESS_TOKEN;
  document.getElementById("cfgZaloRecipient").value = s.ZALO_RECIPIENT_ID;

  document.getElementById("cfgTeleEnabled").checked = s.TELEGRAM_ENABLED;
  document.getElementById("cfgTelePolling").checked = s.TELEGRAM_POLLING_ENABLED;
  document.getElementById("cfgTeleToken").value = s.TELEGRAM_BOT_TOKEN;
  document.getElementById("cfgTeleChatId").value = s.TELEGRAM_CHAT_ID;

  document.getElementById("cfgIctcEnabled").checked = s.ICTC_WEBHOOK_ENABLED;
  document.getElementById("cfgIctcUrl").value = s.ICTC_WEBHOOK_URL;
  document.getElementById("cfgIctcSecret").value = s.ICTC_WEBHOOK_SECRET;
  document.getElementById("cfgRetention").value = s.RETENTION_DAYS;
}

async function saveSettings() {
  const payload = {
    FACE_MATCH_THRESHOLD: document.getElementById("cfgThreshold").value,
    ALERT_COOLDOWN_SECONDS: document.getElementById("cfgCooldown").value,
    STRANGER_CONFIRM_FRAMES: document.getElementById("cfgConfirmFrames").value,
    AI_PROVIDER: document.getElementById("cfgAiProvider").value,
    LIVENESS_ENABLED: document.getElementById("cfgLiveness").checked,
    PERSON_NO_FACE_ENABLED: document.getElementById("cfgPersonNoFace").checked,
    FIRE_SMOKE_ENABLED: document.getElementById("cfgFireSmoke").checked,
    LOITERING_ENABLED: document.getElementById("cfgLoitering").checked,
    LOITERING_SECONDS: document.getElementById("cfgLoiteringSec").value,
    VLM_ENABLED: document.getElementById("cfgVlmEnabled").checked,
    VLM_PROVIDER: document.getElementById("cfgVlmProvider").value,
    VLM_MODEL: document.getElementById("cfgVlmModel").value.trim(),
    VLM_API_KEY: document.getElementById("cfgVlmApiKey").value.trim(),
    VLM_ENDPOINT: document.getElementById("cfgVlmEndpoint").value.trim(),
    SOUND_ALERT_ENABLED: document.getElementById("cfgSound").checked,
    TTS_ENABLED: document.getElementById("cfgTts").checked,
    DESKTOP_POPUP_ENABLED: document.getElementById("cfgPopup").checked,
    ZALO_ENABLED: document.getElementById("cfgZaloEnabled").checked,
    ZALO_BOT_WEBHOOK_URL: document.getElementById("cfgZaloUrl").value.trim(),
    ZALO_ACCESS_TOKEN: document.getElementById("cfgZaloToken").value.trim(),
    ZALO_RECIPIENT_ID: document.getElementById("cfgZaloRecipient").value.trim(),
    TELEGRAM_ENABLED: document.getElementById("cfgTeleEnabled").checked,
    TELEGRAM_POLLING_ENABLED: document.getElementById("cfgTelePolling").checked,
    TELEGRAM_BOT_TOKEN: document.getElementById("cfgTeleToken").value.trim(),
    TELEGRAM_CHAT_ID: document.getElementById("cfgTeleChatId").value.trim(),
    ICTC_WEBHOOK_ENABLED: document.getElementById("cfgIctcEnabled").checked,
    ICTC_WEBHOOK_URL: document.getElementById("cfgIctcUrl").value.trim(),
    ICTC_WEBHOOK_SECRET: document.getElementById("cfgIctcSecret").value.trim(),
    RETENTION_DAYS: document.getElementById("cfgRetention").value,
  };
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  document.getElementById("settingsFeedback").textContent = "Đã lưu cấu hình thành công!";
  showToast("Đã lưu toàn bộ cấu hình hệ sinh thái ICTC!", "safe");
  loadStatus();
}

async function triggerTestAlert() {
  const res = await fetch(`/api/test-alert${state.focusCamId ? `?camera_id=${state.focusCamId}` : ""}`, { method: "POST" });
  const data = await res.json();
  showToast(data.message || "Đã bắn thử cảnh báo!", "danger");
  loadEvents();
  loadStatus();
}

async function snoozeAll(minutes) {
  await fetch("/api/snooze-all", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ minutes }),
  });
  showToast(`Đã tạm ngưng cảnh báo toàn hệ thống trong ${minutes} phút.`, "info");
  loadCameras();
}

async function triggerSiren() {
  await fetch("/api/siren", { method: "POST" });
  showToast("Đã kích hoạt còi báo động tại máy trực!", "danger");
}

async function checkAppUpdate() {
  showToast("Đang kiểm tra phiên bản mới trên GitHub...", "info");
  try {
    const res = await fetch("/api/update/check");
    const d = await res.json();
    if (d.has_update) {
      showToast(`Có phiên bản mới v${d.latest_version}! Đang mở trang tải về...`, "safe");
      window.open(d.download_url || d.release_url, "_blank");
    } else {
      showToast(d.message || `Đang dùng bản mới nhất v${d.current_version}.`, "safe");
    }
  } catch (_) {
    showToast("Không thể kết nối GitHub để kiểm tra cập nhật.", "danger");
  }
}

// ================= INIT =================
connectWebSocket();
loadStatus();
loadCameras();
loadEvents();
loadAnalytics();
setInterval(loadStatus, 5000);
setInterval(loadAnalytics, 20000);
