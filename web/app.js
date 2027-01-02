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
  emap: "Sơ đồ Mặt bằng Trực quan (E-Map)",
  wificsi: "Radar Sóng Wi-Fi (ESP32-S3 CSI & Sensor Fusion)",
  events: "Sự kiện & Bằng chứng An ninh",
  identities: "Hồ sơ Định danh Khuôn mặt",
  attendance: "Chấm công & Điểm danh Tự động ICTC",
  analytics: "Thống kê & Báo cáo Hệ sinh thái",
  settings: "Cấu hình Hệ sinh thái ICTC",
};
let latestUpdateInfo = null;
let authToken = localStorage.getItem("ictc_auth_token") || "";

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    ["enrollModal", "evidenceModal", "updateModal", "voiceModal"].forEach((id) => {
      document.getElementById(id)?.classList.add("hidden");
    });
  }
});

const _origFetch = window.fetch.bind(window);
window.fetch = (url, opts = {}) => {
  if (typeof url === "string" && url.startsWith("/api/") && authToken) {
    opts.headers = { ...(opts.headers || {}), "X-ICTC-Token": authToken };
  }
  return _origFetch(url, opts);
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

  if (view === "emap") loadEmap();
  if (view === "wificsi") {
    refreshCsiPorts();
    loadWifiCsiStatus();
  }
  if (view === "events") loadEvents();
  if (view === "identities") loadKnownPersons();
  if (view === "attendance") loadAttendance();
  if (view === "analytics") loadAnalytics();
  if (view === "settings") {
    loadSettings();
    loadCameras();
    loadLicense();
    loadAuditLogs();
    loadProModulesStatus();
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
    if (d.license) {
      const sb = document.getElementById("sidebarLicBadge");
      if (sb) {
        sb.textContent = d.license.tier_label;
        sb.className = `pill ${d.license.tier === "FREE" ? "pill-warn" : "pill-safe"}`;
      }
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
              <span>${c.resolution || "HD"} · ${c.fps} FPS</span>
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
  if (ev.event_type === "tamper_fusion") return `<span class="pill pill-danger">PHÁ HOẠI + WI-FI FUSION</span>`;
  if (ev.event_type === "wifi_csi_motion") return `<span class="pill pill-info">RADAR SÓNG WI-FI</span>`;
  if (ev.event_type === "fall_detected") return `<span class="pill pill-danger">NGẤT XỈU / TÉ NGÃ</span>`;
  if (ev.event_type === "pet_detected") return `<span class="pill pill-info">THÚ NUÔI</span>`;
  if (ev.event_type === "phone_usage") return `<span class="pill pill-warn">DÙNG ĐIỆN THOẠI</span>`;
  if (ev.event_type === "sleeping_desk") return `<span class="pill pill-warn">NGHI NGỦ GỤC</span>`;
  if (ev.event_type === "desk_absence") return `<span class="pill pill-warn">RỜI VỊ TRÍ TRỰC</span>`;
  if (ev.event_type === "camera_tamper") return `<span class="pill pill-danger">PHÁ HOẠI / MẤT TÍN HIỆU</span>`;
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
      <div class="ticker-item ${escapeHtml(ev.event_type || (ev.is_stranger ? "stranger" : "known"))}" onclick="openEvidence(${Number(ev.id)})">
        <img src="/snapshots/${encodeURIComponent(ev.face_crop_file || ev.snapshot_file || "")}" alt="Face" />
        <div class="ticker-info">
          <strong>${escapeHtml(ev.person_name)} · ${escapeHtml(ev.camera_name)}</strong>
          <span>${escapeHtml(ev.created_at)} · Khớp ${Number(ev.similarity || 0)}%</span>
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
      <div class="event-card ${escapeHtml(ev.event_type || (ev.is_stranger ? "stranger" : "known"))}" onclick="openEvidence(${Number(ev.id)})">
        <div class="event-top">
          ${_eventBadge(ev)}
          <span class="pill pill-muted">${escapeHtml(ev.status)}</span>
        </div>
        <div class="event-imgs">
          <img class="snap" src="/snapshots/${encodeURIComponent(ev.snapshot_file || "")}" alt="Snapshot" loading="lazy" />
          <img class="crop" src="/snapshots/${encodeURIComponent(ev.face_crop_file || ev.snapshot_file || "")}" alt="Crop" loading="lazy" />
        </div>
        ${ev.ai_summary ? `<div class="event-ai-snippet">${escapeHtml(ev.ai_summary)}</div>` : ""}
        <div class="event-meta">
          <span>${escapeHtml(ev.camera_name)} (#${Number(ev.id)})</span>
          <span>${escapeHtml(ev.created_at)}</span>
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
  const clipWrap = document.getElementById("evClipWrap");
  const vid = document.getElementById("evModalVideo");
  if (ev.clip_file) {
    vid.src = `/clips/${ev.clip_file}`;
    clipWrap.classList.remove("hidden");
  } else {
    vid.removeAttribute("src");
    clipWrap.classList.add("hidden");
  }
  document.getElementById("evModalDetails").innerHTML = `
    <div><strong>Đối tượng:</strong> ${escapeHtml(ev.person_name)}</div>
    <div><strong>Loại sự kiện:</strong> ${escapeHtml(ev.event_type)}</div>
    <div><strong>Thời gian:</strong> ${escapeHtml(ev.created_at)}</div>
    <div><strong>Độ khớp khuôn mặt:</strong> ${Number(ev.similarity || 0)}%</div>
    <div><strong>Liveness Score:</strong> ${Number(ev.liveness_score ?? 100)}%</div>
    <div><strong>Thời gian dừng:</strong> ${Number(ev.dwell_seconds ?? 0)} giây</div>
    <div><strong>Trạng thái:</strong> ${escapeHtml(ev.status)}</div>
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
  document.getElementById("cfgCamRes").value = s.CAMERA_RESOLUTION || "max_1080p";
  document.getElementById("cfgCamFps").value = s.CAMERA_TARGET_FPS || 30;
  document.getElementById("cfgJpegQ").value = s.STREAM_JPEG_QUALITY || 92;
  document.getElementById("cfgLowlight").checked = Boolean(s.CAMERA_ENHANCE_LOWLIGHT);
  document.getElementById("cfgDataDir").value = s.DATA_DIR || "";
  loadStorageStats();
  document.getElementById("cfgCooldown").value = s.ALERT_COOLDOWN_SECONDS;
  document.getElementById("cfgConfirmFrames").value = s.STRANGER_CONFIRM_FRAMES;
  document.getElementById("cfgAiProvider").value = s.AI_PROVIDER;
  document.getElementById("cfgLiveness").checked = s.LIVENESS_ENABLED;
  document.getElementById("cfgPersonNoFace").checked = s.PERSON_NO_FACE_ENABLED;
  document.getElementById("cfgFireSmoke").checked = s.FIRE_SMOKE_ENABLED;
  document.getElementById("cfgLoitering").checked = s.LOITERING_ENABLED;
  document.getElementById("cfgLoiteringSec").value = s.LOITERING_SECONDS;
  document.getElementById("cfgFallDetect").checked = s.FALL_DETECTION_ENABLED;
  document.getElementById("cfgFallSec").value = s.FALL_CONFIRM_SECONDS;
  document.getElementById("cfgPetDetect").checked = s.PET_DETECTION_ENABLED;
  document.getElementById("cfgPhoneUsage").checked = s.PHONE_USAGE_ENABLED;
  document.getElementById("cfgPhoneSec").value = s.PHONE_ALERT_SECONDS;
  document.getElementById("cfgSleepDetect").checked = s.SLEEP_DETECTION_ENABLED;
  document.getElementById("cfgSleepSec").value = s.SLEEP_ALERT_SECONDS;
  document.getElementById("cfgDeskAbsence").checked = s.DESK_ABSENCE_ENABLED;
  document.getElementById("cfgAbsenceSec").value = s.DESK_ABSENCE_SECONDS;
  document.getElementById("cfgVlmEnabled").checked = s.VLM_ENABLED;
  document.getElementById("cfgVlmProvider").value = s.VLM_PROVIDER;
  document.getElementById("cfgVlmModel").value = s.VLM_MODEL;
  document.getElementById("cfgVlmApiKey").value = s.VLM_API_KEY;
  document.getElementById("cfgVlmEndpoint").value = s.VLM_ENDPOINT;
  document.getElementById("cfgSound").checked = s.SOUND_ALERT_ENABLED;
  document.getElementById("cfgTts").checked = s.TTS_ENABLED;
  document.getElementById("cfgPopup").checked = s.DESKTOP_POPUP_ENABLED;
  document.getElementById("cfgClipRec").checked = s.CLIP_RECORDING_ENABLED;
  document.getElementById("cfgTamper").checked = s.TAMPER_ALERT_ENABLED;
  document.getElementById("cfgAttendance").checked = s.ATTENDANCE_ENABLED;
  document.getElementById("cfgWorkStart").value = s.WORK_START_TIME || "08:05";
  const asRes = await fetch("/api/system/autostart").then((r) => r.json());
  document.getElementById("cfgAutostart").checked = Boolean(asRes.enabled);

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
    DATA_DIR: document.getElementById("cfgDataDir").value.trim(),
    CAMERA_RESOLUTION: document.getElementById("cfgCamRes").value,
    CAMERA_TARGET_FPS: document.getElementById("cfgCamFps").value,
    STREAM_JPEG_QUALITY: document.getElementById("cfgJpegQ").value,
    CAMERA_ENHANCE_LOWLIGHT: document.getElementById("cfgLowlight").checked,
    FACE_MATCH_THRESHOLD: document.getElementById("cfgThreshold").value,
    ALERT_COOLDOWN_SECONDS: document.getElementById("cfgCooldown").value,
    STRANGER_CONFIRM_FRAMES: document.getElementById("cfgConfirmFrames").value,
    AI_PROVIDER: document.getElementById("cfgAiProvider").value,
    LIVENESS_ENABLED: document.getElementById("cfgLiveness").checked,
    PERSON_NO_FACE_ENABLED: document.getElementById("cfgPersonNoFace").checked,
    FIRE_SMOKE_ENABLED: document.getElementById("cfgFireSmoke").checked,
    LOITERING_ENABLED: document.getElementById("cfgLoitering").checked,
    LOITERING_SECONDS: document.getElementById("cfgLoiteringSec").value,
    FALL_DETECTION_ENABLED: document.getElementById("cfgFallDetect").checked,
    FALL_CONFIRM_SECONDS: document.getElementById("cfgFallSec").value,
    PET_DETECTION_ENABLED: document.getElementById("cfgPetDetect").checked,
    PHONE_USAGE_ENABLED: document.getElementById("cfgPhoneUsage").checked,
    PHONE_ALERT_SECONDS: document.getElementById("cfgPhoneSec").value,
    SLEEP_DETECTION_ENABLED: document.getElementById("cfgSleepDetect").checked,
    SLEEP_ALERT_SECONDS: document.getElementById("cfgSleepSec").value,
    DESK_ABSENCE_ENABLED: document.getElementById("cfgDeskAbsence").checked,
    DESK_ABSENCE_SECONDS: document.getElementById("cfgAbsenceSec").value,
    VLM_ENABLED: document.getElementById("cfgVlmEnabled").checked,
    VLM_PROVIDER: document.getElementById("cfgVlmProvider").value,
    VLM_MODEL: document.getElementById("cfgVlmModel").value.trim(),
    VLM_API_KEY: document.getElementById("cfgVlmApiKey").value.trim(),
    VLM_ENDPOINT: document.getElementById("cfgVlmEndpoint").value.trim(),
    SOUND_ALERT_ENABLED: document.getElementById("cfgSound").checked,
    TTS_ENABLED: document.getElementById("cfgTts").checked,
    DESKTOP_POPUP_ENABLED: document.getElementById("cfgPopup").checked,
    CLIP_RECORDING_ENABLED: document.getElementById("cfgClipRec").checked,
    TAMPER_ALERT_ENABLED: document.getElementById("cfgTamper").checked,
    ATTENDANCE_ENABLED: document.getElementById("cfgAttendance").checked,
    WORK_START_TIME: document.getElementById("cfgWorkStart").value.trim() || "08:05",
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
  const admPin = document.getElementById("cfgAdminPin").value.trim();
  const grdPin = document.getElementById("cfgGuardPin").value.trim();
  if (admPin) payload.ADMIN_PIN = admPin;
  if (grdPin) payload.GUARD_PIN = grdPin;
  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    return showToast(err.detail || "Thao tác yêu cầu mã PIN Admin!", "danger");
  }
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

async function silentCheckUpdate() {
  try {
    const res = await fetch("/api/update/check");
    const d = await res.json();
    latestUpdateInfo = d;
    const btn = document.getElementById("btnSidebarUpdate");
    if (btn && d.has_update && d.latest_version) {
      btn.textContent = `Có phiên bản mới v${d.latest_version} · Cập nhật`;
      btn.classList.remove("hidden");
    } else if (btn) {
      btn.classList.add("hidden");
    }
  } catch (_) {}
}

function openUpdateAndStart() {
  if (!latestUpdateInfo || !latestUpdateInfo.has_update) {
    checkAppUpdate();
    return;
  }
  const d = latestUpdateInfo;
  openModal("updateModal");
  document.getElementById("updTitle").textContent = `Có phiên bản mới v${d.latest_version}`;
  document.getElementById("updMessage").textContent = "Nhấn Cập nhật ngay để tự động tải và cài đặt phiên bản mới (giữ nguyên toàn bộ dữ liệu).";
  if (d.release_notes) {
    const notes = document.getElementById("updNotes");
    notes.textContent = d.release_notes;
    notes.classList.remove("hidden");
  }
  document.getElementById("updProgressWrap").classList.add("hidden");
  if (d.download_url) {
    document.getElementById("btnAutoInstall").classList.remove("hidden");
    document.getElementById("btnOpenRelease").classList.add("hidden");
  } else if (d.release_url) {
    const link = document.getElementById("btnOpenRelease");
    link.href = d.release_url;
    link.classList.remove("hidden");
  }
}

async function checkAppUpdate() {
  openModal("updateModal");
  document.getElementById("updTitle").textContent = "Đang kiểm tra bản cập nhật...";
  document.getElementById("updMessage").textContent = "Đang kết nối máy chủ cập nhật ICTC...";
  document.getElementById("updNotes").classList.add("hidden");
  document.getElementById("updProgressWrap").classList.add("hidden");
  document.getElementById("btnAutoInstall").classList.add("hidden");
  document.getElementById("btnOpenRelease").classList.add("hidden");

  try {
    const res = await fetch("/api/update/check");
    const d = await res.json();
    latestUpdateInfo = d;
    document.getElementById("updTitle").textContent = d.has_update
      ? `Có phiên bản mới v${d.latest_version}`
      : `Phiên bản hiện tại: v${d.current_version}`;
    document.getElementById("updMessage").textContent = d.message;
    if (d.release_notes) {
      const notes = document.getElementById("updNotes");
      notes.textContent = d.release_notes;
      notes.classList.remove("hidden");
    }
    if (d.has_update && d.download_url) {
      document.getElementById("btnAutoInstall").classList.remove("hidden");
    }
  } catch (_) {
    document.getElementById("updMessage").textContent = "Không thể kết nối máy chủ cập nhật.";
  }
}

async function startAutoUpdate() {
  if (!latestUpdateInfo || !latestUpdateInfo.download_url) return;
  document.getElementById("btnAutoInstall").disabled = true;
  document.getElementById("updProgressWrap").classList.remove("hidden");
  await fetch("/api/update/download", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      download_url: latestUpdateInfo.download_url,
      asset_name: latestUpdateInfo.asset_name,
      checksum_url: latestUpdateInfo.checksum_url,
      launch_installer: true,
    }),
  });
  const timer = setInterval(async () => {
    const p = await fetch("/api/update/progress").then((r) => r.json());
    document.getElementById("updProgressBar").style.width = `${p.progress}%`;
    document.getElementById("updProgressText").textContent = `${p.message} (${p.downloaded_mb}/${p.total_mb} MB · ${p.progress}%)`;
    if (["installing", "ready", "error"].includes(p.status)) {
      clearInterval(timer);
      document.getElementById("btnAutoInstall").disabled = false;
    }
  }, 600);
}

// ================= LICENSE, SYSTEM, AUDIT & E-MAP =================
async function loadLicense() {
  const lic = await fetch("/api/license").then((r) => r.json());
  document.getElementById("licHwid").textContent = lic.hwid;
  document.getElementById("licTierLabel").textContent = lic.tier_label;
  document.getElementById("licExpires").textContent = lic.expires_at;
  document.getElementById("licMaxCams").textContent = `${lic.max_cameras} Camera`;
  const pill = document.getElementById("licStatusPill");
  pill.textContent = lic.tier;
  pill.className = `pill ${lic.active ? "pill-safe" : "pill-danger"}`;
}

function copyHwid() {
  const txt = document.getElementById("licHwid").textContent;
  navigator.clipboard?.writeText(txt);
  showToast(`Đã sao chép mã máy: ${txt}`, "info");
}

async function activateLicense() {
  const key = document.getElementById("licKeyInput").value.trim();
  if (!key) return showToast("Vui lòng nhập License Key!", "danger");
  const res = await fetch("/api/license/activate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ license_key: key }),
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.detail || "Key không hợp lệ!", "danger");
  document.getElementById("licKeyInput").value = "";
  showToast(`Kích hoạt thành công gói ${data.license.tier_label}!`, "safe");
  loadLicense();
  loadStatus();
  loadAuditLogs();
}

async function toggleAutostart(enabled) {
  const res = await fetch("/api/system/autostart", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  const data = await res.json();
  showToast(data.message || "Đã cập nhật khởi động cùng Windows.", res.ok ? "safe" : "danger");
}

async function loadStorageStats() {
  try {
    const st = await fetch("/api/system/storage").then((r) => r.json());
    const el = document.getElementById("storageStatsLine");
    if (el) {
      el.textContent = `Đang lưu tại: ${st.data_dir} · Tổng: ${st.total_mb} MB (Ảnh: ${st.snapshots_mb} MB · Clip MP4: ${st.clips_mb} MB · Khuôn mặt: ${st.known_faces_mb} MB)`;
    }
  } catch (_) {}
}

async function openDataFolder() {
  const res = await fetch("/api/system/open-data-dir", { method: "POST" });
  const d = await res.json();
  showToast(d.message || d.detail || "Đã mở thư mục dữ liệu.", res.ok ? "safe" : "danger");
}

async function uploadRestoreFile(input) {
  if (!input.files.length) return;
  const fd = new FormData();
  fd.append("file", input.files[0]);
  const res = await fetch("/api/system/restore", { method: "POST", body: fd });
  const data = await res.json();
  input.value = "";
  showToast(data.message || data.detail, res.ok ? "safe" : "danger");
  if (res.ok) {
    loadCameras();
    loadKnownPersons();
    loadSettings();
  }
}

async function loadAuditLogs() {
  const list = await fetch("/api/audit").then((r) => r.json());
  const tb = document.getElementById("auditTableBody");
  if (!tb) return;
  tb.innerHTML = list.length
    ? list.map((a) => `<tr><td style="font-family:var(--font-mono);font-size:11px">${escapeHtml(a.created_at)}</td><td><span class="pill pill-muted">${escapeHtml(a.action)}</span></td><td>${escapeHtml(a.detail)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="muted-text">Chưa có nhật ký kiểm toán.</td></tr>`;
}

async function loadEmap() {
  const data = await fetch("/api/emap").then((r) => r.json());
  const sel = document.getElementById("emapCamSelect");
  sel.innerHTML = data.cameras.map((c) => `<option value="${c.id}">${c.name} (#${c.id})</option>`).join("");

  const img = document.getElementById("emapImg");
  const empty = document.getElementById("emapEmpty");
  if (data.image_url) {
    img.src = data.image_url;
    img.classList.remove("hidden");
    empty.classList.add("hidden");
  } else {
    img.classList.add("hidden");
    empty.classList.remove("hidden");
  }

  const camMap = Object.fromEntries(data.cameras.map((c) => [c.id, c]));
  const layer = document.getElementById("emapPinsLayer");
  layer.innerHTML = data.pins
    .filter((p) => camMap[p.camera_id])
    .map((p) => {
      const c = camMap[p.camera_id];
      const cls = c.recent_alert ? "alert" : c.connected ? "" : "offline";
      return `<div class="emap-pin ${cls}" style="left:${p.x_norm * 100}%;top:${p.y_norm * 100}%" onclick="event.stopPropagation();selectFocusCamera(${c.id});switchView('live')">
        <span class="status-dot ${c.connected ? "online" : "offline"}"></span>
        <span>${c.name}</span>
      </div>`;
    })
    .join("");
}

async function uploadEmapFile(input) {
  if (!input.files.length) return;
  const fd = new FormData();
  fd.append("file", input.files[0]);
  const res = await fetch("/api/emap/upload", { method: "POST", body: fd });
  input.value = "";
  if (res.ok) {
    showToast("Đã tải sơ đồ mặt bằng lên thành công!", "safe");
    loadEmap();
  }
}

async function onEmapClick(ev) {
  const camId = Number(document.getElementById("emapCamSelect").value);
  if (!camId) return;
  const rect = ev.currentTarget.getBoundingClientRect();
  const x = (ev.clientX - rect.left) / rect.width;
  const y = (ev.clientY - rect.top) / rect.height;
  await fetch("/api/emap/pin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ camera_id: camId, x_norm: x, y_norm: y }),
  });
  showToast("Đã lưu vị trí Camera trên sơ đồ mặt bằng!", "safe");
  loadEmap();
}

// ================= V3.0 ENTERPRISE: ONVIF, ATTENDANCE, AI PACK, GO2RTC, VOICE, PIN =================
async function scanOnvifCameras() {
  const btn = document.getElementById("btnOnvifScan");
  const box = document.getElementById("onvifResults");
  btn.disabled = true;
  btn.textContent = "Đang quét mạng LAN...";
  box.classList.remove("hidden");
  box.innerHTML = `<span class="muted-text">Đang gửi gói tin ONVIF WS-Discovery &amp; quét cổng RTSP 554...</span>`;
  try {
    const res = await fetch("/api/cameras/discover", { method: "POST" });
    const d = await res.json();
    if (!d.cameras || !d.cameras.length) {
      box.innerHTML = `<span class="muted-text">Không tìm thấy Camera IP nào đang mở cổng 554 trong mạng LAN hiện tại.</span>`;
    } else {
      box.innerHTML = d.cameras
        .map(
          (c) => `
          <div class="onvif-item">
            <div><strong>${c.brand}</strong> · <span style="font-family:var(--font-mono)">${c.ip}</span></div>
            <button class="btn-sm" onclick="fillDiscoveredCam('${c.brand} (${c.ip})', '${c.rtsp_templates[0].url}')">Chọn RTSP</button>
          </div>`
        )
        .join("");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Quét Camera LAN (ONVIF)";
  }
}

function fillDiscoveredCam(name, url) {
  document.getElementById("newCamName").value = name;
  document.getElementById("newCamSrc").value = url;
  showToast("Đã điền sẵn mẫu RTSP — bạn chỉ cần thay PASSWORD và bấm Thêm Camera!", "info");
}

async function loadAttendance() {
  const dateInput = document.getElementById("attDate");
  if (!dateInput.value) dateInput.value = new Date().toISOString().slice(0, 10);
  const d = await fetch(`/api/attendance?date=${dateInput.value}`).then((r) => r.json());
  document.getElementById("attPresent").textContent = d.summary.present;
  document.getElementById("attOnTime").textContent = d.summary.on_time;
  document.getElementById("attLate").textContent = d.summary.late;
  document.getElementById("attAbsent").textContent = d.summary.absent;
  document.getElementById("btnExportAtt").href = `/api/attendance/export?month=${dateInput.value.slice(0, 7)}`;
  const tb = document.getElementById("attTableBody");
  tb.innerHTML = d.records.length
    ? d.records
        .map(
          (r) => `<tr>
            <td><strong>${r.person_name}</strong></td>
            <td>${r.role}</td>
            <td style="font-family:var(--font-mono)">${r.first_in}</td>
            <td style="font-family:var(--font-mono)">${r.last_out}</td>
            <td style="font-family:var(--font-mono)">${r.check_count}</td>
            <td>${r.camera_name}</td>
            <td><span class="pill ${r.status === "Đúng giờ" ? "pill-safe" : "pill-warn"}">${r.status}</span></td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="7" class="muted-text">Chưa có lượt chấm công nhân sự nào trong ngày ${dateInput.value}.</td></tr>`;
}

async function loadProModulesStatus() {
  try {
    const ai = await fetch("/api/ai-pack/status").then((r) => r.json());
    document.getElementById("aiPackMeta").textContent = ai.installed
      ? `Đã cài đặt · Engine đang chạy: ${ai.active_engine.toUpperCase()}`
      : `Chưa cài (đang dùng ${ai.active_engine}) · Tải 1-Click để đạt >99% độ chính xác`;
    const g2 = await fetch("/api/go2rtc/status").then((r) => r.json());
    document.getElementById("go2rtcMeta").textContent = g2.running
      ? `Đang chạy WebRTC tại ${g2.ui_url}`
      : g2.installed
      ? "Đã cài đặt (chưa chạy)"
      : "Chưa cài đặt · Tải & cài đặt 1-Click";
  } catch (_) {}
}

async function downloadAiPack() {
  const btn = document.getElementById("btnAiPack");
  btn.disabled = true;
  await fetch("/api/ai-pack/download", { method: "POST" });
  showToast("Đang tải gói AI Tăng tốc YuNet + SFace (~38MB)...", "info");
  const t = setInterval(async () => {
    const st = await fetch("/api/ai-pack/status").then((r) => r.json());
    document.getElementById("aiPackMeta").textContent = `${st.message} (${st.progress}%)`;
    if (st.status === "done" || st.status === "error") {
      clearInterval(t);
      btn.disabled = false;
      showToast(st.message, st.status === "done" ? "safe" : "danger");
      loadStatus();
    }
  }, 1000);
}

async function downloadGo2rtc() {
  const btn = document.getElementById("btnGo2rtc");
  btn.disabled = true;
  await fetch("/api/go2rtc/download", { method: "POST" });
  showToast("Đang tải & kích hoạt go2rtc WebRTC...", "info");
  const t = setInterval(async () => {
    const g2 = await fetch("/api/go2rtc/status").then((r) => r.json());
    const dl = g2.download || {};
    document.getElementById("go2rtcMeta").textContent = `${dl.message || "Đang xử lý..."} (${dl.progress || 0}%)`;
    if (dl.status === "done" || dl.status === "error") {
      clearInterval(t);
      btn.disabled = false;
      showToast(dl.message, dl.status === "done" ? "safe" : "danger");
    }
  }, 1000);
}

async function sendVoiceText(text) {
  if (!text || !text.trim()) return;
  await fetch("/api/voice/broadcast", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: text.trim() }),
  });
  showToast("Đang phát thông báo cảnh cáo giọng nói!", "safe");
  closeModal("voiceModal");
}

async function checkAuthState() {
  const st = await fetch("/api/auth/status").then((r) => r.json());
  const lbl = document.getElementById("roleBtnText");
  if (st.role === "locked") {
    if (lbl) lbl.textContent = "Đã khóa";
    openModal("pinLockModal");
  } else {
    if (lbl) lbl.textContent = st.role === "guard" ? "Trực ban" : "Admin";
    closeModal("pinLockModal");
  }
}

function lockScreen() {
  authToken = "";
  localStorage.removeItem("ictc_auth_token");
  openModal("pinLockModal");
}

async function submitPinLogin() {
  const pin = document.getElementById("pinUnlockInput").value;
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  const d = await res.json();
  if (!res.ok) return showToast(d.detail || "Sai mã PIN!", "danger");
  authToken = d.token;
  localStorage.setItem("ictc_auth_token", authToken);
  document.getElementById("pinUnlockInput").value = "";
  document.getElementById("roleBtnText").textContent = d.role === "guard" ? "Trực ban" : "Admin";
  closeModal("pinLockModal");
  showToast(`Đã đăng nhập: ${d.label}`, "safe");
}

// ================= V3.3.0: WI-FI CSI RADAR =================
async function refreshCsiPorts() {
  try {
    const d = await fetch("/api/wifi-csi/ports").then((r) => r.json());
    const sel = document.getElementById("csiPortSel");
    if (!sel) return;
    const cur = sel.value;
    sel.innerHTML = `<option value="">-- Chọn cổng COM --</option>` +
      (d.ports || []).map((p) => `<option value="${escapeHtml(p.device)}">${escapeHtml(p.device)} (${escapeHtml(p.description)})</option>`).join("");
    if (cur) sel.value = cur;
  } catch (_) {}
}

async function loadWifiCsiStatus() {
  if (state.view !== "wificsi") return;
  try {
    const d = await fetch("/api/wifi-csi/status").then((r) => r.json());
    const stateMap = {
      OFFLINE: "NGOẠI TUYẾN",
      EMPTY: "PHÒNG TRỐNG",
      OCCUPIED_STILL: "CÓ NGƯỜI (TĨNH)",
      ACTIVE_MOTION: "CHUYỂN ĐỘNG MẠNH",
    };
    document.getElementById("csiStateVal").textContent = stateMap[d.presence_state] || d.presence_state;
    const card = document.getElementById("csiStateCard");
    card.className = `stat-card ${d.presence_state === "ACTIVE_MOTION" ? "danger" : d.presence_state === "OCCUPIED_STILL" ? "warn" : d.presence_state === "EMPTY" ? "safe" : ""}`;
    document.getElementById("csiIndexVal").textContent = Number(d.motion_index || 0).toFixed(2);
    document.getElementById("csiOccVal").textContent = d.occupancy_estimate || "0 người";
    document.getElementById("csiMetaVal").textContent = `${d.rssi} dBm · ${d.packet_count} gói`;
    document.getElementById("csiModeSel").value = d.mode || "off";
    if (d.com_port) document.getElementById("csiPortSel").value = d.com_port;
    document.getElementById("csiAlertChk").checked = Boolean(d.alert_enabled);

    const errEl = document.getElementById("csiErrorLine");
    if (d.calibrating_seconds_left > 0) {
      errEl.textContent = `Đang hiệu chuẩn nền phòng trống... còn ${d.calibrating_seconds_left} giây (vui lòng giữ phòng không có người).`;
    } else if (d.error) {
      errEl.textContent = `Trạng thái: ${d.error}`;
    } else {
      errEl.textContent = `Baseline phòng trống: σ = ${d.baseline_std} · Node kết nối: ${(d.nodes || []).join(", ") || "Chưa có"}`;
    }

    // Ve bieu do song SVG
    const svg = document.getElementById("csiWaveSvg");
    const hist = d.history || [];
    const maxY = Math.max(6.0, ...hist.map((h) => h.motion_index || 0));
    const y16 = (180 - (1.6 / maxY) * 160).toFixed(1);
    const y32 = (180 - (3.2 / maxY) * 160).toFixed(1);
    let poly = "";
    if (hist.length >= 2) {
      const pts = hist
        .map((h, i) => {
          const x = ((i / (hist.length - 1)) * 590 + 5).toFixed(1);
          const y = (180 - (Math.min(maxY, h.motion_index) / maxY) * 160).toFixed(1);
          return `${x},${y}`;
        })
        .join(" ");
      poly = `<polyline fill="none" stroke="#38bdf8" stroke-width="2.5" points="${pts}" />`;
    }
    svg.innerHTML = `
      <line x1="0" y1="${y16}" x2="600" y2="${y16}" stroke="#f59e0b" stroke-dasharray="4 4" stroke-width="1" />
      <line x1="0" y1="${y32}" x2="600" y2="${y32}" stroke="#ef4444" stroke-dasharray="4 4" stroke-width="1" />
      ${poly}
    `;
  } catch (_) {}
}

async function applyWifiCsiConfig() {
  const payload = {
    mode: document.getElementById("csiModeSel").value,
    com_port: document.getElementById("csiPortSel").value,
    alert_enabled: document.getElementById("csiAlertChk").checked,
  };
  const res = await fetch("/api/wifi-csi/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    return showToast(err.detail || "Cần quyền Admin để cấu hình Wi-Fi CSI!", "danger");
  }
  showToast(`Đã áp dụng chế độ Radar Wi-Fi CSI: ${payload.mode.toUpperCase()}`, "safe");
  loadWifiCsiStatus();
}

async function setCsiSim(scenario) {
  document.getElementById("csiModeSel").value = "simulator";
  await fetch("/api/wifi-csi/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "simulator", sim_scenario: scenario }),
  });
  showToast(`Đã chuyển kịch bản giả lập sóng Wi-Fi: ${scenario}`, "info");
  loadWifiCsiStatus();
}

async function calibrateWifiCsi() {
  const res = await fetch("/api/wifi-csi/calibrate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seconds: 10 }),
  });
  if (res.ok) {
    showToast("Đang hiệu chuẩn nền phòng trống trong 10 giây...", "info");
    loadWifiCsiStatus();
  }
}

// ================= INIT =================
checkAuthState();
connectWebSocket();
loadStatus();
loadCameras();
loadEvents();
loadAnalytics();
silentCheckUpdate();
setInterval(loadStatus, 5000);
setInterval(loadWifiCsiStatus, 1000);
setInterval(loadAnalytics, 20000);
setInterval(silentCheckUpdate, 1800000);
