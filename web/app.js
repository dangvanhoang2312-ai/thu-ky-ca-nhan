/* Single-Screen Desktop Workspace Client (127.0.0.1 Local-Only) */

function getLocalDateStr(d = new Date()) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const state = {
  lastSystemDay: getLocalDateStr(),
  selectedDate: getLocalDateStr(),
  goalsContext: { onboarding_completed: false, goals: [], fixed_routines: [], free_time_activities: [] },
  draftGoals: [],
  draftRoutines: [],
  draftFree: [],
  lastVoiceProposal: null,
  pinEnabled: false,
  notes: [],
  qaCategories: [],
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
  el.style.borderColor = isError ? "rgba(248, 113, 113, 0.65)" : "rgba(56, 189, 248, 0.55)";
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3400);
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
  if (!res.ok) throw new Error(data.detail || `Lỗi HTTP ${res.status}`);
  return data;
}

function syncDateIfMidnightPassed() {
  const nowDay = getLocalDateStr();
  if (nowDay !== state.lastSystemDay) {
    const wasOnOldToday = state.selectedDate === state.lastSystemDay;
    state.lastSystemDay = nowDay;
    if (wasOnOldToday) {
      state.selectedDate = nowDay;
      const dateInput = document.getElementById("timeline-date");
      if (dateInput) dateInput.value = nowDay;
      updateTodayButtonVisibility();
      loadTimeline().catch(() => {});
    }
  }
}

function updateTodayButtonVisibility() {
  const btn = document.getElementById("btn-today-date");
  if (btn) btn.classList.toggle("hidden", state.selectedDate === getLocalDateStr());
}

/* ==================== MODALS & RIGHT PANE ==================== */
function openGoalsModal() { document.getElementById("goals-modal").classList.remove("hidden"); }
function closeGoalsModal() { document.getElementById("goals-modal").classList.add("hidden"); }
function openSettingsModal() {
  document.getElementById("current-pin-group").classList.toggle("hidden", !state.pinEnabled);
  document.getElementById("btn-disable-pin").classList.toggle("hidden", !state.pinEnabled);
  document.getElementById("pin-setup-msg").textContent = "";
  document.getElementById("settings-modal").classList.remove("hidden");
}
function closeSettingsModal() { document.getElementById("settings-modal").classList.add("hidden"); }

function switchRightPane(paneName) {
  document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.pane === paneName));
  document.querySelectorAll(".right-pane").forEach((p) => p.classList.toggle("active", p.id === `pane-${paneName}`));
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

function setupModalsAndAuth() {
  document.getElementById("btn-open-goals").addEventListener("click", openGoalsModal);
  document.getElementById("close-goals-modal").addEventListener("click", closeGoalsModal);
  document.getElementById("btn-open-settings").addEventListener("click", openSettingsModal);
  document.getElementById("close-settings-modal").addEventListener("click", closeSettingsModal);

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchRightPane(btn.dataset.pane));
  });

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

  document.getElementById("pin-setup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const current_pin = document.getElementById("pin-current-input").value;
    const new_pin = document.getElementById("pin-new-input").value;
    try {
      await api("/api/auth/setup", { method: "POST", body: JSON.stringify({ current_pin, new_pin }) });
      state.pinEnabled = true;
      document.getElementById("btn-lock-now").classList.remove("hidden");
      document.getElementById("pin-new-input").value = "";
      document.getElementById("pin-current-input").value = "";
      document.getElementById("pin-setup-msg").textContent = "Đã lưu mã PIN!";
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
      document.getElementById("pin-setup-msg").textContent = "Đã tắt khóa PIN.";
      showBanner("Đã tắt khóa PIN.");
    } catch (err) {
      document.getElementById("pin-setup-msg").textContent = err.message;
    }
  });

  document.getElementById("btn-lock-now").addEventListener("click", async () => {
    closeSettingsModal();
    await api("/api/auth/lock", { method: "POST" });
    await checkAuthAndBoot();
  });

  document.getElementById("btn-test-toast").addEventListener("click", async () => {
    const res = await api("/api/notifier/test-toast", { method: "POST" });
    showBanner(res.message || "Đã gửi thông báo Windows!");
  });
}

/* ==================== GOALS & ONBOARDING ==================== */
async function loadGoalsContext() {
  const ctx = await api("/api/goals/context");
  state.goalsContext = ctx;
  state.draftGoals = ctx.goals.map((g) => ({ ...g }));
  state.draftRoutines = ctx.fixed_routines.map((r) => ({ ...r }));
  state.draftFree = ctx.free_time_activities.map((f) => ({ ...f }));
  document.getElementById("onboarding-pill").classList.toggle("hidden", ctx.onboarding_completed);
  renderGoalsEditor();
  if (!ctx.onboarding_completed) openGoalsModal();
}

function renderGoalsEditor() {
  document.getElementById("goals-editor-list").innerHTML = state.draftGoals.length
    ? state.draftGoals
        .map(
          (g, idx) => `<div class="editor-row"><span><strong>[P${g.priority}]</strong> ${esc(g.title)}</span><button class="btn btn-danger btn-sm" onclick="removeDraftGoal(${idx})">✕</button></div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có mục tiêu</div>`;

  document.getElementById("routines-editor-list").innerHTML = state.draftRoutines.length
    ? state.draftRoutines
        .map(
          (r, idx) => `<div class="editor-row"><span><strong>${esc(r.start_time)}–${esc(r.end_time)}</strong> ${esc(r.title)}</span><button class="btn btn-danger btn-sm" onclick="removeDraftRoutine(${idx})">✕</button></div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có khung giờ cố định</div>`;

  const goalSelect = document.getElementById("new-free-goal");
  goalSelect.innerHTML = `<option value="">-- Mục tiêu --</option>` +
    state.draftGoals.map((g) => `<option value="${esc(g.title)}">${esc(g.title)}</option>`).join("");

  document.getElementById("free-editor-list").innerHTML = state.draftFree.length
    ? state.draftFree
        .map(
          (f, idx) => `<div class="editor-row"><span><strong>[P${f.priority}]</strong> ${esc(f.title)} (${f.est_minutes}p)</span><button class="btn btn-danger btn-sm" onclick="removeDraftFree(${idx})">✕</button></div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có việc lúc rảnh</div>`;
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
      showBanner("Hãy thêm ít nhất 1 mục tiêu hiện tại!", true);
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
      closeGoalsModal();
      showBanner("Đã lưu Mục tiêu hiện tại!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

/* ==================== LEFT COLUMN: NEXT ACTION & TIMELINE ==================== */
async function loadTimeline() {
  const data = await api(`/api/scheduler/timeline?target_date=${state.selectedDate}`);
  renderNextAction(data.next_action);
  renderConflicts(data.conflicts);
  renderTimeline(data.timeline);
  renderUntimed(data.untimed_tasks);
  const s = data.stats;
  document.getElementById("mini-stats").textContent =
    `${s.done_tasks}/${s.total_tasks} xong • ${s.free_minutes}p rảnh${s.conflict_count ? ` • ${s.conflict_count} trùng` : ""}`;
}

function renderNextAction(na) {
  document.getElementById("na-title").textContent = na.title || "Không có việc tồn đọng";
  document.getElementById("na-reason").textContent = na.reason || "";
  const tags = [];
  if (na.time_window) tags.push(`<span class="badge badge-info">⏰ ${esc(na.time_window)}</span>`);
  if (na.priority) tags.push(`<span class="badge">P${na.priority}</span>`);
  document.getElementById("na-meta").innerHTML = tags.join("");

  const actions = document.getElementById("na-actions");
  if (na.kind === "onboarding_required") {
    actions.innerHTML = `<button class="btn btn-primary btn-sm" onclick="openGoalsModal()">Thiết lập</button>`;
  } else if (na.item_id) {
    actions.innerHTML = `<button class="btn btn-success btn-sm" onclick="markItemDone(${na.item_id}, 'done')">✓ Xong ngay</button>`;
  } else {
    actions.innerHTML = "";
  }
}

function renderConflicts(conflicts) {
  const box = document.getElementById("conflicts-box");
  if (!conflicts.length) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = `<strong>⚠️ Xung đột khung giờ:</strong> ` +
    conflicts.map((c) => esc(c.message)).join(" • ");
}

function renderTimeline(blocks) {
  const el = document.getElementById("timeline-list");
  if (!blocks.length) {
    el.innerHTML = `<div class="empty-state">Chưa có lịch trình trong ngày này.</div>`;
    return;
  }
  el.innerHTML = blocks
    .map((b) => {
      const isDone = b.status === "done";
      const isItem = Boolean(b.item_id);
      const subParts = [];
      if (b.goal_title) subParts.push(`🎯 ${b.goal_title}`);
      if (b.location) subParts.push(`📍 ${b.location}`);
      if (b.item_type === "free_optimized" && b.suggestion) {
        subParts.push(`Gợi ý: ${b.suggestion.goal_title} (~${b.suggestion.est_minutes}p)`);
      }

      let rightControls = "";
      if (isItem) {
        const nextStatus = isDone ? "pending" : "done";
        rightControls = `
          <button class="check-btn ${isDone ? "checked" : ""}" onclick="markItemDone(${b.item_id}, '${nextStatus}')" title="Hoàn thành">✓</button>
          <select class="btn-sm" onchange="changeItemPriority(${b.item_id}, this.value)" title="Ưu tiên">
            ${[5, 4, 3, 2, 1].map((p) => `<option value="${p}" ${Number(b.priority) === p ? "selected" : ""}>P${p}</option>`).join("")}
          </select>
          <button class="btn-icon" onclick="deleteScheduleItem(${b.item_id})" title="Xóa">✕</button>
        `;
      } else if (b.item_type === "free_optimized" && b.suggestion) {
        rightControls = `<button class="btn btn-secondary btn-sm" onclick="acceptFreeSuggestion('${esc(b.suggestion.title)}', '${b.start_time}', '${b.end_time}', ${b.suggestion.priority})">+ Chọn</button>`;
      }

      return `
        <div class="tl-item cg-${esc(b.color_group)} ${isDone ? "is-done" : ""}">
          <div class="tl-time">${esc(b.start_time)}–${esc(b.end_time)}</div>
          <div class="tl-body">
            <div class="tl-title">${esc(b.title)}</div>
            ${subParts.length ? `<div class="tl-sub">${esc(subParts.join(" • "))}</div>` : ""}
          </div>
          <div class="tl-actions">${rightControls}</div>
        </div>
      `;
    })
    .join("");
}

function renderUntimed(items) {
  const sec = document.getElementById("untimed-section");
  const el = document.getElementById("untimed-list");
  if (!items.length) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  el.innerHTML = items
    .map(
      (i) => `
      <div class="editor-row ${i.status === "done" ? "is-done" : ""}">
        <span><strong>[P${i.priority}]</strong> ${esc(i.title)}</span>
        <div class="tl-actions">
          <button class="check-btn ${i.status === "done" ? "checked" : ""}" onclick="markItemDone(${i.id}, '${i.status === "done" ? "pending" : "done"}')">✓</button>
          <button class="btn-icon" onclick="deleteScheduleItem(${i.id})">✕</button>
        </div>
      </div>`
    )
    .join("");
}

window.openGoalsModal = openGoalsModal;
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
  showBanner("Đã đưa gợi ý vào lịch!");
  await loadTimeline();
};

function setupTimelineHandlers() {
  const dateInput = document.getElementById("timeline-date");
  dateInput.value = state.selectedDate;
  updateTodayButtonVisibility();

  dateInput.addEventListener("change", () => {
    state.selectedDate = dateInput.value || getLocalDateStr();
    updateTodayButtonVisibility();
    loadTimeline();
  });

  document.getElementById("btn-today-date").addEventListener("click", () => {
    state.selectedDate = getLocalDateStr();
    dateInput.value = state.selectedDate;
    updateTodayButtonVisibility();
    loadTimeline();
  });

  document.getElementById("quick-task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("qt-title").value.trim();
    if (!title) return;
    await api("/api/scheduler/items", {
      method: "POST",
      body: JSON.stringify({
        title,
        target_date: state.selectedDate,
        start_time: document.getElementById("qt-start").value || null,
        end_time: document.getElementById("qt-end").value || null,
        item_type: document.getElementById("qt-type").value,
        priority: 3,
      }),
    });
    document.getElementById("qt-title").value = "";
    document.getElementById("qt-start").value = "";
    document.getElementById("qt-end").value = "";
    await loadTimeline();
    showBanner("Đã thêm vào lịch!");
  });
}

/* ==================== UNIFIED QUICK ACTION BAR (VOICE + PLAN + GOOGLE Q&A + UPLOAD) ==================== */
function setupQuickActionBar() {
  const input = document.getElementById("quick-command-input");
  const micBtn = document.getElementById("btn-mic-toggle");
  const micStatus = document.getElementById("mic-status");

  const runQuickPlan = async () => {
    const text = input.value.trim();
    if (!text) return showBanner("Hãy nói hoặc nhập kế hoạch trước.", true);
    switchRightPane("feed");
    try {
      const proposal = await api("/api/voice/plan", {
        method: "POST",
        body: JSON.stringify({ transcript: text, target_date: state.selectedDate }),
      });
      state.lastVoiceProposal = proposal;
      renderVoiceProposalInFeed(proposal);
    } catch (err) {
      showBanner(err.message, true);
    }
  };

  const runQuickQA = async () => {
    const question = input.value.trim();
    if (!question) return showBanner("Hãy nhập câu hỏi cần tra cứu.", true);
    switchRightPane("feed");
    const liveBox = document.getElementById("active-assistant-card");
    liveBox.classList.remove("hidden");
    liveBox.innerHTML = `<div class="muted">🔍 Đang tra cứu Google & phân tích bản chất lĩnh vực...</div>`;
    try {
      const qaRes = await api("/api/qa/ask", {
        method: "POST",
        body: JSON.stringify({ question }),
      });
      renderQAResultInFeed(qaRes);
      await loadQACategories();
      input.value = "";
    } catch (err) {
      liveBox.classList.add("hidden");
      showBanner(err.message, true);
    }
  };

  document.getElementById("btn-run-quick-input").addEventListener("click", runQuickPlan);
  document.getElementById("btn-run-qa").addEventListener("click", runQuickQA);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      const val = input.value.trim();
      if (val.endsWith("?") || /^(là gì|tại sao|như thế nào|cách |bao nhiêu|ai |ở đâu|khi nào)/i.test(val)) {
        runQuickQA();
      } else {
        runQuickPlan();
      }
    }
  });

  // Web Speech API (vi-VN)
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  micBtn.addEventListener("click", () => {
    if (!SpeechRec) {
      showBanner("Môi trường hiện tại chưa hỗ trợ SpeechRecognition; hãy gõ trực tiếp vào ô nhập.", true);
      input.focus();
      return;
    }
    if (state.isRecording && state.recognition) {
      state.recognition.stop();
      return;
    }
    const rec = new SpeechRec();
    rec.lang = "vi-VN";
    rec.continuous = false;
    rec.interimResults = true;

    rec.onstart = () => {
      state.isRecording = true;
      micBtn.classList.add("recording-pulse");
      micStatus.textContent = "Đang nghe tiếng Việt...";
    };
    rec.onresult = (event) => {
      let txt = "";
      for (let i = 0; i < event.results.length; i++) txt += event.results[i][0].transcript + " ";
      input.value = txt.trim();
    };
    rec.onerror = (ev) => {
      micStatus.textContent = `Mic: ${ev.error}`;
    };
    rec.onend = () => {
      state.isRecording = false;
      micBtn.classList.remove("recording-pulse");
      micStatus.textContent = "";
      const spoken = input.value.trim();
      if (spoken) {
        if (spoken.endsWith("?")) runQuickQA();
        else runQuickPlan();
      }
    };
    state.recognition = rec;
    rec.start();
  });

  // Region Capture + File Upload / Drag & Drop
  document.getElementById("btn-quick-capture").addEventListener("click", async () => {
    try {
      await api("/api/capture/trigger-region", { method: "POST" });
      showBanner("Kéo chọn vùng màn hình (ESC / Chuột phải / Alt+Tab để thoát).");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  const fileInput = document.getElementById("capture-file-input");
  const dropZone = document.getElementById("drop-zone");
  document.getElementById("btn-upload-trigger").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", async () => {
    if (fileInput.files.length) await uploadCaptureFile(fileInput.files[0]);
    fileInput.value = "";
  });

  dropZone.addEventListener("dragover", (e) => { e.preventDefault(); dropZone.classList.add("dragover"); });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", async (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files.length) await uploadCaptureFile(e.dataTransfer.files[0]);
  });

  document.getElementById("btn-refresh-captures").addEventListener("click", loadRecentCaptures);
}

function renderVoiceProposalInFeed(p) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden");

  let html = `
    <div class="section-row">
      <span class="badge badge-info">🎙️ Kế hoạch đề xuất (${esc(p.target_date)})</span>
      <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">✕</button>
    </div>
  `;

  if (p.conflicts?.length) {
    html += `<div class="alert-danger">${p.conflicts.map((c) => `• ${esc(c.message)}`).join("<br/>")}</div>`;
  }

  html += p.proposed_items
    .map(
      (it) => `<div class="editor-row"><span><strong>${esc(it.start_time || "Linh hoạt")}</strong> — [P${it.priority}] ${esc(it.title)}</span><span class="muted-xs">${esc(it.goal_title || "")}</span></div>`
    )
    .join("");

  if (p.proposed_items.length) {
    html += `<button class="btn btn-success btn-sm btn-block" onclick="applyVoiceProposal()">✓ Áp dụng vào lịch trình</button>`;
  }
  liveBox.innerHTML = html;
}

function renderQAResultInFeed(res) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden");
  const catAction = res.created_new_category ? "✨ Tạo mục mới" : "📂 Xếp vào mục có sẵn";
  const sourcesHtml = (res.sources || [])
    .map((s) => `<a class="source-chip" href="${esc(s.url)}" target="_blank" rel="noopener">🔗 ${esc(s.title)}</a>`)
    .join("");

  liveBox.innerHTML = `
    <div class="section-row">
      <div>
        <span class="badge badge-note">${catAction}: ${esc(res.category.name)}</span>
        ${res.subtopic ? `<span class="badge badge-info">${esc(res.subtopic)}</span>` : ""}
      </div>
      <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">✕</button>
    </div>
    <strong>${esc(res.question)}</strong>
    <div class="qa-answer-text">${esc(res.answer)}</div>
    <div class="muted-xs">${esc(res.classification_reason)} • ${esc(res.search_engine)}</div>
    ${sourcesHtml ? `<div class="qa-sources">${sourcesHtml}</div>` : ""}
  `;
}

window.applyVoiceProposal = async () => {
  if (!state.lastVoiceProposal?.proposed_items?.length) return;
  const res = await api("/api/voice/apply", {
    method: "POST",
    body: JSON.stringify({ items: state.lastVoiceProposal.proposed_items }),
  });
  document.getElementById("active-assistant-card").classList.add("hidden");
  document.getElementById("quick-command-input").value = "";
  showBanner(`Đã áp dụng ${res.saved_count} việc vào lịch!`);
  await loadTimeline();
};

async function uploadCaptureFile(file) {
  switchRightPane("feed");
  const form = new FormData();
  form.append("file", file);
  form.append("user_prompt", document.getElementById("quick-command-input").value.trim());
  try {
    const res = await api("/api/capture/upload", { method: "POST", body: form });
    showBanner(`Đã phân tích ${file.name}`);
    renderLatestCaptureHero(res);
    await loadRecentCaptures();
  } catch (err) {
    showBanner(err.message, true);
  }
}

function renderLatestCaptureHero(c) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden");
  liveBox.innerHTML = buildCaptureCardHtml(c, true);
}

function buildCaptureCardHtml(c, isHero = false) {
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
      details += `<div class="row-actions"><button class="btn btn-sm btn-primary" onclick="confirmCaptureAction(${c.id}, 'save_schedule')">✓ Lưu vào lịch</button></div>`;
    }
  } else if (cat === "exercise") {
    details = (a.solution_hints || []).map((h) => `<div class="muted">💡 ${esc(h)}</div>`).join("");
  } else if (cat === "note") {
    details = `<div class="muted">${esc(a.summary || "")}</div>`;
    if (c.status !== "confirmed") {
      details += `<div class="row-actions"><button class="btn btn-sm btn-success" onclick="confirmCaptureAction(${c.id}, 'save_note')">📒 Lưu ghi chú</button></div>`;
    }
  } else {
    details = (a.clarifying_questions || []).map((q) => `<div class="muted">❓ ${esc(q)}</div>`).join("");
  }

  return `
    <div class="${isHero ? "" : "capture-card"}">
      <div class="section-row" style="margin-bottom:4px;">
        <div>
          <span class="badge badge-${esc(cat)}">${esc(a.category_label || cat)}</span>
          ${a.engine_used ? `<span class="badge badge-info">${esc(a.engine_used)}</span>` : ""}
        </div>
        <span class="muted-xs">${c.status === "confirmed" ? "✅" : esc(c.created_at)}</span>
      </div>
      <strong>${esc(a.headline || "")}</strong>
      ${a.fallback_notice ? `<div class="error-text">${esc(a.fallback_notice)}</div>` : ""}
      <div style="margin-top:4px;">${details}</div>
    </div>
  `;
}

async function loadRecentCaptures() {
  const list = await api("/api/capture/recent?limit=6");
  const container = document.getElementById("capture-results-list");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Chưa có ảnh chụp hay tệp nào. Dùng <strong>Ctrl+Shift+S</strong> hoặc kéo-thả tệp vào thanh nhập bên trên.</div>`;
    return;
  }
  container.innerHTML = list.map((c) => buildCaptureCardHtml(c, false)).join("");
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
  document.getElementById("active-assistant-card").classList.add("hidden");
  await loadRecentCaptures();
};

/* ==================== QUICK Q&A CATEGORIES PANE ==================== */
async function loadQACategories() {
  state.qaCategories = await api("/api/qa/categories");
  const totalItems = state.qaCategories.reduce((acc, c) => acc + (c.item_count || 0), 0);
  document.getElementById("qa-count").textContent = totalItems;
  renderQACategories();
}

function renderQACategories() {
  const q = (document.getElementById("qa-search").value || "").toLowerCase();
  const container = document.getElementById("qa-categories-list");
  const filteredCats = state.qaCategories
    .map((cat) => {
      if (!q) return cat;
      const catMatch = `${cat.name} ${cat.essence_summary}`.toLowerCase().includes(q);
      const matchedItems = (cat.items || []).filter((it) =>
        `${it.question} ${it.answer} ${it.subtopic}`.toLowerCase().includes(q)
      );
      if (catMatch) return cat;
      if (matchedItems.length) return { ...cat, items: matchedItems };
      return null;
    })
    .filter(Boolean);

  if (!filteredCats.length) {
    container.innerHTML = `<div class="empty-state">Chưa có câu hỏi nào. Nhập câu hỏi ở thanh trên và bấm <strong>🔍 Hỏi nhanh</strong>.</div>`;
    return;
  }

  container.innerHTML = filteredCats
    .map(
      (cat, idx) => `
      <details class="qa-cat-card" ${idx === 0 || q ? "open" : ""}>
        <summary>
          <span>📂 ${esc(cat.name)} <span class="badge badge-info">${cat.items.length}</span></span>
          <button type="button" class="btn-icon" onclick="event.preventDefault(); deleteQACategory(${cat.id})" title="Xóa chủ đề">✕</button>
        </summary>
        ${cat.essence_summary ? `<div class="qa-cat-essence">${esc(cat.essence_summary)}</div>` : ""}
        <div class="qa-items-stack">
          ${cat.items
            .map(
              (it) => `
              <div class="qa-item-box">
                <div class="section-row">
                  <div>
                    ${it.subtopic ? `<span class="badge">${esc(it.subtopic)}</span>` : ""}
                    <span class="muted-xs">${esc(it.created_at)}</span>
                  </div>
                  <button class="btn-icon" onclick="deleteQAItem(${it.id})" title="Xóa câu hỏi">✕</button>
                </div>
                <strong>${esc(it.question)}</strong>
                <div class="qa-answer-text">${esc(it.answer)}</div>
                ${
                  it.sources?.length
                    ? `<div class="qa-sources">${it.sources
                        .map((s) => `<a class="source-chip" href="${esc(s.url)}" target="_blank" rel="noopener">🔗 ${esc(s.title)}</a>`)
                        .join("")}</div>`
                    : ""
                }
              </div>`
            )
            .join("")}
        </div>
      </details>
    `
    )
    .join("");
}

window.deleteQAItem = async (id) => {
  await api(`/api/qa/items/${id}`, { method: "DELETE" });
  await loadQACategories();
};
window.deleteQACategory = async (id) => {
  await api(`/api/qa/categories/${id}`, { method: "DELETE" });
  await loadQACategories();
};

function setupQAHandlers() {
  document.getElementById("qa-search").addEventListener("input", renderQACategories);
  document.getElementById("btn-refresh-qa").addEventListener("click", loadQACategories);
}

/* ==================== GEMINI CONFIG ==================== */
async function loadGeminiConfig() {
  try {
    const cfg = await api("/api/capture/gemini-config");
    const pill = document.getElementById("gemini-status-pill");
    const keyInput = document.getElementById("gemini-api-key");
    const modelSelect = document.getElementById("gemini-model-select");
    const toggle = document.getElementById("gemini-enabled-toggle");
    const clearBtn = document.getElementById("btn-clear-gemini");

    if (cfg.model && [...modelSelect.options].some((o) => o.value === cfg.model)) {
      modelSelect.value = cfg.model;
    }
    toggle.checked = cfg.configured ? cfg.enabled : true;
    clearBtn.classList.toggle("hidden", !cfg.configured);
    keyInput.value = "";
    keyInput.placeholder = cfg.configured ? `Đã lưu (${cfg.masked_key}) — dán để đổi` : "Dán Gemini API Key (AIza...)...";

    if (cfg.enabled) {
      pill.textContent = `🟢 ${cfg.model}`;
      pill.className = "badge badge-note";
    } else if (cfg.configured) {
      pill.textContent = `🟡 Tạm tắt`;
      pill.className = "badge badge-unclear";
    } else {
      pill.textContent = "OCR cục bộ";
      pill.className = "badge";
    }
  } catch (_) {}
}

function setupGeminiHandlers() {
  document.getElementById("btn-toggle-gemini-key").addEventListener("click", () => {
    const inp = document.getElementById("gemini-api-key");
    inp.type = inp.type === "password" ? "text" : "password";
  });

  document.getElementById("btn-save-gemini").addEventListener("click", async () => {
    const rawKey = document.getElementById("gemini-api-key").value.trim();
    const payload = {
      model: document.getElementById("gemini-model-select").value,
      enabled: document.getElementById("gemini-enabled-toggle").checked,
    };
    if (rawKey) payload.api_key = rawKey;
    try {
      await api("/api/capture/gemini-config", { method: "POST", body: JSON.stringify(payload) });
      await loadGeminiConfig();
      showBanner("Đã lưu Gemini API Key cục bộ!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-test-gemini").addEventListener("click", async () => {
    const rawKey = document.getElementById("gemini-api-key").value.trim();
    const model = document.getElementById("gemini-model-select").value;
    try {
      if (rawKey) {
        await api("/api/capture/gemini-config", { method: "POST", body: JSON.stringify({ api_key: rawKey, model, enabled: true }) });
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
    showBanner("Đã xóa Gemini API Key.");
  });
}

/* ==================== NOTES ==================== */
async function loadNotes() {
  state.notes = await api("/api/capture/notes");
  document.getElementById("notes-count").textContent = state.notes.length;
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
      <div class="section-row">
        <strong>${esc(n.title)}</strong>
        <button class="btn-icon" onclick="deleteNote(${n.id})">✕</button>
      </div>
      <div class="muted">${esc(n.summary || n.content)}</div>
      <div class="muted-xs">${esc(n.tags)} • ${esc(n.created_at)}</div>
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
  await Promise.all([loadTimeline(), loadRecentCaptures(), loadQACategories(), loadNotes(), loadGeminiConfig()]);
}

document.addEventListener("DOMContentLoaded", async () => {
  setupModalsAndAuth();
  setupGoalsHandlers();
  setupTimelineHandlers();
  setupQuickActionBar();
  setupQAHandlers();
  setupGeminiHandlers();
  setupNotesHandlers();
  await checkAuthAndBoot();

  window.addEventListener("focus", syncDateIfMidnightPassed);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncDateIfMidnightPassed();
  });

  // Sync desktop Ctrl+Shift+S captures and local day rollover automatically
  setInterval(() => {
    syncDateIfMidnightPassed();
    if (document.getElementById("pin-lock-screen").classList.contains("hidden")) {
      loadRecentCaptures().catch(() => {});
    }
  }, 6000);
});
