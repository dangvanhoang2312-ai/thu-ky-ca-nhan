/* Local-Only Personal Assistant Web Client (zero external dependencies) */

const state = {
  selectedDate: new Date().toISOString().slice(0, 10),
  goalsContext: { onboarding_completed: false, goals: [], fixed_routines: [], free_time_activities: [] },
  draftGoals: [],
  draftRoutines: [],
  draftFree: [],
  lastVoiceProposal: null,
  pinEnabled: false,
  notes: [],
  recognition: null,
  isRecording: false,
};

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

function showBanner(msg, isError = false) {
  const el = document.getElementById("toast-banner");
  el.textContent = msg;
  el.style.borderColor = isError ? "#ef4444" : "#38bdf8";
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: options.body instanceof FormData ? {} : { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    document.getElementById("pin-lock-screen").classList.remove("hidden");
    throw new Error("Ứng dụng đang khóa PIN");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Lỗi HTTP ${res.status}`);
  }
  return data;
}

/* ==================== AUTH / PIN ==================== */
async function checkAuthAndBoot() {
  const auth = await api("/api/auth/status");
  state.pinEnabled = auth.pin_enabled;
  document.getElementById("btn-lock-now").classList.toggle("hidden", !auth.pin_enabled);

  if (auth.locked) {
    document.getElementById("pin-lock-screen").classList.remove("hidden");
    return;
  }
  document.getElementById("pin-lock-screen").classList.add("hidden");
  await loadAllInitialData();
}

function setupAuthUI() {
  document.getElementById("pin-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const pin = document.getElementById("pin-login-input").value;
    const errEl = document.getElementById("pin-login-error");
    try {
      await api("/api/auth/login", { method: "POST", body: JSON.stringify({ pin }) });
      errEl.classList.add("hidden");
      document.getElementById("pin-login-input").value = "";
      await checkAuthAndBoot();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  const modal = document.getElementById("pin-setup-modal");
  document.getElementById("btn-pin-settings").addEventListener("click", () => {
    document.getElementById("current-pin-group").classList.toggle("hidden", !state.pinEnabled);
    document.getElementById("btn-disable-pin").classList.toggle("hidden", !state.pinEnabled);
    document.getElementById("pin-setup-msg").textContent = "";
    modal.classList.remove("hidden");
  });
  document.getElementById("close-pin-modal").addEventListener("click", () => modal.classList.add("hidden"));

  document.getElementById("pin-setup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const current_pin = document.getElementById("pin-current-input").value;
    const new_pin = document.getElementById("pin-new-input").value;
    try {
      await api("/api/auth/setup", { method: "POST", body: JSON.stringify({ current_pin, new_pin }) });
      state.pinEnabled = true;
      document.getElementById("btn-lock-now").classList.remove("hidden");
      modal.classList.add("hidden");
      showBanner("Đã bật khóa PIN cục bộ!");
    } catch (err) {
      document.getElementById("pin-setup-msg").textContent = err.message;
    }
  });

  document.getElementById("btn-disable-pin").addEventListener("click", async () => {
    const pin = document.getElementById("pin-current-input").value;
    if (!pin) {
      document.getElementById("pin-setup-msg").textContent = "Nhập mã PIN hiện tại để tắt.";
      return;
    }
    try {
      await api("/api/auth/disable", { method: "POST", body: JSON.stringify({ pin }) });
      state.pinEnabled = false;
      document.getElementById("btn-lock-now").classList.add("hidden");
      modal.classList.add("hidden");
      showBanner("Đã tắt khóa PIN.");
    } catch (err) {
      document.getElementById("pin-setup-msg").textContent = err.message;
    }
  });

  document.getElementById("btn-lock-now").addEventListener("click", async () => {
    await api("/api/auth/lock", { method: "POST" });
    await checkAuthAndBoot();
  });
}

/* ==================== TABS ==================== */
function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
}

function setupTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.getElementById("btn-goto-onboarding").addEventListener("click", () => switchTab("goals"));
}

/* ==================== GOALS & ONBOARDING ==================== */
async function loadGoalsContext() {
  const ctx = await api("/api/goals/context");
  state.goalsContext = ctx;
  state.draftGoals = ctx.goals.map((g) => ({ ...g }));
  state.draftRoutines = ctx.fixed_routines.map((r) => ({ ...r }));
  state.draftFree = ctx.free_time_activities.map((f) => ({ ...f }));

  document.getElementById("onboarding-pill").classList.toggle("hidden", ctx.onboarding_completed);
  document.getElementById("onboarding-banner").classList.toggle("hidden", ctx.onboarding_completed);

  renderGoalsEditor();
  if (!ctx.onboarding_completed) {
    switchTab("goals");
  }
}

function renderGoalsEditor() {
  const goalsList = document.getElementById("goals-editor-list");
  goalsList.innerHTML = state.draftGoals.length
    ? state.draftGoals
        .map(
          (g, idx) => `
      <div class="editor-row">
        <div><strong>[P${g.priority}] ${esc(g.title)}</strong> <span class="muted">${esc(g.keywords || "")}</span></div>
        <button class="btn btn-danger btn-sm" onclick="removeDraftGoal(${idx})">Xóa</button>
      </div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có mục tiêu nào. Hãy thêm ít nhất 1 mục tiêu ưu tiên.</div>`;

  const routinesList = document.getElementById("routines-editor-list");
  routinesList.innerHTML = state.draftRoutines.length
    ? state.draftRoutines
        .map(
          (r, idx) => `
      <div class="editor-row">
        <div><strong>${esc(r.start_time)}–${esc(r.end_time)}</strong> ${esc(r.title)} <span class="muted">(${esc(r.days_of_week)})</span></div>
        <button class="btn btn-danger btn-sm" onclick="removeDraftRoutine(${idx})">Xóa</button>
      </div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có khung giờ cố định (Ngủ, Ăn trưa, Tập thể dục...).</div>`;

  const goalSelect = document.getElementById("new-free-goal");
  goalSelect.innerHTML = `<option value="">-- Gắn với mục tiêu (tùy chọn) --</option>` +
    state.draftGoals.map((g) => `<option value="${esc(g.title)}">${esc(g.title)}</option>`).join("");

  const freeList = document.getElementById("free-editor-list");
  freeList.innerHTML = state.draftFree.length
    ? state.draftFree
        .map(
          (f, idx) => `
      <div class="editor-row">
        <div><strong>[P${f.priority}] ${esc(f.title)}</strong> <span class="muted">~${f.est_minutes}p ${f.goal_title ? "• " + esc(f.goal_title) : ""}</span></div>
        <button class="btn btn-danger btn-sm" onclick="removeDraftFree(${idx})">Xóa</button>
      </div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có việc muốn làm khi có thời gian rảnh.</div>`;
}

window.removeDraftGoal = (idx) => { state.draftGoals.splice(idx, 1); renderGoalsEditor(); };
window.removeDraftRoutine = (idx) => { state.draftRoutines.splice(idx, 1); renderGoalsEditor(); };
window.removeDraftFree = (idx) => { state.draftFree.splice(idx, 1); renderGoalsEditor(); };

function setupGoalsHandlers() {
  document.getElementById("btn-add-goal-row").addEventListener("click", () => {
    const title = document.getElementById("new-goal-title").value.trim();
    if (!title) return;
    state.draftGoals.push({
      title,
      priority: Number(document.getElementById("new-goal-prio").value),
      keywords: document.getElementById("new-goal-kw").value.trim(),
      description: "",
    });
    document.getElementById("new-goal-title").value = "";
    document.getElementById("new-goal-kw").value = "";
    renderGoalsEditor();
  });

  document.getElementById("btn-add-routine-row").addEventListener("click", () => {
    const title = document.getElementById("new-routine-title").value.trim();
    const start_time = document.getElementById("new-routine-start").value;
    const end_time = document.getElementById("new-routine-end").value;
    if (!title || !start_time || !end_time) return;
    state.draftRoutines.push({
      title,
      start_time,
      end_time,
      days_of_week: document.getElementById("new-routine-days").value,
      category: "routine",
    });
    document.getElementById("new-routine-title").value = "";
    renderGoalsEditor();
  });

  document.getElementById("btn-add-free-row").addEventListener("click", () => {
    const title = document.getElementById("new-free-title").value.trim();
    if (!title) return;
    state.draftFree.push({
      title,
      est_minutes: Number(document.getElementById("new-free-mins").value || 30),
      priority: Number(document.getElementById("new-free-prio").value),
      goal_title: document.getElementById("new-free-goal").value || null,
    });
    document.getElementById("new-free-title").value = "";
    renderGoalsEditor();
  });

  document.getElementById("btn-save-onboarding").addEventListener("click", async () => {
    if (!state.draftGoals.length) {
      showBanner("Vui lòng thêm ít nhất 1 mục tiêu hiện tại!", true);
      return;
    }
    try {
      await api("/api/goals/onboarding", {
        method: "POST",
        body: JSON.stringify({
          goals: state.draftGoals,
          fixed_routines: state.draftRoutines,
          free_time_activities: state.draftFree,
          replace_existing: true,
        }),
      });
      await loadGoalsContext();
      await loadTimeline();
      const status = document.getElementById("goals-save-status");
      status.textContent = "Đã lưu Mục tiêu hiện tại! Mọi gợi ý lịch trình từ giờ sẽ đối chiếu theo cấu hình mới này.";
      status.classList.remove("hidden");
      showBanner("Đã cập nhật Mục tiêu hiện tại!");
      switchTab("dashboard");
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

/* ==================== DASHBOARD & TIMELINE ==================== */
async function loadTimeline() {
  const data = await api(`/api/scheduler/timeline?target_date=${state.selectedDate}`);
  renderNextAction(data.next_action);
  renderStats(data.stats);
  renderConflicts(data.conflicts);
  renderTimeline(data.timeline);
  renderUntimed(data.untimed_tasks);
}

function renderNextAction(na) {
  document.getElementById("na-title").textContent = na.title || "Không có việc tồn đọng";
  document.getElementById("na-reason").textContent = na.reason || "";
  const meta = document.getElementById("na-meta");
  const tags = [];
  if (na.time_window) tags.push(`<span class="badge badge-info">⏰ ${esc(na.time_window)}</span>`);
  if (na.priority) tags.push(`<span class="badge">Ưu tiên P${na.priority}</span>`);
  meta.innerHTML = tags.join("");

  const actions = document.getElementById("na-actions");
  if (na.kind === "onboarding_required") {
    actions.innerHTML = `<button class="btn btn-primary" onclick="switchTab('goals')">Thiết lập Mục tiêu</button>`;
  } else if (na.item_id) {
    actions.innerHTML = `<button class="btn btn-success" onclick="markItemDone(${na.item_id}, 'done')">✓ Hoàn thành ngay</button>`;
  } else {
    actions.innerHTML = "";
  }
}

function renderStats(stats) {
  document.getElementById("stat-total").textContent = stats.total_tasks;
  document.getElementById("stat-done").textContent = stats.done_tasks;
  document.getElementById("stat-conflicts").textContent = stats.conflict_count;
  document.getElementById("stat-free").textContent = `${stats.free_minutes}p`;
}

function renderConflicts(conflicts) {
  const box = document.getElementById("conflicts-box");
  if (!conflicts.length) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = `<div><strong>⚠️ Phát hiện ${conflicts.length} xung đột khung giờ:</strong><br/>` +
    conflicts.map((c) => `• ${esc(c.message)}`).join("<br/>") + `</div>`;
}

function renderTimeline(blocks) {
  const el = document.getElementById("timeline-list");
  if (!blocks.length) {
    el.innerHTML = `<div class="empty-state">Chưa có lịch trình trong ngày này.</div>`;
    return;
  }
  el.innerHTML = blocks
    .map((b) => {
      const doneCls = b.status === "done" ? "is-done" : "";
      const isItem = Boolean(b.item_id);
      const subParts = [];
      if (b.goal_title) subParts.push(`🎯 ${b.goal_title}`);
      if (b.location) subParts.push(`📍 ${b.location}`);
      if (b.item_type === "free_optimized" && b.suggestion) {
        subParts.push(`✨ Gợi ý theo: ${b.suggestion.goal_title} (~${b.suggestion.est_minutes}p)`);
      }

      let actionsHtml = "";
      if (isItem) {
        const nextStatus = b.status === "done" ? "pending" : "done";
        actionsHtml = `
          <button class="btn btn-sm ${b.status === "done" ? "btn-secondary" : "btn-success"}" onclick="markItemDone(${b.item_id}, '${nextStatus}')">
            ${b.status === "done" ? "Hoàn tác" : "✓ Xong"}
          </button>
          <select class="btn-sm" onchange="changeItemPriority(${b.item_id}, this.value)" title="Đổi ưu tiên nhanh">
            ${[5, 4, 3, 2, 1].map((p) => `<option value="${p}" ${Number(b.priority) === p ? "selected" : ""}>P${p}</option>`).join("")}
          </select>
          <button class="btn btn-danger btn-sm" onclick="deleteScheduleItem(${b.item_id})">✕</button>
        `;
      } else if (b.item_type === "free_optimized" && b.suggestion) {
        actionsHtml = `<button class="btn btn-sm btn-primary" onclick="acceptFreeSuggestion('${esc(b.suggestion.title)}', '${b.start_time}', '${b.end_time}', ${b.suggestion.priority})">+ Lên lịch</button>`;
      }

      return `
        <div class="tl-item cg-${esc(b.color_group)} ${doneCls}">
          <div class="tl-time">${esc(b.start_time)} – ${esc(b.end_time)}</div>
          <div class="tl-body">
            <div class="tl-title">${esc(b.title)}</div>
            <div class="tl-sub">${esc(subParts.join(" • "))}</div>
          </div>
          <div class="tl-actions">${actionsHtml}</div>
        </div>
      `;
    })
    .join("");
}

function renderUntimed(items) {
  const el = document.getElementById("untimed-list");
  if (!items.length) {
    el.innerHTML = `<div class="empty-state">Không có việc chưa gán giờ.</div>`;
    return;
  }
  el.innerHTML = items
    .map(
      (i) => `
    <div class="editor-row ${i.status === "done" ? "is-done" : ""}">
      <div><strong>[P${i.priority}] ${esc(i.title)}</strong></div>
      <div class="tl-actions">
        <button class="btn btn-sm btn-success" onclick="markItemDone(${i.id}, '${i.status === "done" ? "pending" : "done"}')">${i.status === "done" ? "↺" : "✓"}</button>
        <button class="btn btn-sm btn-danger" onclick="deleteScheduleItem(${i.id})">✕</button>
      </div>
    </div>`
    )
    .join("");
}

window.markItemDone = async (id, status) => {
  await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
  await loadTimeline();
};
window.changeItemPriority = async (id, priority) => {
  await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ priority: Number(priority) }) });
  await loadTimeline();
};
window.deleteScheduleItem = async (id) => {
  await api(`/api/scheduler/items/${id}`, { method: "DELETE" });
  await loadTimeline();
};
window.acceptFreeSuggestion = async (title, start_time, end_time, priority) => {
  await api("/api/scheduler/items", {
    method: "POST",
    body: JSON.stringify({ title, target_date: state.selectedDate, start_time, end_time, item_type: "task", priority, source: "free_optimized" }),
  });
  showBanner("Đã đưa gợi ý giờ rảnh vào lịch!");
  await loadTimeline();
};

function setupDashboardHandlers() {
  const dateInput = document.getElementById("timeline-date");
  dateInput.value = state.selectedDate;
  dateInput.addEventListener("change", () => {
    state.selectedDate = dateInput.value;
    loadTimeline();
  });
  document.getElementById("btn-today").addEventListener("click", () => {
    state.selectedDate = new Date().toISOString().slice(0, 10);
    dateInput.value = state.selectedDate;
    loadTimeline();
  });

  document.getElementById("quick-task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("qt-title").value.trim();
    const start_time = document.getElementById("qt-start").value || null;
    const end_time = document.getElementById("qt-end").value || null;
    try {
      await api("/api/scheduler/items", {
        method: "POST",
        body: JSON.stringify({
          title,
          target_date: state.selectedDate,
          start_time,
          end_time,
          item_type: document.getElementById("qt-type").value,
          priority: Number(document.getElementById("qt-priority").value),
        }),
      });
      document.getElementById("qt-title").value = "";
      await loadTimeline();
      showBanner("Đã thêm vào lịch!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-test-toast").addEventListener("click", async () => {
    const res = await api("/api/notifier/test-toast", { method: "POST" });
    showBanner(res.message || "Đã gửi thông báo Windows Toast!");
  });
}

/* ==================== VOICE-TO-PLAN ==================== */
function setupVoiceHandlers() {
  document.getElementById("voice-target-date").value = state.selectedDate;
  const micBtn = document.getElementById("btn-mic-toggle");
  const micStatus = document.getElementById("mic-status");
  const textarea = document.getElementById("voice-transcript");

  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    micStatus.textContent = "Trình duyệt này chưa hỗ trợ Web Speech API; bạn hãy nhập văn bản trực tiếp hoặc mở bằng Edge/Chrome.";
  }

  micBtn.addEventListener("click", () => {
    if (!SpeechRec) {
      showBanner("Trình duyệt không hỗ trợ SpeechRecognition API.", true);
      return;
    }
    if (state.isRecording && state.recognition) {
      state.recognition.stop();
      return;
    }
    const rec = new SpeechRec();
    rec.lang = "vi-VN";
    rec.continuous = true;
    rec.interimResults = true;
    let finalTxt = textarea.value ? textarea.value + " " : "";

    rec.onstart = () => {
      state.isRecording = true;
      micBtn.classList.add("recording-pulse");
      micBtn.textContent = "⏹️ Dừng thu âm";
      micStatus.textContent = "Đang lắng nghe tiếng Việt...";
    };
    rec.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const txt = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalTxt += txt + " ";
        else interim += txt;
      }
      textarea.value = (finalTxt + interim).trim();
    };
    rec.onerror = (ev) => {
      micStatus.textContent = `Lỗi thu âm: ${ev.error}`;
    };
    rec.onend = () => {
      state.isRecording = false;
      micBtn.classList.remove("recording-pulse");
      micBtn.textContent = "🎤 Bắt đầu nói (vi-VN)";
      micStatus.textContent = "Đã dừng thu âm.";
    };
    state.recognition = rec;
    rec.start();
  });

  document.getElementById("btn-voice-analyze").addEventListener("click", async () => {
    const transcript = textarea.value.trim();
    if (!transcript) {
      showBanner("Hãy nói hoặc nhập kế hoạch trước!", true);
      return;
    }
    try {
      const proposal = await api("/api/voice/plan", {
        method: "POST",
        body: JSON.stringify({
          transcript,
          target_date: document.getElementById("voice-target-date").value || null,
        }),
      });
      state.lastVoiceProposal = proposal;
      renderVoiceProposal(proposal);
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

function renderVoiceProposal(p) {
  const box = document.getElementById("voice-result-box");
  box.classList.remove("empty-state");
  let html = `<p><strong>Ngày lập lịch:</strong> ${esc(p.target_date)}</p>`;

  if (p.conflicts?.length) {
    html += `<div class="alert alert-danger"><div><strong>⚠️ Cảnh báo xung đột:</strong><br/>` +
      p.conflicts.map((c) => `• ${esc(c.message)}`).join("<br/>") + `</div></div>`;
  }

  html += `<div class="timeline-list">` +
    p.proposed_items
      .map(
        (it) => `
      <div class="tl-item cg-${it.item_type === "deadline" ? "deadline" : "task"}">
        <div class="tl-time">${esc(it.start_time || "Chưa gán")} – ${esc(it.end_time || "")}</div>
        <div class="tl-body">
          <div class="tl-title">[P${it.priority}] ${esc(it.title)}</div>
          <div class="tl-sub">${esc(it.notes || "")}</div>
        </div>
      </div>`
      )
      .join("") + `</div>`;

  if (p.remaining_free_slots?.length) {
    html += `<h4 style="margin:12px 0 6px;">✨ Gợi ý cho khoảng trống còn lại (theo Mục tiêu hiện tại):</h4>` +
      p.remaining_free_slots
        .slice(0, 3)
        .map((s) => `<div class="muted">• ${s.start_time}–${s.end_time} (${s.duration_minutes}p): ${s.suggestion ? esc(s.suggestion.title) : "Chưa có gợi ý"}</div>`)
        .join("");
  }

  if (p.proposed_items.length) {
    html += `<button class="btn btn-success btn-block" style="margin-top:12px;" onclick="applyVoiceProposal()">✓ Áp dụng kế hoạch này vào lịch</button>`;
  }
  box.innerHTML = html;
}

window.applyVoiceProposal = async () => {
  if (!state.lastVoiceProposal?.proposed_items?.length) return;
  const res = await api("/api/voice/apply", {
    method: "POST",
    body: JSON.stringify({ items: state.lastVoiceProposal.proposed_items }),
  });
  showBanner(`Đã thêm ${res.saved_count} mục vào lịch!`);
  await loadTimeline();
  switchTab("dashboard");
};

/* ==================== SMART CAPTURE & PORTAL + GEMINI API ==================== */
async function loadGeminiConfig() {
  try {
    const cfg = await api("/api/capture/gemini-config");
    const pill = document.getElementById("gemini-status-pill");
    const keyInput = document.getElementById("gemini-api-key");
    const modelSelect = document.getElementById("gemini-model-select");
    const toggle = document.getElementById("gemini-enabled-toggle");
    const clearBtn = document.getElementById("btn-clear-gemini");

    if (cfg.model) {
      if (![...modelSelect.options].some((o) => o.value === cfg.model)) {
        const opt = document.createElement("option");
        opt.value = cfg.model;
        opt.textContent = cfg.model;
        modelSelect.appendChild(opt);
      }
      modelSelect.value = cfg.model;
    }

    toggle.checked = cfg.configured ? cfg.enabled : true;
    clearBtn.classList.toggle("hidden", !cfg.configured);
    keyInput.value = "";
    keyInput.placeholder = cfg.configured
      ? `Đã lưu key cục bộ (${cfg.masked_key}) — dán key mới nếu muốn đổi`
      : "Dán Gemini API Key (AIza...) vào đây...";

    if (cfg.enabled) {
      pill.textContent = `🟢 Gemini đang bật (${cfg.model} • ${cfg.masked_key})`;
      pill.className = "badge badge-note";
    } else if (cfg.configured) {
      pill.textContent = `🟡 Đã lưu Key (${cfg.masked_key}) nhưng đang tạm tắt`;
      pill.className = "badge badge-unclear";
    } else {
      pill.textContent = "⚪ Đang dùng OCR cục bộ offline";
      pill.className = "badge";
    }
  } catch (_) {}
}

function setupCaptureHandlers() {
  document.getElementById("btn-toggle-gemini-key").addEventListener("click", () => {
    const inp = document.getElementById("gemini-api-key");
    inp.type = inp.type === "password" ? "text" : "password";
  });

  document.getElementById("btn-save-gemini").addEventListener("click", async () => {
    const rawKey = document.getElementById("gemini-api-key").value.trim();
    const model = document.getElementById("gemini-model-select").value;
    const enabled = document.getElementById("gemini-enabled-toggle").checked;
    const payload = { model, enabled };
    if (rawKey) payload.api_key = rawKey;
    try {
      await api("/api/capture/gemini-config", { method: "POST", body: JSON.stringify(payload) });
      await loadGeminiConfig();
      showBanner("Đã lưu cấu hình Gemini API vào file cục bộ (gitignored)!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-test-gemini").addEventListener("click", async () => {
    const rawKey = document.getElementById("gemini-api-key").value.trim();
    const model = document.getElementById("gemini-model-select").value;
    try {
      if (rawKey) {
        await api("/api/capture/gemini-config", {
          method: "POST",
          body: JSON.stringify({ api_key: rawKey, model, enabled: true }),
        });
        await loadGeminiConfig();
      }
      const res = await api("/api/capture/gemini-test", { method: "POST" });
      showBanner(res.message || "Kết nối Gemini thành công!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-clear-gemini").addEventListener("click", async () => {
    await api("/api/capture/gemini-config", { method: "DELETE" });
    await loadGeminiConfig();
    showBanner("Đã xóa Gemini API Key cục bộ.");
  });

  const triggerRegion = async () => {
    try {
      await api("/api/capture/trigger-region", { method: "POST" });
      showBanner("Hãy kéo chuột chọn vùng màn hình (nhấn ESC để hủy).");
    } catch (err) {
      showBanner(err.message, true);
    }
  };
  document.getElementById("btn-quick-capture").addEventListener("click", triggerRegion);
  document.getElementById("btn-trigger-region-tab").addEventListener("click", triggerRegion);

  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("capture-file-input");
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("dragover"); });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", async (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) await uploadCaptureFile(e.dataTransfer.files[0]);
  });
  fileInput.addEventListener("change", async () => {
    if (fileInput.files.length) await uploadCaptureFile(fileInput.files[0]);
    fileInput.value = "";
  });

  document.getElementById("btn-analyze-text-capture").addEventListener("click", async () => {
    const raw_text = document.getElementById("capture-raw-text").value.trim();
    const user_prompt = document.getElementById("capture-prompt").value.trim();
    if (!raw_text) return showBanner("Hãy dán nội dung cần phân tích.", true);
    const input_type = raw_text.includes("<table") || raw_text.includes("<html") ? "html" : "text";
    await api("/api/capture/text", { method: "POST", body: JSON.stringify({ raw_text, input_type, user_prompt }) });
    document.getElementById("capture-raw-text").value = "";
    await loadRecentCaptures();
    showBanner("Đã phân tích xong!");
  });

  document.getElementById("btn-refresh-captures").addEventListener("click", loadRecentCaptures);
}

async function uploadCaptureFile(file) {
  const form = new FormData();
  form.append("file", file);
  form.append("user_prompt", document.getElementById("capture-prompt").value.trim());
  try {
    await api("/api/capture/upload", { method: "POST", body: form });
    await loadRecentCaptures();
    showBanner(`Đã phân tích tệp ${file.name}!`);
  } catch (err) {
    showBanner(err.message, true);
  }
}

async function loadRecentCaptures() {
  const list = await api("/api/capture/recent?limit=8");
  const container = document.getElementById("capture-results-list");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Chưa có ảnh chụp hoặc tệp portal nào. Nhấn Ctrl+Shift+S hoặc kéo-thả tệp vào ô bên trái.</div>`;
    return;
  }
  container.innerHTML = list
    .map((c) => {
      const a = c.analysis || {};
      const cat = a.category || "unclear";
      let details = "";
      if (cat === "schedule" && a.events?.length) {
        details = a.events
          .map(
            (ev) => `<div class="muted">• ${esc(ev.target_date)} ${esc(ev.start_time || "--:--")} — <strong>${esc(ev.title)}</strong> ${ev.already_exists ? '<span class="badge">Đã có</span>' : '<span class="badge badge-note">Mới</span>'}</div>`
          )
          .join("");
        if (c.status !== "confirmed") {
          details += `<div class="row-actions"><button class="btn btn-sm btn-primary" onclick="confirmCaptureAction(${c.id}, 'save_schedule')">✓ Xác nhận lưu vào lịch (tránh trùng)</button></div>`;
        }
      } else if (cat === "exercise") {
        details = (a.solution_hints || []).map((h) => `<div class="muted">💡 ${esc(h)}</div>`).join("");
      } else if (cat === "note") {
        details = `<div class="muted">${esc(a.summary || "")}</div>`;
        if (c.status !== "confirmed") {
          details += `<div class="row-actions"><button class="btn btn-sm btn-success" onclick="confirmCaptureAction(${c.id}, 'save_note')">📒 Lưu vào Kho ghi chú</button></div>`;
        }
      } else {
        details = (a.clarifying_questions || []).map((q) => `<div class="muted">❓ ${esc(q)}</div>`).join("");
      }

      return `
        <div class="capture-card">
          <div class="card-header" style="margin-bottom:6px;">
            <div>
              <span class="badge badge-${esc(cat)}">${esc(a.category_label || cat)}</span>
              ${a.engine_used ? `<span class="badge badge-info">${esc(a.engine_used)}</span>` : ""}
            </div>
            <span class="muted">${esc(c.created_at)} • ${c.status === "confirmed" ? "✅ Đã xử lý" : "⏳ Chờ"}</span>
          </div>
          <strong>${esc(a.headline || "")}</strong>
          ${a.fallback_notice ? `<div class="error-text">${esc(a.fallback_notice)}</div>` : ""}
          <div style="margin-top:6px;">${details}</div>
        </div>
      `;
    })
    .join("");
}

window.confirmCaptureAction = async (captureId, action) => {
  const res = await api(`/api/capture/${captureId}/confirm`, { method: "POST", body: JSON.stringify({ action }) });
  if (action === "save_schedule") {
    showBanner(`Đã lưu ${res.saved_count} lịch mới (bỏ qua ${res.skipped_duplicates} trùng).`);
    await loadTimeline();
  } else if (action === "save_note") {
    showBanner("Đã lưu vào Kho ghi chú!");
    await loadNotes();
  }
  await loadRecentCaptures();
};

/* ==================== NOTES ==================== */
async function loadNotes() {
  state.notes = await api("/api/capture/notes");
  renderNotes();
}

function renderNotes() {
  const q = (document.getElementById("notes-search").value || "").toLowerCase();
  const filtered = state.notes.filter((n) => `${n.title} ${n.summary} ${n.content} ${n.tags}`.toLowerCase().includes(q));
  const el = document.getElementById("notes-list");
  if (!filtered.length) {
    el.innerHTML = `<div class="empty-state">Chưa có ghi chú nào.</div>`;
    return;
  }
  el.innerHTML = filtered
    .map(
      (n) => `
    <div class="note-card">
      <div class="card-header" style="margin-bottom:4px;">
        <strong>${esc(n.title)}</strong>
        <button class="btn btn-danger btn-sm" onclick="deleteNote(${n.id})">✕</button>
      </div>
      <div class="muted">${esc(n.summary || n.content)}</div>
      <div class="muted" style="margin-top:4px;font-size:0.76rem;">${esc(n.tags)} • ${esc(n.created_at)}</div>
    </div>`
    )
    .join("");
}

window.deleteNote = async (id) => {
  await api(`/api/capture/notes/${id}`, { method: "DELETE" });
  await loadNotes();
};

function setupNotesHandlers() {
  document.getElementById("manual-note-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/capture/notes", {
      method: "POST",
      body: JSON.stringify({
        title: document.getElementById("note-title").value,
        content: document.getElementById("note-content").value,
        tags: document.getElementById("note-tags").value,
      }),
    });
    document.getElementById("note-title").value = "";
    document.getElementById("note-content").value = "";
    document.getElementById("note-tags").value = "";
    await loadNotes();
    showBanner("Đã lưu ghi chú!");
  });
  document.getElementById("notes-search").addEventListener("input", renderNotes);
}

/* ==================== BOOTSTRAP ==================== */
async function loadAllInitialData() {
  await loadGoalsContext();
  await Promise.all([loadTimeline(), loadRecentCaptures(), loadNotes(), loadGeminiConfig()]);
}

document.addEventListener("DOMContentLoaded", async () => {
  setupAuthUI();
  setupTabs();
  setupGoalsHandlers();
  setupDashboardHandlers();
  setupVoiceHandlers();
  setupCaptureHandlers();
  setupNotesHandlers();
  await checkAuthAndBoot();
  // Lightweight local polling to sync desktop Ctrl+Shift+S captures into open Dashboard
  setInterval(() => {
    if (document.getElementById("pin-lock-screen").classList.contains("hidden")) {
      loadRecentCaptures().catch(() => {});
    }
  }, 8000);
});
