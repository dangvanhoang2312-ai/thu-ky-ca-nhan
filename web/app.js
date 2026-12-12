/* Single-Screen Desktop Workspace Client (127.0.0.1 Local-Only) */

function foldVn(str) {
  return String(str || "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

async function withButtonBusy(btnOrEl, busyLabel, fn) {
  const btn = typeof btnOrEl === "string" ? document.getElementById(btnOrEl) : btnOrEl;
  if (!btn || !(btn instanceof HTMLElement)) return fn();
  if (btn.dataset.busyLock === "1") return;
  btn.dataset.busyLock = "1";
  const wasDisabled = Boolean(btn.disabled);
  const labelSpan = btn.querySelector("span:last-child");
  const prevText = labelSpan ? labelSpan.textContent : btn.textContent;
  btn.disabled = true;
  btn.classList.add("is-loading");
  if (busyLabel) {
    if (labelSpan) labelSpan.textContent = busyLabel;
    else btn.textContent = busyLabel;
  }
  try {
    return await fn();
  } finally {
    delete btn.dataset.busyLock;
    btn.disabled = wasDisabled;
    btn.classList.remove("is-loading");
    if (busyLabel) {
      if (labelSpan) labelSpan.textContent = prevText;
      else btn.textContent = prevText;
    }
  }
}

function getLocalDateStr(d = new Date()) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function isDateLocked(dateStr) {
  if (!dateStr || !/^\d{4}-\d{2}-\d{2}$/.test(String(dateStr))) return false;
  const [y, m, d] = String(dateStr).split("-").map(Number);
  const now = new Date();
  const todayUtc = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const targetUtc = Date.UTC(y, m - 1, d);
  return Math.round((todayUtc - targetUtc) / 86400000) > 5;
}

function defaultTitleForCategory(cat) {
  const c = String(cat || "").trim().toLowerCase();
  if (c === "sleep" || c === "fixed") return "Cố định / Ngủ";
  if (c === "work" || !c) return "Học tập & Làm việc";
  return "Sinh hoạt & Rảnh";
}

function isElearningBlock(b) {
  if (!b) return false;
  if (b.is_elearning || b.item_type === "elearning") return true;
  return /\be[\s\-]?learning\b/i.test(`${b.location || ""} ${b.title || ""} ${b.notes || ""}`);
}

function updateDateLockUI(lockedFlag = null) {
  const locked = lockedFlag !== null ? Boolean(lockedFlag) : isDateLocked(state.selectedDate);
  document.getElementById("date-lock-badge")?.classList.toggle("hidden", !locked);
  document.getElementById("ruler-lock-badge")?.classList.toggle("hidden", !locked);
  document.getElementById("day-ruler-track")?.classList.toggle("is-date-locked", locked);
  return locked;
}

/* Crisp Lucide/Feather-style inline SVG icon registry (zero raw emojis) */
const SVG_PATHS = {
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  pin: '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  mic: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/>',
  folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
  sparkles: '<path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  wrench: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
  note: '<path d="M13.4 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7.4"/><path d="M2 6h4"/><path d="M2 10h4"/><path d="M2 14h4"/><path d="M2 18h4"/><path d="M21.378 5.626a1 1 0 1 0-3.004-3.004l-5.01 5.012a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506z"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
  edit: '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/>',
};

function svgIcon(name, small = false) {
  const paths = SVG_PATHS[name] || SVG_PATHS.sparkles;
  return `<svg class="ico ${small ? "ico-sm" : ""}" viewBox="0 0 24 24">${paths}</svg>`;
}

const state = {
  lastSystemDay: getLocalDateStr(),
  selectedDate: getLocalDateStr(),
  goalsContext: { onboarding_completed: false, goals: [], fixed_routines: [], free_time_activities: [] },
  draftGoals: [],
  draftRoutines: [],
  draftFree: [],
  lastVoiceProposal: null,
  lastQAAttempt: { question: "", imageFiles: [] },
  pendingQAImages: [],
  pendingQAPreviews: [],
  knowledgeReviews: [],
  editingKnowledgeId: null,
  calPopoverMonth: null,
  sortDoneBottom: false,
  focusTimer: { active: false, paused: false, itemId: null, title: "", totalSec: 1500, remainingSec: 1500, timerId: null },
  cmdPaletteIndex: 0,
  pinEnabled: false,
  notes: [],
  qaCategories: [],
  recognition: null,
  voiceSession: null,
  isRecording: false,
  activeGoalMicBtn: null,
  sessionToken: null,
  scheduleById: {},
  undoStack: [],
  pendingDeleteFn: null,
  scheduleScope: "day",
  welcomeSetupPending: false,
  goalsByScope: { day: [], week: [], month: [], year: [] },
  periodItemsById: {},
  goalsById: {},
  notesById: {},
  quickEditTarget: null,
  lastAnalytics: null,
  lastRulerDynamicKey: "",
  rulerEditingItemId: null,
  rulerEditingRoutine: null,
  rulerEditingActual: null,
  dailyNoteSearchQuery: "",
  krSearchQuery: "",
  cmdSearchResults: [],
  cmdSearchQuery: "",
  cmdSearchTimer: null,
  cmdSearchSeq: 0,
  uiZoomPct: 100,
  cameraZoom: { scale: 1, tx: 0, ty: 0 },
  rulerSaving: false,
  spacePanning: false,
  zoomPersistTimerId: null,
  zoomBadgeTimerId: null,
  inlineTimeEditId: null,
  customZigzagOrderByDate: {},
  zigzagDragIdx: null,
  pendingConflictRetry: null,
  prefs: null,
  overdueExpanded: false,
  redoStack: [],
  inlineRoutineEditKey: null,
  inlineTextEditKey: null,   // "item:<id>" or "routine:<key>"
  zigzagInlineEditIdx: null, // index in state.zigzagNodes
  rulerSelection: null,   // { startMin, endMin, blockIndices: [] }
  rulerClipboard: null,   // { baseStartMin, items: [...] }
  pendingVoiceApproval: null, // { target_date, detected_date_label, confirmation_prompt, items: [...] }
  perfScope: "day",       // "day" | "week" | "month"
  lastPerfData: null,
  lastUntimedItems: [],
  proactivePrompt: null,
  proactiveCadence: null,
  proactiveCollapsed: false,
  proactiveGapSplitMode: false,
  proactiveSelectedNapMin: 45,
  proactiveShutdownEditMode: false,
  proactivePendingTomorrowTaskId: null,
  proactivePollTimerId: null,
  proactiveStatusNote: "",
  lastToastEventSeq: 0,
  proactiveMoodExpandedGroup: null,
  proactiveMoodSelectedWords: [],
  proactiveMoodIntensity: "âm ỉ",
  dailyNotes: [],
  dailyNotesGrouped: [],
  dailyNoteFilterDate: "",
  lastUserActivityAt: Date.now(),
  financeScope: "month",
  financeDashboard: null,
  financeHideAmounts: false,
  pendingFinanceApproval: [],
  pendingPortalScan: null,
  lastPortalScanSeq: 0,
  finTxSubmitting: false,
  finQeIdemKey: "",
  scheduleClipboard: null,
};

function getUserAddressing(prefsObj = null) {
  const p = (prefsObj || state.prefs || {}).profile || {};
  const name = String(p.user_name || "Hoàng").trim() || "Hoàng";
  const gRaw = String(p.gender || "male").trim().toLowerCase();
  const gender = (gRaw === "female" || gRaw === "nữ" || gRaw === "nu") ? "female" : "male";
  const rawPronoun = String(p.pronoun || "").trim();
  const pronoun = rawPronoun || (gender === "female" ? "chị" : "anh");
  const pronounCap = pronoun ? (pronoun.charAt(0).toUpperCase() + pronoun.slice(1)) : "Anh";
  return {
    name,
    gender,
    pronoun,
    pronounCap,
    full: `${pronoun} ${name}`,
    fullCap: `${pronounCap} ${name}`,
    appTitle: `Thư ký của ${name}`,
  };
}

function classifyUrgency(targetDateStr, itemType = "task") {
  const groups = state.prefs?.groups || {};
  const tiers = state.prefs?.urgency_tiers || {};
  if (itemType === "fixed_routine" || itemType === "fixed_class") {
    return { code: "daily_fixed", label: groups.fixed?.label || "Hàng ngày", cls: "cg-fixed" };
  }
  if (itemType === "deadline" || itemType === "exam") {
    return { code: "deadline", label: groups.deadline?.label || "Deadline", cls: "cg-deadline" };
  }
  const todayStr = getLocalDateStr();
  let daysLeft = 0;
  if (targetDateStr && /^\d{4}-\d{2}-\d{2}/.test(targetDateStr)) {
    const [ty, tm, td] = todayStr.split("-").map(Number);
    const [y, m, d] = targetDateStr.slice(0, 10).split("-").map(Number);
    daysLeft = Math.round((new Date(y, m - 1, d) - new Date(ty, tm - 1, td)) / 86400000);
  }
  const t1Days = Number(tiers.tier_1?.min_days ?? 16);
  const t2Days = Number(tiers.tier_2?.min_days ?? 8);
  const t3Days = Number(tiers.tier_3?.min_days ?? 4);
  if (daysLeft >= t1Days) return { code: "tier_1", label: tiers.tier_1?.label || "Cứ từ từ", cls: "tier-1" };
  if (daysLeft >= t2Days) return { code: "tier_2", label: tiers.tier_2?.label || "Chuẩn bị dần đi", cls: "tier-2" };
  if (daysLeft >= t3Days) return { code: "tier_3", label: tiers.tier_3?.label || "Sắp tới rồi, sắp tới rồi", cls: "tier-3" };
  return { code: "tier_4", label: tiers.tier_4?.label || `Em nhắc ${getUserAddressing().pronoun}`, cls: "tier-4" };
}

function priorityLabel(p) {
  const n = Math.max(1, Math.min(4, Number(p) || 3));
  const tiers = state.prefs?.urgency_tiers || {};
  const map = {
    1: tiers.tier_1?.label || "Cứ từ từ",
    2: tiers.tier_2?.label || "Chuẩn bị dần đi",
    3: tiers.tier_3?.label || "Sắp tới rồi, sắp tới rồi",
    4: tiers.tier_4?.label || `Em nhắc ${getUserAddressing().pronoun}`,
  };
  return map[n];
}

function formatDayMonth(val) {
  const raw = String(val || "").trim();
  const m = raw.match(/(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}:\d{2}))?/);
  if (!m) return raw.replace(/(\d{1,2})[\/\-](\d{1,2})[\/\-](?:19|20)\d{2}/g, "$1/$2");
  return m[4] ? `${m[3]}/${m[2]} • ${m[4]}` : `${m[3]}/${m[2]}`;
}

function stripYearInFeedback(val) {
  return String(val ?? "")
    .replace(/(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}:\d{2}))?(?::\d{2}(?:\.\d+)?Z?)?/g, (_, _y, m, d, t) => (t ? `${d}/${m} • ${t}` : `${d}/${m}`))
    .replace(/(\d{1,2})[\/\-](\d{1,2})[\/\-](?:19|20)\d{2}/g, "$1/$2")
    .replace(/(?:,\s*|\s+)năm\s+(?:19|20)\d{2}\b/gi, "")
    .replace(/\((?:19|20)\d{2}\)/g, "");
}

function stitchSpokenTranscript(partsOrText) {
  const raw = Array.isArray(partsOrText) ? partsOrText.filter(Boolean).join(" ") : String(partsOrText || "");
  return raw
    .replace(/[…]+|\.{2,}/g, " ")
    .replace(/(?:^|[\s,;]+)(?:ừm+|ờm+|ừ|ờ|à|ơ|uh+|um+|thì là mà)(?=$|[\s,;!?]+)/gi, " ")
    .replace(/\bthư\s+k[ýí]\s+của\s+(?:ho|hoà|hoang|hoàng)\b/gi, "Thư ký của Hoàng")
    .replace(/\bthư\s+kí\b/gi, "thư ký")
    .replace(/\b(?:đét\s*lai|đét-lai|dead\s+line)\b/gi, "deadline")
    .replace(/\b(?:gêm\s*ni|gê\s*mi\s*ni|gem\s*ni)\b/gi, "Gemini")
    .replace(/\b(?:gô\s*gồ|gu\s*gồ)\b/gi, "Google")
    .replace(/\b(?:mi\s*cờ\s*rô|mích\s*rô)\b/gi, "micro")
    .replace(/\b(?:pô\s*mô\s*đô\s*rô)\b/gi, "Pomodoro")
    .replace(/\b(?:zích\s*zắc|dích\s*dắc)\b/gi, "ziczac")
    .replace(/\b(cần|phải|làm|học|xem|nộp|họp|viết|đọc|chạy|ôn|gửi|sửa|tạo|mua)\s+\1\b/gi, "$1")
    .replace(/\s*,\s*(?=,)/g, "")
    .replace(/\s+/g, " ")
    .replace(/^[\s,.;:-]+|[\s,.;:-]+$/g, "");
}

function closeDeletePopover() {
  const pop = document.getElementById("delete-confirm-popover");
  if (pop) pop.classList.add("hidden");
  state.pendingDeleteFn = null;
}

function requestConfirmDelete(triggerEl, confirmFn) {
  const pop = document.getElementById("delete-confirm-popover");
  if (!pop) {
    Promise.resolve(confirmFn()).catch((err) => showBanner(err.message, true));
    return;
  }
  state.pendingDeleteFn = confirmFn;
  pop.classList.remove("hidden");

  if (triggerEl && typeof triggerEl.getBoundingClientRect === "function") {
    const rect = triggerEl.getBoundingClientRect();
    const popW = pop.offsetWidth || 240;
    const popH = pop.offsetHeight || 88;
    let left = rect.right - popW;
    if (left < 10) left = Math.min(window.innerWidth - popW - 10, rect.left);
    let top = rect.bottom + 6;
    if (top + popH > window.innerHeight - 10) {
      top = Math.max(10, rect.top - popH - 6);
    }
    pop.style.left = `${Math.max(10, Math.round(left))}px`;
    pop.style.top = `${Math.max(10, Math.round(top))}px`;
  }
}

function pushUndoRecord(record, fromRedo = false) {
  state.undoStack.push(record);
  if (state.undoStack.length > 40) state.undoStack.shift();
  if (!fromRedo) state.redoStack = [];
}

function pushRedoRecord(record) {
  state.redoStack.push(record);
  if (state.redoStack.length > 40) state.redoStack.shift();
}

async function redoLastAction() {
  const rec = state.redoStack.pop();
  if (!rec) return;
  try {
    if (rec.kind === "schedule_patch" && rec.redo_patch) {
      const prev = state.scheduleById[rec.id];
      const invPatch = prev ? { title: prev.title, start_time: prev.start_time, end_time: prev.end_time, duration_minutes: prev.duration_minutes, status: prev.status, time_category: prev.time_category || "" } : rec.patch;
      const patched = await api(`/api/scheduler/items/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify({ ...rec.redo_patch, allow_routine_override: true }),
      });
      pushUndoRecord({ kind: "schedule_patch", id: rec.id, patch: invPatch, redo_patch: rec.redo_patch, resolved_changes: patched?.resolved_changes || null, label: rec.label }, true);
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "schedule_recreate" && Array.isArray(rec.items)) {
      const createdIds = [];
      for (const it of rec.items) {
        const c = await api("/api/scheduler/items", { method: "POST", body: JSON.stringify(it) });
        if (c?.id) createdIds.push(c.id);
      }
      if (createdIds.length) {
        pushUndoRecord({ kind: "schedule_created", ids: createdIds, items_backup: rec.items, label: rec.label }, true);
      }
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "schedule_delete_ids" && Array.isArray(rec.ids)) {
      const backups = [];
      for (const id of rec.ids) {
        const cur = state.scheduleById[id];
        if (cur) backups.push({ ...cur });
        await api(`/api/scheduler/items/${id}`, { method: "DELETE" }).catch(() => {});
      }
      if (backups.length) {
        pushUndoRecord({ kind: "ruler_batch_restore", deleted_items: backups, routine_overrides: [], label: rec.label }, true);
      }
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "routine_override" && rec.redo_override) {
      const res = await api("/api/scheduler/routine-override", {
        method: "POST",
        body: JSON.stringify(rec.redo_override),
      });
      pushUndoRecord({ kind: "routine_override", override_date: rec.redo_override.override_date, routine_key: rec.redo_override.routine_key, prior_override: res?.previous_override || null, redo_override: rec.redo_override, label: rec.label }, true);
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "ruler_batch_apply") {
      const createdIds = [];
      const deletedBackups = [];
      for (const it of rec.create_items || []) {
        const c = await api("/api/scheduler/items", { method: "POST", body: JSON.stringify(it) });
        if (c?.id) createdIds.push(c.id);
      }
      for (const id of rec.delete_ids || []) {
        const cur = state.scheduleById[id];
        if (cur) deletedBackups.push({ ...cur });
        await api(`/api/scheduler/items/${id}`, { method: "DELETE" }).catch(() => {});
      }
      const roUndo = [];
      for (const ro of rec.routine_overrides || []) {
        const res = await api("/api/scheduler/routine-override", { method: "POST", body: JSON.stringify(ro) });
        roUndo.push({ override_date: ro.override_date, routine_key: ro.routine_key, prior_override: res?.previous_override || null, new_override: ro });
      }
      pushUndoRecord({ kind: "ruler_batch_restore", created_ids: createdIds, deleted_items: deletedBackups, routine_overrides: roUndo, label: rec.label }, true);
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "proactive_bundle" && rec.bundle) {
      const b = rec.bundle;
      const res = await api("/api/proactive/undo-bundle", {
        method: "POST",
        body: JSON.stringify({
          log_date: b.log_date,
          actual_rows: b.after_actual || [],
          restore_schedule_items: b.after_schedule_items || [],
          delete_schedule_ids: b.deleted_schedule_ids || [],
        }),
      });
      pushUndoRecord({ kind: "proactive_bundle", bundle: b, label: rec.label }, true);
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "actual_patch" && rec.id && rec.redo_patch) {
      if (Array.isArray(rec.redo_delete_ids) && rec.redo_delete_ids.length) {
        let lastDel = null;
        for (const did of rec.redo_delete_ids) {
          lastDel = await api(`/api/proactive/actual/${did}`, { method: "DELETE" }).catch(() => lastDel);
        }
        if (rec.redo_row) {
          const created = await api("/api/proactive/actual", {
            method: "POST",
            body: JSON.stringify({
              log_date: rec.redo_row.log_date,
              start_time: rec.redo_row.start_time,
              end_time: rec.redo_row.end_time,
              category: rec.redo_row.category,
              note: rec.redo_row.note || "",
            }),
          });
          pushUndoRecord({
            kind: "actual_patch",
            id: created?.log?.id || rec.id,
            restore_rows: rec.restore_rows,
            redo_patch: rec.redo_patch,
            redo_row: created?.log || rec.redo_row,
            label: rec.label,
          }, true);
          applyProactiveDayRefresh(created);
        } else if (lastDel) {
          applyProactiveDayRefresh(lastDel);
        }
      } else {
        const res = await api(`/api/proactive/actual/${rec.id}`, {
          method: "PATCH",
          body: JSON.stringify(rec.redo_patch),
        });
        pushUndoRecord({
          kind: "actual_patch",
          id: res?.log?.id || rec.id,
          patch: rec.patch,
          restore_rows: res?.affected_previous || rec.restore_rows,
          redo_patch: rec.redo_patch,
          redo_row: res?.log || rec.redo_row,
          label: rec.label,
        }, true);
        applyProactiveDayRefresh(res);
      }
    } else if (rec.kind === "actual_delete" && rec.id) {
      const res = await api(`/api/proactive/actual/${rec.id}`, { method: "DELETE" });
      if (res?.previous) {
        pushUndoRecord({ kind: "actual_create_restore", item: res.previous, label: rec.label }, true);
      }
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "actual_create" && rec.item) {
      const res = await api("/api/proactive/actual", {
        method: "POST",
        body: JSON.stringify({
          log_date: rec.item.log_date,
          start_time: rec.item.start_time,
          end_time: rec.item.end_time,
          category: rec.item.category,
          note: rec.item.note || "",
        }),
      });
      if (res?.log?.id) {
        pushUndoRecord({ kind: "actual_delete_undo", id: res.log.id, item: res.log, label: rec.label }, true);
      }
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "daily_note_created" && rec.id) {
      await api(`/api/journal/daily-notes/${rec.id}`, { method: "DELETE" });
      await loadDailyNotes();
    } else if (rec.kind === "daily_note_deleted" && rec.item) {
      const recreated = await api("/api/journal/daily-notes", {
        method: "POST",
        body: JSON.stringify({ content: rec.item.content, note_date: rec.item.note_date }),
      });
      if (recreated?.id) {
        pushUndoRecord({ kind: "daily_note_created", id: recreated.id, label: rec.label }, true);
      }
      await loadDailyNotes();
    } else if (rec.kind === "daily_note_patched" && rec.id && rec.patch) {
      await api(`/api/journal/daily-notes/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      await loadDailyNotes();
    } else if (rec.kind === "finance_tx_deleted" && rec.tx) {
      const t = rec.tx;
      const recreated = await api("/api/finance/transactions", {
        method: "POST",
        body: JSON.stringify({
          tx_type: t.tx_type,
          amount: Number(t.amount),
          account_id: t.account_id || null,
          target_account_id: t.target_account_id || null,
          counterparty: t.counterparty || "",
          stock_quantity: Number(t.stock_quantity || 0),
          stock_price: Number(t.stock_price || 0),
          description: t.description || "",
          tx_date: t.tx_date || getLocalDateStr(),
          source: t.source || "redo",
        }),
      });
      if (recreated?.transaction?.id) {
        pushUndoRecord({ kind: "finance_tx_created", id: recreated.transaction.id, label: rec.label }, true);
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_tx_created" && rec.id) {
      const delRes = await api(`/api/finance/transactions/${rec.id}`, { method: "DELETE" });
      if (delRes?.deleted) {
        pushUndoRecord({ kind: "finance_tx_deleted", tx: delRes.deleted, label: rec.label }, true);
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_account_patch" && rec.id && rec.patch) {
      await api(`/api/finance/accounts/${rec.id}`, { method: "PATCH", body: JSON.stringify(rec.patch) });
      if (rec.redo_patch) {
        pushUndoRecord({ kind: "finance_account_patch", id: rec.id, patch: rec.redo_patch, redo_patch: rec.patch, label: rec.label }, true);
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_tx_edit" && rec.id && rec.patch) {
      await api(`/api/finance/transactions/${rec.id}`, { method: "PATCH", body: JSON.stringify(rec.patch) });
      if (rec.redo_patch) {
        pushUndoRecord({ kind: "finance_tx_edit", id: rec.id, patch: rec.redo_patch, redo_patch: rec.patch, label: rec.label }, true);
      }
      await loadFinanceDashboard();
    }
    showBanner(`Đã làm lại (Ctrl+Y): ${rec.label || "thao tác vừa hoàn tác"}`);
  } catch (err) {
    showBanner(err.message, true);
  }
}

async function undoLastAction() {
  const rec = state.undoStack.pop();
  if (!rec) return;
  try {
    if (rec.kind === "checkin") {
      const res = await api(`/api/journal/checkin/${rec.id}?target_date=${encodeURIComponent(rec.target_date || getLocalDateStr())}`, {
        method: "DELETE",
      });
      if (res.analytics) renderTimeAnalytics(res.analytics);
    } else if (rec.kind === "sleep_hours") {
      const res = await api("/api/journal/sleep-hours", {
        method: "POST",
        body: JSON.stringify({
          sleep_hours: rec.prev_hours ?? 8,
          target_date: rec.target_date || getLocalDateStr(),
          sleep_start: rec.prev_sleep_start || null,
          sleep_end: rec.prev_sleep_end || null,
        }),
      });
      if (res.analytics) renderTimeAnalytics(res.analytics);
      loadAnalyticsHistory();
    } else if (rec.kind === "time_allocation") {
      const res = await api("/api/journal/time-allocation", {
        method: "POST",
        body: JSON.stringify({
          changed_field: "sleep",
          sleep_hours: rec.prev.sleep_hours ?? 8,
          work_hours: rec.prev.work_hours ?? 0,
          free_hours: rec.prev.free_hours ?? 16,
          target_date: rec.target_date || getLocalDateStr(),
        }),
      });
      if (res.analytics) renderTimeAnalytics(res.analytics);
      loadAnalyticsHistory();
    } else if (rec.kind === "schedule_patch") {
      const curBeforeUndo = state.scheduleById[rec.id];
      const redoPatch = rec.redo_patch || (curBeforeUndo ? { title: curBeforeUndo.title, start_time: curBeforeUndo.start_time, end_time: curBeforeUndo.end_time, duration_minutes: curBeforeUndo.duration_minutes, status: curBeforeUndo.status, time_category: curBeforeUndo.time_category || "" } : null);
      await api(`/api/scheduler/items/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify({ ...rec.patch, allow_routine_override: true, auto_resolve_conflicts: false }),
      });
      await revertResolvedChanges(rec.resolved_changes, rec.shifted_routines);
      if (redoPatch) pushRedoRecord({ kind: "schedule_patch", id: rec.id, patch: rec.patch, redo_patch: redoPatch, label: rec.label });
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "schedule_created") {
      const ids = Array.isArray(rec.ids) ? rec.ids : [rec.id];
      const redoItems = rec.items_backup || ids.map((id) => state.scheduleById[id]).filter(Boolean).map((it) => ({
        title: it.title,
        target_date: it.target_date || state.selectedDate,
        start_time: it.start_time || null,
        end_time: it.end_time || null,
        duration_minutes: it.duration_minutes || 60,
        item_type: it.item_type || "task",
        priority: Math.max(1, Math.min(4, Number(it.priority) || 3)),
        goal_id: it.goal_id || null,
      }));
      for (const itemId of ids) {
        await api(`/api/scheduler/items/${itemId}`, { method: "DELETE" }).catch(() => {});
      }
      await revertResolvedChanges(rec.resolved_changes, rec.shifted_routines);
      if (redoItems.length) pushRedoRecord({ kind: "schedule_recreate", items: redoItems, label: rec.label });
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "ruler_batch_restore") {
      const redoDeleteIds = [];
      const redoCreateItems = [];
      for (const cid of rec.created_ids || []) {
        const cur = state.scheduleById[cid];
        if (cur) {
          redoCreateItems.push({
            title: cur.title, target_date: cur.target_date || state.selectedDate,
            start_time: cur.start_time || null, end_time: cur.end_time || null,
            duration_minutes: cur.duration_minutes || 60, item_type: cur.item_type || "task",
            priority: Math.max(1, Math.min(4, Number(cur.priority) || 3)), goal_id: cur.goal_id || null,
          });
        }
        await api(`/api/scheduler/items/${cid}`, { method: "DELETE" }).catch(() => {});
      }
      for (const it of rec.deleted_items || []) {
        const restored = await api("/api/scheduler/items", {
          method: "POST",
          body: JSON.stringify({
            title: it.title, target_date: it.target_date || state.selectedDate,
            start_time: it.start_time || null, end_time: it.end_time || null,
            duration_minutes: it.duration_minutes || 60, item_type: it.item_type || "task",
            priority: Math.max(1, Math.min(4, Number(it.priority) || 3)), goal_id: it.goal_id || null,
            auto_resolve_conflicts: false,
          }),
        });
        if (restored?.id) redoDeleteIds.push(restored.id);
      }
      const redoRoutines = [];
      for (const ro of rec.routine_overrides || []) {
        if (ro.new_override) redoRoutines.push(ro.new_override);
        if (ro.prior_override) {
          await api("/api/scheduler/routine-override", { method: "POST", body: JSON.stringify(ro.prior_override) }).catch(() => {});
        } else {
          await api(`/api/scheduler/routine-override?override_date=${encodeURIComponent(ro.override_date)}&routine_key=${encodeURIComponent(ro.routine_key)}`, { method: "DELETE" }).catch(() => {});
        }
      }
      await revertResolvedChanges(rec.resolved_changes, []);
      pushRedoRecord({ kind: "ruler_batch_apply", create_items: redoCreateItems, delete_ids: redoDeleteIds, routine_overrides: redoRoutines, label: rec.label });
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "routine_override") {
      if (rec.redo_override) pushRedoRecord({ kind: "routine_override", redo_override: rec.redo_override, label: rec.label });
      if (rec.prior_override) {
        await api("/api/scheduler/routine-override", {
          method: "POST",
          body: JSON.stringify(rec.prior_override),
        });
      } else {
        await api(`/api/scheduler/routine-override?override_date=${encodeURIComponent(rec.override_date)}&routine_key=${encodeURIComponent(rec.routine_key)}`, {
          method: "DELETE",
        });
      }
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "proactive_bundle" && rec.bundle) {
      const b = rec.bundle;
      const res = await api("/api/proactive/undo-bundle", {
        method: "POST",
        body: JSON.stringify({
          log_date: b.log_date,
          actual_rows: b.before_actual || [],
          restore_schedule_items: b.before_schedule_items || [],
          delete_schedule_ids: b.created_schedule_ids || [],
        }),
      });
      pushRedoRecord({ kind: "proactive_bundle", bundle: b, label: rec.label });
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "actual_patch" && rec.id && (rec.patch || Array.isArray(rec.restore_rows))) {
      if (Array.isArray(rec.restore_rows) && rec.restore_rows.length) {
        let lastRes = await api(`/api/proactive/actual/${rec.id}`, { method: "DELETE" }).catch(() => null);
        const restoredIds = [];
        for (const rr of rec.restore_rows) {
          const cr = await api("/api/proactive/actual", {
            method: "POST",
            body: JSON.stringify({
              log_date: rr.log_date,
              start_time: rr.start_time,
              end_time: rr.end_time,
              category: rr.category,
              note: rr.note || "",
            }),
          });
          if (cr?.log?.id) restoredIds.push(cr.log.id);
          lastRes = cr;
        }
        if (rec.redo_patch) {
          pushRedoRecord({
            kind: "actual_patch",
            id: rec.id,
            restore_rows: rec.restore_rows,
            redo_patch: rec.redo_patch,
            redo_row: rec.redo_row || null,
            redo_delete_ids: restoredIds,
            label: rec.label,
          });
        }
        if (lastRes) applyProactiveDayRefresh(lastRes);
      } else {
        const res = await api(`/api/proactive/actual/${rec.id}`, {
          method: "PATCH",
          body: JSON.stringify(rec.patch),
        });
        if (rec.redo_patch) {
          pushRedoRecord({ kind: "actual_patch", id: res?.log?.id || rec.id, patch: rec.patch, redo_patch: rec.redo_patch, label: rec.label });
        }
        applyProactiveDayRefresh(res);
      }
    } else if (rec.kind === "actual_create_restore" && rec.item) {
      const res = await api("/api/proactive/actual", {
        method: "POST",
        body: JSON.stringify({
          log_date: rec.item.log_date,
          start_time: rec.item.start_time,
          end_time: rec.item.end_time,
          category: rec.item.category,
          note: rec.item.note || "",
        }),
      });
      if (res?.log?.id) {
        pushRedoRecord({ kind: "actual_delete", id: res.log.id, label: rec.label });
      }
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "actual_delete_undo" && rec.id) {
      const res = await api(`/api/proactive/actual/${rec.id}`, { method: "DELETE" });
      if (res?.previous) {
        pushRedoRecord({ kind: "actual_create", item: res.previous, label: rec.label });
      }
      applyProactiveDayRefresh(res);
    } else if (rec.kind === "goal_patch") {
      await api(`/api/goals/items/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      await loadGoalsContext();
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "schedule") {
      const created = await api("/api/scheduler/items", {
        method: "POST",
        body: JSON.stringify({
          title: rec.item.title,
          target_date: rec.item.target_date,
          start_time: rec.item.start_time || null,
          end_time: rec.item.end_time || null,
          duration_minutes: rec.item.duration_minutes || 60,
          item_type: rec.item.item_type || "task",
          priority: Math.max(1, Math.min(4, Number(rec.item.priority) || 3)),
          source: rec.item.source || "manual",
          goal_id: rec.item.goal_id || null,
          location: rec.item.location || "",
          notes: rec.item.notes || "",
        }),
      });
      if (rec.item.status === "done" && created?.id) {
        await api(`/api/scheduler/items/${created.id}`, { method: "PATCH", body: JSON.stringify({ status: "done" }) });
      }
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "finance_tx_created" && rec.id) {
      const delRes = await api(`/api/finance/transactions/${rec.id}`, { method: "DELETE" });
      if (delRes?.deleted) {
        pushRedoRecord({ kind: "finance_tx_deleted", tx: delRes.deleted, label: rec.label });
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_tx_deleted" && rec.tx) {
      const t = rec.tx;
      const recreated = await api("/api/finance/transactions", {
        method: "POST",
        body: JSON.stringify({
          tx_type: t.tx_type,
          amount: Number(t.amount),
          account_id: t.account_id || null,
          target_account_id: t.target_account_id || null,
          counterparty: t.counterparty || "",
          stock_quantity: Number(t.stock_quantity || 0),
          stock_price: Number(t.stock_price || 0),
          description: t.description || "",
          tx_date: t.tx_date || getLocalDateStr(),
          source: t.source || "undo_restore",
        }),
      });
      if (recreated?.transaction?.id) {
        pushRedoRecord({ kind: "finance_tx_created", id: recreated.transaction.id, label: rec.label });
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_account_patch" && rec.id && rec.patch) {
      const patched = await api(`/api/finance/accounts/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      if (rec.redo_patch && patched?.account) {
        pushRedoRecord({ kind: "finance_account_patch", id: rec.id, patch: rec.redo_patch, redo_patch: rec.patch, label: rec.label });
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "finance_tx_edit" && rec.id && rec.patch) {
      await api(`/api/finance/transactions/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      if (rec.redo_patch) {
        pushRedoRecord({ kind: "finance_tx_edit", id: rec.id, patch: rec.redo_patch, redo_patch: rec.patch, label: rec.label });
      }
      await loadFinanceDashboard();
    } else if (rec.kind === "goal") {
      await api("/api/goals/items", {
        method: "POST",
        body: JSON.stringify({
          title: rec.item.title,
          priority: Math.max(1, Math.min(4, Number(rec.item.priority) || 3)),
          scope: rec.item.scope || "day",
          description: rec.item.description || "",
        }),
      });
      await loadGoalsContext();
      await reloadCurrentScheduleScope();
    } else if (rec.kind === "draft_goal") {
      state.draftGoals.splice(Math.min(rec.index, state.draftGoals.length), 0, rec.item);
      renderGoalsEditor();
    } else if (rec.kind === "draft_routine") {
      state.draftRoutines.splice(Math.min(rec.index, state.draftRoutines.length), 0, rec.item);
      renderGoalsEditor();
    } else if (rec.kind === "draft_free") {
      state.draftFree.splice(Math.min(rec.index, state.draftFree.length), 0, rec.item);
      renderGoalsEditor();
    } else if (rec.kind === "note") {
      await api("/api/capture/notes", {
        method: "POST",
        body: JSON.stringify({
          title: rec.item.title,
          content: rec.item.content || rec.item.summary || rec.item.title,
          tags: rec.item.tags || "",
          summary: rec.item.summary || "",
        }),
      });
    } else if (rec.kind === "qa_snapshot") {
      await api("/api/qa/restore", {
        method: "POST",
        body: JSON.stringify(rec.snapshot),
      });
    } else if (rec.kind === "knowledge_patch") {
      await api(`/api/journal/knowledge-review/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      await loadKnowledgeReview();
    } else if (rec.kind === "knowledge_restore") {
      await api("/api/journal/knowledge-review/restore", {
        method: "POST",
        body: JSON.stringify(rec.item),
      });
      await loadKnowledgeReview();
    } else if (rec.kind === "daily_note_created" && rec.id) {
      const deletedRes = await api(`/api/journal/daily-notes/${rec.id}`, { method: "DELETE" });
      if (deletedRes?.deleted) {
        pushRedoRecord({ kind: "daily_note_deleted", item: deletedRes.deleted, label: rec.label });
      }
      await loadDailyNotes();
    } else if (rec.kind === "daily_note_deleted" && rec.item) {
      const recreated = await api("/api/journal/daily-notes", {
        method: "POST",
        body: JSON.stringify({ content: rec.item.content, note_date: rec.item.note_date }),
      });
      if (recreated?.id) {
        pushRedoRecord({ kind: "daily_note_created", id: recreated.id, label: rec.label });
      }
      await loadDailyNotes();
    } else if (rec.kind === "daily_note_patched" && rec.id && rec.patch) {
      await api(`/api/journal/daily-notes/${rec.id}`, {
        method: "PATCH",
        body: JSON.stringify(rec.patch),
      });
      if (rec.redo_patch) {
        pushRedoRecord({ kind: "daily_note_patched", id: rec.id, patch: rec.redo_patch, redo_patch: rec.patch, label: rec.label });
      }
      await loadDailyNotes();
    }
    showBanner(`Đã hoàn tác: "${rec.label || "thao tác vừa rồi"}"`);
  } catch (err) {
    showBanner(`Không thể hoàn tác: ${err.message}`, true);
  }
}
const undoLastDeletion = undoLastAction;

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

function enforceLockScreen() {
  closeGoalsModal();
  closeSettingsModal();
  closeSummaryModal();
  const shell = document.getElementById("app-shell");
  if (shell) shell.classList.add("hidden");
  ["timeline-list", "notes-list", "qa-categories-list"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = "";
  });
  const naTitle = document.getElementById("na-title");
  if (naTitle) naTitle.textContent = "Đã khóa";
  const naReason = document.getElementById("na-reason");
  if (naReason) naReason.textContent = "";
  const liveBox = document.getElementById("active-assistant-card");
  if (liveBox) {
    liveBox.innerHTML = "";
    liveBox.classList.add("hidden");
  }
  const lockScreen = document.getElementById("pin-lock-screen");
  if (lockScreen) lockScreen.classList.remove("hidden");
  const pinInput = document.getElementById("pin-login-input");
  if (pinInput) {
    pinInput.value = "";
    setTimeout(() => pinInput.focus(), 40);
  }
}

async function lockAppNow() {
  try {
    await fetch("/api/auth/lock", {
      method: "POST",
      credentials: "same-origin",
      headers: state.sessionToken ? { "X-Session-Token": state.sessionToken } : {},
    });
  } catch {
    // ignore errors while locking
  }
  state.sessionToken = null;
  enforceLockScreen();
}

async function api(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const isBinary = options.body instanceof ArrayBuffer || ArrayBuffer.isView(options.body);
  const headers = { ...(options.headers || {}) };
  if (!isFormData && !isBinary && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (state.sessionToken && !headers["X-Session-Token"]) {
    headers["X-Session-Token"] = state.sessionToken;
  }

  const res = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  if (res.status === 401) {
    state.sessionToken = null;
    enforceLockScreen();
    throw new Error("Ứng dụng đang khóa PIN");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = `Lỗi HTTP ${res.status}`;
    if (typeof data.detail === "string") {
      msg = data.detail;
    } else if (Array.isArray(data.detail) && data.detail.length) {
      msg = data.detail.map((d) => d?.msg || JSON.stringify(d)).join("; ");
    } else if (data.detail?.message) {
      msg = data.detail.message;
    }
    const err = new Error(msg);
    if (data.detail && typeof data.detail === "object") {
      err.conflictDetail = data.detail;
    }
    err.status = res.status;
    throw err;
  }
  return data;
}

function closeConflictModal() {
  document.getElementById("conflict-confirm-modal")?.classList.add("hidden");
  state.pendingConflictRetry = null;
}

function showConflictWarning(message, suggestedSlot = null, retryConfig = null) {
  const modal = document.getElementById("conflict-confirm-modal");
  const detailEl = document.getElementById("conflict-modal-detail");
  const freeBtn = document.getElementById("btn-conflict-use-free");
  state.pendingConflictRetry = retryConfig ? { ...retryConfig, suggestedSlot } : null;

  if (modal && retryConfig) {
    if (detailEl) detailEl.textContent = message || "";
    if (freeBtn) {
      if (suggestedSlot?.start_time) {
        freeBtn.textContent = `Dùng khung trống ${suggestedSlot.start_time}–${suggestedSlot.end_time}`;
        freeBtn.classList.remove("hidden");
      } else {
        freeBtn.classList.add("hidden");
      }
    }
    modal.classList.remove("hidden");
    return;
  }

  const box = document.getElementById("conflicts-box");
  if (!box) {
    showBanner(message, true);
    return;
  }
  const btnHtml = suggestedSlot
    ? ` <button type="button" class="btn btn-secondary btn-sm" onclick="applySuggestedFreeSlot()">Đặt vào khung trống ${esc(suggestedSlot.start_time)}–${esc(suggestedSlot.end_time)}</button>`
    : "";
  box.classList.remove("hidden");
  box.innerHTML = `<span class="icon-heading">${svgIcon("alert", true)} <strong>Trùng khung giờ:</strong></span> ${esc(message)}${btnHtml}`;
  showBanner(message, true);
}

function clearQuickTaskInputs() {
  const qtTitle = document.getElementById("qt-title");
  const qtStartEl = document.getElementById("qt-start");
  const qtEndEl = document.getElementById("qt-end");
  if (qtTitle) qtTitle.value = "";
  if (qtStartEl) {
    qtStartEl.value = "";
    syncCleanTimeInput(qtStartEl);
  }
  if (qtEndEl) {
    qtEndEl.value = "";
    syncCleanTimeInput(qtEndEl);
  }
}

window.confirmFlexibleRoutineOverride = async () => {
  const ctx = state.pendingConflictRetry;
  if (!ctx) return closeConflictModal();
  try {
    let res;
    if (ctx.method === "PATCH" && ctx.itemId) {
      res = await api(`/api/scheduler/items/${ctx.itemId}`, {
        method: "PATCH",
        body: JSON.stringify({ ...ctx.payload, allow_routine_override: true }),
      });
      if (ctx.undoPrev) {
        pushUndoRecord({
          kind: "schedule_patch",
          id: ctx.itemId,
          patch: ctx.undoPrev,
          shifted_routines: res?.shifted_routines || [],
          label: `Chèn & dời lịch cố định "${res?.title || ""}"`,
        });
      }
    } else {
      res = await api("/api/scheduler/items", {
        method: "POST",
        body: JSON.stringify({ ...ctx.payload, allow_routine_override: true }),
      });
      if (res?.id) {
        pushUndoRecord({
          kind: "schedule_created",
          id: res.id,
          shifted_routines: res?.shifted_routines || [],
          label: `Chèn & dời lịch cố định "${res.title || ""}"`,
        });
      }
    }
    if (ctx.clearQuickAdd) clearQuickTaskInputs();
    state.inlineTimeEditId = null;
    state.rulerEditingItemId = null;
    document.getElementById("ruler-editor-box")?.classList.add("hidden");
    document.getElementById("conflicts-box")?.classList.add("hidden");
    closeConflictModal();
    await reloadCurrentScheduleScope();
    const shiftedCount = (res?.shifted_routines || []).length;
    showBanner(
      shiftedCount
        ? `Đã chèn việc mới & tự dịch ${shiftedCount} lịch cố định hôm nay nối tiếp ngay sau!`
        : "Đã lưu vào lịch hôm nay!"
    );
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.applySuggestedFreeSlot = async () => {
  const ctx = state.pendingConflictRetry;
  if (!ctx || !ctx.suggestedSlot) return;
  const s = ctx.suggestedSlot;
  try {
    let res;
    if (ctx.method === "PATCH" && ctx.itemId) {
      res = await api(`/api/scheduler/items/${ctx.itemId}`, {
        method: "PATCH",
        body: JSON.stringify({ ...ctx.payload, start_time: s.start_time, end_time: s.end_time }),
      });
    } else {
      res = await api("/api/scheduler/items", {
        method: "POST",
        body: JSON.stringify({ ...ctx.payload, start_time: s.start_time, end_time: s.end_time }),
      });
      if (res?.id) pushUndoRecord({ kind: "schedule_created", id: res.id, label: res.title });
    }
    if (ctx.clearQuickAdd) clearQuickTaskInputs();
    state.inlineTimeEditId = null;
    closeConflictModal();
    document.getElementById("conflicts-box")?.classList.add("hidden");
    await reloadCurrentScheduleScope();
    showBanner(`Đã xếp vào khung trống ${s.start_time}–${s.end_time}!`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

function setTimelineDateToToday(reload = false) {
  const today = getLocalDateStr();
  state.lastSystemDay = today;
  state.selectedDate = today;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = today;
  updateTodayButtonVisibility();
  if (reload) loadTimeline().catch(() => {});
}

async function jumpToDate(isoDate, { switchTab = null } = {}) {
  const clean = String(isoDate || "").trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(clean)) return;
  state.selectedDate = clean;
  state.calPopoverMonth = clean;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = clean;
  updateTodayButtonVisibility();
  if (switchTab) {
    switchMainTab(switchTab);
    return;
  }
  const activeTab = document.querySelector("[data-main-tab].active")?.dataset?.mainTab || "schedule";
  if (activeTab === "schedule") {
    await reloadCurrentScheduleScope();
  } else if (activeTab === "analytics") {
    await Promise.all([loadTimeline(), loadPeriodPerformance(state.perfScope || "day")]);
  } else if (activeTab === "ai") {
    await Promise.all([loadKnowledgeReview(), loadDailyNotes()]);
  } else {
    await loadTimeline();
  }
}

function syncDateIfMidnightPassed() {
  const nowDay = getLocalDateStr();
  if (nowDay !== state.lastSystemDay) {
    const wasOnOldToday = state.selectedDate === state.lastSystemDay;
    state.lastSystemDay = nowDay;
    if (wasOnOldToday) {
      setTimelineDateToToday(true);
    }
  }
}

function updateTodayButtonVisibility() {
  const btn = document.getElementById("btn-today-date");
  if (btn) btn.classList.toggle("hidden", state.selectedDate === getLocalDateStr());
}

/* Parse Vietnamese spoken routine like "Ngủ trưa từ 12 giờ đến 13 giờ 30" or "Tập thể dục từ 17h30 đến 18h15" */
function parseSpokenRoutine(text) {
  const cleaned = (text || "").trim();
  const timeRange = /(?:từ\s+)?(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?\s*(?:đến|tới|-|–)\s*(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?/i;
  const m = cleaned.match(timeRange);
  if (!m) return { title: cleaned, start_time: null, end_time: null };

  const normHour = (hRaw, minRaw, periodHint) => {
    let h = Number(hRaw);
    const mins = minRaw === "rưỡi" ? 30 : (minRaw ? Number(minRaw) : 0);
    const p = (periodHint || "").toLowerCase();
    if ((p === "chiều" || p === "tối") && h < 12) h += 12;
    else if (p === "trưa" && h >= 1 && h <= 10) h += 12;
    h = Math.max(0, Math.min(23, h));
    return `${String(h).padStart(2, "0")}:${String(Math.max(0, Math.min(59, mins))).padStart(2, "0")}`;
  };

  const p1 = m[3] || m[6] || "";
  const p2 = m[6] || m[3] || "";
  const start_time = normHour(m[1], m[2], p1);
  let end_time = normHour(m[4], m[5], p2);
  if (end_time <= start_time && Number(m[4]) < 12 && !m[6]) {
    end_time = normHour(m[4], m[5], "chiều");
  }
  const title = cleaned.replace(m[0], "").replace(/\s+/g, " ").trim().replace(/^[,\s-]+|[,\s-]+$/g, "") || cleaned;
  return { title, start_time, end_time };
}

/* ==================== MODALS & RIGHT PANE ==================== */
function openGoalsModal() { document.getElementById("goals-modal").classList.remove("hidden"); }
function closeGoalsModal() { document.getElementById("goals-modal").classList.add("hidden"); }
function openQuickEditModal(target) {
  state.quickEditTarget = target;
  const titleEl = document.getElementById("quick-edit-title");
  const contentEl = document.getElementById("quick-edit-content");
  if (target.type === "daily_note") {
    titleEl.value = `Ghi chú ngày ${formatDayMonth(target.note_date || state.selectedDate)}`;
    titleEl.classList.add("hidden");
    titleEl.required = false;
    contentEl.classList.remove("hidden");
    contentEl.value = target.content || "";
    document.getElementById("quick-edit-modal")?.classList.remove("hidden");
    setTimeout(() => { contentEl.focus(); contentEl.select(); }, 30);
    return;
  }
  titleEl.classList.remove("hidden");
  titleEl.required = true;
  titleEl.value = target.title || "";
  if (target.type === "note") {
    contentEl.classList.remove("hidden");
    contentEl.value = target.content || target.summary || "";
  } else {
    contentEl.classList.add("hidden");
    contentEl.value = "";
  }
  document.getElementById("quick-edit-modal")?.classList.remove("hidden");
  setTimeout(() => { titleEl.focus(); titleEl.select(); }, 30);
}
function closeQuickEditModal() {
  state.quickEditTarget = null;
  document.getElementById("quick-edit-modal")?.classList.add("hidden");
}
function renderWakeAnchorInfo(anchor) {
  const pill = document.getElementById("wake-anchor-pill");
  const prev = document.getElementById("settings-wake-anchor-preview");
  const text = anchor?.summary_text || "";
  if (pill) {
    if (text) {
      pill.innerHTML = `${svgIcon("clock", true)}<span>${esc(text)}</span>`;
      pill.classList.remove("hidden");
    } else {
      pill.classList.add("hidden");
    }
  }
  if (prev) {
    if (text) {
      prev.innerHTML = `${svgIcon("clock", true)}<span>${esc(text)}</span>`;
      prev.classList.remove("hidden");
    } else {
      prev.classList.add("hidden");
    }
  }
}

function openSettingsModal(defaultTab = "customize") {
  document.getElementById("current-pin-group").classList.toggle("hidden", !state.pinEnabled);
  document.getElementById("btn-disable-pin").classList.toggle("hidden", !state.pinEnabled);
  document.getElementById("pin-setup-msg").textContent = "";
  if (state.prefs) populatePreferencesForm(state.prefs);
  loadVoiceLexicon();
  loadStorageStats();
  api("/api/proactive/wake-anchor").then(renderWakeAnchorInfo).catch(() => {});
  const tabName = typeof defaultTab === "string" && defaultTab ? defaultTab : "customize";
  switchSettingsTab(tabName);
  document.getElementById("settings-modal").classList.remove("hidden");
}
function closeSettingsModal() { document.getElementById("settings-modal").classList.add("hidden"); }
function openSummaryModal() { document.getElementById("summary-modal").classList.remove("hidden"); }
function closeSummaryModal() { document.getElementById("summary-modal").classList.add("hidden"); }

function switchMainTab(tabName) {
  document.querySelectorAll("[data-main-tab]").forEach((b) => b.classList.toggle("active", b.dataset.mainTab === tabName));
  document.querySelectorAll("[data-tab-panel]").forEach((p) => p.classList.toggle("active", p.dataset.tabPanel === tabName));
  if (tabName === "analytics") {
    Promise.all([loadTimeAnalytics(), loadAnalyticsHistory()]);
    renderZigzagRoadmap(state.lastTimelineBlocks || []);
  } else if (tabName === "schedule") {
    reloadCurrentScheduleScope();
  } else if (tabName === "ai") {
    loadKnowledgeReview();
    loadDailyNotes();
  } else if (tabName === "finance") {
    loadFinanceDashboard();
  } else if (tabName === "plans") {
    loadPlansTree();
  }
}

/* ==================== AUTH / PIN ==================== */
async function checkAuthAndBoot() {
  const auth = await api("/api/auth/status");
  state.pinEnabled = auth.pin_enabled;
  const btnLockSettings = document.getElementById("btn-lock-now");
  if (btnLockSettings) btnLockSettings.classList.toggle("hidden", !auth.pin_enabled);

  if (auth.locked) {
    enforceLockScreen();
    return;
  }
  document.getElementById("pin-lock-screen").classList.add("hidden");
  const shell = document.getElementById("app-shell");
  if (shell) shell.classList.remove("hidden");
  await loadAllInitialData();
}

function setupModalsAndAuth() {
  document.getElementById("btn-open-goals").addEventListener("click", openGoalsModal);
  document.getElementById("close-goals-modal").addEventListener("click", closeGoalsModal);
  const closeQuickEditBtn = document.getElementById("close-quick-edit-modal");
  if (closeQuickEditBtn) closeQuickEditBtn.addEventListener("click", closeQuickEditModal);
  const quickEditForm = document.getElementById("quick-edit-form");
  if (quickEditForm) {
    quickEditForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const target = state.quickEditTarget;
      const newTitle = document.getElementById("quick-edit-title").value.trim();
      if (!target || !newTitle) return;
      try {
        if (target.type === "schedule") {
          const prevTitle = (state.scheduleById[target.id] || state.periodItemsById[target.id])?.title || target.title;
          await api(`/api/scheduler/items/${target.id}`, {
            method: "PATCH",
            body: JSON.stringify({ title: newTitle }),
          });
          if (prevTitle && prevTitle !== newTitle) {
            pushUndoRecord({ kind: "schedule_patch", id: target.id, patch: { title: prevTitle }, label: `Sửa "${newTitle}"` });
          }
          await reloadCurrentScheduleScope();
        } else if (target.type === "goal") {
          const prevTitle = state.goalsById[target.id]?.title || target.title;
          await api(`/api/goals/items/${target.id}`, {
            method: "PATCH",
            body: JSON.stringify({ title: newTitle }),
          });
          if (prevTitle && prevTitle !== newTitle) {
            pushUndoRecord({ kind: "goal_patch", id: target.id, patch: { title: prevTitle }, label: `Sửa "${newTitle}"` });
          }
          await loadGoalsContext();
          await reloadCurrentScheduleScope();
        } else if (target.type === "note") {
          const newContent = document.getElementById("quick-edit-content").value.trim();
          await api(`/api/capture/notes/${target.id}`, {
            method: "PATCH",
            body: JSON.stringify({ title: newTitle, content: newContent || newTitle }),
          });
        } else if (target.type === "daily_note") {
          const newContent = document.getElementById("quick-edit-content").value.trim();
          if (!newContent) return showBanner("Nội dung ghi chú không được để trống.", true);
          await api(`/api/journal/daily-notes/${target.id}`, {
            method: "PATCH",
            body: JSON.stringify({ content: newContent }),
          });
          if (target.content && target.content !== newContent) {
            pushUndoRecord({
              kind: "daily_note_patched",
              id: target.id,
              patch: { content: target.content },
              redo_patch: { content: newContent },
              label: "Sửa ghi chú",
            });
          }
          await loadDailyNotes();
        } else if (target.type === "finance_account") {
          const parsed = parseVnQuickAmount(newTitle);
          if (!Number.isFinite(parsed) || parsed < 0) {
            return showBanner("Nhập số tiền hợp lệ (>= 0).", true);
          }
          await api(`/api/finance/accounts/${target.id}`, {
            method: "PATCH",
            body: JSON.stringify({ balance: parsed }),
          });
          pushUndoRecord({
            kind: "finance_account_patch",
            id: target.id,
            patch: { balance: target.currentVal || 0 },
            redo_patch: { balance: parsed },
            label: "Cập nhật giá trị tài sản",
          });
          await loadFinanceDashboard();
        }
        closeQuickEditModal();
        showBanner("Đã cập nhật! (Ctrl+Z để hoàn tác)");
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  }
  document.getElementById("btn-open-settings").addEventListener("click", openSettingsModal);
  document.getElementById("close-settings-modal").addEventListener("click", closeSettingsModal);
  document.getElementById("close-summary-modal").addEventListener("click", closeSummaryModal);

  document.querySelectorAll("[data-main-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchMainTab(btn.dataset.mainTab));
  });

  document.getElementById("pin-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const pin = document.getElementById("pin-login-input").value;
    const errEl = document.getElementById("pin-login-error");
    try {
      const res = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ pin }) });
      if (res.token) state.sessionToken = res.token;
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
      const res = await api("/api/auth/setup", { method: "POST", body: JSON.stringify({ current_pin, new_pin }) });
      if (res.token) state.sessionToken = res.token;
      state.pinEnabled = true;
      document.getElementById("btn-lock-now").classList.remove("hidden");
      document.getElementById("current-pin-group").classList.remove("hidden");
      document.getElementById("btn-disable-pin").classList.remove("hidden");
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
      state.sessionToken = null;
      document.getElementById("btn-lock-now").classList.add("hidden");
      document.getElementById("current-pin-group").classList.add("hidden");
      document.getElementById("btn-disable-pin").classList.add("hidden");
      document.getElementById("pin-current-input").value = "";
      document.getElementById("pin-setup-msg").textContent = "Đã tắt khóa PIN.";
      showBanner("Đã tắt khóa PIN.");
    } catch (err) {
      document.getElementById("pin-setup-msg").textContent = err.message;
    }
  });

  document.getElementById("btn-lock-now").addEventListener("click", async () => {
    await lockAppNow();
  });

  document.getElementById("btn-test-toast").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const lbl = btn.querySelector("span");
    const prevTxt = lbl ? lbl.textContent : "";
    btn.disabled = true;
    if (lbl) lbl.textContent = "Đang gửi...";
    try {
      const res = await api("/api/notifier/test-toast", { method: "POST" });
      if (res.ok) {
        showBanner("Đã gửi Test thông báo Windows (3 nút tương tác)!");
      } else {
        showBanner(`Không gửi được Windows Toast: ${res.error || "Kiểm tra Focus Assist / Notification"}`, true);
      }
    } catch (err) {
      showBanner(err.message || "Lỗi gửi thông báo Windows.", true);
    } finally {
      btn.disabled = false;
      if (lbl) lbl.textContent = prevTxt || "Test thông báo Windows";
    }
  });
}

/* ==================== GOALS & ONBOARDING (WITH VOICE INPUT) ==================== */
async function loadGoalsContext() {
  const ctx = await api("/api/goals/context");
  state.goalsContext = ctx;
  state.goalsByScope = ctx.goals_by_scope || { day: ctx.goals || [], week: [], month: [], year: [] };
  state.goalsById = {};
  for (const g of ctx.goals || []) state.goalsById[g.id] = g;
  state.draftGoals = ctx.goals.map((g) => ({ ...g }));
  state.draftRoutines = ctx.fixed_routines.map((r) => ({ ...r }));
  state.draftFree = ctx.free_time_activities.map((f) => ({ ...f }));
  document.getElementById("onboarding-pill").classList.toggle("hidden", ctx.onboarding_completed);
  renderGoalsEditor();
  renderDayGoalsStrip();
  renderWeeklyGoalsCard();
  renderGoalNudgeStrip();
  if (!ctx.onboarding_completed && !state.welcomeSetupPending) openGoalsModal();
}

function renderGoalNudgeStrip() {
  const box = document.getElementById("goal-nudge-strip");
  if (!box) return;
  const byScope = state.goalsByScope || {};
  const missing = [];
  if (!(byScope.week || []).length) missing.push({ scope: "week", label: "Tuần này" });
  if (!(byScope.month || []).length) missing.push({ scope: "month", label: "Tháng này" });
  if (!(byScope.year || []).length) missing.push({ scope: "year", label: "Năm nay" });
  if (!missing.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const addr = getUserAddressing();
  const names = missing.map((m) => m.label.toLowerCase()).join(" / ");
  box.classList.remove("hidden");
  box.innerHTML = `
    <span>${esc(addr.fullCap)} muốn đạt được gì trong <strong>${esc(names)}</strong>?</span>
    <div class="goal-nudge-actions">
      ${missing
        .map(
          (m) =>
            `<button type="button" class="btn btn-secondary btn-xs" onclick="quickFocusPlanScope('${m.scope}')">+ Mục tiêu ${esc(m.label)}</button>`
        )
        .join("")}
    </div>
  `;
}

window.quickFocusPlanScope = (scope) => {
  switchMainTab("plans");
  const scSel = document.getElementById("plan-node-scope");
  if (scSel && ["year", "month", "week", "day"].includes(scope)) scSel.value = scope;
  setTimeout(() => document.getElementById("plan-node-title")?.focus(), 40);
};

function populateQuickGoalSelector() {
  const sel = document.getElementById("qt-goal-id");
  if (!sel) return;
  const prevVal = sel.value;
  const weekGoals = state.goalsByScope?.week || [];
  const otherGoals = Object.values(state.goalsById || {}).filter((g) => g.scope !== "week");
  const opts = [`<option value="">Không gắn mục tiêu</option>`];
  for (const g of weekGoals) {
    opts.push(`<option value="${g.id}">[Tuần] ${esc(g.title)}</option>`);
  }
  for (const g of otherGoals) {
    opts.push(`<option value="${g.id}">${esc(g.title)}</option>`);
  }
  sel.innerHTML = opts.join("");
  if (prevVal && sel.querySelector(`option[value="${prevVal}"]`)) sel.value = prevVal;
}

function renderWeeklyGoalsCard() {
  populateQuickGoalSelector();
  const listEl = document.getElementById("weekly-goals-card-list");
  const titleEl = document.getElementById("wg-hero-title");
  if (!listEl) return;
  const weekGoals = state.goalsByScope?.week || [];
  if (!weekGoals.length) {
    if (titleEl) titleEl.textContent = "Chưa có mục tiêu tuần";
    listEl.innerHTML = `<p class="muted">Thêm trong nút Mục tiêu hoặc tab Tuần này.</p>`;
    return;
  }
  const first = weekGoals[0];
  if (titleEl) {
    titleEl.textContent = first.title;
    titleEl.dataset.ctxType = "goal";
    titleEl.dataset.ctxId = String(first.id);
  }
  const firstDone = Number(first.done_tasks || 0);
  const firstTot = Number(first.total_tasks || 0);
  const firstMins = Number(first.done_minutes || 0);
  const firstPct = firstTot > 0 ? Math.min(100, Math.round((firstDone / firstTot) * 100)) : 0;
  const progHtml = `
    <div class="wg-progress-meta">
      <span>${firstDone}/${firstTot} việc xong</span>
      <span>${firstMins}p đã học/làm</span>
    </div>
    <div class="wg-progress-track"><div class="wg-progress-fill" style="width:${firstPct}%;"></div></div>
  `;
  const rest = weekGoals.slice(1);
  const restHtml = rest
    .map((g) => {
      const dt = Number(g.done_tasks || 0);
      const tt = Number(g.total_tasks || 0);
      const dm = Number(g.done_minutes || 0);
      const stat = tt > 0 ? ` (${dt}/${tt} • ${dm}p)` : "";
      return `<div class="muted" data-ctx-type="goal" data-ctx-id="${g.id}">• ${esc(g.title)}${stat}</div>`;
    })
    .join("");
  listEl.innerHTML = progHtml + restHtml;
}

window.updateWeeklyGoalMinutes = async (goalId, minsRaw) => {
  const est = Math.max(5, Math.min(1440, Number(minsRaw) || 60));
  const prev = Number(state.goalsById[goalId]?.est_minutes || 60);
  await api(`/api/goals/items/${goalId}`, {
    method: "PATCH",
    body: JSON.stringify({ est_minutes: est }),
  });
  pushUndoRecord({ kind: "goal_patch", id: goalId, patch: { est_minutes: prev }, label: `Đổi phút mục tiêu tuần` });
  await loadGoalsContext();
  showBanner(`Đã lưu dự kiến ${est} phút (Ctrl+Z để hoàn tác)`);
};

function scopeBadgeLabel(scope) {
  if (scope === "year") return "Năm";
  if (scope === "week") return "Tuần";
  if (scope === "month") return "Tháng";
  return "Ngày";
}

function renderGoalsEditor() {
  const grSection = document.getElementById("goals-and-routines-section");
  const grList = document.getElementById("goals-and-routines-list");
  const rows = [
    ...state.draftGoals.map(
      (g, idx) =>
        `<div class="editor-row" data-ctx-type="draft_goal" data-ctx-id="${idx}"><span><strong>[${esc(priorityLabel(g.priority))} • ${scopeBadgeLabel(g.scope)}]</strong> ${esc(g.title)}</span><button class="btn-icon" onclick="removeDraftGoal(${idx}, this)" title="Xóa">${svgIcon("x", true)}</button></div>`
    ),
    ...state.draftRoutines.map(
      (r, idx) =>
        `<div class="editor-row"><span><strong>${esc(r.start_time)}–${esc(r.end_time)}</strong> ${esc(r.title)}</span><button class="btn-icon" onclick="removeDraftRoutine(${idx}, this)" title="Xóa">${svgIcon("x", true)}</button></div>`
    ),
  ];
  grList.innerHTML = rows.join("");
  if (grSection) grSection.classList.toggle("hidden", rows.length === 0);

  const freeList = document.getElementById("free-editor-list");
  freeList.innerHTML = state.draftFree
    .map(
      (f, idx) =>
        `<div class="editor-row"><span>${esc(f.title)} <span class="muted-xs">(${f.est_minutes}p)</span></span><button class="btn-icon" onclick="removeDraftFree(${idx}, this)" title="Xóa">${svgIcon("x", true)}</button></div>`
    )
    .join("");
  freeList.classList.toggle("hidden", state.draftFree.length === 0);
}

window.removeDraftGoal = (idx, btnEl) => {
  const item = state.draftGoals[idx];
  if (!item) return;
  requestConfirmDelete(btnEl, () => {
    state.draftGoals.splice(idx, 1);
    pushUndoRecord({ kind: "draft_goal", index: idx, item: { ...item }, label: item.title });
    renderGoalsEditor();
    showBanner(`Đã xóa "${item.title}" • Nhấn Ctrl+Z để hoàn tác.`);
  });
};
window.removeDraftRoutine = (idx, btnEl) => {
  const item = state.draftRoutines[idx];
  if (!item) return;
  requestConfirmDelete(btnEl, () => {
    state.draftRoutines.splice(idx, 1);
    pushUndoRecord({ kind: "draft_routine", index: idx, item: { ...item }, label: item.title });
    renderGoalsEditor();
    showBanner(`Đã xóa "${item.title}" • Nhấn Ctrl+Z để hoàn tác.`);
  });
};
window.removeDraftFree = (idx, btnEl) => {
  const item = state.draftFree[idx];
  if (!item) return;
  requestConfirmDelete(btnEl, () => {
    state.draftFree.splice(idx, 1);
    pushUndoRecord({ kind: "draft_free", index: idx, item: { ...item }, label: item.title });
    renderGoalsEditor();
    showBanner(`Đã xóa "${item.title}" • Nhấn Ctrl+Z để hoàn tác.`);
  });
};

function encodePCMChunksToWavBuffer(chunks, inputSampleRate) {
  let totalLen = 0;
  for (const c of chunks) totalLen += c.length;
  if (!totalLen) return null;

  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }

  const targetRate = 16000;
  let samples = merged;
  if (inputSampleRate && inputSampleRate > targetRate) {
    const ratio = inputSampleRate / targetRate;
    const newLen = Math.max(1, Math.floor(merged.length / ratio));
    samples = new Float32Array(newLen);
    for (let i = 0; i < newLen; i++) {
      samples[i] = merged[Math.floor(i * ratio)];
    }
  }

  // In-RAM silence gate + noise floor trim (compresses >0.9s dead air, trims quiet head/tail, soft peak normalize)
  const frameSize = 400; // 25ms @ 16kHz
  const rmsThreshold = 0.008;
  const maxSilentFrames = 14; // keep up to ~350ms natural pause
  const keptParts = [];
  let keptTotal = 0;
  let silentRun = 0;
  let peak = 0.0001;
  for (let pos = 0; pos < samples.length; pos += frameSize) {
    const end = Math.min(samples.length, pos + frameSize);
    let sumSq = 0;
    for (let j = pos; j < end; j++) {
      const v = samples[j];
      sumSq += v * v;
      const av = Math.abs(v);
      if (av > peak) peak = av;
    }
    const rms = Math.sqrt(sumSq / Math.max(1, end - pos));
    if (rms >= rmsThreshold) {
      silentRun = 0;
      keptParts.push(samples.subarray(pos, end));
      keptTotal += end - pos;
    } else if (keptTotal > 0 && silentRun < maxSilentFrames) {
      silentRun += 1;
      keptParts.push(samples.subarray(pos, end));
      keptTotal += end - pos;
    }
  }
  let gated = samples;
  if (keptTotal >= targetRate * 0.25) {
    gated = new Float32Array(keptTotal);
    let off = 0;
    for (const part of keptParts) {
      gated.set(part, off);
      off += part.length;
    }
  }
  const gainBoost = peak > 0.02 && peak < 0.7 ? Math.min(2.2, 0.85 / peak) : 1.0;

  const buffer = new ArrayBuffer(44 + gated.length * 2);
  const view = new DataView(buffer);
  const writeStr = (pos, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(pos + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + gated.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, targetRate, true);
  view.setUint32(28, targetRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, gated.length * 2, true);

  let idx = 44;
  for (let i = 0; i < gated.length; i++, idx += 2) {
    const clamped = Math.max(-1, Math.min(1, gated[i] * gainBoost));
    view.setInt16(idx, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  }
  merged.fill(0);
  if (samples !== merged) samples.fill(0);
  if (gated !== samples && gated !== merged) gated.fill(0);
  return buffer;
}

async function toggleClickVoiceCapture({
  buttonEl,
  statusEl,
  inputEl,
  idleLabel = null,
  activeLabel = "Dừng",
  mode = "text",
  getTargetDate = null,
  onTranscript = null,
  onServerResult = null,
}) {
  if (state.voiceSession) {
    await state.voiceSession.stop();
    return;
  }

  const labelSpan = buttonEl ? buttonEl.querySelector("span") : null;
  const originalLabel = idleLabel ?? (labelSpan ? labelSpan.textContent : null);
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

  const session = {
    stopped: false,
    segments: [],
    interimText: "",
    speechRec: null,
    stream: null,
    audioCtx: null,
    processor: null,
    gain: null,
    pcmChunks: [],
    inputSampleRate: 16000,
    maxSamples: 16000 * 600,
    totalSamples: 0,
    stop: async () => {},
  };

  // Start continuous in-RAM AudioContext capture (never stops during silence; zero disk writes)
  let hasMicStream = false;
  if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const audioCtx = new AudioCtx();
      if (audioCtx.state === "suspended") await audioCtx.resume();
      const source = audioCtx.createMediaStreamSource(stream);
      const processor = audioCtx.createScriptProcessor(4096, 1, 1);
      const gain = audioCtx.createGain();
      gain.gain.value = 0;

      session.stream = stream;
      session.audioCtx = audioCtx;
      session.processor = processor;
      session.gain = gain;
      session.inputSampleRate = audioCtx.sampleRate || 16000;
      session.maxSamples = session.inputSampleRate * 600;

      processor.onaudioprocess = (ev) => {
        if (session.stopped || session.totalSamples >= session.maxSamples) return;
        const ch = ev.inputBuffer.getChannelData(0);
        session.pcmChunks.push(new Float32Array(ch));
        session.totalSamples += ch.length;
      };

      source.connect(processor);
      processor.connect(gain);
      gain.connect(audioCtx.destination);
      hasMicStream = true;
    } catch (micErr) {
      if (!SpeechRec) {
        showBanner(`Không thể bật Micro: ${micErr.message || "Chưa cấp quyền microphone"}`, true);
        return;
      }
    }
  } else if (!SpeechRec) {
    showBanner("Thiết bị không hỗ trợ ghi âm hoặc nhận diện giọng nói.", true);
    return;
  }

  // Keep Web Speech API continuously alive across silent/hesitation pauses until user clicks Stop
  if (SpeechRec) {
    const startSpeechRec = () => {
      if (session.stopped) return;
      const rec = new SpeechRec();
      rec.lang = "vi-VN";
      rec.continuous = true;
      rec.interimResults = true;
      let segmentFinal = "";

      rec.onresult = (ev) => {
        let segFinal = "";
        let segInterim = "";
        for (let i = 0; i < ev.results.length; i++) {
          const piece = ev.results[i][0].transcript;
          if (ev.results[i].isFinal) segFinal += piece + " ";
          else segInterim += piece + " ";
        }
        segmentFinal = segFinal.trim();
        session.interimText = segInterim.trim();
        const combined = stitchSpokenTranscript([...session.segments, segmentFinal, session.interimText]);
        if (inputEl && combined) inputEl.value = combined;
      };

      rec.onerror = () => {
        // Ignore transient no-speech/network errors; never abort user recording
      };

      rec.onend = () => {
        // Preserve both finalized and still-interim chunk when engine auto-pauses
        const chunk = (segmentFinal || session.interimText || "").trim();
        if (chunk) {
          session.segments.push(chunk);
        }
        segmentFinal = "";
        session.interimText = "";
        if (!session.stopped) {
          setTimeout(() => {
            if (!session.stopped) {
              try {
                startSpeechRec();
              } catch {
                // Keep trying seamlessly on next pause cycle while AudioContext captures RAM
              }
            }
          }, 80);
        }
      };

      session.speechRec = rec;
      try {
        rec.start();
      } catch {
        // ignore if hardware SpeechRecognition fails while RAM capture is active
      }
    };
    startSpeechRec();
  }

  state.isRecording = true;
  state.voiceSession = session;
  state.activeGoalMicBtn = buttonEl || null;
  if (buttonEl) buttonEl.classList.add("recording-pulse");
  if (labelSpan && activeLabel) labelSpan.textContent = activeLabel;
  if (statusEl) {
    statusEl.textContent = hasMicStream
      ? "Đang thu âm liên tục (không tự ngắt)... Bấm Dừng khi nói xong."
      : "Đang nghe tiếng Việt liên tục... Bấm Dừng khi nói xong.";
  }

  session.stop = async () => {
    if (session.stopped) return;
    session.stopped = true;
    state.isRecording = false;
    state.voiceSession = null;
    state.activeGoalMicBtn = null;

    if (buttonEl) buttonEl.classList.remove("recording-pulse");
    if (labelSpan && originalLabel !== null) labelSpan.textContent = originalLabel;

    try {
      session.speechRec?.stop();
    } catch {
      // ignore
    }

    let wavBuffer = encodePCMChunksToWavBuffer(session.pcmChunks, session.inputSampleRate);
    for (const c of session.pcmChunks) c.fill(0);
    session.pcmChunks.length = 0;

    try {
      session.processor?.disconnect();
      session.gain?.disconnect();
      session.stream?.getTracks().forEach((t) => t.stop());
      await session.audioCtx?.close();
    } catch {
      // ignore cleanup errors
    }

    await new Promise((r) => setTimeout(r, 140));
    const spokenText = stitchSpokenTranscript([...session.segments, session.interimText]) || stitchSpokenTranscript(inputEl ? inputEl.value : "");

    const clearWavRam = () => {
      if (wavBuffer) {
        new Uint8Array(wavBuffer).fill(0);
        wavBuffer = null;
      }
    };

    if (spokenText.length >= 2) {
      clearWavRam();
      if (statusEl) statusEl.textContent = mode === "text" ? "Đã chép giọng nói — kiểm tra chính tả trước khi lưu" : "";
      if (onTranscript) await onTranscript(spokenText);
      return;
    }

    if (wavBuffer && wavBuffer.byteLength > 2000) {
      if (statusEl) statusEl.textContent = "Đang xử lý giọng nói...";
      try {
        const tDate = typeof getTargetDate === "function" ? getTargetDate() : getLocalDateStr();
        const hasImg = Boolean(state.pendingQAImages.length);
        const res = await api(
          `/api/voice/transcribe-ram?mode=${encodeURIComponent(mode)}&has_image=${hasImg}&target_date=${encodeURIComponent(tDate)}`,
          {
            method: "POST",
            headers: { "Content-Type": "audio/wav" },
            body: wavBuffer,
          }
        );
        if (inputEl && res.transcript) inputEl.value = res.transcript;
        if (statusEl) statusEl.textContent = mode === "text" && res.transcript ? "Đã chép giọng nói — kiểm tra chính tả trước khi lưu" : "";
        if (onServerResult) await onServerResult(res);
        else if (onTranscript && res.transcript) await onTranscript(res.transcript);
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message;
        showBanner(err.message, true);
      } finally {
        clearWavRam();
      }
      return;
    }

    clearWavRam();
    if (statusEl) statusEl.textContent = "";
    showBanner("Chưa thu được giọng nói. Hãy bấm Mic, nói rõ rồi bấm Dừng.", true);
  };
}

function startSingleFieldVoice(buttonEl, onFinalText) {
  const statusEl = document.getElementById("goals-mic-status");
  toggleClickVoiceCapture({
    buttonEl,
    statusEl,
    idleLabel: buttonEl.querySelector("span") ? buttonEl.querySelector("span").textContent : null,
    activeLabel: buttonEl.querySelector("span") ? "Dừng" : null,
    mode: "text",
    onTranscript: onFinalText,
  });
}

function setupGoalsHandlers() {
  const applyVoiceGoalsText = async (rawText) => {
    const transcript = (rawText || "").trim();
    if (!transcript) return;
    const chosenPrio = Number(document.getElementById("new-goal-prio")?.value || 3);
    const chosenScope = document.getElementById("new-goal-scope")?.value || "day";
    try {
      const parsed = await api("/api/goals/voice-update", {
        method: "POST",
        body: JSON.stringify({ transcript, apply_immediately: false }),
      });
      for (const g of parsed.goals || []) {
        state.draftGoals.push({ ...g, scope: chosenScope, priority: chosenPrio !== 3 ? chosenPrio : g.priority });
      }
      for (const r of parsed.fixed_routines || []) state.draftRoutines.push(r);
      for (const f of parsed.free_time_activities || []) state.draftFree.push(f);
      renderGoalsEditor();
      document.getElementById("goals-voice-input").value = "";
      const totalAdded = (parsed.goals?.length || 0) + (parsed.fixed_routines?.length || 0) + (parsed.free_time_activities?.length || 0);
      showBanner(totalAdded ? `Đã thêm ${totalAdded} mục!` : "Chưa tách được mục nào, hãy nhập hoặc nói rõ hơn.");
    } catch (err) {
      showBanner(err.message, true);
    }
  };

  document.getElementById("btn-goals-voice-all").addEventListener("click", (e) => {
    startSingleFieldVoice(e.currentTarget, (text) => {
      document.getElementById("goals-voice-input").value = text;
      applyVoiceGoalsText(text);
    });
  });
  document.getElementById("btn-goals-voice-parse").addEventListener("click", () => {
    applyVoiceGoalsText(document.getElementById("goals-voice-input").value);
  });
  document.getElementById("goals-voice-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      applyVoiceGoalsText(e.currentTarget.value);
    }
  });

  document.getElementById("btn-add-free-row").addEventListener("click", () => {
    const title = document.getElementById("new-free-title").value.trim();
    if (!title) return;
    state.draftFree.push({
      title,
      est_minutes: Math.max(5, Number(document.getElementById("new-free-mins").value || 30)),
      priority: 3,
      goal_title: null,
    });
    document.getElementById("new-free-title").value = "";
    renderGoalsEditor();
  });

  document.getElementById("new-free-title").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      document.getElementById("btn-add-free-row").click();
    }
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

/* ==================== LEFT ANALYTICS COLUMN (8-8-8 DONUT + 24H RULER + HISTORY) ==================== */
async function loadTimeAnalytics() {
  try {
    const data = await api(`/api/journal/time-analytics?target_date=${state.selectedDate}`);
    renderTimeAnalytics(data);
  } catch (_) {}
}

async function loadPeriodPerformance(scope = state.perfScope || "day") {
  state.perfScope = scope;
  document.querySelectorAll(".perf-scope-tab").forEach((b) => b.classList.toggle("active", b.dataset.pscope === scope));
  try {
    const perf = await api(`/api/journal/performance?scope=${encodeURIComponent(scope)}&target_date=${encodeURIComponent(state.selectedDate || getLocalDateStr())}`);
    state.lastPerfData = perf;
    renderPeriodPerformance(perf);
  } catch (_) {}
}

function renderPeriodPerformance(perf) {
  if (!perf) return;
  const pctEl = document.getElementById("perf-actual-pct");
  const hrsEl = document.getElementById("perf-actual-hours");
  const lazyEl = document.getElementById("perf-laziness-badge");
  const fillEl = document.getElementById("perf-actual-bar-fill");
  const goalEl = document.getElementById("perf-goal-summary-line");
  const pct = Math.max(0, Number(perf.efficiency_pct || 0));
  const lazy = Number(perf.laziness_count || 0);
  const scopeTag = perf.scope === "week" ? "Tuần" : perf.scope === "month" ? "Tháng" : "Ngày";
  if (pctEl) pctEl.textContent = `${pct}%`;
  if (hrsEl) hrsEl.textContent = `Thực làm (${scopeTag}): ${formatHoursClean(perf.actual_work_hours)} / ${formatHoursClean(perf.target_work_hours)}`;
  if (lazyEl) {
    lazyEl.textContent = `Lười / lệch: ${lazy} lần`;
    lazyEl.classList.toggle("is-zero", lazy === 0);
  }
  if (fillEl) fillEl.style.width = `${Math.min(100, pct)}%`;
  if (goalEl) {
    const goals = (perf.goal_progress || []).filter((g) => g.total_tasks > 0);
    if (goals.length) {
      goalEl.textContent = `Mục tiêu: ${goals.slice(0, 2).map((g) => `${g.title} (${g.done_tasks}/${g.total_tasks})`).join(" • ")}`;
    } else {
      goalEl.textContent = `${perf.completed_tasks_count || 0}/${perf.total_tasks_count || 0} việc hoàn thành • Xếp lịch: ${formatHoursClean(perf.planned_work_hours)}`;
    }
  }
  if (perf.scope !== "day" && Array.isArray(perf.daily_breakdown)) {
    renderAnalyticsHistory(
      perf.daily_breakdown.map((d) => ({
        date: d.date,
        work_hours: d.planned_work_hours,
        actual_real_work_hours: d.actual_work_hours,
        actual_efficiency_pct: d.efficiency_pct,
        work_vs_8h: d.efficiency_pct,
        sleep_hours: d.sleep_hours,
        free_hours: d.free_hours,
        laziness_count: d.laziness_count,
        completed_count: d.completed_count,
        total_count: d.total_count,
        completed_minutes: Math.round((d.actual_work_hours || 0) * 60),
        completed_tasks: [],
      }))
    );
  }
}

async function loadAnalyticsHistory() {
  const listEl = document.getElementById("analytics-history-list");
  if (!listEl) return;
  try {
    if (state.perfScope && state.perfScope !== "day") {
      await loadPeriodPerformance(state.perfScope);
      return;
    }
    const [rows] = await Promise.all([
      api("/api/journal/analytics-history?limit=14"),
      loadPeriodPerformance("day"),
    ]);
    renderAnalyticsHistory(rows);
  } catch (_) {}
}

function renderAnalyticsHistory(rows) {
  const listEl = document.getElementById("analytics-history-list");
  const countEl = document.getElementById("analytics-history-count");
  if (!listEl) return;
  const items = Array.isArray(rows) ? rows : [];
  if (countEl) countEl.textContent = `${items.length} ngày`;
  if (!items.length) {
    listEl.innerHTML = `<div class="empty-state">Chưa có dữ liệu lịch sử các ngày.</div>`;
    return;
  }
  const todayIso = getLocalDateStr();
  listEl.innerHTML = items
    .map((r) => {
      const isSelected = r.date === state.selectedDate;
      const effPct = Number(r.actual_efficiency_pct ?? r.work_vs_8h ?? 0);
      const pct = Math.min(100, Math.max(0, effPct));
      const dayTag = r.date === todayIso ? "Hôm nay" : formatDayMonth(r.date);
      const doneList = Array.isArray(r.completed_tasks) ? r.completed_tasks : [];
      const doneMins = Number(r.completed_minutes || 0);
      const lazyCnt = Number(r.laziness_count || 0);
      const realH = r.actual_real_work_hours ?? 0;
      const doneHtml = doneList.length
        ? `<div class="hist-done-list">${doneList
            .slice(0, 4)
            .map(
              (t) =>
                `<div class="hist-done-item">✓ ${esc(t.title)} (${t.duration_minutes || 60}p)${t.goal_title ? ` <span class="hist-goal-tag">• ${esc(t.goal_title)}</span>` : ""}</div>`
            )
            .join("")}${doneList.length > 4 ? `<div class="muted-xs">+${doneList.length - 4} việc khác...</div>` : ""}</div>`
        : "";
      const lockChip = (r.is_locked || isDateLocked(r.date))
        ? `<span title="Đã khóa (>5 ngày)">${svgIcon("lock", true)}</span> `
        : "";
      return `
        <button type="button" class="perf-hist-card ${isSelected ? "active" : ""}" onclick="selectAnalyticsHistoryDate('${esc(r.date)}')">
          <div class="section-row">
            <strong>${lockChip}${esc(dayTag)}${r.date === todayIso ? ` (${esc(formatDayMonth(r.date))})` : ""}</strong>
            <span class="badge ${pct >= 80 ? "badge-note" : "badge-info"}" title="Hiệu suất tính theo thời gian thực sự làm (Actual)">Thực ${pct}%</span>
          </div>
          <div class="perf-hist-bar"><div class="perf-hist-fill" style="width:${pct}%;"></div></div>
          <div class="section-row muted-xs">
            <span>Thực: ${realH}h • Kế hoạch: ${r.work_hours}h • Ngủ: ${r.sleep_hours}h</span>
            <span>${r.completed_count}/${r.total_count}${lazyCnt ? ` • Lười: ${lazyCnt}` : (doneMins ? ` (${doneMins}p)` : "")}</span>
          </div>
          ${doneHtml}
        </button>
      `;
    })
    .join("");
}

window.selectAnalyticsHistoryDate = async (isoDate) => {
  if (!isoDate) return;
  state.selectedDate = isoDate;
  state.calPopoverMonth = isoDate;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = isoDate;
  updateTodayButtonVisibility();
  await Promise.all([reloadCurrentScheduleScope(), loadKnowledgeReview()]);
};

function formatHoursClean(val) {
  const n = Math.round((Number(val) || 0) * 100) / 100;
  return `${Number.isInteger(n) ? n : Number(n.toFixed(2))}h`;
}

function timeGroupLabel(cat) {
  if (cat === "sleep") return "Cố định / Ngủ";
  if (cat === "work") return "Học tập & Làm việc";
  if (cat === "free") return "Sinh hoạt & Rảnh";
  return "Học tập & Làm việc";
}

function renderTimeAnalytics(data) {
  if (!data) return;
  state.lastAnalytics = data;
  const dateLocked = updateDateLockUI(data.is_locked ?? isDateLocked(data.date || state.selectedDate));
  const pcts = data.percentages || {};
  const badge = document.getElementById("analytics-now-badge");
  const dateBadge = document.getElementById("analytics-selected-date");
  const liveClock = document.getElementById("ruler-live-clock");
  const usefulCenter = document.getElementById("donut-useful-pct");
  const sInp = document.getElementById("alloc-sleep-hours");
  const wInp = document.getElementById("alloc-work-hours");
  const fInp = document.getElementById("alloc-free-hours");
  const totEl = document.getElementById("alloc-total-hours");
  if (badge) badge.textContent = data.now_hhmm || "--:--";
  if (dateBadge) dateBadge.textContent = formatDayMonth(data.date || state.selectedDate);
  if (liveClock) liveClock.textContent = data.now_hhmm || "--:--";
  if (usefulCenter) usefulCenter.textContent = `${formatHoursClean(data.work_hours ?? 0)} / ${formatHoursClean(data.target_work_hours ?? 8)}`;
  if (sInp && document.activeElement !== sInp && data.sleep_hours !== undefined) sInp.value = data.sleep_hours;
  if (wInp && document.activeElement !== wInp && data.work_hours !== undefined) wInp.value = data.work_hours;
  if (fInp && document.activeElement !== fInp && data.free_hours !== undefined) fInp.value = data.free_hours;
  if (totEl) {
    const sumH = Math.round(((Number(data.sleep_hours) || 0) + (Number(data.work_hours) || 0) + (Number(data.free_hours) || 0)) * 100) / 100;
    totEl.textContent = `Tổng: ${sumH.toFixed(1)}h`;
  }

  // Ordered strictly from 12 o'clock North clockwise: (1) Fixed/Sleep -> (2) Work/Study -> (3) Free/Leisure
  const groups = [
    { key: "sleep", label: "Cố định / Ngủ", mins: data.sleep_minutes ?? data.hygiene_minutes ?? 480, pct: pcts.sleep ?? pcts.hygiene ?? 33.3, color: "#a78bfa" },
    { key: "work", label: "Học tập & Làm việc", mins: data.actual_work_minutes ?? data.work_minutes ?? 0, pct: pcts.work || 0, color: "#38bdf8" },
    { key: "free", label: "Sinh hoạt & Rảnh", mins: data.free_minutes ?? 0, pct: pcts.free || 0, color: "#34d399" },
  ];

  // SVG Donut (r=44, circumference = 2*pi*44 ≈ 276.46)
  const svg = document.getElementById("time-donut-svg");
  if (svg) {
    const C = 2 * Math.PI * 44;
    let offset = 0;
    const circles = groups
      .map((g) => {
        const dash = (Math.max(0, g.pct) / 100) * C;
        const el = `<circle cx="60" cy="60" r="44" fill="transparent" stroke="${g.color}" stroke-width="15" stroke-dasharray="${dash.toFixed(2)} ${C.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
        offset += dash;
        return el;
      })
      .join("");
    svg.innerHTML = circles;
  }

  const legendEl = document.getElementById("time-donut-legend");
  if (legendEl) {
    legendEl.innerHTML = groups
      .map(
        (g) => `
        <div class="legend-row">
          <span class="legend-lbl"><i class="legend-dot" style="background:${g.color};"></i>${esc(g.label)}</span>
          <span class="muted-xs">${g.pct}% (${formatHoursClean(g.mins / 60)})</span>
        </div>`
      )
      .join("");
  }
  const ovPill = document.getElementById("overnight-sleep-pill");
  if (ovPill) {
    const bd = data.overnight_sleep_breakdown || {};
    const prevM = Number(bd.prev_night_tail_minutes || 0);
    const mornM = Number(bd.morning_sleep_minutes || bd.day_sleep_minutes || 0);
    const ovH = Number(data.overnight_sleep_hours ?? data.sleep_hours ?? 0);
    if (prevM > 0 || (ovH > 0 && Math.abs(ovH - Number(data.sleep_hours || 0)) >= 0.05)) {
      ovPill.classList.remove("hidden");
      ovPill.innerHTML = `<span>Ngủ xuyên đêm (D-1 → D)</span><strong>${formatHoursClean(ovH)}</strong>`;
      ovPill.dataset.tip = `Đêm trước: ${formatHoursClean(prevM / 60)} • Sáng/ngày nay: ${formatHoursClean(mornM / 60)}`;
    } else {
      ovPill.classList.add("hidden");
      ovPill.innerHTML = "";
    }
  }

  // 24h ruler (00:00 - 24:00, default 5-min / 288-slot precision, grid lines at 30-min intervals)
  renderWakeAnchorInfo(data.wake_anchor);
  const ruler = document.getElementById("day-ruler-track");
  const stepBadge = document.getElementById("ruler-step-badge");
  const stepMin = Number(state.prefs?.ruler?.step_minutes || data.ruler_step_minutes || 5);
  if (stepBadge) stepBadge.textContent = `${stepMin}p`;
  if (ruler) {
    state.lastRulerBlocks = data.ruler_blocks || [];
    const segsHtml = (data.ruler_segments || [])
      .map((seg) => {
        const topPct = (seg.start_min / 1440) * 100;
        const hPct = Math.max(0.5, ((seg.end_min - seg.start_min) / 1440) * 100);
        return `<div class="ruler-seg cat-${esc(seg.category)}" style="top:${topPct.toFixed(2)}%;height:${hPct.toFixed(2)}%;"></div>`;
      })
      .join("");

    const hitsHtml = (data.ruler_blocks || [])
      .map((blk, idx) => {
        const durMin = Math.max(5, blk.end_min - blk.start_min);
        const topPct = (blk.start_min / 1440) * 100;
        const hPct = Math.max(0.55, (durMin / 1440) * 100);
        const shortCls = durMin <= 20 ? "is-short" : "";
        const catCls = `cat-${esc(blk.category || "work")}`;
        const actualCls = blk.kind === "actual" ? "is-actual-blk" : "";
        const selCls = (state.rulerSelection?.blockIndices || []).includes(idx) ? "is-selected" : "";
        const handlesHtml = dateLocked
          ? ""
          : `<div class="ruler-resize-handle top" data-edge="top" title="Kéo cạnh trên để chỉnh giờ bắt đầu (${stepMin}p)"></div>
             <div class="ruler-resize-handle bottom" data-edge="bottom" title="Kéo cạnh dưới để chỉnh giờ kết thúc (${stepMin}p)"></div>`;
        const hint = dateLocked
          ? `${blk.title} (${blk.start_time}–${blk.end_time}) • Ngày đã quá 5 ngày (chỉ xem)`
          : blk.kind === "actual"
            ? `${blk.title} (${blk.start_time}–${blk.end_time} • ${timeGroupLabel(blk.category)}) • Click/Double-click để sửa giờ/nhóm, Delete để xóa, kéo để dời/co giãn (${stepMin}p)`
            : `${blk.title} (${blk.start_time}–${blk.end_time} • ${timeGroupLabel(blk.category)}) • Click chọn (Sửa/Chép/Cắt/Dán/Xóa), double-click sửa chữ, kéo viền co giãn (${stepMin}p)`;
        return `
          <div class="ruler-block-hit ${catCls} ${actualCls} ${shortCls} ${selCls} ${dateLocked ? "is-locked-blk" : ""}" data-ridx="${idx}" style="top:${topPct.toFixed(2)}%;height:${hPct.toFixed(2)}%;" title="${esc(hint)}">
            ${handlesHtml}
            <span class="ruler-block-label">${esc(blk.start_time)} ${esc(blk.title)}</span>
          </div>`;
      })
      .join("");

    const ticksLayerHtml = (() => {
      if (ruler.querySelector(".ruler-ticks-layer")) return null;
      let ticksHtml = "";
      for (let m = 0; m <= 1440; m += 30) {
        const topPct = (m / 1440) * 100;
        const isMajor = m % 180 === 0;
        const isHour = !isMajor && m % 60 === 0;
        const tickCls = isMajor ? "major" : isHour ? "hour" : "half";
        const hh = String(Math.floor(m / 60)).padStart(2, "0");
        const mm = String(m % 60).padStart(2, "0");
        ticksHtml += `<div class="ruler-tick ${tickCls}" style="top:${topPct.toFixed(2)}%;">${isMajor && m < 1440 ? `<span class="ruler-tick-lbl">${hh}:${mm}</span>` : ""}</div>`;
      }
      return ticksHtml;
    })();

    let ticksLayer = ruler.querySelector(".ruler-ticks-layer");
    let dynLayer = ruler.querySelector(".ruler-dynamic-layer");
    if (!ticksLayer || !dynLayer) {
      ruler.innerHTML = `<div class="ruler-ticks-layer">${ticksLayerHtml || ""}</div><div class="ruler-dynamic-layer"></div>`;
      ticksLayer = ruler.querySelector(".ruler-ticks-layer");
      dynLayer = ruler.querySelector(".ruler-dynamic-layer");
    }

    const nowMin = Math.max(0, Math.min(1440, Number(data.now_min || 0)));
    const selKey = state.rulerSelection
      ? `${state.rulerSelection.startMin}-${state.rulerSelection.endMin}-${(state.rulerSelection.blockIndices || []).join(",")}`
      : "";
    const blkKey = (data.ruler_blocks || [])
      .map((b) => `${b.kind}:${b.item_id || b.routine_key || b.actual_id || ""}:${b.start_min}-${b.end_min}:${b.category}:${b.title}`)
      .join("|");
    const segKey = (data.ruler_segments || []).map((s) => `${s.start_min}-${s.end_min}:${s.category}`).join("|");
    const dynamicKey = `${data.date || state.selectedDate}#${nowMin}#${stepMin}#${dateLocked ? 1 : 0}#${segKey}#${blkKey}#${selKey}`;

    if (state.lastRulerDynamicKey !== dynamicKey && dynLayer) {
      state.lastRulerDynamicKey = dynamicKey;
      const nowTopPct = (nowMin / 1440) * 100;
      const nowBoxHtml = `
        <div class="ruler-now-line" style="top:${nowTopPct.toFixed(2)}%;">
          <span class="ruler-now-box">${esc(data.now_hhmm || "--:--")}</span>
        </div>
      `;
      const marqueeHtml =
        state.rulerSelection && state.rulerSelection.endMin > state.rulerSelection.startMin
          ? `<div class="ruler-marquee-box" style="top:${((state.rulerSelection.startMin / 1440) * 100).toFixed(2)}%;height:${Math.max(1.04, ((state.rulerSelection.endMin - state.rulerSelection.startMin) / 1440) * 100).toFixed(2)}%;"></div>`
          : "";
      dynLayer.innerHTML = segsHtml + marqueeHtml + hitsHtml + nowBoxHtml;
    }
    renderRulerSelectionToolbar();
  }
}

function balance24hClientValues(changedField, sRaw, wRaw, fRaw) {
  let s = Math.max(0, Math.min(24, Math.round(Number(sRaw || 0) * 100) / 100));
  let w = Math.max(0, Math.min(24, Math.round(Number(wRaw || 0) * 100) / 100));
  let f = Math.max(0, Math.min(24, Math.round(Number(fRaw || 0) * 100) / 100));
  if (changedField === "sleep") {
    w = Math.min(w, Math.round((24 - s) * 100) / 100);
    f = Math.max(0, Math.round((24 - s - w) * 100) / 100);
  } else if (changedField === "work") {
    s = Math.min(s, Math.round((24 - w) * 100) / 100);
    f = Math.max(0, Math.round((24 - s - w) * 100) / 100);
  } else {
    if (s + f > 24) {
      s = Math.max(0, Math.round((24 - f) * 100) / 100);
      w = 0;
    } else {
      w = Math.max(0, Math.round((24 - s - f) * 100) / 100);
    }
  }
  return { sleep_hours: s, work_hours: w, free_hours: f };
}

async function commitTimeAllocation(changedField) {
  const sInp = document.getElementById("alloc-sleep-hours");
  const wInp = document.getElementById("alloc-work-hours");
  const fInp = document.getElementById("alloc-free-hours");
  if (!sInp || !wInp || !fInp) return;

  const prev = {
    sleep_hours: state.lastAnalytics?.sleep_hours ?? 8,
    work_hours: state.lastAnalytics?.work_hours ?? 0,
    free_hours: state.lastAnalytics?.free_hours ?? 16,
  };
  const balanced = balance24hClientValues(changedField, sInp.value, wInp.value, fInp.value);
  sInp.value = balanced.sleep_hours;
  wInp.value = balanced.work_hours;
  fInp.value = balanced.free_hours;

  const targetDate = state.selectedDate || getLocalDateStr();
  try {
    const res = await api("/api/journal/time-allocation", {
      method: "POST",
      body: JSON.stringify({
        changed_field: changedField,
        ...balanced,
        target_date: targetDate,
      }),
    });
    pushUndoRecord({
      kind: "time_allocation",
      prev,
      target_date: targetDate,
      label: `Cân đối 24h (${balanced.sleep_hours}h/${balanced.work_hours}h/${balanced.free_hours}h)`,
    });
    if (res.analytics) renderTimeAnalytics(res.analytics);
    loadAnalyticsHistory();
    showBanner(`Đã cân đối 24h: Ngủ ${balanced.sleep_hours}h • Học/Làm ${balanced.work_hours}h • Rảnh ${balanced.free_hours}h (Ctrl+Z để hoàn tác)`);
  } catch (err) {
    showBanner(err.message, true);
  }
}

window.stepTimeAllocation = async (field, delta) => {
  const idMap = { sleep: "alloc-sleep-hours", work: "alloc-work-hours", free: "alloc-free-hours" };
  const el = document.getElementById(idMap[field]);
  if (!el) return;
  const nextVal = Math.max(0, Math.min(24, Math.round((Number(el.value || 0) + Number(delta)) * 100) / 100));
  el.value = nextVal;
  await commitTimeAllocation(field);
};

function setup888AnalyticsHandlers() {
  const bindings = [
    ["alloc-sleep-hours", "sleep"],
    ["alloc-work-hours", "work"],
    ["alloc-free-hours", "free"],
  ];
  for (const [id, field] of bindings) {
    const inp = document.getElementById(id);
    if (!inp) continue;
    inp.addEventListener("change", () => commitTimeAllocation(field));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        inp.blur();
        commitTimeAllocation(field);
      }
    });
  }
  setupInteractiveRuler();
}

function minToHHMM(m) {
  const clamped = Math.max(0, Math.min(1439, Math.round(m)));
  const hh = String(Math.floor(clamped / 60)).padStart(2, "0");
  const mm = String(clamped % 60).padStart(2, "0");
  return `${hh}:${mm}`;
}

function hhmmToMin(str) {
  if (!str || !str.includes(":")) return 0;
  const [h, m] = str.split(":").map(Number);
  return (Number.isFinite(h) ? h : 0) * 60 + (Number.isFinite(m) ? m : 0);
}

function setupInteractiveRuler() {
  const ruler = document.getElementById("day-ruler-track");
  const editorBox = document.getElementById("ruler-editor-box");
  if (!ruler || !editorBox) return;

  let dragging = false;
  let dragMode = "range"; // "range" | "move" | "resize-top" | "resize-bottom"
  let dragBlock = null;
  let dragOffsetMin = 0;
  let startMin = 0;
  let endMin = 0;
  let cachedRect = null;
  let rafId = null;
  let dragPreviewEl = null;

  const getRulerStep = () => Number(state.prefs?.ruler?.step_minutes || state.lastAnalytics?.ruler_step_minutes || 5);

  const snapFromY = (clientY, step = getRulerStep()) => {
    const rect = cachedRect || ruler.getBoundingClientRect();
    const rel = Math.max(0, Math.min(1, (clientY - rect.top) / Math.max(1, rect.height)));
    return Math.min(1440, Math.max(0, Math.round((rel * 1440) / step) * step));
  };

  const computeDragWindow = () => {
    if (!dragBlock) return null;
    const minStep = Math.min(5, getRulerStep());
    if (dragMode === "resize-top") {
      const ns = Math.max(0, Math.min(dragBlock.end_min - minStep, endMin));
      const ne = dragBlock.end_min;
      return { ns, ne, dur: Math.max(minStep, ne - ns) };
    }
    if (dragMode === "resize-bottom") {
      const ns = dragBlock.start_min;
      const ne = Math.min(1440, Math.max(dragBlock.start_min + minStep, endMin));
      return { ns, ne, dur: Math.max(minStep, ne - ns) };
    }
    if (dragMode === "move") {
      const dur = Math.max(minStep, dragBlock.end_min - dragBlock.start_min);
      const ns = Math.max(0, Math.min(1440 - dur, endMin - dragOffsetMin));
      const ne = Math.min(1440, ns + dur);
      return { ns, ne, dur };
    }
    return null;
  };

  const formatShortDur = (mins) => {
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    return h ? (m ? `${h}h${m}p` : `${h}h`) : `${m}p`;
  };

  const updatePreview = () => {
    if (!dragging) {
      if (dragPreviewEl) {
        dragPreviewEl.remove();
        dragPreviewEl = null;
      }
      return;
    }
    if (!dragPreviewEl || !dragPreviewEl.isConnected) {
      dragPreviewEl = document.createElement("div");
      dragPreviewEl.className = "ruler-drag-preview";
      ruler.appendChild(dragPreviewEl);
    }
    const prev = dragPreviewEl;
    if (dragMode !== "range" && dragBlock) {
      const win = computeDragWindow();
      if (win) {
        prev.style.top = `${(win.ns / 1440) * 100}%`;
        prev.style.height = `${Math.max(1.4, ((win.ne - win.ns) / 1440) * 100)}%`;
        prev.textContent = `${minToHHMM(win.ns)}–${win.ne >= 1440 ? "24:00" : minToHHMM(win.ne)} (${formatShortDur(win.dur)})`;
        return;
      }
    }
    const step = getRulerStep();
    const lo = Math.min(startMin, endMin);
    const hi = Math.max(lo + step, Math.max(startMin, endMin));
    prev.style.top = `${(lo / 1440) * 100}%`;
    prev.style.height = `${Math.max(1.4, ((hi - lo) / 1440) * 100)}%`;
    prev.textContent = `${minToHHMM(lo)}–${hi >= 1440 ? "23:59" : minToHHMM(hi)} (${formatShortDur(hi - lo)})`;
  };

  const openEditor = (lo, hi, clickedBlock = null, focusTitle = false) => {
    if (isDateLocked(state.selectedDate)) {
      showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
      return;
    }
    const step = getRulerStep();
    const loClamped = Math.max(0, Math.min(1440 - step, lo));
    const hiClamped = Math.max(loClamped + step, Math.min(1439, hi >= 1440 ? 1439 : hi));
    state.rulerEditingItemId = null;
    state.rulerEditingRoutine = null;
    state.rulerEditingActual = null;
    const catSel = document.getElementById("ruler-edit-category");
    const autoOpt = catSel?.querySelector('option[value=""]');

    if (clickedBlock?.kind === "actual" && clickedBlock.actual_id) {
      state.rulerEditingActual = { ...clickedBlock };
      document.getElementById("ruler-edit-start").value = clickedBlock.start_time;
      document.getElementById("ruler-edit-end").value = clickedBlock.end_time === "24:00" ? "23:59" : clickedBlock.end_time;
      document.getElementById("ruler-edit-title").value = clickedBlock.title || "Thực tế";
      if (catSel) {
        if (autoOpt) autoOpt.textContent = `Giữ nguyên (${timeGroupLabel(clickedBlock.category || "work")})`;
        catSel.value = clickedBlock.category || "work";
      }
      editorBox.classList.remove("hidden");
      if (focusTitle) {
        const inp = document.getElementById("ruler-edit-start");
        setTimeout(() => inp?.focus(), 20);
      }
      return;
    }

    if (clickedBlock?.kind === "routine" && clickedBlock.routine_key) {
      state.rulerEditingRoutine = { ...clickedBlock };
      document.getElementById("ruler-edit-start").value = clickedBlock.start_time;
      document.getElementById("ruler-edit-end").value = clickedBlock.end_time === "24:00" ? "23:59" : clickedBlock.end_time;
      document.getElementById("ruler-edit-title").value = clickedBlock.title || "";
      if (catSel) {
        if (autoOpt) autoOpt.textContent = `Tự động (${timeGroupLabel(clickedBlock.category || "sleep")})`;
        catSel.value = "";
      }
      editorBox.classList.remove("hidden");
      if (focusTitle) {
        const inp = document.getElementById("ruler-edit-title");
        setTimeout(() => { inp?.focus(); inp?.select(); }, 20);
      }
      return;
    }

    const existing = clickedBlock?.item_id
      ? (state.scheduleById[clickedBlock.item_id] || clickedBlock)
      : null;
    state.rulerEditingItemId = existing ? (existing.item_id || existing.id) : null;
    document.getElementById("ruler-edit-start").value = existing ? existing.start_time : minToHHMM(loClamped);
    document.getElementById("ruler-edit-end").value = existing ? (existing.end_time || minToHHMM(hiClamped)) : minToHHMM(hiClamped);
    document.getElementById("ruler-edit-title").value = existing ? existing.title : "";
    if (catSel) {
      const curCat = clickedBlock?.category || existing?.time_category || "";
      if (autoOpt) autoOpt.textContent = curCat ? `Tự động (${timeGroupLabel(curCat)})` : "Tự động phân nhóm theo tên";
      catSel.value = "";
    }
    editorBox.classList.remove("hidden");
    if (focusTitle) {
      const inp = document.getElementById("ruler-edit-title");
      setTimeout(() => { inp?.focus(); inp?.select(); }, 20);
    }
  };
  window.__openRulerEditor = openEditor;

  const applyRoutineTimeOverride = async (routineBlk, startVal, endVal, titleVal, categoryOverride = null) => {
    const targetDate = state.selectedDate || getLocalDateStr();
    const resolvedCategory = categoryOverride !== null ? categoryOverride : (routineBlk.category || "");
    const payload = {
      override_date: targetDate,
      routine_key: routineBlk.routine_key,
      title: titleVal || routineBlk.title,
      start_time: startVal,
      end_time: endVal,
      category: resolvedCategory,
    };
    const res = await api("/api/scheduler/routine-override", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    pushUndoRecord({
      kind: "routine_override",
      override_date: targetDate,
      routine_key: routineBlk.routine_key,
      prior_override: res?.previous_override || null,
      redo_override: payload,
      label: `Điều chỉnh "${titleVal || routineBlk.title}" (${startVal}–${endVal})`,
    });
    editorBox.classList.add("hidden");
    state.rulerEditingRoutine = null;
    await reloadCurrentScheduleScope();
    showBanner(`Đã cập nhật "${res?.title || titleVal || routineBlk.title}" (${startVal}–${endVal}) • Ctrl+Z / Ctrl+Y`);
  };

  let dragStartShift = false;
  let dragStartCtrl = false;
  let dragBlkIdx = -1;

  const onDragStart = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    if (isDateLocked(state.selectedDate)) {
      showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
      return;
    }
    const handleEl = e.target.closest?.(".ruler-resize-handle");
    const hitEl = e.target.closest?.(".ruler-block-hit");
    cachedRect = ruler.getBoundingClientRect();
    const step = getRulerStep();
    dragStartShift = Boolean(e.shiftKey);
    dragStartCtrl = Boolean(e.ctrlKey || e.metaKey);
    dragBlkIdx = -1;
    dragging = true;
    if (hitEl && !dragStartShift) {
      const idx = Number(hitEl.dataset.ridx);
      const blk = (state.lastRulerBlocks || [])[idx];
      if (blk) {
        dragBlkIdx = idx;
        startMin = snapFromY(e.clientY, step);
        endMin = handleEl ? (handleEl.dataset.edge === "top" ? blk.start_min : blk.end_min) : startMin;
        dragMode = handleEl ? (handleEl.dataset.edge === "top" ? "resize-top" : "resize-bottom") : "move";
        dragBlock = blk;
        dragOffsetMin = Math.max(0, startMin - blk.start_min);
        updatePreview();
        return;
      }
    }
    startMin = snapFromY(e.clientY, step);
    endMin = startMin;
    dragMode = "range";
    dragBlock = null;
    updatePreview();
  };

  const onDragMove = (e) => {
    if (!dragging) return;
    endMin = snapFromY(e.clientY, getRulerStep());
    if (!rafId) {
      rafId = requestAnimationFrame(() => {
        rafId = null;
        updatePreview();
      });
    }
  };

  const onDragEnd = async () => {
    if (!dragging) return;
    dragging = false;
    cachedRect = null;
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    const modeUsed = dragMode;
    const blkUsed = dragBlock;
    const win = computeDragWindow();
    updatePreview();

    if ((modeUsed === "move" || modeUsed === "resize-top" || modeUsed === "resize-bottom") && blkUsed && win) {
      const changed = win.ns !== blkUsed.start_min || win.ne !== blkUsed.end_min;
      if (changed) {
        const newStart = minToHHMM(win.ns);
        const newEnd = win.ne >= 1440 ? "23:59" : minToHHMM(win.ne);
        const verb = modeUsed === "move" ? "dời" : "co giãn";
        if (blkUsed.kind === "actual" && blkUsed.actual_id) {
          try {
            const patch = { start_time: newStart, end_time: win.ne >= 1440 ? "24:00" : newEnd };
            const res = await api(`/api/proactive/actual/${blkUsed.actual_id}`, {
              method: "PATCH",
              body: JSON.stringify(patch),
            });
            if (res?.undo_bundle) {
              pushUndoRecord({
                kind: "proactive_bundle",
                bundle: res.undo_bundle,
                label: `${verb === "dời" ? "Dời" : "Co giãn"} khối Thực tế`,
              });
            } else {
              pushUndoRecord({
                kind: "actual_patch",
                id: res?.log?.id || blkUsed.actual_id,
                patch: {
                  start_time: blkUsed.start_time,
                  end_time: blkUsed.end_time,
                  category: blkUsed.category,
                },
                restore_rows: res?.affected_previous || null,
                redo_patch: patch,
                redo_row: res?.log || null,
                label: `${verb === "dời" ? "Dời" : "Co giãn"} khối Thực tế`,
              });
            }
            applyProactiveDayRefresh(res);
            showBanner(`Đã ${verb} khối Thực tế: ${newStart}–${patch.end_time} (Ctrl+Z / Ctrl+Y)`);
          } catch (err) {
            showBanner(err.message, true);
          }
        } else if (blkUsed.kind === "routine" && blkUsed.routine_key) {
          await applyRoutineTimeOverride(blkUsed, newStart, newEnd, blkUsed.title);
        } else if (blkUsed.item_id) {
          const prev = state.scheduleById[blkUsed.item_id] || blkUsed;
          const undoPrev = { start_time: prev.start_time, end_time: prev.end_time, duration_minutes: prev.duration_minutes || win.dur };
          const patch = { start_time: newStart, end_time: newEnd, duration_minutes: win.dur };
          try {
            const patched = await api(`/api/scheduler/items/${blkUsed.item_id}`, { method: "PATCH", body: JSON.stringify(patch) });
            pushUndoRecord({
              kind: "schedule_patch",
              id: blkUsed.item_id,
              patch: undoPrev,
              redo_patch: patch,
              shifted_routines: patched?.shifted_routines || [],
              resolved_changes: patched?.resolved_changes || null,
              label: `${verb === "dời" ? "Dời" : "Co giãn"} "${blkUsed.title}"`,
            });
            await reloadCurrentScheduleScope();
            const rSum = patched?.resolved_changes?.summary;
            const autoNote = rSum ? ` • ${rSum}` : "";
            showBanner(`Đã ${verb} "${blkUsed.title}": ${newStart}–${newEnd}${autoNote} (Ctrl+Z / Ctrl+Y)`);
          } catch (err) {
            showBanner(err.message, true);
          }
        }
        return;
      }
      // Simple click on block -> select block in-place (preserving DOM nodes so double-click always fires!)
      const prevSel = state.rulerSelection?.blockIndices || [];
      let nextIndices = [dragBlkIdx];
      if (dragStartCtrl) {
        nextIndices = prevSel.includes(dragBlkIdx)
          ? prevSel.filter((x) => x !== dragBlkIdx)
          : [...prevSel, dragBlkIdx];
      }
      if (nextIndices.length) {
        const blks = nextIndices.map((i) => (state.lastRulerBlocks || [])[i]).filter(Boolean);
        state.rulerSelection = {
          startMin: Math.min(...blks.map((b) => b.start_min)),
          endMin: Math.max(...blks.map((b) => b.end_min)),
          blockIndices: nextIndices,
        };
      } else {
        state.rulerSelection = null;
      }
      const selSet = new Set(state.rulerSelection?.blockIndices || []);
      ruler.querySelectorAll(".ruler-block-hit").forEach((el) => {
        el.classList.toggle("is-selected", selSet.has(Number(el.dataset.ridx)));
      });
      renderRulerSelectionToolbar();
      return;
    }

    // Marquee / range selection on empty area (or Shift+Drag across blocks)
    const step = getRulerStep();
    const lo = Math.min(startMin, endMin);
    const hi = Math.max(lo + step, Math.max(startMin, endMin));
    const hits = [];
    (state.lastRulerBlocks || []).forEach((b, i) => {
      if (Math.max(lo, b.start_min) < Math.min(hi, b.end_min)) hits.push(i);
    });
    state.rulerSelection = { startMin: lo, endMin: hi, blockIndices: hits };
    if (state.lastAnalytics) renderTimeAnalytics(state.lastAnalytics);
    if (!hits.length && hi - lo >= step) {
      openEditor(lo, hi);
    }
  };

  ruler.addEventListener("dblclick", (e) => {
    const hitEl = e.target.closest?.(".ruler-block-hit");
    if (!hitEl) return;
    const blk = (state.lastRulerBlocks || [])[Number(hitEl.dataset.ridx)];
    if (blk) openEditor(blk.start_min, blk.end_min, blk, true);
  });

  if (window.PointerEvent) {
    ruler.addEventListener("pointerdown", onDragStart);
    window.addEventListener("pointermove", onDragMove);
    window.addEventListener("pointerup", onDragEnd);
    window.addEventListener("pointercancel", onDragEnd);
  } else {
    ruler.addEventListener("mousedown", onDragStart);
    window.addEventListener("mousemove", onDragMove);
    window.addEventListener("mouseup", onDragEnd);
  }

  document.getElementById("btn-rsel-edit")?.addEventListener("click", () => {
    const sel = state.rulerSelection;
    if (!sel?.blockIndices?.length) return;
    const blk = (state.lastRulerBlocks || [])[sel.blockIndices[0]];
    if (blk) openEditor(blk.start_min, blk.end_min, blk, true);
  });
  document.getElementById("btn-rsel-copy")?.addEventListener("click", rulerCopySelection);
  document.getElementById("btn-rsel-cut")?.addEventListener("click", rulerCutSelection);
  document.getElementById("btn-rsel-paste")?.addEventListener("click", rulerPasteAtSelection);
  document.getElementById("btn-rsel-del")?.addEventListener("click", rulerDeleteSelection);
  document.getElementById("btn-rsel-clear")?.addEventListener("click", clearRulerSelection);
  document.getElementById("btn-rsel-new")?.addEventListener("click", () => {
    const sel = state.rulerSelection;
    if (sel) openEditor(sel.startMin, sel.endMin, null, true);
  });

  document.getElementById("btn-ruler-close")?.addEventListener("click", () => {
    editorBox.classList.add("hidden");
    state.rulerEditingItemId = null;
    state.rulerEditingRoutine = null;
    state.rulerEditingActual = null;
    ruler.querySelector(".ruler-drag-preview")?.remove();
    clearRulerSelection();
  });

  document.getElementById("ruler-edit-title")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      saveRulerSchedule(false);
    } else if (e.key === "Escape") {
      e.preventDefault();
      editorBox.classList.add("hidden");
      state.rulerEditingItemId = null;
      state.rulerEditingRoutine = null;
      state.rulerEditingActual = null;
      ruler.querySelector(".ruler-drag-preview")?.remove();
      clearRulerSelection();
    }
  });

  const saveRulerSchedule = async (markDone) => {
    if (state.rulerSaving) return;
    const targetDate = state.selectedDate || getLocalDateStr();
    if (isDateLocked(targetDate)) {
      showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
      return;
    }
    const startVal = (document.getElementById("ruler-edit-start")?.value || "").trim();
    let endVal = (document.getElementById("ruler-edit-end")?.value || "").trim();
    if (!startVal || !endVal) {
      showBanner("Vui lòng nhập đầy đủ giờ bắt đầu và giờ kết thúc.", true);
      return;
    }
    const sMin = hhmmToMin(startVal);
    let eMin = hhmmToMin(endVal);
    if (endVal === "00:00" && sMin > 0) {
      eMin = 1440;
      endVal = "23:59";
    }
    if (eMin <= sMin) {
      showBanner("Giờ kết thúc phải lớn hơn giờ bắt đầu.", true);
      return;
    }
    const dur = Math.max(5, eMin - sMin);
    const catVal = document.getElementById("ruler-edit-category")?.value || "";
    const rawTitle = (document.getElementById("ruler-edit-title")?.value || "").trim();
    const effCatForTitle = catVal || state.rulerEditingActual?.category || state.rulerEditingRoutine?.category || (markDone ? "work" : "");
    const titleVal = rawTitle || defaultTitleForCategory(effCatForTitle);

    const btnPlan = document.getElementById("btn-ruler-save-plan");
    const btnWork = document.getElementById("btn-ruler-save-work");
    const prevPlanTxt = btnPlan?.textContent || "Lưu lịch";
    const activeBtn = markDone ? btnWork : btnPlan;
    state.rulerSaving = true;
    if (btnPlan) btnPlan.disabled = true;
    if (btnWork) btnWork.disabled = true;
    if (activeBtn) activeBtn.textContent = "Đang lưu...";

    try {
      if (state.rulerEditingActual) {
        const ab = state.rulerEditingActual;
        const effCat = catVal || ab.category || "work";
        const effEnd = (endVal === "23:59" && (ab.end_time === "24:00" || eMin === 1440)) ? "24:00" : endVal;
        const patch = { start_time: startVal, end_time: effEnd, category: effCat, note: titleVal };
        const res = await api(`/api/proactive/actual/${ab.actual_id}`, {
          method: "PATCH",
          body: JSON.stringify(patch),
        });
        if (res?.undo_bundle) {
          pushUndoRecord({
            kind: "proactive_bundle",
            bundle: res.undo_bundle,
            label: `Sửa khối Thực tế (${startVal}–${effEnd})`,
          });
        } else {
          pushUndoRecord({
            kind: "actual_patch",
            id: res?.log?.id || ab.actual_id,
            patch: { start_time: ab.start_time, end_time: ab.end_time, category: ab.category },
            restore_rows: res?.affected_previous || null,
            redo_patch: patch,
            redo_row: res?.log || null,
            label: `Sửa khối Thực tế (${startVal}–${effEnd})`,
          });
        }
        editorBox.classList.add("hidden");
        state.rulerEditingActual = null;
        state.rulerSelection = null;
        ruler.querySelector(".ruler-drag-preview")?.remove();
        applyProactiveDayRefresh(res);
        await loadAnalyticsHistory();
        showBanner(`Đã cập nhật Thực tế ${startVal}–${effEnd} (${timeGroupLabel(effCat)}) • Ctrl+Z`);
        return;
      }
      if (state.rulerEditingRoutine) {
        const effCat = catVal || (markDone ? "work" : "");
        await applyRoutineTimeOverride(state.rulerEditingRoutine, startVal, endVal, titleVal, effCat);
        state.rulerSelection = null;
        ruler.querySelector(".ruler-drag-preview")?.remove();
        return;
      }
      if (state.rulerEditingItemId && state.scheduleById[state.rulerEditingItemId]) {
        const prev = { ...state.scheduleById[state.rulerEditingItemId] };
        const undoPrev = {
          title: prev.title,
          start_time: prev.start_time,
          end_time: prev.end_time,
          duration_minutes: prev.duration_minutes || 60,
          status: prev.status,
          time_category: prev.time_category || "",
        };
        const patch = {
          title: titleVal,
          start_time: startVal,
          end_time: endVal,
          duration_minutes: dur,
          time_category: catVal || (markDone ? "work" : ""),
        };
        if (markDone) patch.status = "done";
        const patched = await api(`/api/scheduler/items/${state.rulerEditingItemId}`, { method: "PATCH", body: JSON.stringify(patch) });
        pushUndoRecord({
          kind: "schedule_patch",
          id: state.rulerEditingItemId,
          patch: undoPrev,
          redo_patch: patch,
          shifted_routines: patched?.shifted_routines || [],
          resolved_changes: patched?.resolved_changes || null,
          label: `Sửa "${titleVal}"`,
        });
      } else {
        const payload = {
          title: titleVal,
          target_date: targetDate,
          start_time: startVal,
          end_time: endVal,
          duration_minutes: dur,
          item_type: "task",
          priority: 3,
          time_category: catVal || (markDone ? "work" : ""),
        };
        const created = await api("/api/scheduler/items", { method: "POST", body: JSON.stringify(payload) });
        if (markDone && created?.id) {
          await api(`/api/scheduler/items/${created.id}`, { method: "PATCH", body: JSON.stringify({ status: "done" }) });
        }
        if (created?.id) {
          pushUndoRecord({
            kind: "schedule_created",
            id: created.id,
            shifted_routines: created?.shifted_routines || [],
            resolved_changes: created?.resolved_changes || null,
            label: titleVal,
          });
        }
      }
      editorBox.classList.add("hidden");
      state.rulerEditingItemId = null;
      state.rulerEditingRoutine = null;
      state.rulerEditingActual = null;
      state.rulerSelection = null;
      ruler.querySelector(".ruler-drag-preview")?.remove();
      await reloadCurrentScheduleScope();
      showBanner(`${markDone ? "Đã ghi nhận Học/Làm" : "Đã lưu lịch"} "${titleVal}" (${startVal}–${endVal}) • Ctrl+Z / Ctrl+Y`);
    } catch (err) {
      showBanner(`Không thể lưu lịch: ${err?.message || "Lỗi không xác định"}`, true);
    } finally {
      state.rulerSaving = false;
      if (btnPlan) {
        btnPlan.disabled = false;
        btnPlan.textContent = prevPlanTxt;
      }
      if (btnWork) {
        btnWork.disabled = false;
        if (markDone) btnWork.textContent = "Học/Làm";
      }
    }
  };

  document.getElementById("btn-ruler-save-work")?.addEventListener("click", () => saveRulerSchedule(true));
  document.getElementById("btn-ruler-save-plan")?.addEventListener("click", () => saveRulerSchedule(false));
  document.getElementById("btn-ruler-save-sleep")?.addEventListener("click", async () => {
    const startVal = document.getElementById("ruler-edit-start").value || "23:00";
    const endVal = document.getElementById("ruler-edit-end").value || "07:00";
    const sMin = hhmmToMin(startVal);
    const eMin = hhmmToMin(endVal);
    const durMin = eMin >= sMin ? Math.max(30, eMin - sMin) : (1440 - sMin + eMin);
    const sleepHours = Math.max(0.5, Math.min(16, Math.round((durMin / 60) * 10) / 10));
    const prevHours = state.lastAnalytics?.sleep_hours ?? 8;
    const targetDate = state.selectedDate || getLocalDateStr();
    try {
      const res = await api("/api/journal/sleep-hours", {
        method: "POST",
        body: JSON.stringify({ sleep_hours: sleepHours, target_date: targetDate, sleep_start: startVal, sleep_end: endVal }),
      });
      pushUndoRecord({ kind: "sleep_hours", prev_hours: prevHours, target_date: targetDate, label: `Ngủ ${startVal}–${endVal}` });
      editorBox.classList.add("hidden");
      state.rulerEditingItemId = null;
      if (res.analytics) renderTimeAnalytics(res.analytics);
      loadAnalyticsHistory();
      showBanner(`Đã cập nhật giấc ngủ ${startVal}–${endVal} (${sleepHours}h) • Ctrl+Z để hoàn tác`);
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

/* ==================== MIDDLE COLUMN: 3-SCOPE TABS, NEXT ACTION & TIMELINE ==================== */
function renderDayGoalsStrip() {
  const strip = document.getElementById("day-goals-strip");
  if (!strip) return;
  const dayGoals = state.goalsByScope?.day || [];
  if (!dayGoals.length) {
    strip.classList.add("hidden");
    strip.innerHTML = "";
    return;
  }
  strip.classList.remove("hidden");
  strip.innerHTML = dayGoals
    .map(
      (g) => `<span class="period-goal-chip" data-ctx-type="goal" data-ctx-id="${g.id}" title="Chuột phải để sửa nhanh">${svgIcon("target", true)} ${esc(g.title)}</span>`
    )
    .join("");
}

async function switchScheduleScope(scope) {
  state.scheduleScope = scope;
  document.querySelectorAll(".scope-tab").forEach((b) => b.classList.toggle("active", b.dataset.scope === scope));
  const dayWrap = document.getElementById("day-view-wrap");
  const periodWrap = document.getElementById("period-view-panel");
  if (scope === "day") {
    dayWrap?.classList.remove("hidden");
    periodWrap?.classList.add("hidden");
    await loadTimeline();
  } else {
    dayWrap?.classList.add("hidden");
    periodWrap?.classList.remove("hidden");
    await loadPeriodView(scope);
  }
}

async function reloadCurrentScheduleScope() {
  if (state.scheduleScope === "week" || state.scheduleScope === "month" || state.scheduleScope === "year") {
    await Promise.all([loadPeriodView(state.scheduleScope), loadTimeAnalytics(), loadAnalyticsHistory()]);
  } else {
    await loadTimeline();
  }
}

async function loadPeriodView(scope) {
  const data = await api(`/api/scheduler/period?scope=${scope}&target_date=${state.selectedDate}`);
  const yr = data.start_date.slice(0, 4);
  document.getElementById("period-goals-heading").textContent =
    scope === "year"
      ? `Mục tiêu năm ${yr}`
      : scope === "week"
        ? `Mục tiêu tuần (${formatDayMonth(data.start_date)} – ${formatDayMonth(data.end_date)})`
        : `Mục tiêu tháng ${data.start_date.slice(5, 7)}`;
  document.getElementById("period-tasks-heading").textContent =
    scope === "year"
      ? `Bảng lịch năm ${yr}`
      : scope === "week"
        ? "Bảng lịch tuần (T2 – CN)"
        : `Bảng lịch tháng ${data.start_date.slice(5, 7)}`;

  const ptDate = document.getElementById("pt-date");
  if (ptDate && !ptDate.value) ptDate.value = state.selectedDate || getLocalDateStr();

  for (const g of data.goals || []) state.goalsById[g.id] = g;
  state.periodItemsById = {};
  for (const it of data.items || []) state.periodItemsById[it.id] = it;

  const pgList = document.getElementById("period-goals-list");
  pgList.innerHTML = (data.goals || []).length
    ? data.goals
        .map(
          (g) => `
          <div class="editor-row" data-ctx-type="goal" data-ctx-id="${g.id}">
            <span>${esc(g.title)}</span>
            <button class="btn-icon" onclick="deleteGoalItem(${g.id}, this)" title="Xóa">${svgIcon("x", true)}</button>
          </div>`
        )
        .join("")
    : `<div class="empty-state">Chưa có mục tiêu ${scope === "year" ? `năm ${yr}` : scope === "week" ? "tuần này" : "tháng này"}.</div>`;

  const ptList = document.getElementById("period-tasks-list");
  const todayIso = getLocalDateStr();
  const itemsByDate = {};
  for (const it of data.items || []) {
    (itemsByDate[it.target_date] ||= []).push(it);
  }
  for (const arr of Object.values(itemsByDate)) {
    arr.sort((a, b) => (a.start_time || "99:99").localeCompare(b.start_time || "99:99"));
  }
  const fixedCount = (data.fixed_routines || []).length;

  const buildCellHtml = (isoStr, dayNumLabel) => {
    const dayItems = itemsByDate[isoStr] || [];
    const itemsHtml = dayItems
      .map((it) => {
        const isDone = it.status === "done";
        const urg = classifyUrgency(it.target_date || isoStr, it.item_type);
        const cls = urg.cls.replace("tier-", "prio-");
        const tLabel = it.start_time ? `${it.start_time}` : "";
        return `
          <div class="cal-mini-task ${cls} ${isDone ? "is-done" : ""}" data-ctx-type="schedule" data-ctx-id="${it.id}" title="${esc(it.title)} • ${esc(urg.label)}">
            <span class="cal-mini-title">${tLabel ? `<b>${esc(tLabel)}</b> ` : ""}${esc(it.title)}</span>
            <button class="check-btn ${isDone ? "checked" : ""}" style="width:16px;height:16px;border-radius:4px;" onclick="markItemDone(${it.id}, '${isDone ? "pending" : "done"}')">${svgIcon("check", true)}</button>
          </div>`;
      })
      .join("");
    const fixedBadge = fixedCount ? `<div class="cal-mini-task cg-fixed"><span class="cal-mini-title">${fixedCount} hàng ngày</span></div>` : "";
    return `
      <div class="cal-cell ${isoStr === todayIso ? "is-today" : ""}" onclick="if(!event.target.closest('button')) jumpToDay('${isoStr}')" title="Click để mở chi tiết ngày ${dayNumLabel}">
        <div class="cal-cell-date">${dayNumLabel}</div>
        ${fixedBadge}
        ${itemsHtml}
      </div>`;
  };

  if (scope === "year") {
    const curMonthPrefix = todayIso.slice(0, 7);
    let monthCards = "";
    for (let m = 1; m <= 12; m++) {
      const mStr = `${yr}-${String(m).padStart(2, "0")}`;
      const mItems = (data.items || [])
        .filter((it) => (it.target_date || "").startsWith(mStr))
        .sort((a, b) => (a.target_date || "").localeCompare(b.target_date || "") || (a.start_time || "99:99").localeCompare(b.start_time || "99:99"));
      const mDone = mItems.filter((it) => it.status === "done").length;
      const rowsHtml = mItems.slice(0, 4).map((it) => {
        const isDone = it.status === "done";
        const urg = classifyUrgency(it.target_date || mStr, it.item_type);
        const cls = urg.cls.replace("tier-", "prio-");
        return `
          <div class="cal-mini-task ${cls} ${isDone ? "is-done" : ""}" data-ctx-type="schedule" data-ctx-id="${it.id}">
            <span class="cal-mini-title"><b>${formatDayMonth(it.target_date)}</b> ${esc(it.title)}</span>
            <button class="check-btn ${isDone ? "checked" : ""}" style="width:16px;height:16px;border-radius:4px;" onclick="markItemDone(${it.id}, '${isDone ? "pending" : "done"}')">${svgIcon("check", true)}</button>
          </div>`;
      }).join("");
      monthCards += `
        <div class="cal-year-card ${mStr === curMonthPrefix ? "is-current-month" : ""}" onclick="if(!event.target.closest('button')) jumpToMonth('${mStr}-01')" title="Click để xem chi tiết Tháng ${String(m).padStart(2, "0")}/${yr}">
          <div class="section-row">
            <span class="cal-cell-date">Tháng ${String(m).padStart(2, "0")}/${yr}</span>
            <span class="muted-xs">${mDone}/${mItems.length}</span>
          </div>
          ${rowsHtml || `<div class="muted-xs">Trống</div>`}
        </div>`;
    }
    ptList.className = "cal-year-grid";
    ptList.innerHTML = monthCards;
  } else {
    const weekdayHeaders = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"].map((d) => `<div class="cal-day-head">${d}</div>`).join("");
    const [sy, sm, sd] = data.start_date.split("-").map(Number);
    const [ey, em, ed] = data.end_date.split("-").map(Number);
    const startDt = new Date(sy, sm - 1, sd);
    const endDt = new Date(ey, em - 1, ed);

    if (scope === "week") {
      let cells = "";
      for (let i = 0; i < 7; i++) {
        const d = new Date(sy, sm - 1, sd + i);
        const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        cells += buildCellHtml(iso, formatDayMonth(iso));
      }
      ptList.className = "cal-week-grid";
      ptList.innerHTML = weekdayHeaders + cells;
    } else {
      const firstPad = (startDt.getDay() + 6) % 7;
      let cells = `<div class="cal-cell is-empty"></div>`.repeat(firstPad);
      for (let d = new Date(startDt); d <= endDt; d.setDate(d.getDate() + 1)) {
        const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        cells += buildCellHtml(iso, formatDayMonth(iso));
      }
      ptList.className = "cal-month-grid";
      ptList.innerHTML = weekdayHeaders + cells;
    }
  }

  const s = data.stats || {};
  document.getElementById("mini-stats").textContent = `${s.done_tasks || 0}/${s.total_tasks || 0} xong`;
}

window.deleteGoalItem = (id, btnEl) => {
  const g = state.goalsById[id] ? { ...state.goalsById[id] } : null;
  requestConfirmDelete(btnEl, async () => {
    await api(`/api/goals/items/${id}`, { method: "DELETE" });
    if (g) pushUndoRecord({ kind: "goal", item: g, label: g.title });
    await loadGoalsContext();
    await reloadCurrentScheduleScope();
    showBanner(`Đã xóa mục tiêu "${g?.title || ""}" • Nhấn Ctrl+Z để khôi phục.`);
  });
};

async function loadTimeline() {
  const data = await api(`/api/scheduler/timeline?target_date=${state.selectedDate}`);
  state.scheduleById = {};
  for (const b of data.timeline || []) {
    if (b.item_id) {
      state.scheduleById[b.item_id] = {
        ...b,
        target_date: data.date,
        duration_minutes: Math.max(5, (b.end_min || 0) - (b.start_min || 0) || 60),
      };
    }
  }
  for (const u of data.untimed_tasks || []) {
    state.scheduleById[u.id] = { ...u, item_id: u.id };
  }
  state.lastUntimedItems = data.untimed_tasks || [];
  updateDateLockUI(data.is_locked ?? isDateLocked(data.date || state.selectedDate));
  renderNextAction(data.next_action);
  renderConflicts(data.conflicts);
  renderOverdueDrawer(data.overdue_pending || []);
  renderTimeline(data.timeline);
  renderUntimed(data.untimed_tasks);
  const s = data.stats;
  document.getElementById("mini-stats").textContent =
    `${s.done_tasks}/${s.total_tasks} xong • ${s.free_minutes}p rảnh${s.conflict_count ? ` • ${s.conflict_count} trùng` : ""}`;
  await Promise.all([loadTimeAnalytics(), loadAnalyticsHistory()]);
}

function renderNextAction(na) {
  document.getElementById("na-title").textContent = na.title || "Không có việc tồn đọng";
  document.getElementById("na-reason").textContent = na.reason || "";
  const tags = [];
  if (na.time_window) tags.push(`<span class="badge badge-info">${svgIcon("clock", true)} ${esc(na.time_window)}</span>`);
  if (na.urgency_label) tags.push(`<span class="badge">${esc(na.urgency_label)}</span>`);
  else if (na.priority) tags.push(`<span class="badge">${esc(priorityLabel(na.priority))}</span>`);
  document.getElementById("na-meta").innerHTML = tags.join("");

  const actions = document.getElementById("na-actions");
  if (na.kind === "onboarding_required") {
    actions.innerHTML = `<button class="btn btn-primary btn-sm" onclick="openGoalsModal()">Thiết lập</button>`;
  } else if (na.item_id) {
    const safeTitle = esc(na.title || "").replace(/'/g, "&#39;");
    actions.innerHTML = `
      <div class="row-actions" style="margin-top:0;">
        <button class="btn btn-secondary btn-sm btn-ico" onclick="startFocusTimer(${na.item_id}, '${safeTitle}', 25)" title="Tập trung Pomodoro 25 phút">${svgIcon("clock", true)} <span>Tập trung 25p</span></button>
        <button class="btn btn-success btn-sm btn-ico" onclick="markItemDone(${na.item_id}, 'done')">${svgIcon("check", true)} <span>Xong ngay</span></button>
      </div>
    `;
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
  box.innerHTML = `<span class="icon-heading">${svgIcon("alert", true)} <strong>Xung đột khung giờ:</strong></span> ` +
    conflicts.map((c) => esc(c.message)).join(" • ");
}

window.jumpToMonth = async (isoDate) => {
  state.selectedDate = isoDate;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = isoDate;
  updateTodayButtonVisibility();
  await switchScheduleScope("month");
};

window.jumpToDay = async (isoDate) => {
  state.selectedDate = isoDate;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = isoDate;
  updateTodayButtonVisibility();
  await switchScheduleScope("day");
};

window.jumpToTimelineItem = async (itemId) => {
  switchMainTab("schedule");
  await switchScheduleScope("day");
  setTimeout(() => {
    const targetEl = document.querySelector(`[data-ctx-type="schedule"][data-ctx-id="${itemId}"]`);
    if (targetEl) {
      targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
      targetEl.classList.add("tl-jump-highlight");
      setTimeout(() => targetEl.classList.remove("tl-jump-highlight"), 1400);
    }
  }, 60);
};

function renderZigzagRoadmap(blocks) {
  const box = document.getElementById("zigzag-roadmap-container");
  const cnt = document.getElementById("zigzag-count");
  if (!box) return;

  // Include real daily timed blocks AND untimed tasks (never weekly goals or filler suggestions)
  const untimedAsNodes = (state.lastUntimedItems || []).map((u) => ({
    ...u,
    id: `item-${u.id}`,
    item_id: u.id,
    start_time: u.start_time || "",
    end_time: u.end_time || "",
    is_untimed: true,
  }));
  let nodes = [
    ...(blocks || []).filter((b) => b.item_type !== "free_optimized" && !b.goal_scope),
    ...untimedAsNodes,
  ];
  const customOrder = state.customZigzagOrderByDate[state.selectedDate];
  if (Array.isArray(customOrder) && customOrder.length) {
    const rankMap = new Map(customOrder.map((k, idx) => [String(k), idx]));
    nodes = [...nodes].sort((a, b) => {
      const ra = rankMap.has(String(a.id)) ? rankMap.get(String(a.id)) : 9999;
      const rb = rankMap.has(String(b.id)) ? rankMap.get(String(b.id)) : 9999;
      return ra - rb;
    });
  }
  state.zigzagNodes = nodes;
  if (cnt) cnt.textContent = `${nodes.length} ô`;

  if (!nodes.length) {
    box.innerHTML = `<div class="empty-state">Chưa có công việc trong ngày để vẽ sơ đồ lộ trình.</div>`;
    return;
  }

  const COLS = 4;
  const rows = [];
  for (let i = 0; i < nodes.length; i += COLS) {
    rows.push(nodes.slice(i, i + COLS).map((node, localIdx) => ({ node, flatIdx: i + localIdx })));
  }

  const arrowSvg = (dir) => {
    const poly =
      dir === "right"
        ? '<line x1="4" y1="12" x2="19" y2="12"/><polyline points="13 6 19 12 13 18"/>'
        : dir === "left"
          ? '<line x1="20" y1="12" x2="5" y2="12"/><polyline points="11 6 5 12 11 18"/>'
          : '<line x1="12" y1="4" x2="12" y2="19"/><polyline points="6 13 12 19 18 13"/>';
    return `<svg viewBox="0 0 24 24" aria-hidden="true">${poly}</svg>`;
  };

  box.innerHTML = rows
    .map((rowItems, rIdx) => {
      const isRev = rIdx % 2 === 1;
      const dir = isRev ? "left" : "right";
      const cardsHtml = rowItems
        .map(({ node: b, flatIdx }, cIdx) => {
          const isDone = b.status === "done";
          const isItem = Boolean(b.item_id);
          const isUntimed = Boolean(b.is_untimed || (!b.start_time && isItem));
          const urg = classifyUrgency(state.selectedDate, b.item_type);
          const colorCls = urg.cls;
          const cardCol = isRev ? 7 - cIdx * 2 : cIdx * 2 + 1;
          const arrowCol = isRev ? 6 - cIdx * 2 : cIdx * 2 + 2;
          const checkCtrl = isItem
            ? `<button type="button" class="check-btn zigzag-node-check ${isDone ? "checked" : ""}" onclick="event.stopPropagation(); markItemDone(${b.item_id}, '${isDone ? "pending" : "done"}')" title="Đánh dấu xong">${svgIcon("check", true)}</button>`
            : "";
          const editCtrl = (isItem || b.routine_key)
            ? `<button type="button" class="zigzag-node-edit" onclick="event.stopPropagation(); openZigzagInlineEdit(${flatIdx})" title="Sửa tên, khung giờ & phân nhóm">${svgIcon("edit", true)}</button>`
            : "";
          const clickAttr = (isItem || b.routine_key)
            ? `onclick="openZigzagInlineEdit(${flatIdx})"`
            : `onclick="switchMainTab('schedule')"`;
          const dblClickAttr = (isItem || b.routine_key)
            ? `ondblclick="event.stopPropagation(); openZigzagInlineEdit(${flatIdx})"`
            : "";
          const arrowEl =
            cIdx < rowItems.length - 1
              ? `<span class="zigzag-arrow" style="grid-column:${arrowCol};grid-row:1;">${arrowSvg(dir)}</span>`
              : "";
          return `
            <div class="zigzag-node ${colorCls} ${isDone ? "is-done" : ""} ${isUntimed ? "is-untimed" : ""}"
                 tabindex="0"
                 style="grid-column:${cardCol};grid-row:1;"
                 draggable="true"
                 data-zz-idx="${flatIdx}"
                 ondragstart="onZigzagDragStart(event, ${flatIdx})"
                 ondragover="onZigzagDragOver(event)"
                 ondragleave="onZigzagDragLeave(event)"
                 ondrop="onZigzagDrop(event, ${flatIdx})"
                 ondragend="onZigzagDragEnd(event)"
                 ${clickAttr}
                 ${dblClickAttr}
                 title="${esc(b.title)}${isElearningBlock(b) ? " (E-learning linh hoạt)" : isUntimed ? " (Chưa gán giờ — Click để sửa tên/giờ/nhóm)" : ` (${esc(b.start_time)}–${esc(b.end_time)}) • Click sửa tên/giờ/nhóm • Kéo-thả đổi vị trí`}">
              ${editCtrl}
              ${checkCtrl}
              ${isElearningBlock(b) ? '<span class="badge-elearning">E-learning</span>' : ""}
              <span class="zigzag-node-title">${esc(b.title)}</span>
            </div>
            ${arrowEl}
          `;
        })
        .join("");

      const turnHtml =
        rIdx < rows.length - 1
          ? `<div class="zigzag-turn ${isRev ? "left" : "right"}"><span class="zigzag-turn-arrow">${arrowSvg("down")}</span></div>`
          : "";
      return `<div class="zigzag-row ${isRev ? "reverse" : ""}">${cardsHtml}</div>${turnHtml}`;
    })
    .join("");

  if (state.zigzagInlineEditIdx !== null && nodes[state.zigzagInlineEditIdx]) {
    const edNode = nodes[state.zigzagInlineEditIdx];
    const curCat = edNode.time_category || edNode.category || "";
    const stVal = edNode.start_time || "";
    const enVal = edNode.end_time === "24:00" ? "23:59" : (edNode.end_time || "");
    const barHtml = `
      <div id="zigzag-inline-edit-bar" class="zigzag-inline-edit-bar" onclick="event.stopPropagation()">
        <div class="muted-xs">Sửa nhanh ô "${esc(edNode.title)}" ${stVal ? `(${esc(stVal)}–${esc(enVal)})` : "(Chưa gán giờ)"}</div>
        <input type="text" id="zz-edit-title" value="${esc(edNode.title || "")}" placeholder="Nhập tên công việc (Enter lưu, Esc hủy)..." onkeydown="handleZigzagInlineKey(event, ${state.zigzagInlineEditIdx})" />
        <div class="zigzag-inline-time-row">
          <input type="time" id="zz-edit-start" value="${esc(stVal)}" title="Giờ bắt đầu (để trống nếu chưa xếp giờ)" />
          <span class="muted-xs">–</span>
          <input type="time" id="zz-edit-end" value="${esc(enVal)}" title="Giờ kết thúc" />
        </div>
        <select id="zz-edit-cat" title="Phân nhóm biểu đồ 24h">
          <option value="">Tự động (${esc(timeGroupLabel(curCat))})</option>
          <option value="sleep">Cố định / Ngủ</option>
          <option value="work">Học tập &amp; Làm việc</option>
          <option value="free">Sinh hoạt &amp; Rảnh</option>
        </select>
        <div class="zigzag-inline-edit-actions">
          <button type="button" class="btn btn-ghost btn-xs" onclick="cancelZigzagInlineEdit()">Hủy</button>
          <button type="button" class="btn btn-primary btn-xs" onclick="saveZigzagInlineEdit(${state.zigzagInlineEditIdx})">Lưu</button>
        </div>
      </div>
    `;
    box.insertAdjacentHTML("beforeend", barHtml);
  }
}

async function saveInlineBlockTextEdit(block, rawTitle, rawCategory = "", rawStart = null, rawEnd = null) {
  const cleanTitle = String(rawTitle || "").trim();
  if (!cleanTitle) {
    showBanner("Tên công việc không được để trống.", true);
    return false;
  }
  const targetDate = state.selectedDate || getLocalDateStr();
  try {
    if (block.item_id) {
      const prev = state.scheduleById[block.item_id] || block;
      const undoPrev = {
        title: prev.title,
        start_time: prev.start_time || null,
        end_time: prev.end_time || null,
        duration_minutes: prev.duration_minutes || 60,
        time_category: prev.time_category || "",
      };
      const patch = {
        title: cleanTitle,
        time_category: rawCategory || "",
      };
      if (rawStart !== null) {
        if (rawStart) {
          const sM = hhmmToMin(rawStart);
          const eM = rawEnd ? hhmmToMin(rawEnd) : Math.min(1440, sM + Math.max(15, prev.duration_minutes || 60));
          const dur = eM > sM ? eM - sM : Math.max(15, prev.duration_minutes || 60);
          patch.start_time = rawStart;
          patch.end_time = rawEnd || minToHHMM(Math.min(1439, sM + dur));
          patch.duration_minutes = dur;
        }
      }
      const patched = await api(`/api/scheduler/items/${block.item_id}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      pushUndoRecord({
        kind: "schedule_patch",
        id: block.item_id,
        patch: undoPrev,
        redo_patch: patch,
        label: `Sửa "${cleanTitle}"`,
      });
      state.inlineTextEditKey = null;
      state.zigzagInlineEditIdx = null;
      await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
      const grp = timeGroupLabel(patched?.time_category || rawCategory || "work");
      showBanner(`Đã cập nhật "${patched?.title || cleanTitle}" • Nhóm: ${grp} (Ctrl+Z / Ctrl+Y)`);
      return true;
    }
    if (block.routine_key) {
      const payload = {
        override_date: targetDate,
        routine_key: block.routine_key,
        title: cleanTitle,
        start_time: (rawStart && rawStart.trim()) ? rawStart.trim() : (block.start_time || "00:00"),
        end_time: (rawEnd && rawEnd.trim()) ? rawEnd.trim() : (block.end_time || "08:00"),
        category: rawCategory || "",
      };
      const res = await api("/api/scheduler/routine-override", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      pushUndoRecord({
        kind: "routine_override",
        override_date: targetDate,
        routine_key: block.routine_key,
        prior_override: res?.previous_override || null,
        redo_override: payload,
        label: `Sửa "${cleanTitle}"`,
      });
      state.inlineTextEditKey = null;
      state.zigzagInlineEditIdx = null;
      await reloadCurrentScheduleScope();
      const grp = timeGroupLabel(res?.category || rawCategory || "sleep");
      showBanner(`Đã cập nhật "${res?.title || cleanTitle}" • Nhóm: ${grp} (Ctrl+Z / Ctrl+Y)`);
      return true;
    }
  } catch (err) {
    showBanner(err.message, true);
  }
  return false;
}

window.openZigzagInlineEdit = (idx) => {
  if (isDateLocked(state.selectedDate)) {
    showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
    return;
  }
  state.zigzagInlineEditIdx = idx;
  renderZigzagRoadmap(state.lastTimelineBlocks || []);
  setTimeout(() => {
    const inp = document.getElementById("zz-edit-title");
    inp?.focus();
    inp?.select();
  }, 20);
};

window.cancelZigzagInlineEdit = () => {
  state.zigzagInlineEditIdx = null;
  renderZigzagRoadmap(state.lastTimelineBlocks || []);
};

window.handleZigzagInlineKey = (e, idx) => {
  if (e.key === "Enter") {
    e.preventDefault();
    window.saveZigzagInlineEdit(idx);
  } else if (e.key === "Escape") {
    e.preventDefault();
    window.cancelZigzagInlineEdit();
  }
};

window.saveZigzagInlineEdit = async (idx) => {
  const node = (state.zigzagNodes || [])[idx];
  const inp = document.getElementById("zz-edit-title");
  const catSel = document.getElementById("zz-edit-cat");
  const sInp = document.getElementById("zz-edit-start");
  const eInp = document.getElementById("zz-edit-end");
  if (!node || !inp) return;
  await saveInlineBlockTextEdit(
    node,
    inp.value,
    catSel ? catSel.value : "",
    sInp ? sInp.value : null,
    eInp ? eInp.value : null
  );
};

window.onZigzagDragStart = (e, idx) => {
  state.zigzagDragIdx = idx;
  e.currentTarget?.classList.add("dragging");
  if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
};

window.onZigzagDragOver = (e) => {
  e.preventDefault();
  e.currentTarget?.classList.add("drag-over");
};

window.onZigzagDragLeave = (e) => {
  e.currentTarget?.classList.remove("drag-over");
};

window.onZigzagDragEnd = (e) => {
  e.currentTarget?.classList.remove("dragging");
  document.querySelectorAll(".zigzag-node.drag-over").forEach((el) => el.classList.remove("drag-over"));
};

window.onZigzagDrop = async (e, toIdx) => {
  e.preventDefault();
  e.currentTarget?.classList.remove("drag-over");
  const fromIdx = state.zigzagDragIdx;
  state.zigzagDragIdx = null;
  if (fromIdx === null || fromIdx === undefined || fromIdx === toIdx) return;
  const nodes = [...(state.zigzagNodes || [])];
  if (!nodes[fromIdx] || !nodes[toIdx]) return;

  const a = nodes[fromIdx];
  const b = nodes[toIdx];
  const tmp = nodes[fromIdx];
  nodes[fromIdx] = nodes[toIdx];
  nodes[toIdx] = tmp;

  state.customZigzagOrderByDate[state.selectedDate] = nodes.map((n) => String(n.id));
  renderZigzagRoadmap(state.lastTimelineBlocks || []);

  // If both are actual scheduled non-fixed-routine items, also swap their start/end times via API
  if (a.item_id && b.item_id && a.start_time && b.start_time) {
    try {
      await api(`/api/scheduler/items/${a.item_id}`, {
        method: "PATCH",
        body: JSON.stringify({ start_time: b.start_time, end_time: b.end_time }),
      });
      await api(`/api/scheduler/items/${b.item_id}`, {
        method: "PATCH",
        body: JSON.stringify({ start_time: a.start_time, end_time: a.end_time }),
      });
      await loadTimeline();
      showBanner(`Đã đổi thứ tự "${a.title}" ⇄ "${b.title}"`);
      return;
    } catch (_) {
      // Visual order still swapped cleanly above
    }
  }
  showBanner(`Đã đổi vị trí "${a.title}" ⇄ "${b.title}" trên sơ đồ!`);
};

function renderStatusRingSvg(isDone, isNowActive) {
  if (isDone) {
    return `<span class="tl-status-ring" title="Đã hoàn thành" style="color:#34d399;"><svg width="14" height="14" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" fill="rgba(52,211,153,0.22)" stroke="#34d399" stroke-width="1.4"/><path d="M5 8.2l2 2 4-4" fill="none" stroke="#34d399" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
  }
  if (isNowActive) {
    return `<span class="tl-status-ring" title="Đang trong khung giờ" style="color:#38bdf8;"><svg width="14" height="14" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" fill="none" stroke="rgba(56,189,248,0.35)" stroke-width="1.4"/><path d="M8 1.5 A6.5 6.5 0 0 1 8 14.5 Z" fill="#38bdf8"/></svg></span>`;
  }
  return `<span class="tl-status-ring" title="Chờ thực hiện"><svg width="14" height="14" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.2" fill="none" stroke="rgba(148,163,184,0.45)" stroke-width="1.3"/></svg></span>`;
}

function renderSignalBarsSvg(urg) {
  const code = urg?.code || "tier_3";
  const level = code === "deadline" || code === "tier_4" ? 3 : code === "tier_3" || code === "daily_fixed" ? 2 : 1;
  const color = code === "deadline" ? "#ef4444" : code === "daily_fixed" ? "#a78bfa" : code === "tier_4" ? "#f59e0b" : code === "tier_3" ? "#38bdf8" : "#2dd4bf";
  return `<span class="tl-signal-bars" style="color:${color};" title="${esc(urg?.label || "")}">
    <i style="height:4px;" class="${level >= 1 ? "on" : ""}"></i>
    <i style="height:7px;" class="${level >= 2 ? "on" : ""}"></i>
    <i style="height:10px;" class="${level >= 3 ? "on" : ""}"></i>
  </span>`;
}

function renderTimeline(blocks) {
  const el = document.getElementById("timeline-list");
  const leftFixedSummary = document.getElementById("left-fixed-summary");
  const finishEstEl = document.getElementById("timeline-finish-est");

  let sortedBlocks = [...(blocks || [])].sort(
    (a, b) => (Number(a.start_min) || 0) - (Number(b.start_min) || 0) || (Number(a.end_min) || 0) - (Number(b.end_min) || 0)
  );
  state.lastTimelineBlocks = sortedBlocks;
  renderZigzagRoadmap(sortedBlocks);

  const pendingItems = sortedBlocks.filter((b) => b.item_id && b.status !== "done");
  if (finishEstEl) {
    if (pendingItems.length) {
      const remMins = pendingItems.reduce((acc, b) => acc + Math.max(15, (Number(b.end_min) || 0) - (Number(b.start_min) || 0) || 60), 0);
      const nowDt = new Date();
      const nowMin = nowDt.getHours() * 60 + nowDt.getMinutes();
      const projEnd = Math.min(1439, nowMin + remMins);
      const hh = String(Math.floor(projEnd / 60)).padStart(2, "0");
      const mm = String(projEnd % 60).padStart(2, "0");
      finishEstEl.textContent = `Còn ${pendingItems.length} việc (~${remMins}p) • Xong ~${hh}:${mm}`;
      finishEstEl.classList.remove("hidden");
    } else {
      finishEstEl.classList.add("hidden");
    }
  }

  if (state.sortDoneBottom) {
    sortedBlocks = [
      ...sortedBlocks.filter((b) => b.status !== "done"),
      ...sortedBlocks.filter((b) => b.status === "done"),
    ];
  }

  const fixedCount = sortedBlocks.filter((b) => b.item_type === "fixed_routine" || b.item_type === "fixed_class").length;
  const shortDate = formatDayMonth(state.selectedDate);
  const nowDt = new Date();
  const isToday = state.selectedDate === getLocalDateStr(nowDt);
  const curWallMin = nowDt.getHours() * 60 + nowDt.getMinutes();

  if (leftFixedSummary) leftFixedSummary.textContent = `${fixedCount} việc cố định • ${shortDate}`;

  if (!sortedBlocks.length) {
    el.innerHTML = `<div class="empty-state">Chưa có lịch trình trong ngày ${shortDate}.</div>`;
    return;
  }
  el.innerHTML = sortedBlocks
    .map((b) => {
      const isDone = b.status === "done";
      const isItem = Boolean(b.item_id);
      const isNowActive = isToday && !isDone && curWallMin >= (Number(b.start_min) || 0) && curWallMin < (Number(b.end_min) || 0);
      const urg = classifyUrgency(state.selectedDate, b.item_type);
      const isInlineEdit = isItem && state.inlineTimeEditId === b.item_id;

      const isRoutine = !isItem && Boolean(b.routine_key);
      const isInlineRoutineEdit = isRoutine && state.inlineRoutineEditKey === b.routine_key;
      const textEditKey = isItem ? `item:${b.item_id}` : isRoutine ? `routine:${b.routine_key}` : "";
      const isInlineTextEdit = Boolean(textEditKey) && state.inlineTextEditKey === textEditKey;

      const timeNode = isItem
        ? (isInlineEdit
            ? `<div class="tl-inline-time-edit" onclick="event.stopPropagation()">
                 <input type="time" id="tl-edit-start-${b.item_id}" value="${esc(b.start_time || "09:00")}" />
                 <span>–</span>
                 <input type="time" id="tl-edit-end-${b.item_id}" value="${esc(b.end_time || "10:00")}" />
                 <button type="button" class="btn btn-primary btn-sm" onclick="saveInlineTimeEdit(${b.item_id})">Lưu</button>
                 <button type="button" class="btn btn-ghost btn-sm" onclick="cancelInlineTimeEdit()">Hủy</button>
               </div>`
            : `<button type="button" class="tl-est-time tl-time-btn" onclick="openInlineTimeEdit(${b.item_id}, event)" title="Click để sửa nhanh khung giờ">${shortDate} • ${esc(b.start_time)} - ${esc(b.end_time)}</button>`)
        : isRoutine
          ? (isInlineRoutineEdit
              ? `<div class="tl-inline-time-edit" onclick="event.stopPropagation()">
                   <input type="time" id="tl-redit-start" value="${esc(b.start_time || "00:00")}" />
                   <span>–</span>
                   <input type="time" id="tl-redit-end" value="${esc(b.end_time === "24:00" ? "23:59" : (b.end_time || "08:00"))}" />
                   <button type="button" class="btn btn-primary btn-sm" onclick="saveInlineRoutineTimeEdit('${esc(b.routine_key)}', '${esc(b.title).replace(/'/g, "&#39;")}', '${esc(b.category || "routine")}')">Lưu</button>
                   <button type="button" class="btn btn-ghost btn-sm" onclick="cancelInlineRoutineTimeEdit()">Hủy</button>
                 </div>`
              : `<button type="button" class="tl-est-time tl-time-btn" onclick="openInlineRoutineTimeEdit('${esc(b.routine_key)}', event)" title="Click để điều chỉnh linh hoạt khung giờ hôm nay">${shortDate} • ${esc(b.start_time)} - ${esc(b.end_time)}</button>`)
          : `<span class="tl-est-time">${shortDate} • ${esc(b.start_time)} - ${esc(b.end_time)}</span>`;

      const subParts = [
        timeNode,
        isElearningBlock(b) ? '<span class="badge-elearning">E-learning</span>' : "",
        `<span class="prio-pill ${urg.cls}">${esc(urg.label)}</span>`,
        b.goal_title ? `<span class="tl-goal-chip" title="Mục tiêu: ${esc(b.goal_title)}">${svgIcon("target", true)} ${esc(b.goal_title)}</span>` : "",
      ].filter(Boolean);

      const safeEditKey = esc(textEditKey).replace(/'/g, "&#39;");
      const editBtn = textEditKey
        ? `<button type="button" class="btn-icon tl-btn-edit-text" onclick="openInlineTextEdit('${safeEditKey}', event)" title="Sửa chữ & phân nhóm">${svgIcon("edit", true)}</button>`
        : "";

      let rightControls = editBtn;
      if (isItem) {
        const nextStatus = isDone ? "pending" : "done";
        rightControls = `
          ${editBtn}
          <button class="check-btn ${isDone ? "checked" : ""}" onclick="markItemDone(${b.item_id}, '${nextStatus}')" title="Hoàn thành">${svgIcon("check", true)}</button>
          <button class="btn-icon" onclick="deleteScheduleItem(${b.item_id}, this)" title="Xóa">${svgIcon("x", true)}</button>
        `;
      }

      const curCat = b.time_category || b.category || "";
      const titleNode = isInlineTextEdit
        ? `<div class="tl-inline-text-edit" onclick="event.stopPropagation()">
             <input type="text" id="tl-text-edit-input" value="${esc(b.title)}" placeholder="Nhập tên việc (Enter lưu, Esc hủy)..." onkeydown="handleInlineTextKey(event, '${safeEditKey}')" />
             <select id="tl-text-edit-cat" title="Phân nhóm biểu đồ 24h">
               <option value="">Tự động (${esc(timeGroupLabel(curCat))})</option>
               <option value="sleep">Cố định / Ngủ</option>
               <option value="work">Học tập &amp; Làm việc</option>
               <option value="free">Sinh hoạt &amp; Rảnh</option>
             </select>
             <button type="button" class="btn btn-primary btn-xs" onclick="saveInlineTextEdit('${safeEditKey}')">Lưu</button>
             <button type="button" class="btn btn-ghost btn-xs" onclick="cancelInlineTextEdit()">Hủy</button>
           </div>`
        : `<div class="tl-title ${textEditKey ? "tl-title-editable" : ""}" ${textEditKey ? `ondblclick="openInlineTextEdit('${safeEditKey}', event)" title="Double-click hoặc bấm bút chì để sửa chữ"` : ""}>${esc(b.title)}</div>`;

      return `
        <div class="tl-item ${urg.cls} ${isDone ? "is-done" : ""}" tabindex="0" ${isItem ? `data-ctx-type="schedule" data-ctx-id="${b.item_id}"` : ""}>
          <div class="tl-body">
            <div class="tl-title-row">
              ${renderStatusRingSvg(isDone, isNowActive)}
              ${titleNode}
              ${renderSignalBarsSvg(urg)}
            </div>
            <div class="tl-sub">${subParts.join("")}</div>
          </div>
          <div class="tl-actions">${rightControls}</div>
        </div>
      `;
    })
    .join("");
}

window.openInlineTextEdit = (key, e) => {
  e?.stopPropagation();
  state.inlineTimeEditId = null;
  state.inlineRoutineEditKey = null;
  state.inlineTextEditKey = key;
  renderTimeline(state.lastTimelineBlocks || []);
  renderUntimed(state.lastUntimedItems || []);
  setTimeout(() => {
    const inp = document.getElementById("tl-text-edit-input");
    inp?.focus();
    inp?.select();
  }, 20);
};

window.cancelInlineTextEdit = () => {
  state.inlineTextEditKey = null;
  renderTimeline(state.lastTimelineBlocks || []);
  renderUntimed(state.lastUntimedItems || []);
};

window.handleInlineTextKey = (e, key) => {
  if (e.key === "Enter") {
    e.preventDefault();
    window.saveInlineTextEdit(key);
  } else if (e.key === "Escape") {
    e.preventDefault();
    window.cancelInlineTextEdit();
  }
};

window.saveInlineTextEdit = async (key) => {
  const inp = document.getElementById("tl-text-edit-input");
  const catSel = document.getElementById("tl-text-edit-cat");
  if (!inp) return;
  let targetBlock = null;
  if (key.startsWith("item:")) {
    const id = Number(key.slice(5));
    targetBlock = (state.lastTimelineBlocks || []).find((b) => b.item_id === id)
      || (state.lastUntimedItems || []).find((u) => u.id === id)
      || state.scheduleById[id];
    if (targetBlock && !targetBlock.item_id) targetBlock = { ...targetBlock, item_id: targetBlock.id };
  } else if (key.startsWith("routine:")) {
    const rk = key.slice(8);
    targetBlock = (state.lastTimelineBlocks || []).find((b) => b.routine_key === rk);
  }
  if (!targetBlock) return;
  await saveInlineBlockTextEdit(targetBlock, inp.value, catSel ? catSel.value : "");
};

window.openInlineRoutineTimeEdit = (routineKey, e) => {
  e?.stopPropagation();
  state.inlineTimeEditId = null;
  state.inlineRoutineEditKey = routineKey;
  renderTimeline(state.lastTimelineBlocks || []);
  setTimeout(() => document.getElementById("tl-redit-start")?.focus(), 20);
};

window.cancelInlineRoutineTimeEdit = () => {
  state.inlineRoutineEditKey = null;
  renderTimeline(state.lastTimelineBlocks || []);
};

window.saveInlineRoutineTimeEdit = async (routineKey, title, category = "routine") => {
  const sEl = document.getElementById("tl-redit-start");
  const eEl = document.getElementById("tl-redit-end");
  if (!sEl || !eEl) return;
  const startVal = sEl.value || "00:00";
  const endVal = eEl.value || "08:00";
  const targetDate = state.selectedDate || getLocalDateStr();
  try {
    const payload = {
      override_date: targetDate,
      routine_key: routineKey,
      title: title || "Giờ ngủ",
      start_time: startVal,
      end_time: endVal,
      category: category || "routine",
    };
    const res = await api("/api/scheduler/routine-override", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    pushUndoRecord({
      kind: "routine_override",
      override_date: targetDate,
      routine_key: routineKey,
      prior_override: res?.previous_override || null,
      redo_override: payload,
      label: `Chỉnh "${title}" (${startVal}–${endVal})`,
    });
    state.inlineRoutineEditKey = null;
    await reloadCurrentScheduleScope();
    showBanner(`Đã điều chỉnh "${title}" hôm nay: ${startVal}–${endVal} (Ctrl+Z / Ctrl+Y)`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.openInlineTimeEdit = (itemId, e) => {
  e?.stopPropagation();
  state.inlineTimeEditId = itemId;
  renderTimeline(state.lastTimelineBlocks || []);
  setTimeout(() => document.getElementById(`tl-edit-start-${itemId}`)?.focus(), 20);
};

window.cancelInlineTimeEdit = () => {
  state.inlineTimeEditId = null;
  renderTimeline(state.lastTimelineBlocks || []);
};

window.saveInlineTimeEdit = async (itemId) => {
  const sEl = document.getElementById(`tl-edit-start-${itemId}`);
  const eEl = document.getElementById(`tl-edit-end-${itemId}`);
  if (!sEl || !eEl) return;
  const startVal = sEl.value || "09:00";
  const endVal = eEl.value || "10:00";
  const sMin = hhmmToMin(startVal);
  const eMin = hhmmToMin(endVal);
  const dur = eMin > sMin ? eMin - sMin : Math.max(15, 1440 - sMin + eMin);

  const prev = state.scheduleById[itemId];
  const undoPrev = prev
    ? { start_time: prev.start_time, end_time: prev.end_time, duration_minutes: prev.duration_minutes || 60 }
    : null;
  const patch = { start_time: startVal, end_time: endVal, duration_minutes: dur, target_date: state.selectedDate };

  try {
    const patched = await api(`/api/scheduler/items/${itemId}`, { method: "PATCH", body: JSON.stringify(patch) });
    if (undoPrev) {
      pushUndoRecord({
        kind: "schedule_patch",
        id: itemId,
        patch: undoPrev,
        shifted_routines: patched?.shifted_routines || [],
        resolved_changes: patched?.resolved_changes || null,
        label: `Sửa giờ "${prev.title || ""}"`,
      });
    }
    state.inlineTimeEditId = null;
    await reloadCurrentScheduleScope();
    const rSum = patched?.resolved_changes?.summary;
    const autoNote = rSum ? ` • ${rSum}` : "";
    showBanner(`Đã cập nhật giờ: ${startVal} – ${endVal}${autoNote} (Ctrl+Z để hoàn tác)`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

function renderUntimed(items) {
  state.lastUntimedItems = items || [];
  const sec = document.getElementById("untimed-section");
  const el = document.getElementById("untimed-list");
  if (!items.length) {
    sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");
  el.innerHTML = items
    .map((i) => {
      const urg = classifyUrgency(i.target_date || state.selectedDate, i.item_type);
      const editKey = `item:${i.id}`;
      const isEditing = state.inlineTextEditKey === editKey;
      const titleHtml = isEditing
        ? `<div class="tl-inline-text-edit" onclick="event.stopPropagation()">
             <input type="text" id="tl-text-edit-input" value="${esc(i.title)}" onkeydown="handleInlineTextKey(event, '${editKey}')" />
             <select id="tl-text-edit-cat" title="Phân nhóm biểu đồ 24h">
               <option value="">Tự động (${esc(timeGroupLabel(i.time_category || ""))})</option>
               <option value="sleep">Cố định / Ngủ</option>
               <option value="work">Học tập &amp; Làm việc</option>
               <option value="free">Sinh hoạt &amp; Rảnh</option>
             </select>
             <button type="button" class="btn btn-primary btn-xs" onclick="saveInlineTextEdit('${editKey}')">Lưu</button>
             <button type="button" class="btn btn-ghost btn-xs" onclick="cancelInlineTextEdit()">Hủy</button>
           </div>`
        : `<div class="tl-title-editable" ondblclick="openInlineTextEdit('${editKey}', event)">${isElearningBlock(i) ? '<span class="badge-elearning">E-learning</span> ' : ""}<span class="prio-pill ${urg.cls}">${esc(urg.label)}</span> ${esc(i.title)}</div>`;
      return `
      <div class="editor-row ${urg.cls} ${i.status === "done" ? "is-done" : ""}" tabindex="0" data-ctx-type="schedule" data-ctx-id="${i.id}">
        <div class="tl-body">
          ${titleHtml}
          <div class="tl-sub"><span class="tl-est-time">Chưa gán giờ (${i.duration_minutes || 60}p)</span></div>
        </div>
        <div class="tl-actions">
          <button type="button" class="btn-icon tl-btn-edit-text" onclick="openInlineTextEdit('${editKey}', event)" title="Sửa chữ">${svgIcon("edit", true)}</button>
          <button class="check-btn ${i.status === "done" ? "checked" : ""}" onclick="markItemDone(${i.id}, '${i.status === "done" ? "pending" : "done"}')">${svgIcon("check", true)}</button>
          <button class="btn-icon" onclick="deleteScheduleItem(${i.id}, this)" title="Xóa">${svgIcon("x", true)}</button>
        </div>
      </div>`;
    })
    .join("");
}

window.openGoalsModal = openGoalsModal;
window.markItemDone = async (id, status) => {
  const existing = state.scheduleById[id] || state.periodItemsById[id];
  const prevStatus = existing?.status || (status === "done" ? "pending" : "done");
  await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
  if (prevStatus !== status) {
    pushUndoRecord({ kind: "schedule_patch", id, patch: { status: prevStatus }, redo_patch: { status }, label: existing?.title || "Đổi trạng thái" });
  }
  await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
};
window.changeItemPriority = async (id, priority) => {
  const existing = state.scheduleById[id] || state.periodItemsById[id];
  const prevPriority = Math.max(1, Math.min(4, Number(existing?.priority) || 3));
  const nextPriority = Number(priority);
  await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ priority: nextPriority }) });
  if (prevPriority !== nextPriority) {
    pushUndoRecord({ kind: "schedule_patch", id, patch: { priority: prevPriority }, label: `Ưu tiên "${existing?.title || ""}"` });
  }
  await reloadCurrentScheduleScope();
};
window.deleteScheduleItem = (id, btnEl) => {
  const snapshot = state.scheduleById[id]
    ? { ...state.scheduleById[id] }
    : (state.periodItemsById[id] ? { ...state.periodItemsById[id] } : null);
  requestConfirmDelete(btnEl, async () => {
    await api(`/api/scheduler/items/${id}`, { method: "DELETE" });
    if (snapshot) {
      pushUndoRecord({ kind: "schedule", item: snapshot, label: snapshot.title });
    }
    await reloadCurrentScheduleScope();
    showBanner(`Đã xóa "${snapshot?.title || "mục lịch"}" • Nhấn Ctrl+Z để khôi phục.`);
  });
};
window.acceptFreeSuggestion = async (title, start_time, end_time, priority) => {
  const created = await api("/api/scheduler/items", {
    method: "POST",
    body: JSON.stringify({ title, target_date: state.selectedDate, start_time, end_time, item_type: "task", priority, source: "free_optimized" }),
  });
  if (created?.id) {
    pushUndoRecord({ kind: "schedule_created", id: created.id, label: title });
  }
  showBanner("Đã đưa gợi ý vào lịch! (Ctrl+Z để hoàn tác)");
  await loadTimeline();
};

function syncCleanTimeInput(el) {
  if (!el) return;
  el.classList.toggle("is-empty-time", !el.value);
}

function renderCustomCalPopover() {
  const pop = document.getElementById("custom-cal-popover");
  if (!pop) return;
  const baseStr = state.calPopoverMonth || state.selectedDate || getLocalDateStr();
  const [y, m] = baseStr.split("-").map(Number);
  const firstDt = new Date(y, m - 1, 1);
  const startOffset = (firstDt.getDay() + 6) % 7;
  const gridStart = new Date(y, m - 1, 1 - startOffset);
  const todayStr = getLocalDateStr();
  const monthNames = [
    "Tháng 1", "Tháng 2", "Tháng 3", "Tháng 4", "Tháng 5", "Tháng 6",
    "Tháng 7", "Tháng 8", "Tháng 9", "Tháng 10", "Tháng 11", "Tháng 12",
  ];
  const cells = [];
  for (let i = 0; i < 42; i++) {
    const dt = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + i);
    const iso = getLocalDateStr(dt);
    const cls = ["custom-cal-day"];
    if (dt.getMonth() !== m - 1) cls.push("is-other-month");
    if (iso === todayStr) cls.push("is-today");
    if (iso === state.selectedDate) cls.push("is-selected");
    cells.push(`<button type="button" class="${cls.join(" ")}" onclick="selectCustomCalDate('${iso}')">${dt.getDate()}</button>`);
  }
  pop.innerHTML = `
    <div class="custom-cal-head">
      <button type="button" class="custom-cal-nav-btn" onclick="shiftCustomCalMonth(-1)" title="Tháng trước">‹</button>
      <span>${monthNames[(m - 1 + 12) % 12]} / ${y}</span>
      <button type="button" class="custom-cal-nav-btn" onclick="shiftCustomCalMonth(1)" title="Tháng sau">›</button>
    </div>
    <div class="custom-cal-weekdays">
      <span>T2</span><span>T3</span><span>T4</span><span>T5</span><span>T6</span><span>T7</span><span>CN</span>
    </div>
    <div class="custom-cal-days">${cells.join("")}</div>
  `;
}

window.shiftCustomCalMonth = (delta) => {
  const baseStr = state.calPopoverMonth || state.selectedDate || getLocalDateStr();
  const [y, m] = baseStr.split("-").map(Number);
  const nextDt = new Date(y, m - 1 + delta, 1);
  state.calPopoverMonth = getLocalDateStr(nextDt);
  renderCustomCalPopover();
};

window.selectCustomCalDate = async (isoDate) => {
  state.selectedDate = isoDate;
  state.calPopoverMonth = isoDate;
  const dateInput = document.getElementById("timeline-date");
  if (dateInput) dateInput.value = isoDate;
  document.getElementById("custom-cal-popover")?.classList.add("hidden");
  updateTodayButtonVisibility();
  await Promise.all([reloadCurrentScheduleScope(), loadKnowledgeReview()]);
};

function setupTimelineHandlers() {
  const dateInput = document.getElementById("timeline-date");
  setTimelineDateToToday(false);

  document.querySelectorAll(".scope-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchScheduleScope(btn.dataset.scope));
  });

  document.getElementById("btn-prev-day")?.addEventListener("click", () => {
    jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), -1));
  });
  document.getElementById("btn-next-day")?.addEventListener("click", () => {
    jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), 1));
  });

  dateInput.addEventListener("change", () => {
    jumpToDate(dateInput.value || getLocalDateStr());
  });

  const calBtn = document.getElementById("btn-open-cal-popover");
  const calPop = document.getElementById("custom-cal-popover");
  if (calBtn && calPop) {
    calBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = calPop.classList.contains("hidden");
      if (willOpen) {
        state.calPopoverMonth = state.selectedDate || getLocalDateStr();
        renderCustomCalPopover();
        calPop.classList.remove("hidden");
      } else {
        calPop.classList.add("hidden");
      }
    });
    document.addEventListener("click", (e) => {
      if (calPop.classList.contains("hidden")) return;
      if (!e.target.closest?.("#timeline-date-wrap")) calPop.classList.add("hidden");
    });
  }

  ["qt-start", "qt-end"].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    syncCleanTimeInput(el);
    el.addEventListener("input", () => syncCleanTimeInput(el));
    el.addEventListener("change", () => syncCleanTimeInput(el));
    el.addEventListener("blur", () => syncCleanTimeInput(el));
  });

  document.getElementById("btn-today-date").addEventListener("click", () => {
    setTimelineDateToToday(true);
    reloadCurrentScheduleScope();
  });

  document.getElementById("period-goal-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("pg-title").value.trim();
    if (!title) return;
    await api("/api/goals/items", {
      method: "POST",
      body: JSON.stringify({
        title,
        priority: Number(document.getElementById("pg-prio")?.value || 3),
        scope: state.scheduleScope === "year" ? "year" : state.scheduleScope === "month" ? "month" : "week",
      }),
    });
    document.getElementById("pg-title").value = "";
    await loadGoalsContext();
    await loadPeriodView(state.scheduleScope);
    showBanner("Đã thêm mục tiêu!");
  });

  document.getElementById("period-task-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("pt-title").value.trim();
    const targetDate = document.getElementById("pt-date").value || state.selectedDate;
    if (!title) return;
    const saved = await api("/api/scheduler/items", {
      method: "POST",
      body: JSON.stringify({
        title,
        target_date: targetDate,
        item_type: "task",
        priority: 3,
      }),
    });
    if (saved?.id) {
      pushUndoRecord({ kind: "schedule_created", id: saved.id, label: title });
    }
    document.getElementById("pt-title").value = "";
    await loadPeriodView(state.scheduleScope);
    showBanner("Đã thêm công việc! (Ctrl+Z để hoàn tác)");
  });

  document.getElementById("quick-task-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
    let title = document.getElementById("qt-title").value.trim();
    if (!title) return;
    await withButtonBusy(submitBtn, "Đang thêm...", async () => {
      const qtStart = document.getElementById("qt-start").value || null;
      let qtEnd = document.getElementById("qt-end").value || null;
      let parsedDur = null;
      const durMatch = title.match(/\s+(\d{1,3})\s*(?:p|phút|m|min)\s*$/i);
      if (durMatch) {
        parsedDur = Math.max(5, Math.min(480, Number(durMatch[1])));
        if (!qtEnd) {
          title = title.slice(0, durMatch.index).trim() || title;
          if (qtStart) {
            const endM = Math.min(1439, hhmmToMin(qtStart) + parsedDur);
            qtEnd = minToHHMM(endM);
          }
        }
      }
      const qtGoalRaw = document.getElementById("qt-goal-id")?.value || "";
      const payload = {
        title,
        target_date: state.selectedDate,
        start_time: qtStart,
        end_time: qtEnd,
        ...(parsedDur ? { duration_minutes: parsedDur } : {}),
        ...(qtGoalRaw ? { goal_id: Number(qtGoalRaw) } : {}),
        item_type: "task",
        priority: 3,
      };
      let saved;
      try {
        saved = await api("/api/scheduler/items", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      } catch (err) {
        showBanner(err.message, true);
        return;
      }
      if (saved?.id) {
        pushUndoRecord({
          kind: "schedule_created",
          id: saved.id,
          shifted_routines: saved?.shifted_routines || [],
          resolved_changes: saved?.resolved_changes || null,
          label: title,
        });
      }
      clearQuickTaskInputs();
      await Promise.all([loadGoalsContext(), loadTimeline()]);
      if (saved?.resolved_changes?.summary) {
        showBanner(`Đã thêm "${title}" • ${saved.resolved_changes.summary} (Ctrl+Z để hoàn tác)`);
      }
      if (!qtStart || !qtEnd) {
        const q = !qtStart && !qtEnd
          ? `Với việc '${title}', bạn muốn bắt đầu lúc mấy giờ và dự kiến làm trong bao lâu?`
          : !qtStart
            ? `Với việc '${title}', bạn dự định bắt đầu lúc mấy giờ?`
            : `Với việc '${title}' (bắt đầu ${qtStart}), bạn dự kiến thực hiện trong bao nhiêu phút?`;
        renderClarificationOnlyCard({
          target_date: state.selectedDate,
          proposed_items: [{ temp_id: 1, title, start_time: qtStart, duration_minutes: saved.duration_minutes || 60, priority: 3 }],
          clarification_questions: [{
            temp_id: 1,
            item_id: saved.id,
            title,
            missing_start: !qtStart,
            missing_duration: !qtEnd,
            suggested_start: qtStart || "",
            suggested_duration: saved.duration_minutes || 60,
            question: q,
          }],
        }, [saved.id]);
      }
      showBanner("Đã thêm vào lịch!");
    });
  });

  document.getElementById("btn-daily-summary").addEventListener("click", generateAndShowDailySummary);
}

/* ==================== DAILY KNOWLEDGE REVIEW (GEMINI) & UPGRADED SUMMARY ==================== */
async function loadKnowledgeReview() {
  const box = document.getElementById("knowledge-review-output");
  if (!box) return;
  try {
    const [res, listRes] = await Promise.all([
      api(`/api/journal/knowledge-review?target_date=${state.selectedDate}`),
      api("/api/journal/knowledge-reviews?limit=20").catch(() => []),
    ]);
    state.knowledgeReviews = Array.isArray(listRes) ? listRes : [];
    renderKnowledgeReview(res, state.knowledgeReviews);
  } catch (_) {}
}

function extractKnowledgeSections(item) {
  const sec = item?.sections || {};
  const pts = item?.core_points || [];
  return {
    core: sec.core || sec.core_5w1h || (pts[0] || "").replace(/^Ý cốt lõi[^:]*:\s*/i, ""),
    application: sec.application || (pts[1] || "").replace(/^Ứng dụng[^:]*:\s*/i, ""),
    review_points: sec.review_points || (pts[2] || "").replace(/^Điểm cần xem lại[^:]*:\s*/i, ""),
  };
}

function buildKnowledgeCardHtml(item, isCurrent = true) {
  const s = extractKnowledgeSections(item);
  const id = item.id;
  const locked = Boolean(item.locked);
  const isEditing = id && state.editingKnowledgeId === id && !locked;

  const lockOrActions = !id
    ? ""
    : locked
      ? `<span class="kr-lock-pill" title="Đã quá 3 ngày không sửa — khóa vĩnh viễn">${svgIcon("lock", true)} Khóa</span>`
      : `<div class="row-actions" style="margin-top:0;">
           <button type="button" class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); openKnowledgeEdit(${id})">Sửa</button>
           <button type="button" class="btn btn-ghost btn-sm" onclick="event.stopPropagation(); deleteKnowledgeReviewItem(${id}, this)">Xóa</button>
         </div>`;

  if (isEditing) {
    return `
      <div class="kr-card-shell">
        <div class="section-row">
          <strong>Chỉnh sửa Review (${esc(formatDayMonth(item.review_date))})</strong>
          <button type="button" class="btn-icon" onclick="cancelKnowledgeEdit()">${svgIcon("x", true)}</button>
        </div>
        <div class="kr-edit-fields">
          <label class="muted-xs">1. Ý cốt lõi</label>
          <textarea id="kr-edit-core-${id}" rows="2">${esc(s.core)}</textarea>
          <label class="muted-xs">2. Ứng dụng vào đâu</label>
          <input type="text" id="kr-edit-app-${id}" value="${esc(s.application)}" />
          <label class="muted-xs">3. Điểm cần xem lại</label>
          <input type="text" id="kr-edit-rev-${id}" value="${esc(s.review_points)}" />
        </div>
        <div class="row-actions">
          <button type="button" class="btn btn-primary btn-sm" onclick="saveKnowledgeEdit(${id})">Lưu thay đổi</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick="cancelKnowledgeEdit()">Hủy</button>
        </div>
      </div>
    `;
  }

  if (isCurrent) {
    return `
      <div class="kr-card-shell">
        <div class="section-row">
          <span class="muted-xs">Ngày ${esc(formatDayMonth(item.review_date))}${item.updated_at ? ` • Lưu ${esc(formatDayMonth(item.updated_at))}` : ""}</span>
          ${lockOrActions}
        </div>
        <div class="kr-point-card"><strong>1. Ý cốt lõi:</strong> ${esc(stripYearInFeedback(s.core))}</div>
        <div class="kr-point-card"><strong>2. Ứng dụng vào đâu:</strong> ${esc(stripYearInFeedback(s.application))}</div>
        <div class="kr-point-card"><strong>3. Điểm cần xem lại:</strong> ${esc(stripYearInFeedback(s.review_points))}</div>
      </div>
    `;
  }

  return `
    <div class="kr-history-item" onclick="jumpToDate('${esc(item.review_date)}', { switchTab: 'ai' })" style="cursor:pointer;" title="Bấm để xem bản Review 5W1H ngày ${esc(formatDayMonth(item.review_date))}">
      <div class="section-row">
        <strong>${esc(formatDayMonth(item.review_date))}</strong>
        ${lockOrActions}
      </div>
      <div class="muted-xs">${esc(stripYearInFeedback(s.core))}</div>
    </div>
  `;
}

function renderKnowledgeReview(res, historyList = state.knowledgeReviews) {
  const box = document.getElementById("knowledge-review-output");
  const badge = document.getElementById("kr-engine-badge");
  if (!box) return;
  if (res) state.lastKnowledgeReview = res;

  const engine = res?.source_engine || "none";
  if (badge) {
    badge.textContent = engine.startsWith("gemini:") ? engine.replace("gemini:", "") : engine === "local-condensed" ? "Cô đặc cục bộ" : "Gemini";
  }

  const krQ = foldVn((state.krSearchQuery || "").trim());
  const sec = res?.sections || {};
  const pts = res?.core_points || [];
  let html = "";
  if (!pts.length && !sec.core && !sec.core_5w1h) {
    html = `<div class="empty-state">Chưa có bản review kiến thức ngày ${esc(formatDayMonth(state.selectedDate))}. Nhập hoặc bấm Mic nói nội dung vừa học.</div>`;
  } else {
    html = buildKnowledgeCardHtml(res, true);
  }

  const others = (historyList || []).filter((it) => {
    if (it.review_date === (res?.review_date || state.selectedDate)) return false;
    if (!krQ) return true;
    const s = extractKnowledgeSections(it);
    return foldVn(`${it.review_date} ${s.core} ${s.application} ${s.review_points}`).includes(krQ);
  });
  if (others.length) {
    html += `<div class="kr-history-list"><span class="muted-xs">Các ngày đã lưu (${others.length})</span>${others
      .slice(0, krQ ? 16 : 8)
      .map((it) => buildKnowledgeCardHtml(it, false))
      .join("")}</div>`;
  } else if (krQ) {
    html += `<div class="empty-state" style="margin-top:8px;">Không tìm thấy bản Review 5W1H khớp "${esc(state.krSearchQuery)}".</div>`;
  }
  box.innerHTML = html;
}

window.openKnowledgeEdit = (id) => {
  state.editingKnowledgeId = id;
  loadKnowledgeReview();
};

window.cancelKnowledgeEdit = () => {
  state.editingKnowledgeId = null;
  loadKnowledgeReview();
};

window.saveKnowledgeEdit = async (id) => {
  const core = document.getElementById(`kr-edit-core-${id}`)?.value.trim() || "";
  const application = document.getElementById(`kr-edit-app-${id}`)?.value.trim() || "";
  const review_points = document.getElementById(`kr-edit-rev-${id}`)?.value.trim() || "";
  if (!core) return showBanner("Ý cốt lõi không được để trống.", true);

  const prevItem = (state.knowledgeReviews || []).find((x) => x.id === id);
  const prevSec = prevItem ? extractKnowledgeSections(prevItem) : null;

  try {
    await api(`/api/journal/knowledge-review/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ core, application, review_points }),
    });
    if (prevSec) {
      pushUndoRecord({
        kind: "knowledge_patch",
        id,
        patch: { core: prevSec.core, application: prevSec.application, review_points: prevSec.review_points },
        label: `Sửa review ngày ${formatDayMonth(prevItem.review_date)}`,
      });
    }
    state.editingKnowledgeId = null;
    await loadKnowledgeReview();
    showBanner("Đã cập nhật bản review kiến thức! (Ctrl+Z để hoàn tác)");
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.deleteKnowledgeReviewItem = (id, btnEl) => {
  const found = (state.knowledgeReviews || []).find((x) => x.id === id);
  if (found?.locked) {
    showBanner("Bản review đã quá 3 ngày và bị khóa vĩnh viễn.", true);
    return;
  }
  requestConfirmDelete(btnEl, async () => {
    const res = await api(`/api/journal/knowledge-review/${id}`, { method: "DELETE" });
    if (res?.deleted) {
      pushUndoRecord({
        kind: "knowledge_restore",
        item: res.deleted,
        label: `Review ngày ${formatDayMonth(res.deleted.review_date)}`,
      });
    }
    if (state.editingKnowledgeId === id) state.editingKnowledgeId = null;
    await loadKnowledgeReview();
    showBanner("Đã xóa bản review kiến thức • Nhấn Ctrl+Z để khôi phục.");
  });
};

function setupKnowledgeReviewHandlers() {
  const btn = document.getElementById("btn-generate-knowledge");
  const krMicBtn = document.getElementById("btn-kr-mic");
  const inp = document.getElementById("knowledge-review-input");
  const micStatus = document.getElementById("mic-status");

  if (krMicBtn && inp) {
    krMicBtn.addEventListener("click", () => {
      toggleClickVoiceCapture({
        buttonEl: krMicBtn,
        statusEl: micStatus,
        inputEl: inp,
        idleLabel: "Mic",
        activeLabel: "Dừng",
        mode: "text",
        onTranscript: (spoken) => {
          if (spoken) inp.value = spoken;
          if (micStatus) micStatus.textContent = "";
          inp.focus();
          showBanner("Đã chép giọng nói vào ô nhập — kiểm tra chính tả trước khi bấm 'Chắt lọc & Lưu'.");
        },
        onServerResult: (res) => {
          if (res?.transcript) inp.value = res.transcript;
          if (micStatus) micStatus.textContent = "";
          inp.focus();
          if (res?.transcript) {
            showBanner("Đã chép giọng nói vào ô nhập — kiểm tra chính tả trước khi bấm 'Chắt lọc & Lưu'.");
          }
        },
      });
    });
  }

  const krSearchInp = document.getElementById("kr-search-input");
  krSearchInp?.addEventListener("input", () => {
    state.krSearchQuery = krSearchInp.value || "";
    renderKnowledgeReview(state.lastKnowledgeReview || { review_date: state.selectedDate }, state.knowledgeReviews);
  });

  if (!btn) return;
  btn.addEventListener("click", async () => {
    const content = (inp?.value || "").trim();
    await withButtonBusy(btn, "Đang lọc...", async () => {
      try {
        await api("/api/journal/knowledge-review", {
          method: "POST",
          body: JSON.stringify({ content, target_date: state.selectedDate, use_gemini: true }),
        });
        await loadKnowledgeReview();
        if (inp) inp.value = "";
        showBanner("Đã chắt lọc 3 ý & lưu!");
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });
}

async function generateAndShowDailySummary() {
  openSummaryModal();
  const box = document.getElementById("summary-detail-box");
  box.innerHTML = `<div class="muted">Đang tổng hợp tiến trình ngày ${esc(formatDayMonth(state.selectedDate))}...</div>`;
  try {
    const summary = await api("/api/journal/summary", {
      method: "POST",
      body: JSON.stringify({ target_date: state.selectedDate }),
    });
    const [history, progressData] = await Promise.all([
      api("/api/journal/summaries"),
      api(`/api/journal/progress?target_date=${state.selectedDate}`),
    ]);
    renderSummaryDetail(summary, progressData);
    renderSummaryHistory(history, summary.summary_date);
    showBanner(`Đã lưu bản tổng kết ngày ${formatDayMonth(summary.summary_date)}!`);
  } catch (err) {
    box.innerHTML = `<div class="error-text">${esc(err.message)}</div>`;
  }
}

function renderSummaryDetail(s, progressData = null) {
  document.getElementById("summary-modal-subtitle").textContent = `Tổng kết ${formatDayMonth(s.summary_date)} • Cập nhật ${formatDayMonth(s.updated_at)}`;
  const d = s.details || {};
  const pcts = d.time_analytics?.percentages || {};
  const cmp = d.comparative_stats || {};
  const yday = cmp.yesterday || {};
  const lweek = cmp.last_week_avg || {};
  const mon = cmp.month_progress || {};
  const recurring = cmp.top_recurring || [];
  const krPts = d.knowledge_review?.core_points || [];

  const todayPct = Math.min(100, Number(pcts.work_vs_8h || 0));
  const ydayPct = Math.min(100, Number(yday.work_vs_8h || 0));
  const weekPct = Math.min(100, Number(lweek.work_vs_8h || 0));

  const recurHtml = recurring.length
    ? recurring
        .map(
          (r) => `
          <div class="perf-bar-row">
            <span class="tl-title" title="${esc(r.title)}">${esc(r.title)}</span>
            <div class="perf-bar-track"><div class="perf-bar-fill" style="width:${Math.min(100, r.count * 10)}%;background:${r.kind === "Cố định" ? "#a78bfa" : "#38bdf8"};"></div></div>
            <span class="muted-xs">${r.count}x (${esc(r.kind)})</span>
          </div>`
        )
        .join("")
    : `<div class="muted-xs">Chưa có dữ liệu lặp lại.</div>`;

  const completedList = (d.completed_tasks || [])
    .map((t) => `<div class="editor-row"><span class="icon-heading">${svgIcon("check", true)} ${esc(t.title)}${t.goal_title ? ` <span class="tl-goal-chip">${svgIcon("target", true)} ${esc(t.goal_title)}</span>` : ""}</span><span class="muted-xs">${esc(t.start_time || `${t.duration_minutes}p`)} (${t.duration_minutes || 60}p)</span></div>`)
    .join("");

  const goalContribs = d.goal_contributions || [];
  const goalContribHtml = goalContribs.length
    ? `<div class="summary-chart-card"><strong>Đóng góp vào Mục tiêu (${goalContribs.length})</strong><div class="qa-items-stack">${goalContribs
        .map(
          (gc) =>
            `<div class="editor-row"><span class="icon-heading">${svgIcon("target", true)} ${esc(gc.goal_title)}</span><span class="muted-xs">${gc.done_count} việc • ${gc.minutes}p</span></div>`
        )
        .join("")}</div></div>`
    : "";

  const knowledgeHtml = krPts.length
    ? `<div class="summary-chart-card"><strong>Kiến thức cốt lõi đã học được (${krPts.length} ý)</strong>${krPts
        .map((p) => `<div class="kr-point-card">• ${esc(stripYearInFeedback(p))}</div>`)
        .join("")}</div>`
    : "";

  const progRows = progressData?.rows || [];
  const wkRoll = progressData?.week_summary || {};
  const moRoll = progressData?.month_summary || {};
  const progressTableHtml = progRows.length
    ? `
      <div class="summary-chart-card">
        <div class="section-row">
          <strong>Bảng thống kê tiến độ</strong>
          <span class="muted-xs">Tuần: ${wkRoll.completed_tasks || 0} việc (${wkRoll.total_minutes || 0}p) • Tháng: ${moRoll.completed_tasks || 0} việc (${moRoll.total_minutes || 0}p)</span>
        </div>
        <table class="progress-table">
          <thead><tr><th>Ngày</th><th>Việc xong</th><th>Thời lượng</th><th>Hiệu suất</th><th>Kiến thức</th></tr></thead>
          <tbody>
            ${progRows
              .slice(0, 10)
              .map(
                (r) => `<tr><td>${esc(formatDayMonth(r.summary_date))}</td><td>${r.completed_count}/${r.completed_count + r.pending_count}</td><td>${r.total_completed_minutes}p</td><td>${r.work_vs_8h_pct}%</td><td>${r.knowledge_count} ý</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`
    : "";

  const commentaryHtml = d.ai_commentary
    ? `<div class="ai-commentary-box"><strong>Nhận xét cuối ngày:</strong><div>${esc(stripYearInFeedback(d.ai_commentary))}</div></div>`
    : "";
  const financeTodayHtml = d.finance_today?.line
    ? `<div class="summary-chart-card"><strong>Tài chính hôm nay</strong><div class="muted">${esc(d.finance_today.line)}</div></div>`
    : "";

  document.getElementById("summary-detail-box").innerHTML = `
    <div class="summary-kpis">
      <div class="kpi-box"><div class="kpi-val">${s.completed_count}/${s.completed_count + s.pending_count}</div><div class="kpi-lbl">Việc đã làm</div></div>
      <div class="kpi-box"><div class="kpi-val">${s.total_completed_minutes || 0}p</div><div class="kpi-lbl">Tổng phút thực hiện</div></div>
      <div class="kpi-box"><div class="kpi-val">${pcts.work_vs_8h ?? 0}%</div><div class="kpi-lbl">Hiệu suất ngày (${mon.completion_rate_pct ?? 0}% tháng)</div></div>
    </div>

    ${commentaryHtml}
    ${financeTodayHtml}
    ${completedList ? `<div class="summary-chart-card"><strong>Các việc đã làm (${s.completed_count})</strong><div class="qa-items-stack">${completedList}</div></div>` : ""}
    ${goalContribHtml}
    ${knowledgeHtml}

    <div class="summary-chart-card">
      <strong>Biểu đồ so sánh hiệu suất Học/Làm (mục tiêu 8h)</strong>
      <div class="perf-bar-row">
        <span>Hôm nay (${formatDayMonth(s.summary_date)})</span>
        <div class="perf-bar-track"><div class="perf-bar-fill" style="width:${todayPct}%;background:#38bdf8;"></div></div>
        <strong>${pcts.work_vs_8h ?? 0}%</strong>
      </div>
      <div class="perf-bar-row">
        <span>Hôm qua (${formatDayMonth(yday.date)})</span>
        <div class="perf-bar-track"><div class="perf-bar-fill" style="width:${ydayPct}%;background:#2dd4bf;"></div></div>
        <strong>${yday.work_vs_8h ?? 0}%</strong>
      </div>
      <div class="perf-bar-row">
        <span>TB Tuần trước</span>
        <div class="perf-bar-track"><div class="perf-bar-fill" style="width:${weekPct}%;background:#a78bfa;"></div></div>
        <strong>${lweek.work_vs_8h ?? 0}%</strong>
      </div>
    </div>

    <div class="summary-chart-card">
      <strong>Phân bổ 8-8-8 &amp; Tiến bộ tháng</strong>
      <div class="pct-summary-grid" style="margin-bottom:0;">
        <div class="pct-chip"><span>Cố định / Ngủ</span><strong>${pcts.sleep ?? pcts.hygiene ?? 33.3}%</strong></div>
        <div class="pct-chip"><span>Học tập &amp; Làm</span><strong>${pcts.work ?? 0}%</strong></div>
        <div class="pct-chip"><span>Sinh hoạt &amp; Rảnh</span><strong>${pcts.free ?? 0}%</strong></div>
        <div class="pct-chip"><span>TB ngày trong tháng</span><strong>${mon.avg_daily_work_hours ?? 0}h/ngày</strong></div>
      </div>
    </div>

    ${progressTableHtml}

    <div class="summary-chart-card">
      <strong>Tần suất lặp lại công việc</strong>
      ${recurHtml}
    </div>
  `;
}

function renderSummaryHistory(list, activeDate) {
  const el = document.getElementById("summary-history-list");
  if (!list.length) {
    el.innerHTML = `<div class="empty-state">Chưa có lịch sử tổng kết.</div>`;
    return;
  }
  el.innerHTML = list
    .map(
      (item) => `
      <button type="button" class="summary-hist-item ${item.summary_date === activeDate ? "active" : ""}" onclick="viewSavedSummary('${esc(item.summary_date)}')">
        <strong>${esc(formatDayMonth(item.summary_date))}</strong>
        <div class="muted-xs">${item.completed_count} xong • ${item.total_completed_minutes}p</div>
      </button>`
    )
    .join("");
}

window.viewSavedSummary = async (summaryDate) => {
  const [s, history, progressData] = await Promise.all([
    api(`/api/journal/summaries/${summaryDate}`),
    api("/api/journal/summaries"),
    api(`/api/journal/progress?target_date=${summaryDate}`),
  ]);
  renderSummaryDetail(s, progressData);
  renderSummaryHistory(history, summaryDate);
};

/* ==================== SIMPLIFIED UNIFIED INPUT BAR (MIC + CTRL+V PASTE SAVE + GOOGLE Q&A) ==================== */
function renderPendingPastedImages() {
  const preview = document.getElementById("qa-image-preview");
  if (!preview) return;
  if (!state.pendingQAImages.length) {
    preview.innerHTML = "";
    preview.classList.add("hidden");
    return;
  }
  preview.classList.remove("hidden");
  preview.innerHTML = state.pendingQAImages
    .map((f, idx) => {
      const src = state.pendingQAPreviews[idx] || "";
      const altName = esc(f?.name || `Ảnh ${idx + 1}`);
      return `
        <div class="chat-thumb-chip" title="${altName}">
          <img src="${src}" alt="${altName}" />
          <button type="button" class="chat-thumb-remove" onclick="removePendingPastedImage(${idx})" title="Gỡ ảnh">×</button>
        </div>
      `;
    })
    .join("");
}

function addPendingPastedImages(files) {
  const list = (Array.isArray(files) ? files : [files]).filter(Boolean);
  if (!list.length) return;
  list.forEach((file) => {
    const idx = state.pendingQAImages.length;
    state.pendingQAImages.push(file);
    state.pendingQAPreviews.push("");
    const reader = new FileReader();
    reader.onload = () => {
      state.pendingQAPreviews[idx] = String(reader.result || "");
      renderPendingPastedImages();
    };
    reader.readAsDataURL(file);
  });
  renderPendingPastedImages();
}

window.removePendingPastedImage = (idx) => {
  state.pendingQAImages.splice(idx, 1);
  state.pendingQAPreviews.splice(idx, 1);
  renderPendingPastedImages();
};

function clearPendingPastedImages() {
  state.pendingQAImages = [];
  state.pendingQAPreviews = [];
  renderPendingPastedImages();
}

async function readClipboardImagesIfMissing() {
  if (state.pendingQAImages.length) return state.pendingQAImages;
  if (!navigator.clipboard || typeof navigator.clipboard.read !== "function") return [];
  const collected = [];
  try {
    const items = await navigator.clipboard.read();
    for (const item of items) {
      const imgType = item.types.find((t) => t.startsWith("image/"));
      if (imgType) {
        const blob = await item.getType(imgType);
        const ext = imgType.split("/")[1] || "png";
        collected.push(new File([blob], `clipboard_${collected.length + 1}.${ext}`, { type: imgType }));
      }
    }
    if (collected.length) addPendingPastedImages(collected);
  } catch (_) {
    return [];
  }
  return state.pendingQAImages;
}

async function processPastedImageToNotes() {
  const imgFiles = await readClipboardImagesIfMissing();
  if (!imgFiles.length) {
    showBanner("Hãy sao chép ảnh rồi nhấn Ctrl+V vào ô nhập trước khi lưu thông tin.", true);
    document.getElementById("quick-command-input").focus();
    return;
  }

  switchMainTab("ai");
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden", "assistant-diag-box");
  liveBox.innerHTML = `<div class="muted icon-heading">${svgIcon("sparkles", true)} <span>Đang phân tích ${imgFiles.length} ảnh vừa dán &amp; lưu vào Kho ghi chú...</span></div>`;

  const promptText = document.getElementById("quick-command-input").value.trim();
  const form = new FormData();
  imgFiles.forEach((f, idx) => {
    form.append("files", f, f.name || `pasted_${idx + 1}.png`);
  });
  form.append("user_prompt", promptText);

  try {
    const capRes = await api("/api/capture/upload", { method: "POST", body: form });
    const a = capRes.analysis || {};

    let savedToNotes = false;
    if (a.category === "note" || a.category === "unclear") {
      await api(`/api/capture/${capRes.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "save_note" }),
      });
      savedToNotes = true;
    } else if (a.category === "exercise") {
      const hints = (a.solution_hints || []).join(" • ");
      await api("/api/capture/notes", {
        method: "POST",
        body: JSON.stringify({
          title: a.headline || "Phân tích bài tập từ ảnh",
          content: `${a.extracted_text || ""}\n\nGợi ý: ${hints}`.trim(),
          summary: hints || a.headline || "",
          tags: "pasted-image,exercise",
        }),
      });
      savedToNotes = true;
    }

    renderLatestCaptureHero(capRes, savedToNotes);
    await loadRecentCaptures();
    clearPendingPastedImages();
    document.getElementById("quick-command-input").value = "";
    showBanner(savedToNotes ? `Đã phân tích ${imgFiles.length} ảnh & lưu vào Kho ghi chú!` : `Đã phân tích ${imgFiles.length} ảnh!`);
  } catch (err) {
    liveBox.classList.add("hidden");
    showBanner(err.message, true);
  }
}

async function executeQuickQA(questionOverride = null, imagesOverride = null, forceMode = null) {
  const input = document.getElementById("quick-command-input");
  const question = questionOverride !== null ? questionOverride : input.value.trim();
  const imgFiles = imagesOverride !== null ? imagesOverride : [...state.pendingQAImages];

  state.lastQAAttempt = { question, imageFiles: imgFiles };
  switchMainTab("ai");
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden", "assistant-diag-box");
  liveBox.innerHTML = `<div class="muted icon-heading">${svgIcon("sparkles", true)} <span>Đang tra cứu Google &amp; phân tích${imgFiles.length ? ` (${imgFiles.length} ảnh)` : ""}...</span></div>`;

  try {
    let qaRes;
    if (imgFiles.length) {
      const form = new FormData();
      form.append("question", question);
      imgFiles.forEach((f, idx) => {
        form.append("files", f, f.name || `pasted_${idx + 1}.png`);
      });
      if (forceMode) form.append("force_mode", forceMode);
      qaRes = await api("/api/qa/ask-with-image", { method: "POST", body: form });
    } else {
      qaRes = await api("/api/qa/ask", {
        method: "POST",
        body: JSON.stringify({ question, force_mode: forceMode }),
      });
    }

    if (qaRes.ok === false) {
      renderQADiagnosticsInFeed(qaRes);
      return;
    }

    renderQAResultInFeed(qaRes);
    if (questionOverride === null) {
      input.value = "";
      clearPendingPastedImages();
    }
  } catch (err) {
    renderQADiagnosticsInFeed({
      error: err.message,
      diagnostics: {
        root_cause: err.message,
        steps: [
          { step: 1, title: "Kiểm tra kết nối cục bộ / mạng", detail: "Đảm bảo server 127.0.0.1 và mạng Internet vẫn hoạt động." },
        ],
        auto_actions: [
          { action: "retry", label: "Thử lại" },
          { action: "save_draft_note", label: "Lưu nháp vào Ghi chú" },
        ],
      },
    });
  }
}

function setupQuickActionBar() {
  const input = document.getElementById("quick-command-input");
  const micBtn = document.getElementById("btn-mic-toggle");
  const micStatus = document.getElementById("mic-status");

  const runVoicePlanAutoToday = async (overrideText = null) => {
    const text = (overrideText !== null ? overrideText : input.value).trim();
    if (!text) return showBanner("Hãy nói hoặc nhập kế hoạch trước.", true);

    try {
      const proposal = await api("/api/voice/plan", {
        method: "POST",
        body: JSON.stringify({ transcript: text }),
      });
      state.lastVoiceProposal = proposal;
      const schedCnt = proposal.proposed_items?.length || 0;
      const finCnt = proposal.proposed_finance_items?.length || 0;
      if (schedCnt || finCnt) {
        renderVoiceApprovalBanner(proposal);
        input.value = "";
        const dLbl = proposal.detected_date_label || formatDayMonth(proposal.target_date);
        if (finCnt && schedCnt) {
          showBanner(`AI đã tách ${schedCnt} việc & ${finCnt} giao dịch tài chính chờ duyệt (Ôkê / Vứt).`);
        } else if (finCnt) {
          showBanner(`AI đã tách ${finCnt} giao dịch tài chính chờ ký chủ duyệt (Ôkê / Vứt).`);
        } else {
          showBanner(`AI đã tách ${schedCnt} nhiệm vụ cho ${dLbl} chờ ký chủ duyệt (Ôkê / Vứt).`);
        }
      } else {
        showBanner("Chưa nhận diện được nhiệm vụ hoặc giao dịch cụ thể từ câu nói.", true);
      }
      renderVoiceProposalInFeed(proposal, []);
    } catch (err) {
      showBanner(err.message, true);
    }
  };

  const renderIntentClarificationCard = (info, text, hasImage) => {
    switchMainTab("ai");
    state.pendingIntentText = text;
    const liveBox = document.getElementById("active-assistant-card");
    liveBox.classList.remove("hidden", "assistant-diag-box");
    const secondBtn = hasImage
      ? `<button type="button" class="btn btn-accent btn-sm" onclick="resolveUncertainIntent('image_note')">Chèn ảnh / Ghi chú</button>`
      : `<button type="button" class="btn btn-primary btn-sm" onclick="resolveUncertainIntent('schedule')">Lưu vào lịch trình</button>`;
    liveBox.innerHTML = `
      <div class="intent-choice-box">
        <div class="section-row">
          <span class="badge badge-info">${svgIcon("sparkles", true)} Cần xác nhận ý định</span>
          <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">${svgIcon("x", true)}</button>
        </div>
        <div>${esc(info.question || "Chọn thao tác cho yêu cầu vừa nhận:")}</div>
        <div class="intent-choice-actions">
          <button type="button" class="btn btn-secondary btn-sm" onclick="resolveUncertainIntent('search')">Tìm kiếm trên mạng</button>
          ${secondBtn}
        </div>
      </div>
    `;
  };

  window.resolveUncertainIntent = async (choice) => {
    const txt = (state.pendingIntentText || input.value || "").trim();
    if (choice === "search") {
      input.value = txt;
      await executeQuickQA();
    } else if (choice === "image_note") {
      input.value = txt;
      await processPastedImageToNotes();
    } else {
      await runVoicePlanAutoToday(txt);
    }
  };

  const executeClassifiedIntent = async (info, text, hasImage) => {
    const cleaned = (info?.transcript || text || "").trim();
    if (info?.intent === "search" && info.confident) {
      input.value = cleaned;
      await executeQuickQA();
      return;
    }
    if (info?.intent === "image_note" && info.confident) {
      input.value = cleaned;
      await processPastedImageToNotes();
      return;
    }
    if (info?.intent === "note" && info.confident) {
      await api("/api/capture/notes", {
      method: "POST",
      body: JSON.stringify({ title: cleaned.slice(0, 60), content: cleaned, tags: "voice-note" }),
    });
    input.value = "";
    showBanner("Đã lưu ghi chú nhanh!");
      return;
    }
    if ((info?.intent === "schedule" || info?.intent === "finance") && info.confident) {
      await runVoicePlanAutoToday(cleaned);
      return;
    }
    renderIntentClarificationCard(info || {}, cleaned, hasImage);
  };

  const routeUnifiedCommand = async (overrideText = null) => {
    const text = (overrideText !== null ? overrideText : input.value).trim();
    const hasImage = state.pendingQAImages.length > 0;
    if (!text && !hasImage) return;
    if (hasImage && !text) {
      await executeQuickQA();
      return;
    }
    try {
      const info = await api("/api/voice/classify-intent", {
        method: "POST",
        body: JSON.stringify({ transcript: text, has_image: hasImage }),
      });
      await executeClassifiedIntent(info, text, hasImage);
    } catch (err) {
      showBanner(err.message, true);
    }
  };

  document.getElementById("btn-paste-save-image").addEventListener("click", processPastedImageToNotes);
  document.getElementById("btn-run-qa").addEventListener("click", () => executeQuickQA());

  // Multi-image Ctrl+V clipboard paste inside unified input bar
  input.addEventListener("paste", (e) => {
    const items = e.clipboardData?.items || [];
    const pastedFiles = [];
    for (const item of items) {
      if (item.type && item.type.startsWith("image/")) {
        const blob = item.getAsFile();
        if (blob) pastedFiles.push(blob);
      }
    }
    if (pastedFiles.length) {
      addPendingPastedImages(pastedFiles);
      showBanner(`Đã đính kèm ${pastedFiles.length} ảnh (tổng ${state.pendingQAImages.length} ảnh). Nhấn 'Chèn ảnh' hoặc 'Hỏi nhanh' / Enter.`);
    }
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      routeUnifiedCommand(input.value);
    }
  });

  // Click-to-Start / Click-to-Stop in-RAM Mic capture -> auto-infer intent & execute cleanly without raw echo
  micBtn.addEventListener("click", () => {
    toggleClickVoiceCapture({
      buttonEl: micBtn,
      statusEl: micStatus,
      inputEl: input,
      idleLabel: "Mic",
      activeLabel: "Dừng",
      mode: "auto",
      getTargetDate: () => null,
      onTranscript: async (spoken) => {
        if (micStatus) micStatus.textContent = "";
        await routeUnifiedCommand(spoken);
      },
      onServerResult: async (res) => {
        if (micStatus) micStatus.textContent = "";
        if ((res.intent === "schedule" || res.intent === "finance") && res.plan) {
          if (res.plan.proposed_items?.length) setTimelineDateToToday(false);
          state.lastVoiceProposal = res.plan;
          const sCnt = res.plan.proposed_items?.length || 0;
          const fCnt = res.plan.proposed_finance_items?.length || 0;
          if (sCnt || fCnt) {
            renderVoiceApprovalBanner(res.plan);
            input.value = "";
            showBanner(`AI đã tách ${sCnt ? `${sCnt} việc ` : ""}${fCnt ? `${fCnt} giao dịch tài chính ` : ""}chờ ký chủ duyệt (Ôkê / Vứt).`);
          }
          renderVoiceProposalInFeed(res.plan, []);
          return;
        }
        await executeClassifiedIntent(res, res.transcript || "", state.pendingQAImages.length > 0);
      },
    });
  });

  const refreshBtn = document.getElementById("btn-refresh-captures");
  if (refreshBtn) {
    refreshBtn.innerHTML = `<span class="icon-heading">${svgIcon("refresh", true)}<span>Làm mới</span></span>`;
    refreshBtn.addEventListener("click", async () => {
      refreshBtn.disabled = true;
      const ico = refreshBtn.querySelector(".ico");
      if (ico) ico.classList.add("spin-icon");
      try {
        await loadRecentCaptures();
        showBanner("Đã làm mới danh sách phân tích!");
      } catch (err) {
        showBanner(`Không thể làm mới: ${err.message}`, true);
      } finally {
        refreshBtn.disabled = false;
        if (ico) ico.classList.remove("spin-icon");
      }
    });
  }
}

function renderClarificationQuestionsHtml(questions, proposedItems, appliedIds) {
  if (!questions || !questions.length) return "";
  return questions
    .map((q, idx) => {
      const propIdx = (proposedItems || []).findIndex((it) => it.temp_id === q.temp_id);
      const itemId = q.item_id || (propIdx >= 0 ? appliedIds[propIdx] : null) || "";
      const defStart = q.suggested_start || "09:00";
      const defDur = q.suggested_duration || 60;
      return `
        <div class="clarify-box">
          <div class="clarify-q">${esc(q.question)}</div>
          <div class="clarify-controls">
            <label class="muted-xs">Bắt đầu:</label>
            <input type="time" id="clarify-start-${idx}" value="${esc(defStart)}" />
            <label class="muted-xs">Dự kiến (phút):</label>
            <input type="number" id="clarify-dur-${idx}" value="${Number(defDur)}" min="5" max="720" style="width:68px;" />
            <button type="button" class="btn btn-primary btn-sm" onclick="applyClarificationTime(${itemId || 0}, ${idx})">Cập nhật</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderClarificationOnlyCard(p, appliedIds = []) {
  switchMainTab("ai");
  renderVoiceProposalInFeed(p, appliedIds);
}

window.applyClarificationTime = async (itemId, idx) => {
  const startVal = (document.getElementById(`clarify-start-${idx}`)?.value || "").trim();
  const durVal = Math.max(5, Math.min(720, Number(document.getElementById(`clarify-dur-${idx}`)?.value || 60)));
  if (!startVal) {
    showBanner("Hãy chọn giờ bắt đầu trước.", true);
    return;
  }
  const [hh, mm] = startVal.split(":").map(Number);
  const endMin = Math.min(1440, hh * 60 + mm + durVal);
  const endVal = endMin === 1440 ? "24:00" : `${String(Math.floor(endMin / 60)).padStart(2, "0")}:${String(endMin % 60).padStart(2, "0")}`;
  if (itemId) {
    await api(`/api/scheduler/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({ start_time: startVal, end_time: endVal, duration_minutes: durVal }),
    });
    await loadTimeline();
    showBanner(`Đã cập nhật lịch: ${startVal}–${endVal} (${durVal} phút)!`);
  }
};

function renderVoiceProposalInFeed(p, appliedIds = []) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden", "assistant-diag-box");

  const statusText = appliedIds.length
    ? `Đã tự xếp ${appliedIds.length} việc vào lịch (${esc(formatDayMonth(p.target_date))})`
    : `Kế hoạch (${esc(formatDayMonth(p.target_date))})`;

  let html = `
    <div class="section-row">
      <span class="badge badge-note">${svgIcon("mic", true)} ${statusText}</span>
      <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">${svgIcon("x", true)}</button>
    </div>
  `;

  if (p.conflicts?.length) {
    html += `<div class="alert-danger">${p.conflicts.map((c) => `• ${esc(stripYearInFeedback(c.message))}`).join("<br/>")}</div>`;
  }

  html += (p.proposed_items || [])
    .map(
      (it) => `<div class="editor-row"><span><strong>${esc(it.start_time || "Chưa gán giờ")}</strong> (${it.duration_minutes || 60}p) — [${esc(priorityLabel(it.priority))}] ${esc(stripYearInFeedback(it.title))}</span><span class="muted-xs">${esc(stripYearInFeedback(it.goal_title || ""))}</span></div>`
    )
    .join("");

  if (p.clarification_questions?.length) {
    html += renderClarificationQuestionsHtml(p.clarification_questions, p.proposed_items, appliedIds);
  }

  if (appliedIds.length) {
    html += `<div class="row-actions"><button class="btn btn-secondary btn-sm" onclick="undoAutoVoiceItems([${appliedIds.join(",")}])">Hoàn tác</button></div>`;
  } else if (p.proposed_items?.length) {
    html += `<button class="btn btn-success btn-sm btn-block btn-ico" onclick="applyVoiceProposal()">${svgIcon("check", true)} <span>Áp dụng vào lịch trình</span></button>`;
  }
  liveBox.innerHTML = html;
}

window.undoAutoVoiceItems = async (ids) => {
  for (const id of ids) {
    await api(`/api/scheduler/items/${id}`, { method: "DELETE" }).catch(() => {});
  }
  document.getElementById("active-assistant-card").classList.add("hidden");
  await loadTimeline();
  showBanner("Đã hoàn tác các việc vừa xếp.");
};

function renderQAResultInFeed(res) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden", "assistant-diag-box");
  const catAction = res.created_new_category ? "Tạo mục mới" : "Xếp vào mục có sẵn";
  const sourcesHtml = (res.sources || [])
    .map((s) => `<a class="source-chip" href="${esc(s.url)}" target="_blank" rel="noopener">${svgIcon("link", true)} ${esc(s.title)}</a>`)
    .join("");

  liveBox.innerHTML = `
    <div class="section-row">
      <div class="row-actions" style="margin-top:0;">
        <span class="badge badge-note">${svgIcon("folder", true)} ${catAction}: ${esc(res.category.name)}</span>
        ${res.subtopic ? `<span class="badge badge-info">${esc(res.subtopic)}</span>` : ""}
      </div>
      <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">${svgIcon("x", true)}</button>
    </div>
    <strong>${esc(stripYearInFeedback(res.question))}</strong>
    ${res.image_url ? `<img class="qa-inline-thumb" src="${esc(res.image_url)}" alt="Ảnh đính kèm" />` : ""}
    <div class="qa-answer-text">${esc(stripYearInFeedback(res.answer))}</div>
    <div class="muted-xs">${esc(stripYearInFeedback(res.classification_reason))} • ${esc(res.search_engine)}</div>
    ${sourcesHtml ? `<div class="qa-sources">${sourcesHtml}</div>` : ""}
  `;
}

function renderQADiagnosticsInFeed(res) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden");
  liveBox.classList.add("assistant-diag-box");
  const diag = res.diagnostics || {};
  const stepsHtml = (diag.steps || [])
    .map((s) => `<div><strong>Bước ${s.step} — ${esc(s.title)}:</strong> <span class="muted">${esc(s.detail)}</span></div>`)
    .join("");

  const actionsHtml = (diag.auto_actions || [])
    .map(
      (a) => `<button type="button" class="btn btn-secondary btn-sm" onclick="handleQARecovery('${esc(a.action)}', '${esc(a.model || "")}')">${esc(a.label)}</button>`
    )
    .join("");

  liveBox.innerHTML = `
    <div class="section-row">
      <span class="badge badge-unclear">${svgIcon("wrench", true)} Tự chẩn đoán &amp; Phương án sửa lỗi</span>
      <button class="btn-icon" onclick="document.getElementById('active-assistant-card').classList.add('hidden')">${svgIcon("x", true)}</button>
    </div>
    <div><strong>Nguyên nhân:</strong> ${esc(diag.root_cause || res.error)}</div>
    ${stepsHtml ? `<div class="diag-steps">${stepsHtml}</div>` : ""}
    ${actionsHtml ? `<div class="row-actions">${actionsHtml}</div>` : ""}
  `;
}

window.handleQARecovery = async (action, model) => {
  const last = state.lastQAAttempt;
  const imgList = last.imageFiles || (last.imageFile ? [last.imageFile] : []);
  if (action === "retry") {
    await executeQuickQA(last.question, imgList, null);
  } else if (action === "retry_without_gemini") {
    await executeQuickQA(last.question, imgList, "direct_web");
  } else if (action === "switch_fallback_model") {
    await api("/api/capture/gemini-config", {
      method: "POST",
      body: JSON.stringify({ model: model || "gemini-3.5-flash-lite", enabled: true }),
    });
    await loadGeminiConfig();
    await executeQuickQA(last.question, imgList, null);
  } else if (action === "open_settings") {
    openSettingsModal();
  } else if (action === "save_draft_note") {
    await api("/api/capture/notes", {
      method: "POST",
      body: JSON.stringify({
        title: `Câu hỏi chờ tra cứu: ${(last.question || "Chưa có tiêu đề").slice(0, 60)}`,
        content: last.question || "(Đính kèm ảnh)",
        tags: "qa-draft",
      }),
    });
    showBanner("Đã lưu nháp câu hỏi vào Ghi chú!");
  }
};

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

function renderLatestCaptureHero(c, autoSaved = false) {
  const liveBox = document.getElementById("active-assistant-card");
  liveBox.classList.remove("hidden", "assistant-diag-box");
  liveBox.innerHTML = buildCaptureCardHtml(c, true, autoSaved);
}

function buildCaptureCardHtml(c, isHero = false, autoSaved = false) {
  const a = c.analysis || {};
  const cat = a.category || "unclear";
  let details = "";

  if (cat === "schedule" && a.events?.length) {
    details = a.events
      .map(
        (ev) => `<div class="muted">• ${esc(formatDayMonth(ev.target_date))} ${esc(ev.start_time || "--:--")} — <strong>${esc(stripYearInFeedback(ev.title))}</strong> ${ev.already_exists ? '<span class="badge">Đã có</span>' : '<span class="badge badge-note">Mới</span>'}</div>`
      )
      .join("");
    if (c.status !== "confirmed") {
      details += `<div class="row-actions">
        <button class="btn btn-sm btn-primary btn-ico" onclick="confirmCaptureAction(${c.id}, 'save_schedule')">${svgIcon("check", true)} <span>Lưu vào lịch</span></button>
        <button class="btn btn-sm btn-secondary btn-ico" onclick="confirmCaptureAction(${c.id}, 'save_note')">${svgIcon("note", true)} <span>Lưu ghi chú</span></button>
      </div>`;
    }
  } else if (cat === "exercise") {
    details = (a.solution_hints || []).map((h) => `<div class="muted icon-heading">${svgIcon("bulb", true)} <span>${esc(stripYearInFeedback(h))}</span></div>`).join("");
  } else if (cat === "note") {
    details = `<div class="muted">${esc(stripYearInFeedback(a.summary || ""))}</div>`;
    if (c.status !== "confirmed" && !autoSaved) {
      details += `<div class="row-actions"><button class="btn btn-sm btn-success btn-ico" onclick="confirmCaptureAction(${c.id}, 'save_note')">${svgIcon("note", true)} <span>Lưu ghi chú</span></button></div>`;
    }
  } else {
    details = (a.clarifying_questions || []).map((q) => `<div class="muted icon-heading">${svgIcon("help", true)} <span>${esc(stripYearInFeedback(q))}</span></div>`).join("");
  }

  return `
    <div class="${isHero ? "" : "capture-card"}">
      <div class="section-row" style="margin-bottom:4px;">
        <div class="row-actions" style="margin-top:0;">
          <span class="badge badge-${esc(cat)}">${esc(a.category_label || cat)}</span>
          ${a.engine_used ? `<span class="badge badge-info">${esc(a.engine_used)}</span>` : ""}
          ${autoSaved ? `<span class="badge badge-note">Đã lưu</span>` : ""}
        </div>
        <span class="muted-xs">${c.status === "confirmed" || autoSaved ? "Đã lưu" : esc(formatDayMonth(c.created_at))}</span>
      </div>
      <strong>${esc(stripYearInFeedback(a.headline || ""))}</strong>
      ${a.fallback_notice ? `<div class="error-text">${esc(stripYearInFeedback(a.fallback_notice))}</div>` : ""}
      <div style="margin-top:4px;">${details}</div>
    </div>
  `;
}

async function loadRecentCaptures() {
  const list = await api("/api/capture/recent?limit=6");
  const container = document.getElementById("capture-results-list");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Chưa có phân tích nào. Nhập câu hỏi, nói kế hoạch hoặc nhấn <strong>Ctrl+V</strong> dán ảnh vào thanh trên.</div>`;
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
  }
  document.getElementById("active-assistant-card").classList.add("hidden");
  await loadRecentCaptures();
};

/* ==================== GEMINI CONFIG ==================== */
async function loadGeminiConfig() {
  try {
    const cfg = await api("/api/capture/gemini-config");
    const pill = document.getElementById("gemini-status-pill");
    const keyInput = document.getElementById("gemini-api-key");
    const modelSelect = document.getElementById("gemini-model-select");
    const toggle = document.getElementById("gemini-enabled-toggle");
    const clearBtn = document.getElementById("btn-clear-gemini");

    if (Array.isArray(cfg.recommended_models)) {
      for (const m of cfg.recommended_models) {
        if (![...modelSelect.options].some((o) => o.value === m)) {
          const opt = document.createElement("option");
          opt.value = m;
          opt.textContent = m;
          modelSelect.appendChild(opt);
        }
      }
    }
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
    keyInput.placeholder = cfg.configured ? `Đã lưu (${cfg.masked_key}) — dán để đổi` : "Dán Gemini API Key (AIza...)...";

    if (cfg.enabled) {
      pill.textContent = cfg.model;
      pill.className = "badge badge-note";
    } else if (cfg.configured) {
      pill.textContent = "Tạm tắt";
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

  document.getElementById("btn-save-gemini").addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lưu...", async () => {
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
    })
  );

  document.getElementById("btn-test-gemini").addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang kiểm tra...", async () => {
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
    })
  );

  document.getElementById("btn-clear-gemini").addEventListener("click", async () => {
    await api("/api/capture/gemini-config", { method: "DELETE" });
    await loadGeminiConfig();
    showBanner("Đã xóa Gemini API Key.");
  });
}

/* ==================== RIGHT-CLICK CONTEXT MENU & BOOTSTRAP ==================== */
function shiftIsoDate(isoStr, deltaDays) {
  const [y, m, d] = (isoStr || getLocalDateStr()).split("-").map(Number);
  const dt = new Date(y, m - 1, d + deltaDays);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

function closeContextMenu() {
  document.getElementById("ctx-menu")?.classList.add("hidden");
}

function setupRightClickContextMenu() {
  const menu = document.getElementById("ctx-menu");
  if (!menu) return;

  document.addEventListener("contextmenu", (e) => {
    const card = e.target.closest?.("[data-ctx-type]");
    if (!card) {
      closeContextMenu();
      return;
    }
    e.preventDefault();
    const type = card.dataset.ctxType;
    const rawId = card.dataset.ctxId;
    const id = Number(rawId);

    let item = null;
    if (type === "schedule") item = state.scheduleById[id] || state.periodItemsById[id];
    else if (type === "goal") item = state.goalsById[id];
    else if (type === "note") item = state.notesById[id];
    else if (type === "draft_goal") item = state.draftGoals[id];
    if (!item) return;

    window.__ctxCurrent = { type, id, item, card };
    const isDone = item.status === "done";
    const curPrio = Math.max(1, Math.min(4, Number(item.priority) || 3));
    const parts = [];

    if (type === "schedule") {
      parts.push(
        `<button type="button" class="ctx-menu-item" onclick="handleCtxAction('toggle_done')">${isDone ? "Đánh dấu chưa xong" : "Đánh dấu hoàn thành"}</button>`
      );
    }
    if (type === "schedule" || type === "goal" || type === "note") {
      parts.push(`<button type="button" class="ctx-menu-item" onclick="handleCtxAction('edit')">Sửa nhanh</button>`);
    }
    if (type === "schedule") {
      parts.push(`<button type="button" class="ctx-menu-item" onclick="handleCtxAction('move_tomorrow')">Chuyển sang ngày mai</button>`);
      parts.push(`<button type="button" class="ctx-menu-item" onclick="handleCtxAction('move_next_week')">Chuyển sang tuần sau</button>`);
    } else if (type === "goal") {
      parts.push(`<button type="button" class="ctx-menu-item" onclick="handleCtxAction('goal_week')">Chuyển sang Tuần này</button>`);
      parts.push(`<button type="button" class="ctx-menu-item" onclick="handleCtxAction('goal_month')">Chuyển sang Tháng này</button>`);
    }
    parts.push(`<button type="button" class="ctx-menu-item danger" onclick="handleCtxAction('delete')">Xóa</button>`);

    menu.innerHTML = parts.join("");
    menu.classList.remove("hidden");
    const mw = menu.offsetWidth || 220;
    const mh = menu.offsetHeight || 180;
    const x = Math.min(e.clientX, window.innerWidth - mw - 10);
    const y = Math.min(e.clientY, window.innerHeight - mh - 10);
    menu.style.left = `${Math.max(8, x)}px`;
    menu.style.top = `${Math.max(8, y)}px`;
  });

  document.addEventListener("click", (e) => {
    if (!menu.classList.contains("hidden") && !menu.contains(e.target)) closeContextMenu();
  });

  window.handleCtxAction = async (action, val = null) => {
    const ctx = window.__ctxCurrent;
    closeContextMenu();
    if (!ctx) return;
    const { type, id, item, card } = ctx;
    try {
      if (action === "toggle_done" && type === "schedule") {
        await window.markItemDone(id, item.status === "done" ? "pending" : "done");
      } else if (action === "edit") {
        openQuickEditModal({ type, id, title: item.title, content: item.content, summary: item.summary });
      } else if (action === "prio") {
        if (type === "schedule") await window.changeItemPriority(id, val);
        else if (type === "goal") {
          await api(`/api/goals/items/${id}`, { method: "PATCH", body: JSON.stringify({ priority: Number(val) }) });
          await loadGoalsContext();
          await reloadCurrentScheduleScope();
        }
      } else if (action === "move_tomorrow" && type === "schedule") {
        const prevDate = item.target_date || state.selectedDate;
        const nextDate = shiftIsoDate(prevDate, 1);
        await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ target_date: nextDate }) });
        pushUndoRecord({ kind: "schedule_patch", id, patch: { target_date: prevDate }, label: `Dời "${item.title}"` });
        await reloadCurrentScheduleScope();
        showBanner(`Đã chuyển sang ${formatDayMonth(nextDate)} (Ctrl+Z để hoàn tác)`);
      } else if (action === "move_next_week" && type === "schedule") {
        const prevDate = item.target_date || state.selectedDate;
        const nextWeek = shiftIsoDate(prevDate, 7);
        await api(`/api/scheduler/items/${id}`, { method: "PATCH", body: JSON.stringify({ target_date: nextWeek }) });
        pushUndoRecord({ kind: "schedule_patch", id, patch: { target_date: prevDate }, label: `Dời "${item.title}"` });
        await reloadCurrentScheduleScope();
        showBanner(`Đã chuyển sang ${formatDayMonth(nextWeek)} (Ctrl+Z để hoàn tác)`);
      } else if (action === "goal_week" || action === "goal_month") {
        const prevScope = item.scope || "day";
        const sc = action === "goal_week" ? "week" : "month";
        await api(`/api/goals/items/${id}`, { method: "PATCH", body: JSON.stringify({ scope: sc }) });
        pushUndoRecord({ kind: "goal_patch", id, patch: { scope: prevScope }, label: `Chuyển mục tiêu "${item.title}"` });
        await loadGoalsContext();
        await reloadCurrentScheduleScope();
        showBanner(`Đã chuyển mục tiêu sang ${sc === "week" ? "Tuần này" : "Tháng này"}`);
      } else if (action === "delete") {
        if (type === "schedule") window.deleteScheduleItem(id, card);
        else if (type === "goal") window.deleteGoalItem(id, card);
        else if (type === "draft_goal") window.removeDraftGoal(id, card);
      }
    } catch (err) {
      showBanner(err.message, true);
    }
  };
}

async function checkFirstRunOnboarding() {
  try {
    const res = await api("/api/first-run-status");
    if (res && res.needs_setup) {
      state.welcomeSetupPending = true;
      document.getElementById("welcome-setup-modal")?.classList.remove("hidden");
    }
  } catch (_) {}
}

function setupWelcomeHandlers() {
  const modal = document.getElementById("welcome-setup-modal");
  if (!modal) return;
  document.querySelectorAll("#welcome-pronoun-chips [data-welcome-pronoun]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inp = document.getElementById("welcome-user-pronoun");
      if (inp) inp.value = btn.dataset.welcomePronoun || "bạn";
    });
  });

  const finishSetup = async (saveInputs) => {
    const rawName = (document.getElementById("welcome-user-name")?.value || "").trim();
    const rawPronoun = (document.getElementById("welcome-user-pronoun")?.value || "").trim() || "bạn";
    const apiKey = (document.getElementById("welcome-gemini-key")?.value || "").trim();
    const profilePatch = {
      user_name: (saveInputs && rawName) ? rawName : "Bạn",
      pronoun: saveInputs ? rawPronoun : "bạn",
      gender: ["chị", "chi", "cô", "co", "dì", "di", "bà", "ba"].includes(rawPronoun.toLowerCase()) ? "female" : "male",
    };
    await api("/api/preferences", {
      method: "PATCH",
      body: JSON.stringify({ profile: profilePatch }),
    });
    if (saveInputs && apiKey) {
      await api("/api/capture/gemini-config", {
        method: "POST",
        body: JSON.stringify({ api_key: apiKey, enabled: true }),
      });
    }
    state.welcomeSetupPending = false;
    modal.classList.add("hidden");
    await loadPreferences();
    await loadGeminiConfig();
    if (state.goalsContext && !state.goalsContext.onboarding_completed) {
      openGoalsModal();
    }
    showBanner(saveInputs ? `Xin chào ${getUserAddressing().full}!` : "Đã sẵn sàng sử dụng!");
  };

  document.getElementById("welcome-setup-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await finishSetup(true);
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-welcome-skip")?.addEventListener("click", async () => {
    try {
      await finishSetup(false);
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

async function loadAllInitialData() {
  syncDateIfMidnightPassed();
  await loadPreferences();
  await checkFirstRunOnboarding();
  await loadGoalsContext();
  await Promise.all([loadTimeline(), loadRecentCaptures(), loadKnowledgeReview(), loadDailyNotes(), loadGeminiConfig()]);
}

/* ==================== PHASE 2 UX: FOCUS POMODORO PILL & QUICK SEARCH (CTRL+F) ==================== */
function renderFocusTimerUi() {
  const ft = state.focusTimer;
  const pill = document.getElementById("focus-timer-pill");
  const hair = document.getElementById("focus-hairline-progress");
  const fill = document.getElementById("focus-hairline-fill");
  const titleEl = document.getElementById("focus-timer-title");
  const clockEl = document.getElementById("focus-timer-clock");
  const pauseBtn = document.getElementById("btn-focus-pause");
  if (!pill) return;

  if (!ft.active) {
    pill.classList.add("hidden");
    hair?.classList.add("hidden");
    document.title = getUserAddressing().appTitle;
    return;
  }
  pill.classList.remove("hidden");
  pill.classList.toggle("is-paused", ft.paused);
  hair?.classList.remove("hidden");
  const m = String(Math.floor(ft.remainingSec / 60)).padStart(2, "0");
  const s = String(ft.remainingSec % 60).padStart(2, "0");
  const mmss = `${m}:${s}`;
  if (titleEl) titleEl.textContent = ft.title || "Tập trung";
  if (clockEl) clockEl.textContent = mmss;
  if (pauseBtn) pauseBtn.textContent = ft.paused ? "▶" : "⏸";
  if (fill) {
    const pct = Math.min(100, Math.max(0, ((ft.totalSec - ft.remainingSec) / Math.max(1, ft.totalSec)) * 100));
    fill.style.width = `${pct.toFixed(1)}%`;
  }
  document.title = `${mmss} • ${ft.title || getUserAddressing().appTitle}`;
}

function stopFocusTimer(silent = false) {
  const ft = state.focusTimer;
  if (ft.timerId) clearInterval(ft.timerId);
  ft.active = false;
  ft.paused = false;
  ft.timerId = null;
  renderFocusTimerUi();
  if (!silent) showBanner("Đã dừng bộ đếm tập trung.");
}

async function completeFocusSession() {
  const ft = state.focusTimer;
  const itemId = ft.itemId;
  const title = ft.title;
  const elapsedMin = Math.max(5, Math.round((ft.totalSec - ft.remainingSec) / 60) || Math.round(ft.totalSec / 60));
  stopFocusTimer(true);
  try {
    if (itemId) {
      await markItemDone(itemId, "done");
    } else {
      await api("/api/journal/checkin", {
        method: "POST",
        body: JSON.stringify({ status: "work", duration_minutes: elapsedMin, note: title || "Focus", target_date: state.selectedDate }),
      });
      await Promise.all([loadTimeAnalytics(), loadAnalyticsHistory()]);
    }
    showBanner(`Hoàn thành phiên tập trung (${elapsedMin}p): "${title}"!`);
  } catch (err) {
    showBanner(err.message, true);
  }
}

window.startFocusTimer = (itemId, title, minutes = 25) => {
  const ft = state.focusTimer;
  if (ft.timerId) clearInterval(ft.timerId);
  const secs = Math.max(60, Math.round(Number(minutes) || 25) * 60);
  ft.active = true;
  ft.paused = false;
  ft.itemId = itemId || null;
  ft.title = title || "Tập trung công việc";
  ft.totalSec = secs;
  ft.remainingSec = secs;
  ft.timerId = setInterval(() => {
    if (!ft.active || ft.paused) return;
    ft.remainingSec = Math.max(0, ft.remainingSec - 1);
    renderFocusTimerUi();
    if (ft.remainingSec <= 0) {
      completeFocusSession();
    }
  }, 1000);
  renderFocusTimerUi();
  showBanner(`Bắt đầu tập trung ${minutes}p: "${ft.title}"`);
};

function getCommandPaletteCommands() {
  return [
    { id: "tab_schedule", label: "Chuyển sang tab Lịch trình", hint: "Ctrl+1", run: () => switchMainTab("schedule") },
    { id: "tab_analytics", label: "Chuyển sang tab Hiệu suất", hint: "Ctrl+2", run: () => switchMainTab("analytics") },
    { id: "tab_ai", label: "Chuyển sang tab Ghi chú", hint: "Ctrl+3", run: () => switchMainTab("ai") },
    { id: "tab_finance", label: "Chuyển sang tab Tài chính", hint: "Ctrl+4", run: () => switchMainTab("finance") },
    {
      id: "fin_quick_add",
      label: "Ghi nhanh giao dịch tài chính",
      hint: "Ctrl+N",
      run: () => {
        switchMainTab("finance");
        setTimeout(() => document.getElementById("fin-qe-amount")?.focus(), 40);
      },
    },
    {
      id: "focus_25",
      label: "Bắt đầu tập trung 25p (Việc ưu tiên)",
      hint: "Pomodoro",
      run: () => {
        const naTitle = document.getElementById("na-title")?.textContent || "Tập trung 25p";
        const firstPending = Object.values(state.scheduleById || {}).find((x) => x.status !== "done");
        window.startFocusTimer(firstPending?.id || null, firstPending?.title || naTitle, 25);
      },
    },
    {
      id: "toggle_done_bottom",
      label: `${state.sortDoneBottom ? "Tắt" : "Bật"} đưa việc đã xong xuống cuối`,
      hint: "Lịch trình",
      run: () => document.getElementById("btn-toggle-done-bottom")?.click(),
    },
    {
      id: "quick_add",
      label: "Thêm việc nhanh mới",
      hint: "Ctrl+N",
      run: () => {
        switchMainTab("schedule");
        setTimeout(() => document.getElementById("qt-title")?.focus(), 40);
      },
    },
    { id: "go_today", label: "Quay về ngày Hôm nay", hint: "Lịch", run: () => setTimelineDateToToday(true) && reloadCurrentScheduleScope() },
    { id: "go_prev_day", label: "Xem ngày hôm qua / lùi 1 ngày", hint: "Phím [", run: () => jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), -1)) },
    { id: "go_next_day", label: "Xem ngày mai / tiến 1 ngày", hint: "Phím ]", run: () => jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), 1)) },
    { id: "daily_summary", label: "Mở Tổng kết ngày", hint: "Ctrl+S", run: () => generateAndShowDailySummary() },
    { id: "refresh_tab", label: "Làm mới dữ liệu / giá cổ phiếu", hint: "F5", run: () => triggerContextRefreshAction() },
    { id: "open_goals", label: "Mở cài đặt Mục tiêu", hint: "Mục tiêu", run: () => openGoalsModal() },
    { id: "open_settings", label: "Mở Cài đặt & Tùy chỉnh giao diện", hint: "Cài đặt", run: () => openSettingsModal("customize") },
    { id: "export_backup", label: "Sao lưu dữ liệu ra file JSON (Backup)", hint: "An toàn", run: () => exportBackupJson() },
    {
      id: "auto_backup_now",
      label: "Tạo bản sao lưu tự động ngay (xoay vòng 5 bản)",
      hint: "Backup",
      run: async () => {
        await api("/api/backup/auto-now", { method: "POST" });
        await loadAutoBackups();
        showBanner("Đã tạo bản sao lưu tự động JSON!");
      },
    },
    {
      id: "cycle_ruler_step",
      label: "Đổi bậc chia trục 24h (5p ↔ 15p ↔ 30p ↔ 60p)",
      hint: "Trục 24h",
      run: async () => {
        const cur = Number(state.prefs?.ruler?.step_minutes || 5);
        const nxt = cur === 5 ? 15 : cur === 15 ? 30 : cur === 30 ? 60 : 5;
        const updated = await api("/api/preferences", { method: "PATCH", body: JSON.stringify({ ruler: { step_minutes: nxt } }) });
        state.prefs = updated;
        applyPreferencesToUI(updated);
        await loadTimeAnalytics();
        showBanner(`Đã đổi bậc chia trục 24h sang ${nxt} phút.`);
      },
    },
  ];
}

function parsePaletteDateToken(raw) {
  const s = foldVn(raw).trim();
  const today = getLocalDateStr();
  if (!s) return null;
  if (s === "hom nay" || s === "today") return { date: today, label: `Hôm nay (${formatDayMonth(today)})` };
  if (s === "hom qua" || s === "yesterday") {
    const d = shiftIsoDate(today, -1);
    return { date: d, label: `Hôm qua (${formatDayMonth(d)})` };
  }
  if (s === "ngay mai" || s === "mai" || s === "tomorrow") {
    const d = shiftIsoDate(today, 1);
    return { date: d, label: `Ngày mai (${formatDayMonth(d)})` };
  }
  if (s === "ngay kia") {
    const d = shiftIsoDate(today, 2);
    return { date: d, label: `Ngày kia (${formatDayMonth(d)})` };
  }
  const isoM = s.match(/^(?:ngay\s+)?(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (isoM) {
    const iso = `${isoM[1]}-${isoM[2].padStart(2, "0")}-${isoM[3].padStart(2, "0")}`;
    return { date: iso, label: `Ngày ${formatDayMonth(iso)}` };
  }
  const vnM = s.match(/^(?:ngay\s+)?(\d{1,2})[\/\-](\d{1,2})(?:[\/\-](\d{4}))?$/);
  if (vnM) {
    const dd = Number(vnM[1]);
    const mm = Number(vnM[2]);
    const yyyy = vnM[3] ? Number(vnM[3]) : new Date().getFullYear();
    if (dd >= 1 && dd <= 31 && mm >= 1 && mm <= 12) {
      const iso = `${yyyy}-${String(mm).padStart(2, "0")}-${String(dd).padStart(2, "0")}`;
      return { date: iso, label: `Ngày ${formatDayMonth(iso)}` };
    }
  }
  return null;
}

function buildSmartPaletteActions(rawQuery) {
  const q = String(rawQuery || "").trim();
  if (!q) return [];
  const actions = [];
  const qFold = foldVn(q);

  const dateHit = parsePaletteDateToken(q);
  if (dateHit) {
    actions.push({
      id: `smart_jump_${dateHit.date}`,
      group: "Hành động thông minh",
      label: `Nhảy tới ${dateHit.label}`,
      hint: "Nhảy ngày",
      run: () => jumpToDate(dateHit.date),
    });
  }

  const taskMatch = q.match(/^(?:\+\s*|việc\s+|viec\s+|thêm\s+|them\s+)(.+)$/i);
  if (taskMatch && taskMatch[1].trim()) {
    let rawTask = taskMatch[1].trim();
    let startTime = null;
    let endTime = null;
    let durMin = 60;
    const durMatch = rawTask.match(/\s+(\d{1,3})\s*(?:p|phút|phut|m|min)\b/i);
    if (durMatch) {
      durMin = Math.max(5, Math.min(480, Number(durMatch[1])));
      rawTask = (rawTask.slice(0, durMatch.index) + rawTask.slice(durMatch.index + durMatch[0].length)).trim();
    }
    const timeMatch = rawTask.match(/(?:lúc|luc|từ|tu)?\s*(\d{1,2})(?::(\d{2})|h(\d{2})?)\b/i);
    if (timeMatch) {
      const hh = Number(timeMatch[1]);
      const mm = Number(timeMatch[2] || timeMatch[3] || 0);
      if (hh >= 0 && hh <= 23 && mm >= 0 && mm <= 59) {
        startTime = `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
        const endM = Math.min(1439, hh * 60 + mm + durMin);
        endTime = minToHHMM(endM);
        rawTask = (rawTask.slice(0, timeMatch.index) + rawTask.slice(timeMatch.index + timeMatch[0].length)).trim();
      }
    }
    const cleanTitle = rawTask || taskMatch[1].trim();
    const targetDate = state.selectedDate || getLocalDateStr();
    actions.push({
      id: "smart_add_task",
      group: "Hành động thông minh",
      label: `Thêm việc: "${cleanTitle}"${startTime ? ` (${startTime}–${endTime})` : ` (${durMin}p)`}`,
      hint: formatDayMonth(targetDate),
      run: async () => {
        const saved = await api("/api/scheduler/items", {
          method: "POST",
          body: JSON.stringify({
            title: cleanTitle,
            target_date: targetDate,
            start_time: startTime,
            end_time: endTime,
            duration_minutes: durMin,
            item_type: "task",
            priority: 3,
          }),
        });
        if (saved?.id) pushUndoRecord({ kind: "schedule_created", id: saved.id, label: cleanTitle });
        await reloadCurrentScheduleScope();
        showBanner(`Đã thêm việc "${cleanTitle}" (Ctrl+Z hoàn tác).`);
      },
    });
  }

  const finPrefix = /^(chi|thu|mua|vay|cho vay|chuyen|chuyển)\b/i.test(qFold);
  const hasMoneyToken = /\d+\s*(k|nghin|nghìn|tr|trieu|triệu|cu|củ|d|đ|000)\b/i.test(qFold) || /\b\d{4,}\b/.test(qFold);
  if (finPrefix && hasMoneyToken) {
    actions.push({
      id: "smart_add_finance",
      group: "Hành động thông minh",
      label: `Ghi nhanh tài chính: "${q}"`,
      hint: "Tài chính",
      run: async () => {
        const parsed = await api("/api/finance/parse", {
          method: "POST",
          body: JSON.stringify({ transcript: q, default_date: getLocalDateStr() }),
        });
        const fit = (parsed?.finance_items || [])[0];
        if (!fit) {
          openFinanceQuickModal();
          return;
        }
        const res = await api("/api/finance/transactions", {
          method: "POST",
          body: JSON.stringify({
            tx_type: fit.tx_type,
            amount: fit.amount,
            account_id: fit.account_id || null,
            target_account_id: fit.target_account_id || null,
            counterparty: fit.counterparty || "",
            stock_quantity: fit.stock_quantity || 0,
            description: fit.description || q,
            tx_date: fit.tx_date || getLocalDateStr(),
            source: "cmd_palette",
          }),
        });
        if (res?.transaction?.id) {
          pushUndoRecord({ kind: "finance_tx_created", id: res.transaction.id, label: fit.description || q });
        }
        if (document.querySelector('[data-tab-panel="finance"].active')) {
          await loadFinanceDashboard();
        }
        notifyFinanceBudgetAlerts(res?.budget_alerts);
        showBanner(`Đã ghi ${fit.tx_label || "giao dịch"}: ${fit.description || q} (Ctrl+Z hoàn tác).`);
      },
    });
  }

  const noteMatch = q.match(/^(?:ghi\s+chú|ghi\s+chu|ghi|note)\s+(.+)$/i);
  if (noteMatch && noteMatch[1].trim()) {
    const content = noteMatch[1].trim();
    const targetDate = state.selectedDate || getLocalDateStr();
    actions.push({
      id: "smart_add_note",
      group: "Hành động thông minh",
      label: `Lưu ghi chú: "${content}"`,
      hint: formatDayMonth(targetDate),
      run: async () => {
        const created = await api("/api/journal/daily-notes", {
          method: "POST",
          body: JSON.stringify({ content, note_date: targetDate }),
        });
        if (created?.id) {
          pushUndoRecord({ kind: "daily_note_created", id: created.id, label: content.slice(0, 40) });
        }
        if (document.querySelector('[data-tab-panel="ai"].active')) {
          await loadDailyNotes();
        }
        showBanner(`Đã lưu ghi chú ngày ${formatDayMonth(targetDate)} (Ctrl+Z hoàn tác).`);
      },
    });
  }
  return actions;
}

const SEARCH_TYPE_LABELS = {
  schedule: "Lịch trình",
  daily_note: "Ghi chú",
  note: "Kho ghi chú",
  knowledge: "5W1H",
  qa: "Hỏi đáp",
  finance_tx: "Tài chính",
  finance_debt: "Sổ nợ",
};

function navigateToSearchResult(item) {
  if (!item) return;
  if (item.tab === "schedule") {
    jumpToDate(item.date || getLocalDateStr(), { switchTab: "schedule" });
    return;
  }
  if (item.tab === "finance") {
    switchMainTab("finance");
    return;
  }
  if (item.type === "knowledge" && item.date) {
    jumpToDate(item.date, { switchTab: "ai" });
    return;
  }
  if (item.type === "daily_note") {
    const filterInp = document.getElementById("quick-note-filter-date");
    const clearBtn = document.getElementById("btn-clear-note-filter");
    state.dailyNoteFilterDate = item.date || "";
    if (filterInp) filterInp.value = state.dailyNoteFilterDate;
    clearBtn?.classList.toggle("hidden", !state.dailyNoteFilterDate);
    switchMainTab("ai");
    return;
  }
  switchMainTab("ai");
}

function renderCommandPalette(query = "") {
  const listEl = document.getElementById("cmd-palette-list");
  if (!listEl) return;
  const rawQ = String(query || "").trim();
  const qFold = foldVn(rawQ);
  const smartItems = buildSmartPaletteActions(rawQ);
  const cmdItems = getCommandPaletteCommands()
    .filter((c) => !qFold || foldVn(`${c.label} ${c.hint}`).includes(qFold))
    .map((c) => ({ ...c, group: "Điều hướng nhanh" }));

  const searchItems = (rawQ.length >= 2 && state.cmdSearchQuery === rawQ ? state.cmdSearchResults || [] : []).map((r) => {
    const typeLbl = SEARCH_TYPE_LABELS[r.type] || r.type;
    const amtText = typeof r.amount === "number" ? ` • ${formatMoneyVnd(r.amount)}` : "";
    const dateText = r.date ? formatDayMonth(r.date) : "";
    const snippet = [dateText, r.snippet].filter(Boolean).join(" • ") + amtText;
    return {
      id: `search_${r.type}_${r.id}`,
      group: "Tìm kiếm xuyên app",
      label: r.title || typeLbl,
      snippet,
      hint: typeLbl,
      run: () => navigateToSearchResult(r),
    };
  });

  const items = [...smartItems, ...cmdItems, ...searchItems];
  window.__cmdFiltered = items;
  if (state.cmdPaletteIndex >= items.length) state.cmdPaletteIndex = 0;
  if (!items.length) {
    listEl.innerHTML = `<div class="muted-xs" style="padding:8px;">Không tìm thấy lệnh hoặc dữ liệu phù hợp.</div>`;
    return;
  }

  let lastGroup = "";
  listEl.innerHTML = items
    .map((c, idx) => {
      const grpHead =
        c.group && c.group !== lastGroup
          ? `<div class="cmd-palette-group-label">${esc(c.group)}</div>`
          : "";
      lastGroup = c.group || lastGroup;
      return `
        ${grpHead}
        <button type="button" class="cmd-palette-item ${idx === state.cmdPaletteIndex ? "active" : ""}" onclick="runCommandPaletteItem(${idx})">
          <div class="cmd-palette-item-main">
            <span>${esc(c.label)}</span>
            ${c.snippet ? `<span class="cmd-palette-snippet">${esc(c.snippet)}</span>` : ""}
          </div>
          <kbd class="kbd-chip cmd-palette-badge">${esc(c.hint)}</kbd>
        </button>
      `;
    })
    .join("");
}

window.runCommandPaletteItem = (idx) => {
  const item = (window.__cmdFiltered || [])[idx];
  closeCommandPalette();
  if (item?.run) item.run();
};

function openCommandPalette() {
  const modal = document.getElementById("cmd-palette-modal");
  const inp = document.getElementById("cmd-palette-input");
  if (!modal || !inp) return;
  state.cmdPaletteIndex = 0;
  state.cmdSearchResults = [];
  state.cmdSearchQuery = "";
  inp.value = "";
  renderCommandPalette("");
  modal.classList.remove("hidden");
  setTimeout(() => inp.focus(), 20);
}

function closeCommandPalette() {
  if (state.cmdSearchTimer) {
    clearTimeout(state.cmdSearchTimer);
    state.cmdSearchTimer = null;
  }
  document.getElementById("cmd-palette-modal")?.classList.add("hidden");
}

function setupPhase2Enhancements() {
  document.getElementById("btn-toggle-done-bottom")?.addEventListener("click", (e) => {
    state.sortDoneBottom = !state.sortDoneBottom;
    e.currentTarget.classList.toggle("active", state.sortDoneBottom);
    renderTimeline(state.lastTimelineBlocks || []);
  });

  document.getElementById("btn-focus-pause")?.addEventListener("click", () => {
    if (!state.focusTimer.active) return;
    state.focusTimer.paused = !state.focusTimer.paused;
    renderFocusTimerUi();
  });
  document.getElementById("btn-focus-complete")?.addEventListener("click", completeFocusSession);
  document.getElementById("btn-focus-stop")?.addEventListener("click", () => stopFocusTimer(false));

  const cmdModal = document.getElementById("cmd-palette-modal");
  const cmdInp = document.getElementById("cmd-palette-input");
  cmdModal?.addEventListener("click", (e) => {
    if (e.target === cmdModal) closeCommandPalette();
  });
  cmdInp?.addEventListener("input", () => {
    const q = (cmdInp.value || "").trim();
    state.cmdPaletteIndex = 0;
    renderCommandPalette(q);
    if (state.cmdSearchTimer) clearTimeout(state.cmdSearchTimer);
    if (q.length < 2) {
      state.cmdSearchResults = [];
      state.cmdSearchQuery = "";
      return;
    }
    const reqSeq = ++state.cmdSearchSeq;
    state.cmdSearchTimer = setTimeout(async () => {
      try {
        const res = await api(`/api/search?q=${encodeURIComponent(q)}&limit=18`);
        if (reqSeq !== state.cmdSearchSeq) return;
        state.cmdSearchQuery = q;
        state.cmdSearchResults = Array.isArray(res?.results) ? res.results : [];
        renderCommandPalette(cmdInp.value);
      } catch (_) {}
    }, 160);
  });
  cmdInp?.addEventListener("keydown", (e) => {
    const items = window.__cmdFiltered || [];
    if (e.key === "ArrowDown") {
      e.preventDefault();
      state.cmdPaletteIndex = items.length ? (state.cmdPaletteIndex + 1) % items.length : 0;
      renderCommandPalette(cmdInp.value);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      state.cmdPaletteIndex = items.length ? (state.cmdPaletteIndex - 1 + items.length) % items.length : 0;
      renderCommandPalette(cmdInp.value);
    } else if (e.key === "Enter") {
      e.preventDefault();
      window.runCommandPaletteItem(state.cmdPaletteIndex);
    }
  });
}

async function revertResolvedChanges(resolvedChanges, fallbackShiftedRoutines) {
  const created = resolvedChanges?.created_items || [];
  for (const ci of created) {
    if (ci?.id) {
      await api(`/api/scheduler/items/${ci.id}`, { method: "DELETE" }).catch(() => {});
    }
  }
  const updated = resolvedChanges?.updated_items || [];
  for (const ui of updated) {
    if (ui?.id && ui?.prior) {
      await api(`/api/scheduler/items/${ui.id}`, {
        method: "PATCH",
        body: JSON.stringify({ ...ui.prior, allow_routine_override: true, auto_resolve_conflicts: false }),
      }).catch(() => {});
    }
  }
  const routines = resolvedChanges?.routines?.length ? resolvedChanges.routines : (fallbackShiftedRoutines || []);
  for (const sr of routines) {
    if (sr.had_prior_override && sr.prior_override) {
      await api("/api/scheduler/routine-override", {
        method: "POST",
        body: JSON.stringify({
          override_date: sr.override_date,
          routine_key: sr.routine_key,
          title: sr.prior_override.title,
          start_time: sr.prior_override.start_time,
          end_time: sr.prior_override.end_time,
          category: sr.prior_override.category || "routine",
        }),
      }).catch(() => {});
    } else {
      await api(
        `/api/scheduler/routine-override?override_date=${encodeURIComponent(sr.override_date)}&routine_key=${encodeURIComponent(sr.routine_key)}`,
        { method: "DELETE" }
      ).catch(() => {});
    }
  }
}

function renderOverdueDrawer(items) {
  const el = document.getElementById("overdue-drawer");
  if (!el) return;
  const rows = Array.isArray(items) ? items : [];
  if (!rows.length) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }
  el.classList.remove("hidden");
  const listHtml = state.overdueExpanded
    ? `<div class="overdue-list">${rows
        .map(
          (r) => `
          <div class="overdue-row">
            <span class="wg-row-title"><b>${esc(formatDayMonth(r.target_date))}</b> • ${esc(r.title)}</span>
            <div class="row-actions" style="margin:0;gap:4px;">
              <button type="button" class="btn btn-secondary btn-sm" style="padding:2px 7px;font-size:0.72rem;" onclick="moveOverdueToToday(${r.id})">Dời hôm nay</button>
              <button type="button" class="btn btn-success btn-sm" style="padding:2px 7px;font-size:0.72rem;" onclick="markItemDone(${r.id}, 'done')">Xong</button>
            </div>
          </div>`
        )
        .join("")}</div>`
    : "";
  el.innerHTML = `
    <button type="button" class="overdue-toggle-btn" onclick="toggleOverdueDrawer()">
      <span>Việc tồn đọng trước hôm nay (${rows.length}) — vẫn giữ nguyên 100%</span>
      <span>${state.overdueExpanded ? "Thu gọn ▲" : "Xem ▼"}</span>
    </button>
    ${listHtml}
  `;
}

window.toggleOverdueDrawer = () => {
  state.overdueExpanded = !state.overdueExpanded;
  loadTimeline();
};

window.moveOverdueToToday = async (itemId) => {
  const todayIso = getLocalDateStr();
  try {
    const res = await api(`/api/scheduler/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({ target_date: todayIso }),
    });
    pushUndoRecord({
      kind: "schedule_patch",
      id: itemId,
      patch: { target_date: state.selectedDate },
      resolved_changes: res?.resolved_changes || null,
      label: "Dời việc tồn đọng sang hôm nay",
    });
    await reloadCurrentScheduleScope();
    showBanner("Đã chuyển việc tồn đọng sang hôm nay (Ctrl+Z để hoàn tác)");
  } catch (err) {
    showBanner(err.message, true);
  }
};

/* ==================== FULL CUSTOMIZATION PREFERENCES & SAFE BACKUP/RESTORE ==================== */
function switchSettingsTab(tabName) {
  document.querySelectorAll("#settings-tabs .settings-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.stab === tabName);
  });
  document.querySelectorAll("#settings-modal .settings-pane").forEach((p) => {
    p.classList.toggle("active", p.dataset.spane === tabName);
  });
  if (tabName === "rules") {
    loadAutoBackups();
  }
}

function applyPreferencesToUI(prefs) {
  if (!prefs) return;
  const root = document.documentElement;
  const tiers = prefs.urgency_tiers || {};
  const groups = prefs.groups || {};
  const disp = prefs.display || {};

  if (tiers.tier_1?.color) root.style.setProperty("--prio1", tiers.tier_1.color);
  if (tiers.tier_2?.color) root.style.setProperty("--prio2", tiers.tier_2.color);
  if (tiers.tier_3?.color) root.style.setProperty("--prio3", tiers.tier_3.color);
  if (tiers.tier_4?.color) root.style.setProperty("--prio4", tiers.tier_4.color);
  if (groups.fixed?.color) root.style.setProperty("--fixed", groups.fixed.color);
  if (groups.deadline?.color) root.style.setProperty("--deadline", groups.deadline.color);

  const setText = (id, val) => {
    const el = document.getElementById(id);
    if (el && val) el.textContent = val;
  };
  const addr = getUserAddressing(prefs);
  if (!state.focusTimer?.active) {
    document.title = addr.appTitle;
  }
  const brandEl = document.querySelector(".brand-title");
  if (brandEl) brandEl.textContent = addr.appTitle;
  const settingsBrand = document.getElementById("settings-brand-name");
  if (settingsBrand) settingsBrand.textContent = addr.appTitle;
  const profPrev = document.getElementById("pref-profile-preview");
  if (profPrev) profPrev.textContent = `Thư ký sẽ gọi: ${addr.full}`;

  setText("leg-fixed", groups.fixed?.label || "Hàng ngày");
  setText("leg-deadline", groups.deadline?.label || "Deadline");
  setText("leg-tier1", tiers.tier_1?.label || "Cứ từ từ");
  setText("leg-tier2", tiers.tier_2?.label || "Chuẩn bị dần đi");
  setText("leg-tier3", tiers.tier_3?.label || "Sắp tới rồi, sắp tới rồi");
  setText("leg-tier4", tiers.tier_4?.label || `Em nhắc ${addr.pronoun}`);

  document.body.classList.remove("font-compact", "font-large", "density-compact", "density-comfortable");
  if (disp.font_scale === "compact") document.body.classList.add("font-compact");
  if (disp.font_scale === "large") document.body.classList.add("font-large");
  if (disp.density === "compact") document.body.classList.add("density-compact");
  if (disp.density === "comfortable") document.body.classList.add("density-comfortable");

  const wgCard = document.getElementById("weekly-goals-card");
  if (wgCard) wgCard.classList.toggle("hidden", disp.show_weekly_goals === false);
  const splitTop = document.querySelector(".schedule-top-split");
  if (splitTop) splitTop.style.gridTemplateColumns = disp.show_weekly_goals === false ? "1fr" : "";

  document.getElementById("zigzag-roadmap-panel")?.classList.toggle("hidden", disp.show_zigzag === false);
  document.getElementById("analytics-history-panel")?.classList.toggle("hidden", disp.show_history === false);
  document.getElementById("knowledge-review-panel")?.classList.toggle("hidden", disp.show_knowledge_review === false);
  document.querySelector(".ai-split-grid")?.classList.toggle("no-kr", disp.show_knowledge_review === false);
  const finEst = document.getElementById("timeline-finish-est");
  if (finEst && disp.show_finish_estimate === false) finEst.classList.add("hidden");

  const stepBadge = document.getElementById("ruler-step-badge");
  if (stepBadge && prefs.ruler?.step_minutes) stepBadge.textContent = `${prefs.ruler.step_minutes}p`;

  if (typeof disp.zoom_pct === "number") {
    applyUiZoom(disp.zoom_pct, { persist: false, showBadge: false });
  }
}

function _clampCameraTranslation(scale, tx, ty) {
  const vp = document.getElementById("camera-viewport");
  const stage = document.getElementById("camera-stage");
  if (!vp || !stage || scale <= 1) return { tx: 0, ty: 0 };
  const vw = vp.clientWidth || window.innerWidth;
  const vh = vp.clientHeight || window.innerHeight;
  const sw = (stage.scrollWidth || vw) * scale;
  const sh = (stage.scrollHeight || vh) * scale;
  const minTx = Math.min(0, vw - sw);
  const minTy = Math.min(0, vh - sh);
  return {
    tx: Math.max(minTx, Math.min(0, tx)),
    ty: Math.max(minTy, Math.min(0, ty)),
  };
}

function applyCameraTransform() {
  const vp = document.getElementById("camera-viewport");
  const stage = document.getElementById("camera-stage");
  if (!stage) return;
  const cam = state.cameraZoom || { scale: 1, tx: 0, ty: 0 };
  if (Math.abs(cam.scale - 1) < 0.001) {
    stage.style.transform = "none";
    vp?.classList.remove("is-zoomed");
  } else {
    const clamped = _clampCameraTranslation(cam.scale, cam.tx, cam.ty);
    cam.tx = clamped.tx;
    cam.ty = clamped.ty;
    stage.style.transform = `translate3d(${cam.tx.toFixed(1)}px, ${cam.ty.toFixed(1)}px, 0) scale(${cam.scale.toFixed(3)})`;
    vp?.classList.add("is-zoomed");
  }
}

function applyUiZoom(pct, { persist = false, showBadge = false, clientX = null, clientY = null } = {}) {
  const clamped = Math.max(75, Math.min(150, Math.round((Number(pct) || 100) / 5) * 5));
  const oldScale = state.cameraZoom?.scale || 1;
  const newScale = clamped / 100;
  state.uiZoomPct = clamped;

  const vp = document.getElementById("camera-viewport");
  const stage = document.getElementById("camera-stage");
  document.documentElement.style.zoom = "";

  if (vp && stage) {
    if (clamped === 100) {
      state.cameraZoom = { scale: 1, tx: 0, ty: 0 };
    } else {
      const rect = vp.getBoundingClientRect();
      const mx = Number.isFinite(clientX) ? (clientX - rect.left) : rect.width / 2;
      const my = Number.isFinite(clientY) ? (clientY - rect.top) : rect.height / 2;
      const curTx = state.cameraZoom?.tx || 0;
      const curTy = state.cameraZoom?.ty || 0;
      const ratio = newScale / Math.max(0.1, oldScale);
      const nextTx = mx - (mx - curTx) * ratio;
      const nextTy = my - (my - curTy) * ratio;
      const cPos = _clampCameraTranslation(newScale, nextTx, nextTy);
      state.cameraZoom = { scale: newScale, tx: cPos.tx, ty: cPos.ty };
    }
    applyCameraTransform();
  }

  if (showBadge) {
    const badge = document.getElementById("zoom-toast-badge");
    if (badge) {
      badge.textContent = `Camera Zoom: ${clamped}%`;
      badge.classList.remove("hidden");
      if (state.zoomBadgeTimerId) clearTimeout(state.zoomBadgeTimerId);
      state.zoomBadgeTimerId = setTimeout(() => badge.classList.add("hidden"), 1500);
    }
  }
  if (persist) {
    if (state.prefs?.display) state.prefs.display.zoom_pct = clamped;
    if (state.zoomPersistTimerId) clearTimeout(state.zoomPersistTimerId);
    state.zoomPersistTimerId = setTimeout(() => {
      api("/api/preferences", {
        method: "PATCH",
        body: JSON.stringify({ display: { zoom_pct: clamped } }),
      }).catch(() => {});
    }, 300);
  }
  return clamped;
}

function populatePreferencesForm(prefs) {
  if (!prefs) return;
  const setVal = (id, v) => {
    const el = document.getElementById(id);
    if (el && v !== undefined && v !== null) el.value = String(v);
  };
  const setChk = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.checked = Boolean(v);
  };
  const t = prefs.urgency_tiers || {};
  const g = prefs.groups || {};
  const m = prefs.model_888 || {};
  const d = prefs.display || {};

  const prof = prefs.profile || {};
  const resolvedAddr = getUserAddressing(prefs);
  setVal("pref-profile-name", prof.user_name || "Hoàng");
  setVal("pref-profile-pronoun", resolvedAddr.pronoun || "anh");
  document.querySelectorAll("#pref-pronoun-presets .pronoun-chip").forEach((ch) => {
    ch.classList.toggle("active", ch.dataset.pronoun === resolvedAddr.pronoun);
  });
  const profPrev = document.getElementById("pref-profile-preview");
  if (profPrev) profPrev.textContent = `Cửa sổ: ${resolvedAddr.appTitle} • Thư ký sẽ gọi: ${resolvedAddr.full}`;

  setVal("pref-tier1-color", t.tier_1?.color);
  setVal("pref-tier1-label", t.tier_1?.label);
  setVal("pref-tier1-days", t.tier_1?.min_days);
  setVal("pref-tier2-color", t.tier_2?.color);
  setVal("pref-tier2-label", t.tier_2?.label);
  setVal("pref-tier2-days", t.tier_2?.min_days);
  setVal("pref-tier3-color", t.tier_3?.color);
  setVal("pref-tier3-label", t.tier_3?.label);
  setVal("pref-tier3-days", t.tier_3?.min_days);
  setVal("pref-tier4-color", t.tier_4?.color);
  setVal("pref-tier4-label", t.tier_4?.label);
  setVal("pref-group-fixed-color", g.fixed?.color);
  setVal("pref-group-fixed-label", g.fixed?.label);
  setVal("pref-group-deadline-color", g.deadline?.color);
  setVal("pref-group-deadline-label", g.deadline?.label);

  setVal("pref-font-scale", d.font_scale || "normal");
  setVal("pref-density", d.density || "normal");
  setChk("pref-show-weekly-goals", d.show_weekly_goals !== false);
  setChk("pref-show-zigzag", d.show_zigzag !== false);
  setChk("pref-show-history", d.show_history !== false);
  setChk("pref-show-kr", d.show_knowledge_review !== false);
  setChk("pref-show-finish", d.show_finish_estimate !== false);

  setVal("pref-888-sleep", m.sleep_hours ?? 8);
  setVal("pref-888-work", m.work_hours ?? 8);
  setVal("pref-sleep-start", m.sleep_start || "00:00");
  setVal("pref-sleep-end", m.sleep_end || "08:00");
  setVal("pref-ruler-step", prefs.ruler?.step_minutes || 5);
  setVal("pref-conflict-policy", prefs.conflict_policy || "carve");

  const pro = prefs.proactive || {};
  setChk("pref-proactive-enabled", pro.enabled !== false);
  setVal("pref-proactive-interval", pro.base_interval_minutes ?? 10);
  setVal("pref-proactive-idle", pro.idle_threshold_minutes ?? 5);

  const sc = prefs.sleep_causal || {};
  setVal("pref-causal-prep", sc.prep_minutes ?? 15);
  setVal("pref-causal-commute", sc.commute_minutes ?? 25);

  const sysCfg = prefs.system || {};
  setChk("pref-windows-startup", Boolean(sysCfg.run_on_windows_startup));

  const finCfg = prefs.finance || {};
  state.financeHideAmounts = Boolean(finCfg.hide_amounts);
  const mb = finCfg.monthly_budget || {};
  setVal("pref-budget-consumption", Number(mb.expense_consumption || 0));
  setVal("pref-budget-liability", Number(mb.expense_liability || 0));
  updatePrivacyButtonLabel();

  const portalUrl = (prefs.portal || {}).url || "https://portal.ut.edu.vn";
  setVal("pref-portal-url", portalUrl);
  const pfUrl = document.getElementById("portal-fallback-url");
  if (pfUrl) pfUrl.value = portalUrl;
  const pfLink = document.getElementById("portal-open-tab-link");
  if (pfLink) pfLink.href = portalUrl;
}

function collectPreferencesFromUI() {
  const val = (id, fb = "") => document.getElementById(id)?.value ?? fb;
  const chk = (id) => Boolean(document.getElementById(id)?.checked);
  const profName = String(val("pref-profile-name", "Hoàng")).trim() || "Hoàng";
  const profPronoun = String(val("pref-profile-pronoun", "anh")).trim() || "anh";
  const profGender = ["chị", "chi", "cô", "co", "dì", "di", "bà", "ba"].includes(profPronoun.toLowerCase()) ? "female" : "male";
  return {
    profile: {
      user_name: profName,
      gender: profGender,
      pronoun: profPronoun,
    },
    urgency_tiers: {
      tier_1: { label: val("pref-tier1-label", "Cứ từ từ"), color: val("pref-tier1-color", "#94a3b8"), min_days: Number(val("pref-tier1-days", 16)) },
      tier_2: { label: val("pref-tier2-label", "Chuẩn bị dần đi"), color: val("pref-tier2-color", "#2dd4bf"), min_days: Number(val("pref-tier2-days", 8)) },
      tier_3: { label: val("pref-tier3-label", "Sắp tới rồi, sắp tới rồi"), color: val("pref-tier3-color", "#38bdf8"), min_days: Number(val("pref-tier3-days", 4)) },
      tier_4: { label: val("pref-tier4-label", `Em nhắc ${profPronoun}`), color: val("pref-tier4-color", "#f59e0b"), min_days: 0 },
    },
    groups: {
      fixed: { label: val("pref-group-fixed-label", "Hàng ngày"), color: val("pref-group-fixed-color", "#a78bfa") },
      deadline: { label: val("pref-group-deadline-label", "Deadline"), color: val("pref-group-deadline-color", "#ef4444") },
    },
    model_888: {
      sleep_hours: Number(val("pref-888-sleep", 8)),
      work_hours: Number(val("pref-888-work", 8)),
      sleep_start: val("pref-sleep-start", "00:00"),
      sleep_end: val("pref-sleep-end", "08:00"),
    },
    ruler: { step_minutes: Number(val("pref-ruler-step", 5)) },
    conflict_policy: val("pref-conflict-policy", "carve"),
    display: {
      font_scale: val("pref-font-scale", "normal"),
      density: val("pref-density", "normal"),
      zoom_pct: state.uiZoomPct || 100,
      show_weekly_goals: chk("pref-show-weekly-goals"),
      show_zigzag: chk("pref-show-zigzag"),
      show_history: chk("pref-show-history"),
      show_knowledge_review: chk("pref-show-kr"),
      show_finish_estimate: chk("pref-show-finish"),
    },
    proactive: {
      enabled: chk("pref-proactive-enabled"),
      base_interval_minutes: Math.max(1, Math.min(60, Number(val("pref-proactive-interval", 10)) || 10)),
      idle_threshold_minutes: Math.max(1, Math.min(60, Number(val("pref-proactive-idle", 5)) || 5)),
    },
    sleep_causal: {
      prep_minutes: Math.max(0, Math.min(120, Number(val("pref-causal-prep", 15)) || 0)),
      commute_minutes: Math.max(0, Math.min(180, Number(val("pref-causal-commute", 25)) || 0)),
    },
    finance: {
      hide_amounts: Boolean(state.financeHideAmounts),
      monthly_budget: {
        expense_consumption: Math.max(0, Number(val("pref-budget-consumption", 0)) || 0),
        expense_liability: Math.max(0, Number(val("pref-budget-liability", 0)) || 0),
      },
    },
    portal: {
      url: String(val("pref-portal-url", "https://portal.ut.edu.vn")).trim() || "https://portal.ut.edu.vn",
    },
  };
}

async function loadPreferences() {
  try {
    const prefs = await api("/api/preferences");
    state.prefs = prefs;
    applyPreferencesToUI(prefs);
    populatePreferencesForm(prefs);
    api("/api/system/startup")
      .then((stRes) => {
        const el = document.getElementById("pref-windows-startup");
        if (el && stRes && typeof stRes.enabled === "boolean") {
          el.checked = stRes.enabled;
        }
      })
      .catch(() => {});
  } catch (_) {}
}

async function loadAutoBackups() {
  const box = document.getElementById("auto-backup-list");
  if (!box) return;
  try {
    const res = await api("/api/backup/auto-list");
    const list = Array.isArray(res?.backups) ? res.backups : [];
    if (!list.length) {
      box.innerHTML = `<div class="muted-xs">Chưa có bản sao lưu tự động nào.</div>`;
      return;
    }
    box.innerHTML = list
      .map((b) => {
        const kb = Math.max(1, Math.round(Number(b.size_bytes || 0) / 1024));
        const ts = formatDayMonth(b.created_at);
        return `
          <div class="auto-backup-row">
            <span class="muted-xs"><strong>${esc(b.filename)}</strong> (${kb} KB • ${esc(ts)})</span>
            <button type="button" class="btn btn-ghost btn-xs" onclick="restoreAutoBackupFile('${esc(b.filename)}', this)">Khôi phục</button>
          </div>
        `;
      })
      .join("");
  } catch (_) {
    box.innerHTML = `<div class="muted-xs">Không tải được danh sách sao lưu tự động.</div>`;
  }
}

window.restoreAutoBackupFile = async (filename, btnEl) => {
  await withButtonBusy(btnEl, "Đang khôi phục...", async () => {
    try {
      const res = await api(`/api/backup/auto-restore/${encodeURIComponent(filename)}`, { method: "POST" });
      if (res.preferences) {
        state.prefs = res.preferences;
        applyPreferencesToUI(res.preferences);
        populatePreferencesForm(res.preferences);
      }
      await loadAllInitialData();
      const msgEl = document.getElementById("backup-status-msg");
      if (msgEl) msgEl.textContent = `Đã khôi phục từ ${filename} (+${res.total_restored || 0} bản ghi, giữ nguyên dữ liệu cũ).`;
      showBanner(`Khôi phục bản sao lưu ${filename} thành công!`);
    } catch (err) {
      showBanner(err.message, true);
    }
  });
};

async function exportBackupJson() {
  try {
    const data = await api("/api/backup/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `ThuKyCuaHoang_backup_${getLocalDateStr().replace(/-/g, "")}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    const msgEl = document.getElementById("backup-status-msg");
    if (msgEl) msgEl.textContent = "Đã tải xuống bản sao lưu JSON sạch (không chứa PIN/API Key).";
    showBanner("Đã xuất bản sao lưu JSON thành công!");
  } catch (err) {
    showBanner(err.message, true);
  }
}

function setupPreferencesHandlers() {
  document.querySelectorAll("#settings-tabs .settings-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchSettingsTab(btn.dataset.stab));
  });

  const refreshProfilePreview = () => {
    const nm = String(document.getElementById("pref-profile-name")?.value || "Hoàng").trim() || "Hoàng";
    const pr = String(document.getElementById("pref-profile-pronoun")?.value || "anh").trim() || "anh";
    const prevEl = document.getElementById("pref-profile-preview");
    if (prevEl) prevEl.textContent = `Cửa sổ: Thư ký của ${nm} • Thư ký sẽ gọi: ${pr} ${nm}`;
    document.querySelectorAll("#pref-pronoun-presets .pronoun-chip").forEach((ch) => {
      ch.classList.toggle("active", ch.dataset.pronoun === pr);
    });
    const t4Input = document.getElementById("pref-tier4-label");
    if (t4Input && /^Em nhắc\s+/i.test(t4Input.value.trim())) {
      t4Input.value = `Em nhắc ${pr}`;
    }
  };
  document.getElementById("pref-profile-name")?.addEventListener("input", refreshProfilePreview);
  document.getElementById("pref-profile-pronoun")?.addEventListener("input", refreshProfilePreview);
  document.querySelectorAll("#pref-pronoun-presets .pronoun-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const inp = document.getElementById("pref-profile-pronoun");
      if (inp) inp.value = chip.dataset.pronoun || "anh";
      refreshProfilePreview();
    });
  });

  const handleSavePrefs = async () => {
    try {
      const payload = collectPreferencesFromUI();
      const updated = await api("/api/preferences", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      state.prefs = updated;
      applyPreferencesToUI(updated);
      populatePreferencesForm(updated);
      await reloadCurrentScheduleScope();
      showBanner("Đã áp dụng cài đặt tùy chỉnh ngay lập tức!");
    } catch (err) {
      showBanner(err.message, true);
    }
  };

  document.getElementById("btn-save-prefs")?.addEventListener("click", (e) => withButtonBusy(e.currentTarget, "Đang lưu...", handleSavePrefs));
  document.getElementById("btn-save-prefs-rules")?.addEventListener("click", (e) => withButtonBusy(e.currentTarget, "Đang lưu...", handleSavePrefs));
  document.getElementById("btn-save-prefs-proactive")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lưu...", async () => {
      await handleSavePrefs();
      await pollProactivePrompt(false);
    })
  );
  document.getElementById("pref-windows-startup")?.addEventListener("change", async (e) => {
    const chkEl = e.currentTarget;
    const enabled = Boolean(chkEl?.checked);
    try {
      const res = await api("/api/system/startup", {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      if (state.prefs) {
        state.prefs.system = { ...(state.prefs.system || {}), run_on_windows_startup: Boolean(res?.enabled) };
      }
      showBanner(res?.enabled ? "Đã bật tự chạy ngầm khi khởi động Windows (khay hệ thống)." : "Đã tắt tự chạy ngầm khi khởi động Windows.");
    } catch (err) {
      if (chkEl) chkEl.checked = !enabled;
      showBanner(err.message, true);
    }
  });
  document.getElementById("btn-ask-proactive-now")?.addEventListener("click", async () => {
    closeSettingsModal();
    state.proactiveCollapsed = false;
    await pollProactivePrompt(true);
  });
  document.getElementById("btn-trigger-proactive-toast")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang gửi...", async () => {
      try {
        const res = await api("/api/proactive/dispatch-toast?force=true", { method: "POST" });
        showBanner(res.sent ? "Đã gửi Windows Toast 3 nút tương tác!" : "Chưa gửi được Toast.");
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("btn-reset-prefs")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang đặt lại...", async () => {
      try {
        const defaults = await api("/api/preferences/reset", { method: "POST" });
        state.prefs = defaults;
        applyPreferencesToUI(defaults);
        populatePreferencesForm(defaults);
        await reloadCurrentScheduleScope();
        showBanner("Đã khôi phục cài đặt giao diện & quy tắc mặc định (giữ nguyên 100% dữ liệu)!");
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("btn-export-backup")?.addEventListener("click", (e) => withButtonBusy(e.currentTarget, "Đang xuất...", exportBackupJson));
  document.getElementById("btn-auto-backup-now")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lưu...", async () => {
      try {
        const res = await api("/api/backup/auto-now", { method: "POST" });
        await loadAutoBackups();
        const msgEl = document.getElementById("backup-status-msg");
        if (msgEl) msgEl.textContent = `Đã tạo ${res.filename || "bản sao lưu"} (tự xoay vòng tối đa 5 bản).`;
        showBanner("Đã tạo bản sao lưu tự động JSON!");
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );
  const fileInp = document.getElementById("backup-file-input");
  document.getElementById("btn-import-backup")?.addEventListener("click", () => fileInp?.click());
  fileInp?.addEventListener("change", async () => {
    const file = fileInp.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await api("/api/backup/restore", {
        method: "POST",
        body: JSON.stringify(parsed),
      });
      if (res.preferences) {
        state.prefs = res.preferences;
        applyPreferencesToUI(res.preferences);
        populatePreferencesForm(res.preferences);
      }
      await loadAllInitialData();
      const msgEl = document.getElementById("backup-status-msg");
      if (msgEl) msgEl.textContent = `Đã khôi phục an toàn (gộp thêm ${res.total_restored || 0} bản ghi, không xóa dữ liệu cũ).`;
      showBanner(`Khôi phục JSON thành công (+${res.total_restored || 0} bản ghi)!`);
    } catch (err) {
      showBanner(`Lỗi đọc file sao lưu: ${err.message}`, true);
    } finally {
      fileInp.value = "";
    }
  });
  document.getElementById("btn-add-lexicon")?.addEventListener("click", async () => {
    const wInp = document.getElementById("lex-wrong-input");
    const cInp = document.getElementById("lex-correct-input");
    const wrong_phrase = (wInp?.value || "").trim();
    const correct_phrase = (cInp?.value || "").trim();
    if (!wrong_phrase || !correct_phrase) return showBanner("Nhập đủ cụm từ hay nghe nhầm và từ đúng.", true);
    try {
      await api("/api/voice/lexicon", { method: "POST", body: JSON.stringify({ wrong_phrase, correct_phrase }) });
      if (wInp) wInp.value = "";
      if (cInp) cInp.value = "";
      await loadVoiceLexicon();
      showBanner(`Đã học từ điển: "${wrong_phrase}" → "${correct_phrase}"`);
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-vacuum-db")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang tối ưu...", async () => {
      try {
        const res = await api("/api/system/vacuum", { method: "POST" });
        const fmtSz = (b, allowZero = false) => {
          const n = Number(b || 0);
          if (n <= 0 && allowZero) return "0 KB";
          return n >= 1024 * 1024 ? `${(n / (1024 * 1024)).toFixed(2)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
        };
        const msg = `Trước: ${fmtSz(res.db_bytes_before)} → Sau: ${fmtSz(res.db_bytes_after)} (Giảm ${fmtSz(res.saved_bytes, true)} • Toàn vẹn: ${res.integrity_ok ? "OK" : "Lỗi"})`;
        const msgEl = document.getElementById("vacuum-status-msg");
        if (msgEl) msgEl.textContent = msg;
        await loadStorageStats();
        showBanner(`Đã tối ưu bộ nhớ SQLite (${fmtSz(res.db_bytes_before)} → ${fmtSz(res.db_bytes_after)}).`);
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("btn-save-portal-url")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lưu...", async () => {
      const urlVal = (document.getElementById("pref-portal-url")?.value || "").trim() || "https://portal.ut.edu.vn";
      try {
        const updated = await api("/api/preferences", {
          method: "PATCH",
          body: JSON.stringify({ portal: { url: urlVal } }),
        });
        state.prefs = updated;
        populatePreferencesForm(updated);
        showBanner(`Đã lưu link Portal: ${updated?.portal?.url || urlVal}`);
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.querySelectorAll("[data-portal-preset]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const presetUrl = btn.getAttribute("data-portal-preset") || "https://portal.ut.edu.vn";
      setVal("pref-portal-url", presetUrl);
      const pfUrl = document.getElementById("portal-fallback-url");
      if (pfUrl) pfUrl.value = presetUrl;
      const pfLink = document.getElementById("portal-open-tab-link");
      if (pfLink) pfLink.href = presetUrl;
      try {
        const res = await api("/api/portal/config", {
          method: "POST",
          body: JSON.stringify({ portal_url: presetUrl }),
        });
        if (state.prefs) {
          state.prefs.portal = { url: res.portal_url || presetUrl };
        }
        showBanner(`Đã chọn & lưu link Portal: ${res.portal_url || presetUrl}`);
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });
}

async function loadStorageStats() {
  const el = document.getElementById("storage-stats-summary");
  if (!el) return;
  try {
    const s = await api("/api/system/storage");
    const totalB = Number(s?.total_bytes || 0);
    const szStr = totalB >= 1024 * 1024 ? `${(totalB / (1024 * 1024)).toFixed(2)} MB` : `${Math.max(1, Math.round(totalB / 1024))} KB`;
    el.textContent = `Dung lượng DB: ${szStr} (${s?.auto_vacuum_mode || "INCREMENTAL"} • ${s?.freelist_count ?? 0} trang trống)`;
  } catch (_) {
    el.textContent = "Dung lượng DB: chưa đo được.";
  }
}

/* ==================== RULER MARQUEE SELECTION & WORD/EXCEL CLIPBOARD ==================== */
function clearRulerSelection() {
  if (!state.rulerSelection) return;
  state.rulerSelection = null;
  if (state.lastAnalytics) renderTimeAnalytics(state.lastAnalytics);
  else renderRulerSelectionToolbar();
}

function renderRulerSelectionToolbar() {
  const bar = document.getElementById("ruler-selection-toolbar");
  const lbl = document.getElementById("ruler-sel-label");
  if (!bar) return;
  const sel = state.rulerSelection;
  if (!sel) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  const cnt = (sel.blockIndices || []).length;
  const rng = `${minToHHMM(sel.startMin)}–${sel.endMin >= 1440 ? "24:00" : minToHHMM(sel.endMin)}`;
  if (lbl) lbl.textContent = cnt ? `${rng} • ${cnt} mục` : `${rng} • Trống`;
  const hasBlocks = cnt > 0;
  document.getElementById("btn-rsel-edit")?.classList.toggle("hidden", !hasBlocks);
  document.getElementById("btn-rsel-copy")?.classList.toggle("hidden", !hasBlocks);
  document.getElementById("btn-rsel-cut")?.classList.toggle("hidden", !hasBlocks);
  document.getElementById("btn-rsel-del")?.classList.toggle("hidden", !hasBlocks);
  document.getElementById("btn-rsel-paste")?.classList.toggle("hidden", !state.rulerClipboard);
}

function rulerCopySelection() {
  const sel = state.rulerSelection;
  if (!sel?.blockIndices?.length) return showBanner("Chưa chọn block nào để sao chép.", true);
  const blks = sel.blockIndices.map((i) => (state.lastRulerBlocks || [])[i]).filter(Boolean);
  if (!blks.length) return;
  const baseStartMin = Math.min(...blks.map((b) => b.start_min));
  state.rulerClipboard = {
    baseStartMin,
    items: blks.map((b) => {
      const full = b.item_id ? state.scheduleById[b.item_id] : null;
      return {
        title: b.title,
        offsetMin: b.start_min - baseStartMin,
        duration_minutes: Math.max(15, b.end_min - b.start_min),
        item_type: full?.item_type || "task",
        priority: full?.priority || 3,
        goal_id: full?.goal_id || null,
        time_category: full?.time_category || b.category || "",
      };
    }),
  };
  renderRulerSelectionToolbar();
  showBanner(`Đã sao chép ${blks.length} mục (Ctrl+V để dán vào khung giờ đang chọn).`);
}

async function rulerDeleteSelection(fromCut = false) {
  if (isDateLocked(state.selectedDate)) {
    return showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
  }
  const sel = state.rulerSelection;
  if (!sel?.blockIndices?.length) return;
  const blks = sel.blockIndices.map((i) => (state.lastRulerBlocks || [])[i]).filter(Boolean);
  if (!blks.length) return;

  const targetDate = state.selectedDate || getLocalDateStr();
  const deletedItems = [];
  const routineOverrides = [];
  for (const b of blks) {
    if (b.kind === "task" && b.item_id) {
      const prev = state.scheduleById[b.item_id] ? { ...state.scheduleById[b.item_id] } : {
        title: b.title, target_date: targetDate, start_time: b.start_time, end_time: b.end_time,
        duration_minutes: Math.max(15, b.end_min - b.start_min), item_type: "task", priority: 3,
      };
      await api(`/api/scheduler/items/${b.item_id}`, { method: "DELETE" }).catch(() => {});
      deletedItems.push(prev);
    } else if (b.kind === "actual" && b.actual_id) {
      const delRes = await api(`/api/proactive/actual/${b.actual_id}`, { method: "DELETE" }).catch(() => null);
      if (delRes?.previous) {
        pushUndoRecord({
          kind: "actual_create_restore",
          item: delRes.previous,
          label: `Xóa khối Thực tế (${b.start_time}–${b.end_time})`,
        });
      }
      state.rulerSelection = null;
      if (delRes) applyProactiveDayRefresh(delRes);
      else await loadTimeAnalytics();
      if (blks.length === 1) {
        showBanner("Đã xóa khối Thực tế (Ctrl+Z để khôi phục).");
        return;
      }
    } else if (b.kind === "routine" && b.routine_key) {
      const payload = {
        override_date: targetDate,
        routine_key: b.routine_key,
        title: b.title,
        start_time: "00:00",
        end_time: "00:00",
        category: b.category || "routine",
      };
      const res = await api("/api/scheduler/routine-override", { method: "POST", body: JSON.stringify(payload) });
      routineOverrides.push({
        override_date: targetDate,
        routine_key: b.routine_key,
        prior_override: res?.previous_override || null,
        new_override: payload,
      });
    }
  }
  pushUndoRecord({
    kind: "ruler_batch_restore",
    created_ids: [],
    deleted_items: deletedItems,
    routine_overrides: routineOverrides,
    label: `${fromCut ? "Cắt" : "Xóa"} ${blks.length} mục trên trục 24h`,
  });
  state.rulerSelection = null;
  await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
  showBanner(`Đã ${fromCut ? "cắt" : "xóa"} ${blks.length} mục (Ctrl+Z hoàn tác • Ctrl+Y làm lại).`);
}

async function rulerCutSelection() {
  rulerCopySelection();
  if (state.rulerClipboard) {
    await rulerDeleteSelection(true);
  }
}

async function rulerPasteAtSelection() {
  if (isDateLocked(state.selectedDate)) {
    return showBanner("Ngày đã quá 5 ngày nên bị khóa chỉnh sửa (chỉ xem).", true);
  }
  const clip = state.rulerClipboard;
  if (!clip?.items?.length) return showBanner("Bộ nhớ tạm trống — bấm Ctrl+C trước khi dán.", true);
  const targetDate = state.selectedDate || getLocalDateStr();
  const anchorMin = state.rulerSelection ? state.rulerSelection.startMin : 540;
  const createdIds = [];
  const combinedResolved = { routines: [], updated_items: [], created_items: [] };

  try {
    for (const ci of clip.items) {
      const ns = Math.max(0, Math.min(1425, anchorMin + (ci.offsetMin || 0)));
      const ne = Math.min(1440, ns + Math.max(15, ci.duration_minutes || 30));
      const res = await api("/api/scheduler/items", {
        method: "POST",
        body: JSON.stringify({
          title: ci.title,
          target_date: targetDate,
          start_time: minToHHMM(ns),
          end_time: ne >= 1440 ? "23:59" : minToHHMM(ne),
          duration_minutes: Math.max(15, ne - ns),
          item_type: ci.item_type || "task",
          priority: Math.max(1, Math.min(4, Number(ci.priority) || 3)),
          goal_id: ci.goal_id || null,
          time_category: ci.time_category || "",
        }),
      });
      if (res?.id) createdIds.push(res.id);
      if (res?.resolved_changes) {
        combinedResolved.routines.push(...(res.resolved_changes.routines || []));
        combinedResolved.updated_items.push(...(res.resolved_changes.updated_items || []));
        combinedResolved.created_items.push(...(res.resolved_changes.created_items || []));
      }
    }
    if (createdIds.length) {
      pushUndoRecord({
        kind: "ruler_batch_restore",
        created_ids: createdIds,
        deleted_items: [],
        routine_overrides: [],
        resolved_changes: combinedResolved,
        label: `Dán ${createdIds.length} mục lúc ${minToHHMM(anchorMin)}`,
      });
    }
    await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
    showBanner(`Đã dán ${createdIds.length} mục tại ${minToHHMM(anchorMin)} (Ctrl+Z / Ctrl+Y).`);
  } catch (err) {
    showBanner(err.message, true);
  }
}

/* ==================== VOICE MULTI-TASK & FINANCE APPROVAL (ÔKÊ / VỨT) & LEXICON ==================== */
function renderVoiceApprovalBanner(proposal) {
  const box = document.getElementById("voice-approval-banner");
  if (!box) return;
  const items = (proposal?.proposed_items || []).map((it, i) => ({
    ...it,
    _origTitle: it.title,
    _key: i,
  }));
  const finItems = (proposal?.proposed_finance_items || []).map((it, i) => ({
    ...it,
    _key: i,
  }));
  if (!items.length && !finItems.length) {
    state.pendingVoiceApproval = null;
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const todayIso = getLocalDateStr();
  const tmrIso = shiftIsoDate(todayIso, 1);
  const resolvedD = proposal.target_date || tmrIso;
  const dLabel =
    proposal.detected_date_label ||
    (resolvedD === todayIso ? "Hôm nay" : resolvedD === tmrIso ? "Ngày mai" : formatDayMonth(resolvedD));
  state.pendingVoiceApproval = {
    target_date: resolvedD,
    detected_date_label: dLabel,
    confirmation_prompt:
      proposal.confirmation_prompt ||
      "Phát hiện nhiệm vụ hàng ngày của ký chủ. Bạn có chấp nhận đưa hoạt động này vào lịch trình hay không?",
    items,
    finance_items: finItems,
  };
  paintVoiceApprovalBanner();
}

window.setVoiceApprovalDate = (which) => {
  const pend = state.pendingVoiceApproval;
  if (!pend) return;
  const todayIso = getLocalDateStr();
  const nextIso = which === "today" ? todayIso : shiftIsoDate(todayIso, 1);
  pend.target_date = nextIso;
  pend.detected_date_label = which === "today" ? "Hôm nay" : "Ngày mai";
  for (const it of pend.items) it.target_date = nextIso;
  paintVoiceApprovalBanner();
};

function paintVoiceApprovalBanner() {
  const box = document.getElementById("voice-approval-banner");
  const pend = state.pendingVoiceApproval;
  const schedLen = pend?.items?.length || 0;
  const finLen = pend?.finance_items?.length || 0;
  if (!box || !pend || (!schedLen && !finLen)) {
    if (box) {
      box.classList.add("hidden");
      box.innerHTML = "";
    }
    state.pendingVoiceApproval = null;
    return;
  }
  const todayIso = getLocalDateStr();
  const isTodayTarget = pend.target_date === todayIso;
  const allGoals = [
    ...(state.goalsByScope?.week || []).map((g) => ({ ...g, _lbl: `[Tuần] ${g.title}` })),
    ...Object.values(state.goalsById || {})
      .filter((g) => g.scope !== "week")
      .map((g) => ({ ...g, _lbl: g.title })),
  ];
  const totalCount = schedLen + finLen;
  const rowsHtml = (pend.items || [])
    .map((it, idx) => {
      const win = it.start_time ? `${it.start_time}–${it.end_time || ""}` : `Chưa xếp giờ (Sơ đồ lộ trình)`;
      const goalOpts = [
        `<option value="">Không gắn mục tiêu</option>`,
        ...allGoals.map(
          (g) => `<option value="${g.id}" ${Number(it.goal_id) === Number(g.id) ? "selected" : ""}>${esc(g._lbl)}</option>`
        ),
      ].join("");
      return `
        <div class="voice-approval-row" data-va-idx="${idx}">
          <span class="voice-approval-time">${esc(win)}</span>
          <input type="text" class="voice-approval-title-input" id="va-title-${idx}" value="${esc(it.title)}" title="Có thể sửa chính tả trước khi bấm Ôkê — AI sẽ tự học" />
          <select class="voice-approval-goal-sel" id="va-goal-${idx}" title="Mục tiêu liên quan">${goalOpts}</select>
          <div class="voice-approval-actions">
            <button type="button" class="btn btn-success btn-sm" ${totalCount === 1 ? 'data-kbd-confirm="true"' : ""} onclick="approveVoiceProposalItem(${idx})">Ôkê</button>
            <button type="button" class="btn btn-danger btn-sm" onclick="discardVoiceProposalItem(${idx})">Vứt</button>
          </div>
        </div>
      `;
    })
    .join("");

  const finTypeOpts = [
    ["expense_consumption", "Chi tiêu dùng"],
    ["expense_liability", "Chi tiêu sản"],
    ["expense_asset", "Chi mua tài sản"],
    ["income", "Thu nhập"],
    ["transfer", "Chuyển khoản nội bộ"],
    ["borrow", "Đi vay"],
    ["lend", "Cho vay"],
  ];
  const finRowsHtml = (pend.finance_items || [])
    .map((fit, fidx) => {
      const amtText = formatMoneyVnd(fit.amount, false);
      const tgtText = fit.target_account_name ? ` → ${fit.target_account_name}` : "";
      const typeOptions = finTypeOpts
        .map(([val, lbl]) => `<option value="${val}" ${fit.tx_type === val ? "selected" : ""}>${lbl}</option>`)
        .join("");
      return `
        <div class="voice-approval-row" data-vaf-idx="${fidx}">
          <span class="fin-tx-badge fin-badge-fin">${esc(amtText)}</span>
          <select class="voice-approval-goal-sel" id="vaf-type-${fidx}">${typeOptions}</select>
          <input type="text" class="voice-approval-title-input" id="vaf-desc-${fidx}" value="${esc(fit.description || "")}" />
          <span class="muted-xs">${esc(fit.account_name || "Ví")}${esc(tgtText)}</span>
          <div class="voice-approval-actions">
            <button type="button" class="btn btn-success btn-sm" ${totalCount === 1 ? 'data-kbd-confirm="true"' : ""} onclick="approveFinanceProposalItem(${fidx})">Ôkê</button>
            <button type="button" class="btn btn-danger btn-sm" onclick="discardFinanceProposalItem(${fidx})">Vứt</button>
          </div>
        </div>
      `;
    })
    .join("");

  const batchHtml =
    totalCount > 1
      ? `<div class="row-actions" style="margin:0;">
           <button type="button" class="btn btn-success btn-sm" data-kbd-confirm="true" onclick="approveAllVoiceProposals()">Ôkê tất cả (${totalCount})</button>
           <button type="button" class="btn btn-ghost btn-sm" onclick="discardAllVoiceProposals()">Vứt tất cả</button>
         </div>`
      : "";

  const dateBarHtml = schedLen
    ? `<div class="voice-date-bar">
         <span class="voice-date-pill">${svgIcon("calendar", true)} Ngày đích: <strong>${esc(pend.detected_date_label || formatDayMonth(pend.target_date))} (${esc(formatDayMonth(pend.target_date))})</strong></span>
         <div class="row-actions" style="margin:0;">
           <button type="button" class="btn ${isTodayTarget ? "btn-primary" : "btn-ghost"} btn-xs" onclick="setVoiceApprovalDate('today')">Hôm nay</button>
           <button type="button" class="btn ${!isTodayTarget ? "btn-primary" : "btn-ghost"} btn-xs" onclick="setVoiceApprovalDate('tomorrow')">Ngày mai</button>
         </div>
       </div>`
    : "";

  box.classList.remove("hidden");
  box.innerHTML = `
    ${dateBarHtml}
    <div class="voice-approval-list">${rowsHtml}${finRowsHtml}</div>
    <div class="voice-approval-footer">
      <div class="voice-approval-prompt">${esc(pend.confirmation_prompt)}</div>
      ${batchHtml}
    </div>
  `;
}

window.approveFinanceProposalItem = async (fidx) => {
  const pend = state.pendingVoiceApproval;
  const fit = pend?.finance_items?.[fidx];
  if (!fit) return;
  const txType = document.getElementById(`vaf-type-${fidx}`)?.value || fit.tx_type;
  const desc = (document.getElementById(`vaf-desc-${fidx}`)?.value || fit.description || "").trim();
  try {
    const res = await api("/api/finance/transactions", {
      method: "POST",
      body: JSON.stringify({
        tx_type: txType,
        amount: Number(fit.amount),
        account_id: fit.account_id || null,
        target_account_id: fit.target_account_id || null,
        counterparty: fit.counterparty || "",
        description: desc,
        tx_date: fit.tx_date || getLocalDateStr(),
        source: "voice_chat",
      }),
    });
    if (res?.transaction?.id) {
      pushUndoRecord({ kind: "finance_tx_created", id: res.transaction.id, label: desc || fit.tx_label });
    }
    pend.finance_items.splice(fidx, 1);
    paintVoiceApprovalBanner();
    await loadFinanceDashboard();
    notifyFinanceBudgetAlerts(res?.budget_alerts);
    showBanner(`Ôkê! Đã ghi ${formatMoneyVnd(fit.amount, false)} vào sổ Tài chính (Ctrl+Z hoàn tác).`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.discardFinanceProposalItem = (fidx) => {
  const pend = state.pendingVoiceApproval;
  if (!pend?.finance_items?.[fidx]) return;
  const removed = pend.finance_items.splice(fidx, 1)[0];
  paintVoiceApprovalBanner();
  showBanner(`Đã bỏ qua giao dịch "${removed.description || formatMoneyVnd(removed.amount, false)}".`);
};

window.approveVoiceProposalItem = async (idx) => {
  const pend = state.pendingVoiceApproval;
  if (!pend || !pend.items[idx]) return;
  const it = pend.items[idx];
  const editedTitle = (document.getElementById(`va-title-${idx}`)?.value || it.title).trim() || it.title;
  const goalVal = document.getElementById(`va-goal-${idx}`)?.value || "";
  const chosenGoalId = goalVal ? Number(goalVal) : (it.goal_id || null);

  // Auto-learn spelling/phrase correction if user refined the recognized text
  if (it._origTitle && editedTitle !== it._origTitle) {
    api("/api/voice/lexicon", {
      method: "POST",
      body: JSON.stringify({ original_text: it._origTitle, corrected_text: editedTitle }),
    }).catch(() => {});
  }

  try {
    const res = await api("/api/voice/apply", {
      method: "POST",
      body: JSON.stringify({
        items: [
          {
            title: editedTitle,
            target_date: it.target_date || pend.target_date,
            start_time: it.start_time || null,
            end_time: it.end_time || null,
            duration_minutes: Number(it.duration_minutes) || 60,
            item_type: it.item_type || "voice_plan",
            priority: Math.max(1, Math.min(4, Number(it.priority) || 3)),
            goal_id: chosenGoalId,
            notes: it.notes || "",
          },
        ],
      }),
    });
    const saved = res?.saved_items || [];
    const savedIds = saved.map((x) => x.id);
    if (savedIds.length) {
      pushUndoRecord({
        kind: "schedule_created",
        ids: savedIds,
        resolved_changes: saved[0]?.resolved_changes || null,
        shifted_routines: saved.flatMap((x) => x.shifted_routines || []),
        label: editedTitle,
      });
    }
    pend.items.splice(idx, 1);
    paintVoiceApprovalBanner();
    await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
    showBanner(`Ôkê! Đã đưa "${editedTitle}" vào lịch trình (Ctrl+Z để hoàn tác).`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.discardVoiceProposalItem = (idx) => {
  const pend = state.pendingVoiceApproval;
  if (!pend || !pend.items[idx]) return;
  const removed = pend.items.splice(idx, 1)[0];
  paintVoiceApprovalBanner();
  showBanner(`Đã bỏ qua đề xuất "${removed.title}".`);
};

window.approveAllVoiceProposals = async () => {
  const pend = state.pendingVoiceApproval;
  if (!pend || (!pend.items?.length && !pend.finance_items?.length)) return;
  const itemsPayload = (pend.items || []).map((it, idx) => {
    const editedTitle = (document.getElementById(`va-title-${idx}`)?.value || it.title).trim() || it.title;
    const goalVal = document.getElementById(`va-goal-${idx}`)?.value || "";
    if (it._origTitle && editedTitle !== it._origTitle) {
      api("/api/voice/lexicon", {
        method: "POST",
        body: JSON.stringify({ original_text: it._origTitle, corrected_text: editedTitle }),
      }).catch(() => {});
    }
    return {
      title: editedTitle,
      target_date: it.target_date || pend.target_date,
      start_time: it.start_time || null,
      end_time: it.end_time || null,
      duration_minutes: Number(it.duration_minutes) || 60,
      item_type: it.item_type || "voice_plan",
      priority: Math.max(1, Math.min(4, Number(it.priority) || 3)),
      goal_id: goalVal ? Number(goalVal) : (it.goal_id || null),
      notes: it.notes || "",
    };
  });
  const finPayloads = (pend.finance_items || []).map((fit, fidx) => ({
    tx_type: document.getElementById(`vaf-type-${fidx}`)?.value || fit.tx_type,
    amount: Number(fit.amount),
    account_id: fit.account_id || null,
    target_account_id: fit.target_account_id || null,
    counterparty: fit.counterparty || "",
    description: (document.getElementById(`vaf-desc-${fidx}`)?.value || fit.description || "").trim(),
    tx_date: fit.tx_date || getLocalDateStr(),
    source: "voice_chat",
  }));
  try {
    let savedSchedCount = 0;
    if (itemsPayload.length) {
      const res = await api("/api/voice/apply", { method: "POST", body: JSON.stringify({ items: itemsPayload }) });
      const saved = res?.saved_items || [];
      const savedIds = saved.map((x) => x.id);
      savedSchedCount = res?.saved_count || savedIds.length;
      if (savedIds.length) {
        pushUndoRecord({
          kind: "schedule_created",
          ids: savedIds,
          shifted_routines: saved.flatMap((x) => x.shifted_routines || []),
          label: `${savedIds.length} nhiệm vụ giọng nói`,
        });
      }
    }
    let savedFinCount = 0;
    let lastAlerts = [];
    for (const fp of finPayloads) {
      const fRes = await api("/api/finance/transactions", { method: "POST", body: JSON.stringify(fp) });
      if (fRes?.transaction?.id) {
        savedFinCount += 1;
        pushUndoRecord({ kind: "finance_tx_created", id: fRes.transaction.id, label: fp.description || fp.tx_type });
      }
      if (fRes?.budget_alerts?.length) lastAlerts = fRes.budget_alerts;
    }
    state.pendingVoiceApproval = null;
    paintVoiceApprovalBanner();
    await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope(), loadFinanceDashboard()]);
    notifyFinanceBudgetAlerts(lastAlerts);
    showBanner(`Ôkê! Đã lưu ${savedSchedCount} lịch trình & ${savedFinCount} giao dịch tài chính (Ctrl+Z hoàn tác).`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.discardAllVoiceProposals = () => {
  state.pendingVoiceApproval = null;
  paintVoiceApprovalBanner();
  showBanner("Đã vứt toàn bộ đề xuất chờ duyệt.");
};

async function loadVoiceLexicon() {
  const el = document.getElementById("voice-lexicon-list");
  if (!el) return;
  try {
    const data = await api("/api/voice/lexicon");
    const items = data.items || [];
    if (!items.length) {
      el.innerHTML = `<div class="muted-xs">Chưa có từ điển cá nhân — AI sẽ tự học khi bạn sửa chữ nhận sai.</div>`;
      return;
    }
    el.innerHTML = items
      .map(
        (e) =>
          `<div class="editor-row"><span><code>${esc(e.wrong_phrase)}</code> → <strong>${esc(e.correct_phrase)}</strong></span><button type="button" class="btn-icon" onclick="deleteLexiconItem(${e.id})" title="Xóa">${svgIcon("x", true)}</button></div>`
      )
      .join("");
  } catch (_) {}
}

window.deleteLexiconItem = async (id) => {
  await api(`/api/voice/lexicon/${id}`, { method: "DELETE" }).catch(() => {});
  await loadVoiceLexicon();
};

const MOOD_GROUPS_CATALOG = [
  { key: "roi_boi", label: "Rối bời & Mông lung", words: ["Chơi vơi", "Mông lung", "Lửng lơ", "Ngổn ngang", "Bế tắc", "Giằng xé"] },
  { key: "buon", label: "Buồn & Tổn thương", words: ["Hụt hẫng", "Tủi thân", "Chạnh lòng", "Trống rỗng", "Day dứt", "Ngậm ngùi"] },
  { key: "tuc_gian", label: "Tức giận & Khó chịu", words: ["Ấm ức", "Bứt rứt", "Ngột ngạt", "Bức bối", "Phẫn uất", "Hậm hực"] },
  { key: "lo_au", label: "Lo âu & Sợ hãi", words: ["Bất an", "Thấp thỏm", "Hoang mang", "E dè", "Choáng ngợp"] },
  { key: "binh_yen", label: "Bình yên & Tích cực", words: ["Nhẹ nhõm", "Thanh thản", "Lâng lâng", "Mãn nguyện", "Hứng khởi", "Đồng điệu"] },
];
const MOOD_INTENSITY_LIST = ["thoáng qua", "âm ỉ", "trào dâng", "dữ dội"];

/* ==================== PROACTIVE FLOW ASSISTANT (BOTTOM-LEFT CORNER) & DAY/WEEK/MONTH PERF ==================== */
function renderProactiveCornerCard() {
  const card = document.getElementById("proactive-corner-card");
  const mini = document.getElementById("proactive-corner-mini");
  const miniLbl = document.getElementById("proactive-mini-label");
  if (!card || !mini) return;

  const prompt = state.proactivePrompt;
  const cad = state.proactiveCadence || {};
  const enabled = cad.enabled !== false;

  if (!enabled) {
    card.classList.add("hidden");
    mini.classList.add("hidden");
    return;
  }

  const flowBadge = cad.flow_mode === "deep_flow"
    ? `Flow ${cad.in_app_interval_minutes}p`
    : cad.flow_mode === "sleep_quiet"
      ? `Nghỉ ${cad.in_app_interval_minutes}p`
      : cad.flow_mode === "nudge_back"
        ? `Nhắc ${cad.in_app_interval_minutes}p`
        : `${cad.in_app_interval_minutes || 10}p`;

  if (!prompt || state.proactiveCollapsed) {
    card.classList.add("hidden");
    mini.classList.remove("hidden");
    if (miniLbl) {
      if (prompt) {
        miniLbl.textContent = "Thư ký đang hỏi...";
      } else if (state.proactiveStatusNote) {
        miniLbl.textContent = state.proactiveStatusNote;
      } else if (cad.next_prompt_hhmm && cad.last_category) {
        miniLbl.textContent = `Đã ghi nhận ${timeGroupLabel(cad.last_category)} • Hỏi lại lúc ${cad.next_prompt_hhmm}`;
      } else {
        miniLbl.textContent = `Thư ký • ${flowBadge}`;
      }
    }
    return;
  }

  mini.classList.add("hidden");
  card.classList.remove("hidden");

  card.classList.remove("sleep-tier-good", "sleep-tier-ok", "sleep-tier-warn", "sleep-tier-critical");
  if (prompt.type === "sleep_warning" && prompt.severity) {
    card.classList.add(`sleep-tier-${prompt.severity}`);
  }
  const addr = getUserAddressing();
  let bodyHtml = "";
  if (prompt.type === "sleep_warning") {
    bodyHtml = `
      <div class="proactive-corner-msg"><strong>${esc(prompt.title || "Cảnh báo giấc ngủ")}</strong><br/>${esc(prompt.message)}</div>
      <div class="proactive-btn-grid">
        <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitProactiveStatus('sleep')">Ghi nhận bắt đầu Ngủ</button>
        <button type="button" class="btn btn-ghost btn-xs" onclick="dismissProactiveCard()">Đã hiểu, chuẩn bị ngủ</button>
      </div>
    `;
  } else if (prompt.type === "nap_suggestion") {
    const opts = Array.isArray(prompt.options) ? prompt.options : [];
    const selDur = Number(state.proactiveSelectedNapMin || prompt.default_duration || 45);
    const activeOpt = opts.find((o) => Number(o.duration_minutes) === selDur) || opts[0] || prompt.default_slot;
    const slotText = activeOpt ? `${activeOpt.start_time}–${activeOpt.end_time}` : "11:30–14:00";
    const pillsHtml = opts
      .map((o) => {
        const isAct = Number(o.duration_minutes) === Number(activeOpt?.duration_minutes || selDur);
        return `<button type="button" class="btn ${isAct ? "btn-primary" : "btn-secondary"} btn-xs" onclick="selectNapDuration(${Number(o.duration_minutes)})">${Number(o.duration_minutes)}p</button>`;
      })
      .join("");
    bodyHtml = `
      <div class="proactive-corner-msg">
        <strong>${esc(prompt.title || "Đề xuất Ngủ bù trưa")}</strong><br/>
        Đêm qua ngủ ~${esc(String(prompt.last_night_sleep_hours ?? "≤5"))}h. Chèn Ngủ bù khung <strong>${esc(slotText)}</strong> nhé ${esc(addr.full)}?
      </div>
      <div class="proactive-btn-grid" style="margin-bottom:4px;">${pillsHtml}</div>
      <div class="proactive-btn-grid">
        <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitNapSuggestion('accept')">Ôkê</button>
        <button type="button" class="btn btn-ghost btn-xs" onclick="submitNapSuggestion('dismiss')">Vứt</button>
      </div>
    `;
  } else if (prompt.type === "shutdown_sleep") {
    if (state.proactiveShutdownEditMode) {
      bodyHtml = `
        <div class="proactive-corner-msg"><strong>Chỉnh lại giờ ngủ thực tế</strong></div>
        <div style="display:flex;gap:6px;align-items:center;margin-bottom:6px;">
          <input type="time" id="pro-sd-start" value="${esc(prompt.start_time || "00:00")}" style="font-size:0.75rem;padding:3px 6px;flex:1;" />
          <span>–</span>
          <input type="time" id="pro-sd-end" value="${esc(prompt.end_time === "24:00" ? "23:59" : (prompt.end_time || "06:00"))}" style="font-size:0.75rem;padding:3px 6px;flex:1;" />
        </div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitShutdownSleep('adjust')">Lưu giờ ngủ</button>
          <button type="button" class="btn btn-ghost btn-xs" onclick="toggleShutdownSleepEdit(false)">Hủy</button>
        </div>
      `;
    } else {
      bodyHtml = `
        <div class="proactive-corner-msg">${esc(prompt.message)}</div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitShutdownSleep('confirm')">Ôkê</button>
          <button type="button" class="btn btn-secondary btn-xs" onclick="toggleShutdownSleepEdit(true)">Chỉnh lại</button>
        </div>
      `;
    }
  } else if (prompt.type === "status_check") {
    bodyHtml = `
      <div class="proactive-corner-msg">${esc(prompt.message || `Hiện tại ${addr.full} đang làm gì?`)}</div>
      <div class="proactive-btn-grid">
        <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveStatus('sleep')">Đang ngủ</button>
        <button type="button" class="btn btn-primary btn-xs" onclick="submitProactiveStatus('work')">Không rảnh</button>
        <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveStatus('free')">Rảnh</button>
      </div>
      <div style="display:flex;justify-content:flex-end;">
        <button type="button" class="btn btn-ghost btn-xs" onclick="openManualMoodCheckin()">Ghi cảm xúc</button>
      </div>
    `;
  } else if (prompt.type === "idle_gap") {
    const chunks = Array.isArray(prompt.suggested_chunks) ? prompt.suggested_chunks : [];
    const splitHtml = state.proactiveGapSplitMode && chunks.length
      ? `
        <div class="proactive-gap-chunks" id="proactive-gap-chunks">
          ${chunks
            .map(
              (c, idx) => `
              <div class="proactive-chunk-row" data-chunk-idx="${idx}">
                <span>${esc(c.start_time)}–${esc(c.end_time)}</span>
                <select id="pro-chunk-cat-${idx}">
                  <option value="sleep" ${c.category === "sleep" ? "selected" : ""}>Đang ngủ</option>
                  <option value="work" ${c.category === "work" ? "selected" : ""}>Không rảnh</option>
                  <option value="free" ${c.category === "free" ? "selected" : ""}>Rảnh</option>
                </select>
              </div>`
            )
            .join("")}
        </div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitProactiveGapChunks()">Lưu tất cả khung (${chunks.length})</button>
          <button type="button" class="btn btn-ghost btn-xs" onclick="toggleProactiveGapSplit(false)">Gộp lại 1 nhóm</button>
        </div>
      `
      : `
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveGapWhole('sleep')">Đang ngủ</button>
          <button type="button" class="btn btn-primary btn-xs" onclick="submitProactiveGapWhole('work')">Không rảnh</button>
          <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveGapWhole('free')">Rảnh</button>
        </div>
        ${chunks.length > 1 ? `<button type="button" class="btn btn-ghost btn-xs" onclick="toggleProactiveGapSplit(true)">Chia nhiều khung giờ để chọn cùng lúc (${chunks.length} khung)</button>` : ""}
      `;
    bodyHtml = `
      <div class="proactive-corner-msg">${esc(prompt.message)}</div>
      ${splitHtml}
    `;
  } else if (prompt.type === "task_check") {
    if (state.proactivePendingTomorrowTaskId === prompt.task_id) {
      bodyHtml = `
        <div class="proactive-corner-msg">${esc(prompt.follow_up_msg || `Đẩy vào hôm sau nhé ${addr.full}?`)}</div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="confirmPushTaskTomorrow(${prompt.task_id}, true)">Ôkê</button>
          <button type="button" class="btn btn-ghost btn-xs" onclick="confirmPushTaskTomorrow(${prompt.task_id}, false)">Vứt</button>
        </div>
      `;
    } else {
      bodyHtml = `
        <div class="proactive-corner-msg">${esc(prompt.message)}</div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-success btn-xs" onclick="submitProactiveTaskCheck(${prompt.task_id}, 'done')">Làm rồi</button>
          <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveTaskCheck(${prompt.task_id}, 'partial')">Mới làm một phần</button>
          <button type="button" class="btn btn-danger btn-xs" onclick="submitProactiveTaskCheck(${prompt.task_id}, 'not_done')">Chưa làm</button>
        </div>
      `;
    }
  } else if (prompt.type === "summary_reminder") {
    bodyHtml = `
      <div class="proactive-corner-msg">${esc(prompt.message)}</div>
      <div class="proactive-btn-grid">
        <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="openDailySummaryFromProactive('${esc(prompt.target_date || "")}')">Tổng kết ngay (15p)</button>
        <button type="button" class="btn btn-ghost btn-xs" onclick="dismissProactiveCard()">Để lát nữa</button>
      </div>
    `;
  } else if (prompt.type === "expense_checkin") {
    const alreadyLbl = prompt.already_entered_label || `${addr.pronounCap} nhập rồi em ạ`;
    bodyHtml = `
      <div class="proactive-corner-msg">${esc(prompt.message)}</div>
      <div style="margin:6px 0;">
        <input
          type="text"
          id="proactive-expense-input"
          placeholder="${esc(prompt.placeholder || "VD: ăn trưa 45k tiền mặt, gửi xe 5k")}"
          style="width:100%;font-size:12.5px;padding:6px 9px;border-radius:7px;border:1px solid var(--border);background:var(--bg-elevated, #0f172a);color:var(--text);"
          onkeydown="if(event.key==='Enter'){event.preventDefault();submitProactiveExpenseCheckin('submit');}"
        />
      </div>
      <div class="proactive-btn-grid">
        <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitProactiveExpenseCheckin('submit')">Gửi ghi nhận</button>
        <button type="button" class="btn btn-accent btn-xs" onclick="submitProactiveExpenseCheckin('already_entered')">${esc(alreadyLbl)}</button>
        <button type="button" class="btn btn-secondary btn-xs" onclick="submitProactiveExpenseCheckin('no_spend')">Hôm nay không chi</button>
      </div>
    `;
  } else if (prompt.type === "mood_check") {
    const picked = Array.isArray(state.proactiveMoodSelectedWords) ? state.proactiveMoodSelectedWords : [];
    const expKey = state.proactiveMoodExpandedGroup || "";
    const curInt = state.proactiveMoodIntensity || "âm ỉ";

    const groupsHtml = MOOD_GROUPS_CATALOG.map((g) => {
      const cnt = g.words.filter((w) => picked.includes(w)).length;
      const isExp = expKey === g.key;
      return `
        <button type="button" class="mood-group-btn ${isExp ? "is-expanded" : ""} ${cnt ? "has-picked" : ""}" onclick="toggleMoodGroup('${g.key}')">
          <span>${esc(g.label)}</span>
          ${cnt ? `<span class="mood-group-count">${cnt}</span>` : ""}
        </button>
      `;
    }).join("");

    const activeGrp = MOOD_GROUPS_CATALOG.find((g) => g.key === expKey);
    const drawerHtml = activeGrp
      ? `<div class="mood-words-drawer">
           ${activeGrp.words
             .map(
               (w) =>
                 `<button type="button" class="mood-word-btn ${picked.includes(w) ? "is-selected" : ""}" onclick="toggleMoodWord('${esc(w)}')">${esc(w)}</button>`
             )
             .join("")}
         </div>`
      : "";

    const phraseTxt = picked.length === 2 ? `Vừa ${picked[0]} vừa ${picked[1]}` : (picked[0] || "");
    const selectedHtml = picked.length
      ? `
        <div class="mood-selected-bar">
          <span><strong>${esc(phraseTxt)}</strong></span>
          <button type="button" class="btn-link" onclick="clearNuancedMoodSelection()">Bỏ chọn</button>
        </div>
        <div class="mood-intensity-row">
          ${MOOD_INTENSITY_LIST.map(
            (iv) =>
              `<button type="button" class="mood-intensity-btn ${curInt === iv ? "is-active" : ""}" onclick="selectMoodIntensity('${esc(iv)}')">${esc(iv)}</button>`
          ).join("")}
        </div>
        <div class="proactive-btn-grid">
          <button type="button" class="btn btn-primary btn-xs" data-kbd-confirm="true" onclick="submitNuancedProactiveMood()">Ôkê</button>
          <button type="button" class="btn btn-ghost btn-xs" onclick="dismissProactiveCard()">Để sau</button>
        </div>
      `
      : `<div class="muted-xs">Chọn 1 nhóm để xổ từ, có thể ghép chéo tối đa 2 từ.</div>`;

    bodyHtml = `
      <div class="proactive-corner-msg">${esc(prompt.message || `Lúc này ${addr.full} đang cảm thấy thế nào?`)}</div>
      <div class="mood-groups-grid">${groupsHtml}</div>
      ${drawerHtml}
      ${selectedHtml}
    `;
  }

  card.innerHTML = `
    <div class="proactive-corner-head">
      <span class="proactive-corner-title">${svgIcon("sparkles", true)} Thư ký hỏi thăm</span>
      <div style="display:flex;align-items:center;gap:4px;">
        <span class="proactive-cadence-pill" title="Tần suất trong app (Windows Toast giãn gấp đôi)">${esc(flowBadge)}</span>
        <button type="button" class="btn-icon" onclick="collapseProactiveCard()" title="Thu gọn xuống góc dưới trái">${svgIcon("x", true)}</button>
      </div>
    </div>
    ${bodyHtml}
  `;
}

window.collapseProactiveCard = () => {
  state.proactiveCollapsed = true;
  renderProactiveCornerCard();
};

window.dismissProactiveCard = () => {
  state.proactivePrompt = null;
  state.proactivePendingTomorrowTaskId = null;
  renderProactiveCornerCard();
};

window.toggleProactiveGapSplit = (flag) => {
  state.proactiveGapSplitMode = Boolean(flag);
  renderProactiveCornerCard();
};

function applyProactiveDayRefresh(res) {
  if (res?.analytics) renderTimeAnalytics(res.analytics);
  if (res?.performance && state.perfScope === "day") {
    renderPeriodPerformance(res.performance);
  }
  if (res?.timeline) {
    const tl = res.timeline;
    state.scheduleById = {};
    for (const b of tl.timeline || []) {
      if (b.item_id) {
        state.scheduleById[b.item_id] = {
          ...b,
          target_date: tl.date,
          duration_minutes: Math.max(5, (b.end_min || 0) - (b.start_min || 0) || 60),
        };
      }
    }
    for (const u of tl.untimed_tasks || []) {
      state.scheduleById[u.id] = { ...u, item_id: u.id };
    }
    state.lastUntimedItems = tl.untimed_tasks || [];
    if (tl.next_action) renderNextAction(tl.next_action);
    if (tl.conflicts) renderConflicts(tl.conflicts);
    if (tl.overdue_pending) renderOverdueDrawer(tl.overdue_pending);
    if (tl.timeline) renderTimeline(tl.timeline);
    if (tl.untimed_tasks) renderUntimed(tl.untimed_tasks);
  }
  // Background sync for Week/Month summary + History cards (never blocks instant UI re-render)
  loadPeriodPerformance(state.perfScope || "day");
  if ((state.perfScope || "day") === "day") loadAnalyticsHistory();
}

function rescheduleProactivePoll() {
  if (state.proactivePollTimerId) {
    clearInterval(state.proactivePollTimerId);
    state.proactivePollTimerId = null;
  }
  state.proactivePollTimerId = setInterval(() => {
    if (!document.hidden) pollProactivePrompt(false);
  }, 60000);
}

window.selectNapDuration = (dur) => {
  state.proactiveSelectedNapMin = Number(dur || 45);
  renderProactiveCornerCard();
};

window.submitNapSuggestion = async (action) => {
  const p = state.proactivePrompt;
  if (!p) return;
  const opts = Array.isArray(p.options) ? p.options : [];
  const dur = Number(state.proactiveSelectedNapMin || p.default_duration || 45);
  const activeOpt = opts.find((o) => Number(o.duration_minutes) === dur) || opts[0] || p.default_slot;
  try {
    const res = await api("/api/proactive/nap-suggestion", {
      method: "POST",
      body: JSON.stringify({
        action,
        duration_minutes: activeOpt?.duration_minutes || dur,
        start_time: activeOpt?.start_time || null,
        target_date: p.date || state.selectedDate || getLocalDateStr(),
      }),
    });
    state.proactivePrompt = null;
    state.proactiveSelectedNapMin = 45;
    renderProactiveCornerCard();
    if (action === "accept") {
      if (res?.undo_bundle) {
        pushUndoRecord({
          kind: "proactive_bundle",
          bundle: res.undo_bundle,
          label: `Ngủ bù trưa (${activeOpt?.duration_minutes || dur}p)`,
        });
      }
      applyProactiveDayRefresh(res);
      showBanner(`Đã chèn Ngủ bù ${activeOpt?.start_time || ""}–${activeOpt?.end_time || ""} (Ctrl+Z để hoàn tác)`);
    } else {
      showBanner("Đã bỏ qua đề xuất Ngủ bù hôm nay.");
    }
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.toggleShutdownSleepEdit = (flag) => {
  state.proactiveShutdownEditMode = Boolean(flag);
  renderProactiveCornerCard();
};

window.submitShutdownSleep = async (action) => {
  const p = state.proactivePrompt;
  if (!p) return;
  const payload = {
    action,
    target_date: p.date || getLocalDateStr(),
  };
  if (action === "adjust") {
    payload.start_time = document.getElementById("pro-sd-start")?.value || p.start_time;
    payload.end_time = document.getElementById("pro-sd-end")?.value || p.end_time;
  }
  try {
    const res = await api("/api/proactive/shutdown-sleep", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    state.proactiveShutdownEditMode = false;
    if (res?.undo_bundle) {
      pushUndoRecord({
        kind: "proactive_bundle",
        bundle: res.undo_bundle,
        label: "Ghi nhận giấc ngủ lúc tắt máy",
      });
    }
    applyProactiveDayRefresh(res);
    if (res?.nap_suggestion) {
      state.proactivePrompt = res.nap_suggestion;
      state.proactiveSelectedNapMin = res.nap_suggestion.default_duration || 45;
    } else {
      state.proactivePrompt = null;
    }
    renderProactiveCornerCard();
    showBanner(`Đã ghi nhận giấc ngủ thực tế (~${res?.total_sleep_hours ?? "?"}h) • Ctrl+Z`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.submitProactiveStatus = async (category) => {
  try {
    const res = await api("/api/proactive/respond", {
      method: "POST",
      body: JSON.stringify({ category, channel: "in_app" }),
    });
    state.proactiveCadence = res.cadence || state.proactiveCadence;
    state.lastUserActivityAt = Date.now();
    if (res?.undo_bundle) {
      pushUndoRecord({
        kind: "proactive_bundle",
        bundle: res.undo_bundle,
        label: `Thực tế: ${timeGroupLabel(category)}`,
      });
    }
    if (res.needs_split && res.conflict_gap) {
      state.proactivePrompt = { type: "idle_gap", ...res.conflict_gap };
      state.proactiveGapSplitMode = true;
    } else {
      state.proactivePrompt = null;
      state.proactiveGapSplitMode = false;
      state.proactiveCollapsed = false;
      state.proactiveStatusNote = res.status_message || `Đã ghi nhận ${timeGroupLabel(category)}`;
    }
    renderProactiveCornerCard();
    applyProactiveDayRefresh(res);
    rescheduleProactivePoll();
    const pushed = res.plan_conflict?.pushed_tasks || [];
    if (pushed.length) {
      showBanner(`${res.status_message || timeGroupLabel(category)} • Tự đẩy ${pushed.length} việc chưa làm sang khung rảnh sau.`);
    } else {
      showBanner(res.status_message || `Đã ghi nhận: ${timeGroupLabel(category)}`);
    }
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.submitProactiveGapWhole = async (category) => {
  const p = state.proactivePrompt;
  if (!p) return;
  try {
    const res = await api("/api/proactive/resolve-gap", {
      method: "POST",
      body: JSON.stringify({
        target_date: p.date || state.selectedDate || getLocalDateStr(),
        segments: [{ start_time: p.start_time, end_time: p.end_time, category }],
      }),
    });
    if (res?.undo_bundle) {
      pushUndoRecord({
        kind: "proactive_bundle",
        bundle: res.undo_bundle,
        label: `Cập nhật ${p.start_time}–${p.end_time} (${timeGroupLabel(category)})`,
      });
    }
    state.proactivePrompt = null;
    state.proactiveGapSplitMode = false;
    state.proactiveCollapsed = false;
    state.lastUserActivityAt = Date.now();
    state.proactiveCadence = res.cadence || state.proactiveCadence;
    state.proactiveStatusNote = res.status_message || `Đã cập nhật ${p.start_time}–${p.end_time}`;
    renderProactiveCornerCard();
    applyProactiveDayRefresh(res);
    rescheduleProactivePoll();
    showBanner(res.status_message || `Đã cập nhật khoảng ${p.start_time}–${p.end_time} vào nhóm ${timeGroupLabel(category)}.`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.submitProactiveGapChunks = async () => {
  const p = state.proactivePrompt;
  const chunks = Array.isArray(p?.suggested_chunks) ? p.suggested_chunks : [];
  if (!chunks.length) return;
  const segments = chunks.map((c, idx) => ({
    start_time: c.start_time,
    end_time: c.end_time,
    category: document.getElementById(`pro-chunk-cat-${idx}`)?.value || c.category || "free",
  }));
  try {
    const res = await api("/api/proactive/resolve-gap", {
      method: "POST",
      body: JSON.stringify({
        target_date: p.date || state.selectedDate || getLocalDateStr(),
        segments,
      }),
    });
    if (res?.undo_bundle) {
      pushUndoRecord({
        kind: "proactive_bundle",
        bundle: res.undo_bundle,
        label: `Chia khung Thực tế (${segments.length} khung)`,
      });
    }
    state.proactivePrompt = null;
    state.proactiveGapSplitMode = false;
    state.proactiveCollapsed = false;
    state.lastUserActivityAt = Date.now();
    state.proactiveCadence = res.cadence || state.proactiveCadence;
    state.proactiveStatusNote = res.status_message || `Đã lưu ${res.logged_count || segments.length} khung thực tế`;
    renderProactiveCornerCard();
    applyProactiveDayRefresh(res);
    rescheduleProactivePoll();
    showBanner(res.status_message || `Đã lưu đồng loạt ${res.logged_count || segments.length} khung thời gian thực tế!`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.submitProactiveTaskCheck = async (taskId, decision) => {
  try {
    const res = await api("/api/proactive/task-check", {
      method: "POST",
      body: JSON.stringify({ task_id: taskId, decision }),
    });
    if (decision === "not_done" && res.ask_push_tomorrow) {
      state.proactivePendingTomorrowTaskId = taskId;
      if (state.proactivePrompt) {
        state.proactivePrompt.follow_up_msg = `${res.message} ${res.follow_up_question || `Đẩy vào hôm sau nhé ${getUserAddressing().full}?`}`;
      }
      renderProactiveCornerCard();
    } else {
      state.proactivePrompt = null;
      state.proactivePendingTomorrowTaskId = null;
      renderProactiveCornerCard();
    }
    await Promise.all([loadGoalsContext(), reloadCurrentScheduleScope()]);
    showBanner(res.message || "Đã cập nhật trạng thái công việc.");
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.confirmPushTaskTomorrow = async (taskId, accept) => {
  state.proactivePendingTomorrowTaskId = null;
  state.proactivePrompt = null;
  renderProactiveCornerCard();
  if (!accept) {
    showBanner("Đã giữ nguyên việc trong ngày hôm nay.");
    return;
  }
  try {
    const res = await api(`/api/proactive/task-push-tomorrow/${taskId}`, { method: "POST" });
    pushUndoRecord({
      kind: "schedule_patch",
      id: taskId,
      patch: { target_date: res.old_date },
      redo_patch: { target_date: res.new_date },
      label: "Đẩy việc sang ngày mai",
    });
    await reloadCurrentScheduleScope();
    showBanner(`${res.message} (Ctrl+Z để hoàn tác)`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.openDailySummaryFromProactive = async (targetDate) => {
  state.proactivePrompt = null;
  renderProactiveCornerCard();
  if (targetDate && targetDate !== state.selectedDate) {
    await window.selectAnalyticsHistoryDate(targetDate);
  }
  await generateAndShowDailySummary();
};

window.submitProactiveExpenseCheckin = async (decision = "submit") => {
  const p = state.proactivePrompt;
  const inputEl = document.getElementById("proactive-expense-input");
  const textVal = (inputEl?.value || "").trim();
  if (decision === "submit" && !textVal) {
    showBanner("Hãy nhập khoản chi (vd: ăn trưa 45k tiền mặt, gửi xe 5k) hoặc bấm «Hôm nay không chi».", true);
    inputEl?.focus();
    return;
  }
  try {
    const res = await api("/api/proactive/expense-checkin", {
      method: "POST",
      body: JSON.stringify({
        decision,
        text: textVal,
        target_date: p?.target_date || state.selectedDate || getLocalDateStr(),
        channel: "in_app",
      }),
    });
    if (res?.ok === false) {
      showBanner(res.status_message || "Chưa nhận diện được khoản chi.", true);
      return;
    }
    state.proactivePrompt = null;
    state.proactiveStatusNote = res?.status_message || "Đã ghi nhận chi tiêu hôm nay.";
    renderProactiveCornerCard();
    if (typeof loadFinanceDashboard === "function") {
      await loadFinanceDashboard().catch(() => {});
    }
    if (res?.status_message) showBanner(res.status_message);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.openManualMoodCheckin = () => {
  const addr = getUserAddressing();
  state.proactiveMoodExpandedGroup = null;
  state.proactiveMoodSelectedWords = [];
  state.proactiveMoodIntensity = "âm ỉ";
  state.proactiveCollapsed = false;
  state.proactivePrompt = {
    type: "mood_check",
    message: `Lúc này ${addr.full} đang cảm thấy thế nào?`,
  };
  renderProactiveCornerCard();
};

window.toggleMoodGroup = (groupKey) => {
  state.proactiveMoodExpandedGroup = state.proactiveMoodExpandedGroup === groupKey ? null : groupKey;
  renderProactiveCornerCard();
};

window.toggleMoodWord = (word) => {
  const cur = Array.isArray(state.proactiveMoodSelectedWords) ? [...state.proactiveMoodSelectedWords] : [];
  const idx = cur.indexOf(word);
  if (idx >= 0) {
    cur.splice(idx, 1);
  } else if (cur.length < 2) {
    cur.push(word);
  } else {
    cur[0] = cur[1];
    cur[1] = word;
  }
  state.proactiveMoodSelectedWords = cur;
  renderProactiveCornerCard();
};

window.selectMoodIntensity = (val) => {
  state.proactiveMoodIntensity = val;
  renderProactiveCornerCard();
};

window.clearNuancedMoodSelection = () => {
  state.proactiveMoodSelectedWords = [];
  renderProactiveCornerCard();
};

window.submitNuancedProactiveMood = async () => {
  const words = Array.isArray(state.proactiveMoodSelectedWords) ? state.proactiveMoodSelectedWords : [];
  if (!words.length) return;
  const intensity = state.proactiveMoodIntensity || "âm ỉ";
  try {
    const res = await api("/api/proactive/mood", {
      method: "POST",
      body: JSON.stringify({ words, intensity }),
    });
    state.proactivePrompt = null;
    state.proactiveMoodExpandedGroup = null;
    state.proactiveMoodSelectedWords = [];
    state.proactiveMoodIntensity = "âm ỉ";
    renderProactiveCornerCard();
    showBanner(`Đã lưu cảm xúc: ${res.phrase || res.label_vi} (${res.intensity || intensity})`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.submitProactiveMood = async (moodLabel) => {
  const note = document.getElementById("pro-mood-note")?.value?.trim() || "";
  try {
    const res = await api("/api/proactive/mood", {
      method: "POST",
      body: JSON.stringify({ mood_label: moodLabel, note }),
    });
    state.proactivePrompt = null;
    renderProactiveCornerCard();
    showBanner(`Đã lưu trạng thái cảm xúc: ${res.label_vi || moodLabel}`);
  } catch (err) {
    showBanner(err.message, true);
  }
};

/* ==================== TAB 3: MINIMALIST DAILY NOTES ==================== */
async function loadDailyNotes() {
  const listEl = document.getElementById("quick-notes-list");
  if (!listEl) return;
  const todayBadge = document.getElementById("quick-note-today-badge");
  if (todayBadge) todayBadge.textContent = formatDayMonth(getLocalDateStr());
  const fd = state.dailyNoteFilterDate || "";
  const url = fd ? `/api/journal/daily-notes?note_date=${encodeURIComponent(fd)}` : "/api/journal/daily-notes";
  try {
    const res = await api(url);
    state.dailyNotes = res.items || [];
    state.dailyNotesGrouped = res.grouped || [];
    renderDailyNotes();
  } catch (_) {}
}

function renderDailyNotes() {
  const listEl = document.getElementById("quick-notes-list");
  if (!listEl) return;
  const qFold = foldVn((state.dailyNoteSearchQuery || "").trim());
  const groups = (state.dailyNotesGrouped || [])
    .map((grp) => {
      if (!qFold) return grp;
      const filtered = (grp.notes || []).filter((n) => foldVn(`${grp.note_date} ${n.content}`).includes(qFold));
      return filtered.length ? { ...grp, notes: filtered } : null;
    })
    .filter(Boolean);
  if (!groups.length) {
    listEl.innerHTML = qFold
      ? `<div class="empty-state">Không tìm thấy ghi chú khớp "${esc(state.dailyNoteSearchQuery)}".</div>`
      : `<div class="empty-state">Chưa có ghi chú nào.</div>`;
    return;
  }
  listEl.innerHTML = groups
    .map((grp) => {
      const dateLbl = formatDayMonth(grp.note_date);
      const itemsHtml = (grp.notes || [])
        .map((n) => {
          const hm = (n.created_at || "").slice(11, 16) || "";
          return `
            <div class="quick-note-item" tabindex="0" data-note-id="${n.id}">
              <div class="quick-note-content">${esc(n.content)}</div>
              <div class="quick-note-meta">
                <span class="muted-xs">${esc(dateLbl)}${hm ? ` • ${esc(hm)}` : ""}</span>
                <div class="quick-note-actions">
                  <button type="button" class="btn-icon" onclick="editQuickDailyNote(${n.id})" title="Sửa ghi chú">${svgIcon("edit", true)}</button>
                  <button type="button" class="btn-icon" onclick="deleteQuickDailyNote(${n.id}, this)" title="Xóa ghi chú">${svgIcon("x", true)}</button>
                </div>
              </div>
            </div>
          `;
        })
        .join("");
      return `
        <div class="quick-note-date-group">
          <div class="quick-note-date-head">${esc(dateLbl)}</div>
          ${itemsHtml}
        </div>
      `;
    })
    .join("");
}

async function saveQuickDailyNote() {
  const inp = document.getElementById("quick-note-input");
  const btn = document.getElementById("btn-save-quick-note");
  if (!inp) return;
  const content = (inp.value || "").trim();
  if (!content) return;
  await withButtonBusy(btn, "Đang lưu...", async () => {
    try {
      const fd = state.dailyNoteFilterDate || getLocalDateStr();
      const res = await api("/api/journal/daily-notes", {
        method: "POST",
        body: JSON.stringify({ content, note_date: fd }),
      });
      const noteObj = res?.note || res;
      if (noteObj?.id) {
        pushUndoRecord({ kind: "daily_note_created", id: noteObj.id, label: content.slice(0, 40) });
      }
      inp.value = "";
      await loadDailyNotes();
      renderNotePlanSuggestion(res?.plan_suggestion || null);
      showBanner(`Đã lưu ghi chú ngày ${formatDayMonth(fd)} (Ctrl+Z hoàn tác)`);
    } catch (err) {
      showBanner(err.message, true);
    }
  });
}

function renderNotePlanSuggestion(sug) {
  const box = document.getElementById("note-plan-suggestion-card");
  if (!box) return;
  if (!sug || !sug.detected) {
    state.pendingNotePlanSuggestion = null;
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  state.pendingNotePlanSuggestion = sug;
  box.classList.remove("hidden");
  box.innerHTML = `
    <div><strong>Gợi ý sang Kế hoạch (${esc(sug.scope_label || "Tuần này")}):</strong> ${esc(sug.message || sug.title)}</div>
    <div class="row-actions" style="margin:0;">
      <button type="button" class="btn btn-success btn-xs" onclick="acceptNotePlanSuggestion()">Ôkê — Đưa vào Kế hoạch</button>
      <button type="button" class="btn btn-ghost btn-xs" onclick="dismissNotePlanSuggestion()">Vứt</button>
    </div>
  `;
}

window.acceptNotePlanSuggestion = async () => {
  const sug = state.pendingNotePlanSuggestion;
  if (!sug) return;
  try {
    await api("/api/plans/from-note", {
      method: "POST",
      body: JSON.stringify({
        note_id: sug.note_id || null,
        title: sug.title,
        scope: sug.scope || "week",
        steps: sug.steps || [],
        push_timed_steps: true,
      }),
    });
    renderNotePlanSuggestion(null);
    await Promise.all([loadPlansTree(), loadGoalsContext(), reloadCurrentScheduleScope()]);
    showBanner("Đã chuyển ghi chú thành Kế hoạch (liên thông sang Lịch trình & Hiệu suất)!");
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.dismissNotePlanSuggestion = () => {
  renderNotePlanSuggestion(null);
};

window.editQuickDailyNote = (noteId) => {
  const found = (state.dailyNotes || []).find((n) => Number(n.id) === Number(noteId));
  if (!found) return;
  openQuickEditModal({
    type: "daily_note",
    id: found.id,
    note_date: found.note_date,
    content: found.content || "",
  });
};

window.deleteQuickDailyNote = (noteId, btnEl) => {
  const found = (state.dailyNotes || []).find((n) => Number(n.id) === Number(noteId));
  requestConfirmDelete(btnEl, async () => {
    const res = await api(`/api/journal/daily-notes/${noteId}`, { method: "DELETE" });
    const backup = res?.deleted || found;
    if (backup) {
      pushUndoRecord({ kind: "daily_note_deleted", item: backup, label: (backup.content || "").slice(0, 40) });
    }
    await loadDailyNotes();
    showBanner("Đã xóa ghi chú (Ctrl+Z hoàn tác).");
  });
};

function setupQuickNotesHandlers() {
  document.getElementById("btn-save-quick-note")?.addEventListener("click", saveQuickDailyNote);
  document.getElementById("quick-note-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      saveQuickDailyNote();
    }
  });
  const searchInp = document.getElementById("quick-note-search");
  searchInp?.addEventListener("input", () => {
    state.dailyNoteSearchQuery = searchInp.value || "";
    renderDailyNotes();
  });
  const filterInp = document.getElementById("quick-note-filter-date");
  const clearBtn = document.getElementById("btn-clear-note-filter");
  filterInp?.addEventListener("change", async () => {
    state.dailyNoteFilterDate = filterInp.value || "";
    clearBtn?.classList.toggle("hidden", !state.dailyNoteFilterDate);
    await loadDailyNotes();
  });
  clearBtn?.addEventListener("click", async () => {
    state.dailyNoteFilterDate = "";
    state.dailyNoteSearchQuery = "";
    if (filterInp) filterInp.value = "";
    if (searchInp) searchInp.value = "";
    clearBtn.classList.add("hidden");
    await loadDailyNotes();
  });
}

/* ==================== APP-WIDE ARROW KEY & ENTER NAVIGATION ==================== */
function _isElemVisible(el) {
  if (!el || !el.isConnected) return false;
  if (el.disabled || el.closest(".hidden")) return false;
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
}

function _getKeyboardNavScope() {
  const delPop = document.getElementById("delete-confirm-popover");
  if (delPop && !delPop.classList.contains("hidden")) return delPop;
  const conflictM = document.getElementById("conflict-confirm-modal");
  if (conflictM && !conflictM.classList.contains("hidden")) return conflictM;

  const modalIds = ["quick-edit-modal", "finance-quick-modal", "settings-modal", "goals-modal", "summary-modal", "pin-lock-screen"];
  for (const id of modalIds) {
    const m = document.getElementById(id);
    if (m && !m.classList.contains("hidden")) return m;
  }
  return document;
}

function _collectNavItems(scope) {
  const selector = [
    "button",
    ".main-nav-tab",
    ".scope-tab",
    ".scope-btn",
    ".perf-scope-tab",
    ".settings-tab",
    ".tl-item[tabindex]",
    ".editor-row[tabindex]",
    ".zigzag-node[tabindex]",
    ".quick-note-item[tabindex]",
    ".fin-acc-row[tabindex]",
    ".fin-debt-row[tabindex]",
    ".fin-tx-row[tabindex]",
    ".mood-group-btn",
    ".mood-word-btn",
    ".mood-intensity-btn",
  ].join(",");

  const seen = new Set();
  const list = [];
  if (scope === document) {
    const roots = [
      document.getElementById("proactive-corner-card"),
      document.getElementById("voice-approval-banner"),
      document.querySelector(".topbar"),
      document.getElementById("main-view-tabs"),
      document.querySelector(".main-tab-pane.active"),
      document.getElementById("proactive-corner-mini"),
    ].filter((r) => r && !r.classList.contains("hidden"));
    for (const root of roots) {
      root.querySelectorAll(selector).forEach((el) => {
        if (!seen.has(el) && _isElemVisible(el)) {
          seen.add(el);
          list.push(el);
        }
      });
    }
  } else {
    scope.querySelectorAll(selector).forEach((el) => {
      if (!seen.has(el) && _isElemVisible(el)) {
        seen.add(el);
        list.push(el);
      }
    });
  }
  return list;
}

function _moveArrowFocus(dirKey) {
  const scope = _getKeyboardNavScope();
  const items = _collectNavItems(scope);
  if (!items.length) return false;

  document.body.classList.add("kbd-nav-active");
  const active = document.activeElement;
  if (!active || !items.includes(active)) {
    const first = dirKey === "ArrowUp" || dirKey === "ArrowLeft" ? items[items.length - 1] : items[0];
    first.focus();
    first.scrollIntoView({ block: "nearest", inline: "nearest" });
    return true;
  }

  const cur = active.getBoundingClientRect();
  const cx = cur.left + cur.width / 2;
  const cy = cur.top + cur.height / 2;

  let best = null;
  let bestScore = Infinity;

  for (const el of items) {
    if (el === active) continue;
    const r = el.getBoundingClientRect();
    const ex = r.left + r.width / 2;
    const ey = r.top + r.height / 2;
    const dx = ex - cx;
    const dy = ey - cy;

    let valid = false;
    let primary = 0;
    let cross = 0;
    if (dirKey === "ArrowRight") {
      valid = dx > 4;
      primary = dx;
      cross = Math.abs(dy);
    } else if (dirKey === "ArrowLeft") {
      valid = dx < -4;
      primary = -dx;
      cross = Math.abs(dy);
    } else if (dirKey === "ArrowDown") {
      valid = dy > 4;
      primary = dy;
      cross = Math.abs(dx);
    } else if (dirKey === "ArrowUp") {
      valid = dy < -4;
      primary = -dy;
      cross = Math.abs(dx);
    }
    if (!valid) continue;

    const weight = (dirKey === "ArrowLeft" || dirKey === "ArrowRight") ? 3.5 : 2.5;
    const score = primary + cross * weight;
    if (score < bestScore) {
      bestScore = score;
      best = el;
    }
  }

  if (!best) {
    const idx = items.indexOf(active);
    const step = (dirKey === "ArrowUp" || dirKey === "ArrowLeft") ? -1 : 1;
    best = items[(idx + step + items.length) % items.length];
  }

  if (best) {
    best.focus();
    best.scrollIntoView({ block: "nearest", inline: "nearest" });
    return true;
  }
  return false;
}

function _activateFocusedOrConfirm() {
  const scope = _getKeyboardNavScope();
  const active = document.activeElement;
  if (active && scope.contains(active) && _isElemVisible(active)) {
    if (active.tagName === "BUTTON" || active.classList.contains("mood-group-btn") || active.classList.contains("mood-word-btn") || active.classList.contains("mood-intensity-btn")) {
      active.click();
      return true;
    }
    if (active.classList.contains("zigzag-node")) {
      const edBtn = active.querySelector(".zigzag-node-edit");
      if (edBtn) edBtn.click();
      else active.click();
      return true;
    }
    if (active.classList.contains("tl-item") || active.classList.contains("editor-row")) {
      const actBtn = active.querySelector(".check-btn, .tl-btn-edit-text, button");
      if (actBtn) actBtn.click();
      else active.click();
      return true;
    }
  }

  const prioritySelectors = [
    "#delete-confirm-popover:not(.hidden) [data-kbd-confirm='true']",
    "#conflict-confirm-modal:not(.hidden) [data-kbd-confirm='true']",
    "#portal-approval-banner:not(.hidden) [data-kbd-confirm='true']",
    "#voice-approval-banner:not(.hidden) [data-kbd-confirm='true']",
    "#proactive-corner-card:not(.hidden) [data-kbd-confirm='true']",
    ".overlay:not(.hidden) [data-kbd-confirm='true']",
  ];
  for (const sel of prioritySelectors) {
    const btn = document.querySelector(sel);
    if (btn && _isElemVisible(btn)) {
      btn.click();
      return true;
    }
  }
  return false;
}

function setupKeyboardNavigation() {
  window.addEventListener("pointerdown", () => {
    document.body.classList.remove("kbd-nav-active");
  }, { passive: true });
}

window.onNativeToastAction = async (ev) => {
  if (!ev || typeof ev !== "object") return;
  const seq = Number(ev.seq || 0);
  if (seq && seq <= (state.lastToastEventSeq || 0)) return;
  if (seq) state.lastToastEventSeq = seq;

  state.proactivePrompt = null;
  state.proactiveGapSplitMode = false;
  if (ev.status_message) {
    state.proactiveStatusNote = ev.status_message;
  } else if (ev.category) {
    state.proactiveStatusNote = `Đã ghi nhận ${timeGroupLabel(ev.category)}`;
  }
  renderProactiveCornerCard();
  rescheduleProactivePoll();
  try {
    await Promise.all([
      loadTimeline(),
      loadPeriodPerformance(state.perfScope || "day"),
      (state.perfScope || "day") === "day" ? loadAnalyticsHistory() : Promise.resolve(),
      ev.action === "expense_checkin" && typeof loadFinanceDashboard === "function"
        ? loadFinanceDashboard()
        : Promise.resolve(),
    ]);
  } catch (_) {}
  if (ev.status_message) showBanner(ev.status_message);
  if (ev.open_summary && !document.hidden && typeof window.openDailySummaryFromProactive === "function") {
    window.openDailySummaryFromProactive(ev.target_date || "");
  }
};

async function pollProactivePrompt(forceStatus = false) {
  try {
    const idleSec = Math.max(0, Math.floor((Date.now() - (state.lastUserActivityAt || Date.now())) / 1000));
    const url = `/api/proactive/poll?client_idle_seconds=${idleSec}${forceStatus ? "&force_status=true" : ""}`;
    const res = await api(url);
    if (res.toast_event_seq && res.toast_event_seq > (state.lastToastEventSeq || 0) && res.last_toast_event) {
      await window.onNativeToastAction(res.last_toast_event);
    }
    state.proactiveCadence = res.cadence || state.proactiveCadence;
    const nextIso = res.next_prompt_at || res.next_inapp_prompt_at || res.cadence?.next_prompt_at;
    const nextMs = nextIso ? Date.parse(nextIso) : NaN;
    const workLocked = !forceStatus && res.cadence?.last_category === "work" && Number.isFinite(nextMs) && Date.now() < nextMs;
    if (!workLocked && res.should_prompt && res.prompt) {
      state.proactivePrompt = res.prompt;
      if (forceStatus) state.proactiveCollapsed = false;
    } else {
      state.proactivePrompt = null;
      if (res.cadence?.next_prompt_hhmm && res.cadence?.last_category) {
        state.proactiveStatusNote = `Đã ghi nhận ${timeGroupLabel(res.cadence.last_category)} • Hỏi lại lúc ${res.cadence.next_prompt_hhmm}`;
      }
    }
    renderProactiveCornerCard();
  } catch (_) {}
}

function setupProactiveAssistant() {
  document.querySelectorAll("#perf-scope-tabs .perf-scope-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sc = btn.dataset.pscope || "day";
      loadPeriodPerformance(sc);
      if (sc === "day") loadAnalyticsHistory();
    });
  });

  document.getElementById("proactive-corner-mini")?.addEventListener("click", async () => {
    state.proactiveCollapsed = false;
    await pollProactivePrompt(true);
  });

  const markActivity = () => {
    state.lastUserActivityAt = Date.now();
  };
  ["pointerdown", "keydown", "mousemove"].forEach((ev) => {
    window.addEventListener(ev, markActivity, { passive: true });
  });

  // Single Source of Truth polling (1 clean timer only, never duplicates)
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) pollProactivePrompt(false);
  });
  setTimeout(() => pollProactivePrompt(false), 1800);
  rescheduleProactivePoll();
}

document.addEventListener("DOMContentLoaded", async () => {
  setupModalsAndAuth();
  setupWelcomeHandlers();
  setupGoalsHandlers();
  setup888AnalyticsHandlers();
  setupTimelineHandlers();
  setupQuickActionBar();
  setupKnowledgeReviewHandlers();
  setupGeminiHandlers();
  setupQuickNotesHandlers();
  setupRightClickContextMenu();
  setupPhase2Enhancements();
  setupPreferencesHandlers();
  setupFinanceHandlers();
  setupPlansHandlers();
  setupPortalSyncHandlers();
  setupOfficeTooltips();
  setupProactiveAssistant();
  setupKeyboardNavigation();

  document.getElementById("btn-conflict-allow-override")?.addEventListener("click", window.confirmFlexibleRoutineOverride);
  document.getElementById("btn-conflict-use-free")?.addEventListener("click", window.applySuggestedFreeSlot);
  document.getElementById("btn-conflict-cancel")?.addEventListener("click", closeConflictModal);
  document.getElementById("btn-conflict-close")?.addEventListener("click", closeConflictModal);
  const conflictBackdrop = document.getElementById("conflict-confirm-modal");
  conflictBackdrop?.addEventListener("click", (e) => {
    if (e.target === conflictBackdrop) closeConflictModal();
  });

  document.getElementById("btn-confirm-delete-yes").addEventListener("click", async () => {
    const fn = state.pendingDeleteFn;
    closeDeletePopover();
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    if (fn) {
      try {
        await fn();
      } catch (err) {
        showBanner(err.message, true);
      }
    }
  });
  document.getElementById("btn-confirm-delete-no").addEventListener("click", closeDeletePopover);
  document.addEventListener("click", (e) => {
    const pop = document.getElementById("delete-confirm-popover");
    if (!pop || pop.classList.contains("hidden")) return;
    if (pop.contains(e.target) || e.target.closest?.("[onclick*='delete'],[onclick*='removeDraft']")) return;
    closeDeletePopover();
  });
  window.addEventListener(
    "wheel",
    (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const delta = e.deltaY < 0 ? 5 : -5;
        applyUiZoom((state.uiZoomPct || 100) + delta, {
          persist: true,
          showBadge: true,
          clientX: e.clientX,
          clientY: e.clientY,
        });
        return;
      }
      // Smooth camera panning when zoomed > 100% and wheel isn't inside an independently scrollable list
      const cam = state.cameraZoom;
      if (cam && cam.scale > 1) {
        const innerScroll = e.target.closest?.(".ruler-scroll-wrap, .analytics-history-list, .zigzag-roadmap-container, .capture-results-list, .knowledge-review-output, .modal-card");
        if (!innerScroll) {
          e.preventDefault();
          const cPos = _clampCameraTranslation(cam.scale, cam.tx - (e.deltaX || 0), cam.ty - (e.deltaY || 0));
          cam.tx = cPos.tx;
          cam.ty = cPos.ty;
          applyCameraTransform();
        }
      }
    },
    { passive: false }
  );

  // Middle-mouse drag or Space+drag panning inside zoomed Camera Viewport
  (() => {
    const vp = document.getElementById("camera-viewport");
    if (!vp) return;
    let panActive = false;
    let panStartX = 0;
    let panStartY = 0;
    let panInitTx = 0;
    let panInitTy = 0;
    vp.addEventListener("pointerdown", (e) => {
      const isMid = e.button === 1;
      const isSpaceDrag = e.button === 0 && state.spacePanning;
      if ((isMid || isSpaceDrag) && (state.cameraZoom?.scale || 1) > 1) {
        e.preventDefault();
        panActive = true;
        panStartX = e.clientX;
        panStartY = e.clientY;
        panInitTx = state.cameraZoom.tx || 0;
        panInitTy = state.cameraZoom.ty || 0;
        vp.classList.add("is-panning");
      }
    });
    window.addEventListener("pointermove", (e) => {
      if (!panActive) return;
      const cPos = _clampCameraTranslation(
        state.cameraZoom.scale,
        panInitTx + (e.clientX - panStartX),
        panInitTy + (e.clientY - panStartY)
      );
      state.cameraZoom.tx = cPos.tx;
      state.cameraZoom.ty = cPos.ty;
      applyCameraTransform();
    });
    window.addEventListener("pointerup", () => {
      if (panActive) {
        panActive = false;
        vp.classList.remove("is-panning");
      }
    });
    window.addEventListener("keydown", (e) => {
      if (e.code === "Space" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "")) {
        state.spacePanning = true;
      }
    });
    window.addEventListener("keyup", (e) => {
      if (e.code === "Space") state.spacePanning = false;
    });
  })();

  document.addEventListener("keydown", async (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      if (e.key === "=" || e.key === "+") {
        e.preventDefault();
        applyUiZoom((state.uiZoomPct || 100) + 5, { persist: true, showBadge: true });
        return;
      }
      if (e.key === "-" || e.key === "_") {
        e.preventDefault();
        applyUiZoom((state.uiZoomPct || 100) - 5, { persist: true, showBadge: true });
        return;
      }
      if (e.key === "0") {
        e.preventDefault();
        applyUiZoom(100, { persist: true, showBadge: true });
        return;
      }
    }
    if (e.key === "Escape") {
      hideOfficeTooltip();
      closeDeletePopover();
      closeContextMenu();
      closeQuickEditModal();
      closeFinanceQuickModal();
      closeFinanceEditModal();
      closeFinanceReportModal();
      closePortalFallbackModal();
      closeCommandPalette();
      closeConflictModal();
      closeSettingsModal();
      closeGoalsModal();
      closeSummaryModal();
      clearRulerSelection();
      document.getElementById("custom-cal-popover")?.classList.add("hidden");
      const proCard = document.getElementById("proactive-corner-card");
      if (proCard && !proCard.classList.contains("hidden")) {
        window.collapseProactiveCard?.();
      }
      return;
    }

    const kLow = e.key.toLowerCase();
    const active = document.activeElement;
    const isTyping =
      active &&
      (active.tagName === "TEXTAREA" || active.tagName === "INPUT" || active.tagName === "SELECT" || active.isContentEditable);
    const isCmdOpen = !document.getElementById("cmd-palette-modal")?.classList.contains("hidden");
    const hasNativeTextSel = Boolean(window.getSelection && window.getSelection().toString().trim());

    // Microsoft Office Standard Shortcuts
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
      if (kLow === "f") {
        e.preventDefault();
        if (isCmdOpen) closeCommandPalette();
        else openCommandPalette();
        return;
      }
      if (kLow === "1") { e.preventDefault(); switchMainTab("schedule"); return; }
      if (kLow === "2") { e.preventDefault(); switchMainTab("analytics"); return; }
      if (kLow === "3") { e.preventDefault(); switchMainTab("ai"); return; }
      if (kLow === "4") { e.preventDefault(); switchMainTab("finance"); return; }
      if (kLow === "5") { e.preventDefault(); switchMainTab("plans"); return; }
      if (kLow === "n") {
        e.preventDefault();
        triggerContextNewAction();
        return;
      }
      if (kLow === "s") {
        e.preventDefault();
        await triggerContextSaveAction();
        return;
      }
    }

    if (e.key === "F5" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      await triggerContextRefreshAction();
      return;
    }

    if (!isTyping && !isCmdOpen && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) {
        if (_moveArrowFocus(e.key)) {
          e.preventDefault();
          return;
        }
      }
      if (e.key === "Enter" && !e.shiftKey) {
        if (_activateFocusedOrConfirm()) {
          e.preventDefault();
          return;
        }
      }
    }
    const isAnalyticsActive = Boolean(document.querySelector('[data-tab-panel="analytics"].active'));

    if (!isTyping && !e.altKey) {
      if (isAnalyticsActive) {
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "c" && state.rulerSelection && !hasNativeTextSel) {
          e.preventDefault();
          rulerCopySelection();
          return;
        }
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "x" && state.rulerSelection && !hasNativeTextSel) {
          e.preventDefault();
          await rulerCutSelection();
          return;
        }
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "v" && state.rulerClipboard) {
          e.preventDefault();
          await rulerPasteAtSelection();
          return;
        }
        if (!e.ctrlKey && !e.metaKey && (e.key === "Delete" || e.key === "Backspace") && state.rulerSelection?.blockIndices?.length) {
          e.preventDefault();
          await rulerDeleteSelection();
          return;
        }
      }

      // Context Copy/Cut/Paste & Delete on focused cards (Schedule item / Note / Finance Tx)
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "c" && !hasNativeTextSel) {
        const tlEl = active?.closest?.(".tl-item[data-ctx-type='schedule']");
        if (tlEl) {
          const item = state.scheduleById[Number(tlEl.dataset.ctxId)];
          if (item) {
            e.preventDefault();
            state.scheduleClipboard = { ...item };
            showBanner(`Đã sao chép việc "${item.title}" (Ctrl+V để dán).`);
            return;
          }
        }
      }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "x" && !hasNativeTextSel) {
        const tlEl = active?.closest?.(".tl-item[data-ctx-type='schedule']");
        if (tlEl && !isDateLocked(state.selectedDate)) {
          const id = Number(tlEl.dataset.ctxId);
          const item = state.scheduleById[id];
          if (item) {
            e.preventDefault();
            state.scheduleClipboard = { ...item };
            await api(`/api/scheduler/items/${id}`, { method: "DELETE" });
            pushUndoRecord({ kind: "schedule_deleted", item, label: `Cắt "${item.title}"` });
            await reloadCurrentScheduleScope();
            showBanner(`Đã cắt "${item.title}" (Ctrl+V dán • Ctrl+Z hoàn tác).`);
            return;
          }
        }
      }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && kLow === "v" && state.scheduleClipboard) {
        if (!isDateLocked(state.selectedDate)) {
          e.preventDefault();
          const clip = state.scheduleClipboard;
          const targetDate = state.selectedDate || getLocalDateStr();
          const saved = await api("/api/scheduler/items", {
            method: "POST",
            body: JSON.stringify({
              title: clip.title,
              target_date: targetDate,
              start_time: clip.start_time || null,
              end_time: clip.end_time || null,
              duration_minutes: clip.duration_minutes || 60,
              item_type: clip.item_type || "task",
              priority: Math.max(1, Math.min(4, Number(clip.priority) || 3)),
              goal_id: clip.goal_id || null,
              time_category: clip.time_category || "",
            }),
          });
          if (saved?.id) pushUndoRecord({ kind: "schedule_created", id: saved.id, label: clip.title });
          await reloadCurrentScheduleScope();
          showBanner(`Đã dán "${clip.title}" vào ngày ${formatDayMonth(targetDate)}.`);
          return;
        }
      }
      if (!e.ctrlKey && !e.metaKey && e.key === "Delete") {
        const tlEl = active?.closest?.(".tl-item[data-ctx-type='schedule']");
        if (tlEl) {
          e.preventDefault();
          tlEl.querySelector(".tl-btn-del")?.click();
          return;
        }
        const txEl = active?.closest?.(".fin-tx-row[data-tx-id]");
        if (txEl) {
          e.preventDefault();
          await window.deleteFinanceTransaction(Number(txEl.dataset.txId));
          return;
        }
        const noteEl = active?.closest?.(".quick-note-item[data-note-id]");
        if (noteEl) {
          e.preventDefault();
          noteEl.querySelector("button[onclick*='deleteDailyNote']")?.click();
          return;
        }
      }
    }
    if (!isTyping && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (e.key === "1") return switchMainTab("schedule");
      if (e.key === "2") return switchMainTab("analytics");
      if (e.key === "3") return switchMainTab("ai");
      if (e.key === "4") return switchMainTab("finance");
      if (e.key === "5") return switchMainTab("plans");
      if (e.key === "[") {
        e.preventDefault();
        jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), -1));
        return;
      }
      if (e.key === "]") {
        e.preventDefault();
        jumpToDate(shiftIsoDate(state.selectedDate || getLocalDateStr(), 1));
        return;
      }
      if (kLow === "t") {
        e.preventDefault();
        switchMainTab("schedule");
        document.getElementById("qt-title")?.focus();
        return;
      }
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (kLow === "y" || (e.shiftKey && kLow === "z"))) {
      if (isTyping && active.value) return;
      if (!state.redoStack.length) return;
      e.preventDefault();
      await redoLastAction();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && kLow === "z") {
      const isEditingText =
        active &&
        (active.tagName === "TEXTAREA" ||
          (active.tagName === "INPUT" && ["text", "search", "password", "number", "date", "time"].includes(active.type)));
      if (isEditingText && active.value) return;
      if (!state.undoStack.length) return;
      e.preventDefault();
      await undoLastAction();
    }
  });

  await checkAuthAndBoot();

  window.addEventListener("focus", syncDateIfMidnightPassed);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncDateIfMidnightPassed();
  });

  setInterval(() => {
    syncDateIfMidnightPassed();
    if (!document.hidden && document.querySelector('[data-tab-panel="analytics"].active, [data-tab-panel="schedule"].active')) {
      loadTimeAnalytics();
    }
  }, 30000);
});


/* ==================== TAB 4: FINANCE (100% SQLITE) ==================== */
const FIN_TX_LABELS = {
  income: "Thu nhập",
  transfer: "Chuyển khoản nội bộ",
  expense_consumption: "Chi tiêu dùng",
  expense_liability: "Chi tiêu sản",
  expense_asset: "Chi mua tài sản",
  borrow: "Đi vay",
  lend: "Cho vay",
  repay_borrow: "Trả nợ vay",
  collect_lend: "Thu nợ cho vay",
};

function formatMoneyVnd(amount, respectPrivacy = true) {
  if (respectPrivacy && state.financeHideAmounts) return "***";
  const num = Math.round(Number(amount || 0));
  const sign = num < 0 ? "-" : "";
  return `${sign}${Math.abs(num).toLocaleString("vi-VN")}đ`;
}

function parseVnQuickAmount(raw) {
  const txt = String(raw || "").trim().toLowerCase();
  if (!txt) return 0;
  const clean = txt.replace(/\s+/g, "");
  const mTr = clean.match(/^(\d+(?:[.,]\d+)?)(?:tr|trieu|triệu|cu|củ)(\d{1,3})?$/);
  if (mTr) {
    let val = parseFloat(mTr[1].replace(",", ".")) * 1_000_000;
    if (mTr[2] && !mTr[1].includes(".") && !mTr[1].includes(",")) {
      val += parseInt(mTr[2], 10) * (10 ** (6 - mTr[2].length));
    }
    return Math.round(val);
  }
  const mK = clean.match(/^(\d+(?:[.,]\d+)?)(?:k|nghin|nghìn|ngan|ngàn)$/);
  if (mK) {
    return Math.round(parseFloat(mK[1].replace(",", ".")) * 1000);
  }
  const digits = clean.replace(/[^\d.-]/g, "").replace(/\.(?=\d{3}(?:\D|$))/g, "");
  return Math.max(0, Math.round(parseFloat(digits) || 0));
}

function updatePrivacyButtonLabel() {
  const btn = document.getElementById("btn-fin-toggle-privacy");
  if (!btn) return;
  btn.innerHTML = state.financeHideAmounts
    ? `${svgIcon("eye", true)}<span>Đang ẩn số tiền</span>`
    : `${svgIcon("eye", true)}<span>Ẩn/Hiện số tiền</span>`;
}

function notifyFinanceBudgetAlerts(alerts) {
  if (!Array.isArray(alerts) || !alerts.length) return;
  for (const a of alerts) {
    if (a?.message) {
      showBanner(a.message, a.alert_level === "exceeded_100");
    }
  }
}

function closeFinanceQuickModal() {
  document.getElementById("finance-quick-modal")?.classList.add("hidden");
}

function syncFinanceQuickModalFields() {
  const txType = document.getElementById("fq-tx-type")?.value || "expense_consumption";
  const needTarget = txType === "transfer" || txType === "expense_asset";
  const needParty = txType === "borrow" || txType === "lend";
  const tgtWrap = document.getElementById("fq-target-wrap");
  const stockWrap = document.getElementById("fq-stock-wrap");
  const partyWrap = document.getElementById("fq-party-wrap");
  if (tgtWrap) tgtWrap.classList.toggle("hidden", !needTarget);
  if (partyWrap) partyWrap.classList.toggle("hidden", !needParty);

  const tgtSel = document.getElementById("fq-target-account");
  const accounts = state.financeDashboard?.accounts || [];
  const chosenTgt = accounts.find((a) => Number(a.id) === Number(tgtSel?.value));
  const showStockQty = txType === "expense_asset" && chosenTgt?.asset_subtype === "stock_vn";
  if (stockWrap) stockWrap.classList.toggle("hidden", !showStockQty);
}

function syncFinanceInlineQuickFields() {
  const txType = document.getElementById("fin-qe-tx-type")?.value || "expense_consumption";
  const needTarget = txType === "transfer" || txType === "expense_asset";
  const needParty = txType === "borrow" || txType === "lend";
  document.getElementById("fin-qe-target-wrap")?.classList.toggle("hidden", !needTarget);
  document.getElementById("fin-qe-party-wrap")?.classList.toggle("hidden", !needParty);

  const tgtSel = document.getElementById("fin-qe-target-account");
  const accounts = state.financeDashboard?.accounts || [];
  const chosenTgt = accounts.find((a) => Number(a.id) === Number(tgtSel?.value));
  const showStockQty = txType === "expense_asset" && chosenTgt?.asset_subtype === "stock_vn";
  document.getElementById("fin-qe-stock-wrap")?.classList.toggle("hidden", !showStockQty);
}

function populateFinanceAccountSelects(accounts) {
  const list = Array.isArray(accounts) ? accounts : [];
  const optsHtml = list.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  const assetFirst = [...list].sort(
    (a, b) => (a.account_group === "other_asset" ? -1 : 1) - (b.account_group === "other_asset" ? -1 : 1)
  );
  const tgtOptsHtml = assetFirst.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");

  for (const [srcId, tgtId] of [
    ["fq-account", "fq-target-account"],
    ["fin-qe-account", "fin-qe-target-account"],
  ]) {
    const srcSel = document.getElementById(srcId);
    const tgtSel = document.getElementById(tgtId);
    const prevSrc = srcSel?.value;
    const prevTgt = tgtSel?.value;
    if (srcSel) {
      srcSel.innerHTML = optsHtml;
      if (prevSrc && list.some((a) => String(a.id) === String(prevSrc))) srcSel.value = prevSrc;
    }
    if (tgtSel) {
      tgtSel.innerHTML = tgtOptsHtml;
      if (prevTgt && assetFirst.some((a) => String(a.id) === String(prevTgt))) {
        tgtSel.value = prevTgt;
      } else if (assetFirst.length > 1 && srcSel && tgtSel.value === srcSel.value) {
        tgtSel.value = String(assetFirst[1].id);
      }
    }
  }
  const qeDate = document.getElementById("fin-qe-date");
  if (qeDate && !qeDate.value) qeDate.value = getLocalDateStr();
  syncFinanceInlineQuickFields();
}

function openFinanceQuickModal() {
  const modal = document.getElementById("finance-quick-modal");
  if (!modal) return;
  const dateInp = document.getElementById("fq-date");
  if (dateInp) dateInp.value = getLocalDateStr();
  const amtInp = document.getElementById("fq-amount");
  if (amtInp) amtInp.value = "";
  const descInp = document.getElementById("fq-desc");
  if (descInp) descInp.value = "";
  const partyInp = document.getElementById("fq-counterparty");
  if (partyInp) partyInp.value = "";
  const qtyInp = document.getElementById("fq-stock-qty");
  if (qtyInp) qtyInp.value = "";

  const accounts = state.financeDashboard?.accounts || [];
  if (!accounts.length) {
    loadFinanceDashboard().then(() => {
      populateFinanceAccountSelects(state.financeDashboard?.accounts || []);
      syncFinanceQuickModalFields();
    });
  } else {
    populateFinanceAccountSelects(accounts);
    syncFinanceQuickModalFields();
  }
  modal.classList.remove("hidden");
  setTimeout(() => amtInp?.focus(), 30);
}

function renderFinanceBucketChart(period) {
  const box = document.getElementById("fin-bucket-chart");
  const totLbl = document.getElementById("fin-bucket-total-lbl");
  if (!box) return;
  const b = period?.buckets || {};
  const cons = b.expense_consumption || { amount: 0, pct: 0, label: "Chi tiêu dùng" };
  const liab = b.expense_liability || { amount: 0, pct: 0, label: "Chi tiêu sản" };
  const asset = b.expense_asset || { amount: 0, pct: 0, label: "Chi mua tài sản" };
  const total = Number(period?.expense_total || 0);
  if (totLbl) totLbl.textContent = formatMoneyVnd(total);

  if (total <= 0) {
    box.innerHTML = `<div class="muted-xs" style="padding:14px 0;">Chưa có khoản chi nào trong kỳ.</div>`;
    return;
  }
  box.innerHTML = `
    <div class="fin-bucket-bar-wrap" title="Tiêu dùng ${cons.pct}% • Tiêu sản ${liab.pct}% • Mua tài sản ${asset.pct}%">
      <div style="width:${cons.pct}%;background:#38bdf8;"></div>
      <div style="width:${liab.pct}%;background:#f59e0b;"></div>
      <div style="width:${asset.pct}%;background:#34d399;"></div>
    </div>
    <div class="fin-bucket-legend">
      <div class="fin-legend-row"><span><span class="fin-dot" style="background:#38bdf8;"></span>${esc(cons.label)}</span><strong>${formatMoneyVnd(cons.amount)} (${cons.pct}%)</strong></div>
      <div class="fin-legend-row"><span><span class="fin-dot" style="background:#f59e0b;"></span>${esc(liab.label)}</span><strong>${formatMoneyVnd(liab.amount)} (${liab.pct}%)</strong></div>
      <div class="fin-legend-row"><span><span class="fin-dot" style="background:#34d399;"></span>${esc(asset.label)}</span><strong>${formatMoneyVnd(asset.amount)} (${asset.pct}%)</strong></div>
    </div>
  `;
}

function renderFinanceNavChart(history, delta) {
  const box = document.getElementById("fin-nav-chart");
  const deltaLbl = document.getElementById("fin-nav-delta-lbl");
  if (!box) return;
  if (deltaLbl) {
    const sign = delta > 0 ? "+" : "";
    deltaLbl.textContent = `${sign}${formatMoneyVnd(delta)}`;
  }
  const pts = Array.isArray(history) ? history : [];
  if (!pts.length) {
    box.innerHTML = `<div class="muted-xs" style="padding:14px 0;">Chưa có dữ liệu biến động NAV.</div>`;
    return;
  }
  if (pts.length === 1) {
    box.innerHTML = `<div class="muted-xs" style="padding:14px 0;">NAV hiện tại (${esc(formatDayMonth(pts[0].snapshot_date))}): <strong>${formatMoneyVnd(pts[0].nav)}</strong></div>`;
    return;
  }
  const w = 360;
  const h = 92;
  const vals = pts.map((p) => Number(p.nav || 0));
  const minV = Math.min(...vals);
  const maxV = Math.max(...vals);
  const span = Math.max(1, maxV - minV);
  const coords = pts.map((p, i) => {
    const x = 10 + (i / Math.max(1, pts.length - 1)) * (w - 20);
    const y = h - 14 - ((Number(p.nav || 0) - minV) / span) * (h - 28);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  box.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="92" aria-label="Biểu đồ biến động NAV">
      <polyline fill="none" stroke="#34d399" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" points="${coords.join(" ")}" />
    </svg>
    <div class="section-row muted-xs">
      <span>${esc(formatDayMonth(pts[0].snapshot_date))}: ${formatMoneyVnd(pts[0].nav)}</span>
      <span>${esc(formatDayMonth(pts[pts.length - 1].snapshot_date))}: ${formatMoneyVnd(pts[pts.length - 1].nav)}</span>
    </div>
  `;
}

function renderFinanceAccounts(accounts) {
  const el = document.getElementById("fin-accounts-list");
  const settingsList = document.getElementById("fin-settings-accounts-list");
  const groups = [
    ["bank", "Tiền tài khoản"],
    ["cash", "Tiền mặt"],
    ["other_asset", "Tài sản khác"],
  ];

  if (el) {
    const html = groups
      .map(([gKey, gLabel]) => {
        const items = (accounts || []).filter((a) => a.account_group === gKey);
        if (!items.length) return "";
        const rows = items
          .map((a) => {
            let subMeta = "";
            let pnlBadge = "";
            let editBtn = "";
            if (a.asset_subtype === "stock_vn") {
              const pnl = Number(a.pnl_amount || 0);
              const pct = Number(a.pnl_pct || 0);
              const sign = pnl >= 0 ? "+" : "";
              const cls = pnl >= 0 ? "fin-pnl-pos" : "fin-pnl-neg";
              subMeta = `${a.stock_symbol || a.name} • SL ${a.quantity} • Vốn ${formatMoneyVnd(a.cost_price)} • Giá ${formatMoneyVnd(a.current_price || a.cost_price)}`;
              pnlBadge = `<span class="${cls}">${state.financeHideAmounts ? "***" : `${sign}${formatMoneyVnd(pnl, false)} (${sign}${pct}%)`}</span>`;
            } else if (gKey === "other_asset") {
              subMeta = a.asset_subtype === "bond" ? "Trái phiếu" : a.asset_subtype === "savings" ? "Tiết kiệm" : "Tài sản khác";
              editBtn = `<button type="button" class="btn btn-ghost btn-xs" onclick="promptUpdateAssetBalance(${a.id}, ${Number(a.market_value || 0)})" title="Cập nhật giá trị tay">Sửa giá trị</button>`;
            }
            return `
              <div class="fin-acc-row" tabindex="0">
                <div class="fin-acc-main">
                  <strong>${esc(a.name)}</strong>
                  ${subMeta ? `<span class="muted-xs">${esc(subMeta)}</span>` : ""}
                </div>
                <div class="fin-acc-val">
                  ${pnlBadge}
                  <strong>${formatMoneyVnd(a.market_value)}</strong>
                  ${editBtn}
                </div>
              </div>
            `;
          })
          .join("");
        return `<div class="fin-group-title">${esc(gLabel)}</div>${rows}`;
      })
      .join("");
    el.innerHTML = html || `<div class="muted-xs">Chưa có ví / tài sản nào.</div>`;
  }

  if (settingsList) {
    settingsList.innerHTML = (accounts || [])
      .map((a) => {
        const grpLbl = a.account_group === "bank" ? "Tài khoản" : a.account_group === "cash" ? "Tiền mặt" : "Tài sản khác";
        return `
          <div class="editor-row">
            <span><strong>${esc(a.name)}</strong> <span class="muted-xs">(${grpLbl}${a.stock_symbol ? ` • ${esc(a.stock_symbol)} x${a.quantity}` : ""})</span></span>
            <div class="row-actions" style="margin:0;gap:5px;">
              <span class="muted-xs">${formatMoneyVnd(a.market_value)}</span>
              <button type="button" class="btn-icon" onclick="deleteFinanceAccount(${a.id}, '${esc(a.name)}', this)" title="Xóa / Ẩn">${svgIcon("x", true)}</button>
            </div>
          </div>
        `;
      })
      .join("") || `<div class="muted-xs">Chưa có ví nào.</div>`;
  }
}

function renderFinanceDebts(debts, summary) {
  const el = document.getElementById("fin-debts-list");
  const lbl = document.getElementById("fin-debt-summary-lbl");
  if (lbl) {
    lbl.textContent = `Cho vay ${formatMoneyVnd(summary?.total_receivables || 0)} • Đi vay ${formatMoneyVnd(summary?.total_liabilities || 0)}`;
  }
  if (!el) return;
  const openDebts = (debts || []).filter((d) => d.status === "open");
  if (!openDebts.length) {
    el.innerHTML = `<div class="muted-xs">Không có khoản vay / cho vay nào đang mở.</div>`;
    return;
  }
  el.innerHTML = openDebts
    .map((d) => {
      const isBorrow = d.debt_type === "borrow";
      const badgeCls = isBorrow ? "fin-badge-neg" : "fin-badge-fin";
      const typeLbl = isBorrow ? "Đi vay" : "Cho vay";
      const actLbl = isBorrow ? "Trả hết" : "Đã thu";
      return `
        <div class="fin-debt-row" tabindex="0">
          <div class="fin-acc-main">
            <div><span class="fin-tx-badge ${badgeCls}">${typeLbl}</span> <strong>${esc(d.counterparty)}</strong></div>
            <span class="muted-xs">${esc(formatDayMonth(d.debt_date))}${d.account_name ? ` • ${esc(d.account_name)}` : ""}</span>
          </div>
          <div class="fin-acc-val">
            <strong>${formatMoneyVnd(d.remaining)}</strong>
            <button type="button" class="btn btn-secondary btn-xs" onclick="settleFinanceDebt(${d.id})">${actLbl}</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderFinanceTransactions(transactions) {
  const el = document.getElementById("fin-transactions-list");
  const cntLbl = document.getElementById("fin-tx-count-lbl");
  const list = Array.isArray(transactions) ? transactions : [];
  if (cntLbl) cntLbl.textContent = `${list.length} giao dịch`;
  if (!el) return;
  if (!list.length) {
    el.innerHTML = `<div class="muted-xs">Chưa có giao dịch nào trong kỳ này. Bấm "+ Ghi nhanh" hoặc nói vào Mic.</div>`;
    return;
  }
  el.innerHTML = list
    .map((t) => {
      const lbl = FIN_TX_LABELS[t.tx_type] || t.tx_type;
      const isNeg = t.tx_type.startsWith("expense_") || t.tx_type === "lend" || t.tx_type === "repay_borrow";
      const sign = t.tx_type === "transfer" ? "" : (isNeg ? "-" : "+");
      const badgeCls = t.tx_type === "income" || t.tx_type === "expense_asset" ? "fin-badge-fin" : (isNeg ? "fin-badge-neg" : "");
      const route = t.target_account_name ? `${t.account_name || ""} → ${t.target_account_name}` : (t.account_name || "");
      return `
        <div class="fin-tx-row" tabindex="0" data-tx-id="${t.id}">
          <div class="fin-tx-main">
            <div><span class="fin-tx-badge ${badgeCls}">${esc(lbl)}</span> <strong>${esc(t.description || lbl)}</strong></div>
            <span class="muted-xs">${esc(formatDayMonth(t.tx_date))} • ${esc(route)}${t.counterparty ? ` • ${esc(t.counterparty)}` : ""}</span>
          </div>
          <div class="fin-acc-val">
            <strong>${state.financeHideAmounts ? "***" : `${sign}${formatMoneyVnd(t.amount, false)}`}</strong>
            <button type="button" class="btn-icon" onclick="openFinanceEditModal(${t.id})" title="Sửa giao dịch quá khứ">✎</button>
            <button type="button" class="btn-icon" onclick="deleteFinanceTransaction(${t.id})" title="Xóa & hoàn tác số dư">${svgIcon("x", true)}</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderFinanceBalanceSheet(data) {
  const box = document.getElementById("fin-balance-sheet");
  const eqBadge = document.getElementById("fin-equity-badge");
  if (!box) return;
  const s = data.summary || {};
  const p = data.period || {};
  const bs = data.balance_sheet || {};
  const assets = Array.isArray(bs.assets) ? bs.assets : [];
  const gross = Number(bs.gross_assets ?? s.gross_assets ?? ((s.total_assets || 0) + (s.total_receivables || 0)));
  const liab = Number(bs.total_liabilities ?? s.total_liabilities ?? 0);
  const nav = Number(bs.nav ?? s.nav ?? 0);
  const eqPct = Number(bs.equity_ratio_pct ?? s.equity_ratio_pct ?? (gross > 0 ? Math.round((nav / gross) * 1000) / 10 : 100));
  const debtPct = Number(bs.debt_to_asset_pct ?? s.debt_to_asset_pct ?? 0);

  if (eqBadge) eqBadge.textContent = `Vốn chủ: ${eqPct}%`;

  const assetRowsHtml = (assets.length ? assets : [
    { key: "bank", label: "Tiền tài khoản", amount: s.bank_total || 0 },
    { key: "cash", label: "Tiền mặt", amount: s.cash_total || 0 },
    { key: "stock_vn", label: "Cổ phiếu", amount: s.stock_total || 0, pnl_amount: s.stock_pnl_total || 0, pnl_pct: s.stock_pnl_pct || 0 },
    { key: "bond", label: "Trái phiếu", amount: s.bond_total || 0 },
    { key: "savings_other", label: "Tiết kiệm & Tài sản khác", amount: (s.savings_total || 0) + (s.other_misc_total || 0) },
    { key: "receivables", label: "Khoản cho vay (Phải thu)", amount: s.total_receivables || 0 },
  ])
    .map((row) => {
      let pnlHint = "";
      if (row.key === "stock_vn" && Number(row.amount || 0) > 0 && Number(row.pnl_amount || 0) !== 0) {
        const pnl = Number(row.pnl_amount || 0);
        const cls = pnl >= 0 ? "fin-pnl-pos" : "fin-pnl-neg";
        const sign = pnl >= 0 ? "+" : "";
        pnlHint = ` <span class="${cls}">(${state.financeHideAmounts ? "***" : `${sign}${formatMoneyVnd(pnl, false)}`})</span>`;
      }
      return `
        <div class="fin-bs-row">
          <span class="muted-xs">${esc(row.label)}</span>
          <strong>${formatMoneyVnd(row.amount || 0)}${pnlHint}</strong>
        </div>
      `;
    })
    .join("");

  const delta = Number(p.nav_delta || 0);
  const deltaSign = delta > 0 ? "+" : "";
  const deltaCls = delta >= 0 ? "fin-pnl-pos" : "fin-pnl-neg";
  const stockPnl = Number(s.stock_pnl_total || 0);
  const stockSign = stockPnl > 0 ? "+" : "";
  const stockCls = stockPnl >= 0 ? "fin-pnl-pos" : "fin-pnl-neg";

  box.innerHTML = `
    <div class="fin-bs-cols">
      <div class="fin-bs-side">
        <div class="fin-bs-side-title">Tổng Tài sản (Assets)</div>
        ${assetRowsHtml}
        <div class="fin-bs-total">
          <span>Tổng Tài sản</span>
          <span>${formatMoneyVnd(gross)}</span>
        </div>
      </div>
      <div class="fin-bs-side">
        <div class="fin-bs-side-title">Nợ phải trả &amp; Tài sản ròng</div>
        <div class="fin-bs-row">
          <span class="muted-xs">Nợ phải trả (Đi vay)</span>
          <strong style="color:${liab > 0 ? "#fca5a5" : "#e2e8f0"};">${formatMoneyVnd(liab)}</strong>
        </div>
        <div class="fin-bs-row">
          <span class="muted-xs">Tỷ lệ Nợ / Tài sản</span>
          <span class="muted-xs">${debtPct}%</span>
        </div>
        <div class="fin-bs-row">
          <span class="muted-xs">Lãi/Lỗ cổ phiếu</span>
          <span class="${stockCls}">${state.financeHideAmounts ? "***" : `${stockSign}${formatMoneyVnd(stockPnl, false)}`}</span>
        </div>
        <div class="fin-bs-nav-hero">
          <div class="section-row">
            <span class="muted-xs">TÀI SẢN RÒNG (NAV)</span>
            <span class="${deltaCls}">Kỳ: ${state.financeHideAmounts ? "***" : `${deltaSign}${formatMoneyVnd(delta, false)}`}</span>
          </div>
          <strong>${formatMoneyVnd(nav)}</strong>
          <div class="fin-bs-ratio-bar" title="Tỷ lệ Vốn chủ sở hữu ${eqPct}% • Nợ ${debtPct}%">
            <div class="fin-bs-ratio-fill" style="width:${Math.max(0, Math.min(100, eqPct))}%;"></div>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderFinanceAssetAllocation(data) {
  const box = document.getElementById("fin-allocation-chart");
  const totLbl = document.getElementById("fin-allocation-total-lbl");
  if (!box) return;
  const s = data.summary || {};
  const alloc = Array.isArray(data.asset_allocation) ? data.asset_allocation : [];
  const gross = Number(s.gross_assets ?? ((s.total_assets || 0) + (s.total_receivables || 0)));
  if (totLbl) totLbl.textContent = formatMoneyVnd(gross);

  if (!alloc.length || gross <= 0) {
    box.innerHTML = `<div class="muted-xs" style="padding:18px 0;">Chưa có tài sản dương để tính tỷ trọng. Ghi thu nhập hoặc thêm số dư ví trong Cài đặt.</div>`;
    return;
  }

  const C = 2 * Math.PI * 42;
  let offset = 0;
  const circles = alloc
    .map((item) => {
      const dash = (Math.max(0, Number(item.pct || 0)) / 100) * C;
      const c = `<circle cx="58" cy="58" r="42" fill="transparent" stroke="${esc(item.color)}" stroke-width="15" stroke-dasharray="${dash.toFixed(2)} ${C.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
      offset += dash;
      return c;
    })
    .join("");

  const barHtml = alloc
    .map((item) => `<div style="width:${Math.max(1, item.pct)}%;background:${esc(item.color)};" title="${esc(item.label)}: ${item.pct}%"></div>`)
    .join("");

  const legendHtml = alloc
    .map(
      (item) => `
      <div class="fin-alloc-item">
        <span class="fin-alloc-item-lbl"><span class="fin-dot" style="background:${esc(item.color)};"></span>${esc(item.label)}</span>
        <span><strong>${item.pct}%</strong> <span class="muted-xs">(${formatMoneyVnd(item.amount)})</span></span>
      </div>`
    )
    .join("");

  box.innerHTML = `
    <div class="fin-alloc-layout">
      <div class="fin-alloc-donut">
        <svg viewBox="0 0 116 116" width="118" height="118" aria-label="Biểu đồ tỷ trọng tài sản">${circles}</svg>
        <div class="fin-alloc-center">
          <strong>${alloc.length} nhóm</strong>
          <span>Tài sản</span>
        </div>
      </div>
      <div>
        <div class="fin-bucket-bar-wrap" style="margin-bottom:8px;">${barHtml}</div>
        <div class="fin-alloc-legend">${legendHtml}</div>
      </div>
    </div>
  `;
}

function renderFinanceDashboard(data) {
  if (!data) return;
  state.financeDashboard = data;
  if (typeof data.hide_amounts === "boolean" && state.prefs?.finance == null) {
    state.financeHideAmounts = data.hide_amounts;
  }
  updatePrivacyButtonLabel();
  populateFinanceAccountSelects(data.accounts || []);

  const rangeEl = document.getElementById("fin-period-range");
  if (rangeEl) rangeEl.textContent = `${formatDayMonth(data.start_date)} – ${formatDayMonth(data.end_date)}`;

  const s = data.summary || {};
  const p = data.period || {};
  renderFinanceBalanceSheet(data);
  renderFinanceAssetAllocation(data);

  const kpiEl = document.getElementById("fin-kpi-grid");
  if (kpiEl) {
    const netCf = Number(p.net_cashflow ?? ((p.income_total || 0) - (p.real_spend_total || 0)));
    const netSign = netCf > 0 ? "+" : "";
    kpiEl.innerHTML = `
      <div class="fin-kpi-card">
        <span class="muted-xs">Thu nhập kỳ này</span>
        <strong style="color:#6ee7b7;">${formatMoneyVnd(p.income_total || 0)}</strong>
        <span class="muted-xs">Dòng tiền vào ví</span>
      </div>
      <div class="fin-kpi-card">
        <span class="muted-xs">Chi tiêu thực (Tiêu dùng + Tiêu sản)</span>
        <strong style="color:#fca5a5;">${formatMoneyVnd(p.real_spend_total || 0)}</strong>
        <span class="muted-xs">Mua tài sản (giữ NAV): ${formatMoneyVnd(p.buckets?.expense_asset?.amount || 0)}</span>
      </div>
      <div class="fin-kpi-card">
        <span class="muted-xs">Dòng tiền ròng (Net Cash Flow)</span>
        <strong>${state.financeHideAmounts ? "***" : `${netSign}${formatMoneyVnd(netCf, false)}`}</strong>
        <span class="muted-xs">Thu nhập − Chi tiêu thực</span>
      </div>
      <div class="fin-kpi-card">
        <span class="muted-xs">Chuyển khoản nội bộ</span>
        <strong>${formatMoneyVnd(p.transfer_total || 0)}</strong>
        <span class="muted-xs">Không tính vào chi tiêu</span>
      </div>
    `;
  }

  const alertBox = document.getElementById("fin-budget-alerts");
  if (alertBox) {
    const activeAlerts = Object.values(data.budgets || {}).filter((b) => b.limit > 0 && b.pct >= 80);
    if (activeAlerts.length) {
      alertBox.classList.remove("hidden");
      alertBox.innerHTML = activeAlerts
        .map((b) => {
          const cls = b.alert_level === "exceeded_100" ? "fin-alert-danger" : "fin-alert-warn";
          return `<div class="fin-alert-banner ${cls}"><span>${esc(b.message)}</span><strong>${b.pct}%</strong></div>`;
        })
        .join("");
    } else {
      alertBox.classList.add("hidden");
      alertBox.innerHTML = "";
    }
  }

  renderFinanceBucketChart(p);
  renderFinanceNavChart(data.nav_history || [], p.nav_delta || 0);
  renderFinanceAccounts(data.accounts || []);
  renderFinanceDebts(data.debts || [], s);
  renderFinanceTransactions(data.transactions || []);
}

async function loadFinanceDashboard() {
  try {
    const scope = state.financeScope || "month";
    const data = await api(`/api/finance/dashboard?scope=${encodeURIComponent(scope)}&date=${encodeURIComponent(getLocalDateStr())}`);
    renderFinanceDashboard(data);
  } catch (err) {
    showBanner(`Lỗi tải Tài chính: ${err.message}`, true);
  }
}

window.promptUpdateAssetBalance = (accountId, currentVal) => {
  openQuickEditModal({
    type: "finance_account",
    id: accountId,
    title: String(Math.round(currentVal || 0)),
    currentVal: Number(currentVal || 0),
  });
};

window.deleteFinanceAccount = (accountId, name, btnEl) => {
  requestConfirmDelete(btnEl, async () => {
    await api(`/api/finance/accounts/${accountId}`, { method: "DELETE" });
    await loadFinanceDashboard();
    showBanner(`Đã gỡ ví/tài sản "${name}".`);
  });
};

window.settleFinanceDebt = async (debtId) => {
  try {
    const res = await api(`/api/finance/debts/${debtId}/settle`, { method: "POST", body: JSON.stringify({}) });
    if (res?.transaction?.id) {
      pushUndoRecord({ kind: "finance_tx_created", id: res.transaction.id, label: "Tất toán sổ nợ" });
    }
    await loadFinanceDashboard();
    showBanner("Đã tất toán khoản nợ (Ctrl+Z hoàn tác).");
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.deleteFinanceTransaction = async (txId) => {
  try {
    const res = await api(`/api/finance/transactions/${txId}`, { method: "DELETE" });
    if (res?.deleted) {
      pushUndoRecord({ kind: "finance_tx_deleted", tx: res.deleted, label: res.deleted.description || "Xóa giao dịch" });
    }
    await loadFinanceDashboard();
    showBanner("Đã xóa giao dịch và khôi phục số dư (Ctrl+Z hoàn tác).");
  } catch (err) {
    showBanner(err.message, true);
  }
};

function setupFinanceHandlers() {
  document.querySelectorAll("#fin-scope-switch [data-fin-scope]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.financeScope = btn.dataset.finScope || "month";
      document.querySelectorAll("#fin-scope-switch [data-fin-scope]").forEach((b) => b.classList.toggle("active", b === btn));
      loadFinanceDashboard();
    });
  });

  document.querySelectorAll("#fin-qe-type-pills .fin-qe-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      const txType = pill.dataset.txType || "expense_consumption";
      const hiddenInp = document.getElementById("fin-qe-tx-type");
      if (hiddenInp) hiddenInp.value = txType;
      document.querySelectorAll("#fin-qe-type-pills .fin-qe-pill").forEach((p) => p.classList.toggle("active", p === pill));
      syncFinanceInlineQuickFields();
      document.getElementById("fin-qe-amount")?.focus();
    });
  });
  document.getElementById("fin-qe-target-account")?.addEventListener("change", syncFinanceInlineQuickFields);
  document.getElementById("fin-qe-amount")?.addEventListener("input", () => {
    state.finQeIdemKey = "";
  });

  document.getElementById("fin-inline-quick-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (state.finTxSubmitting) return;
    const submitBtn = document.getElementById("btn-fin-qe-submit");
    const tx_type = document.getElementById("fin-qe-tx-type")?.value || "expense_consumption";
    const amount = parseVnQuickAmount(document.getElementById("fin-qe-amount")?.value || "");
    if (!amount || amount <= 0) return showBanner("Nhập số tiền hợp lệ (> 0).", true);
    const account_id = Number(document.getElementById("fin-qe-account")?.value || 0) || null;
    const needTarget = tx_type === "transfer" || tx_type === "expense_asset";
    const target_account_id = needTarget ? (Number(document.getElementById("fin-qe-target-account")?.value || 0) || null) : null;
    const stock_quantity = Number(document.getElementById("fin-qe-stock-qty")?.value || 0) || 0;
    const counterparty = (document.getElementById("fin-qe-party")?.value || "").trim();
    const description = (document.getElementById("fin-qe-desc")?.value || "").trim();
    const tx_date = document.getElementById("fin-qe-date")?.value || getLocalDateStr();
    if (!state.finQeIdemKey) {
      state.finQeIdemKey = `fin_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    }
    const idemKey = state.finQeIdemKey;

    state.finTxSubmitting = true;
    await withButtonBusy(submitBtn, "Đang lưu...", async () => {
      try {
        const res = await api("/api/finance/transactions", {
          method: "POST",
          body: JSON.stringify({
            tx_type,
            amount,
            account_id,
            target_account_id,
            stock_quantity,
            counterparty,
            description,
            tx_date,
            source: "inline_quick_bar",
            idempotency_key: idemKey,
            prevent_duplicate: true,
          }),
        });
        if (!res?.deduplicated && res?.transaction?.id) {
          pushUndoRecord({ kind: "finance_tx_created", id: res.transaction.id, label: description || FIN_TX_LABELS[tx_type] });
        }
        state.finQeIdemKey = "";
        const amtInp = document.getElementById("fin-qe-amount");
        const descInp = document.getElementById("fin-qe-desc");
        const qtyInp = document.getElementById("fin-qe-stock-qty");
        const partyInp = document.getElementById("fin-qe-party");
        if (amtInp) amtInp.value = "";
        if (descInp) descInp.value = "";
        if (qtyInp) qtyInp.value = "";
        if (partyInp) partyInp.value = "";
        await loadFinanceDashboard();
        notifyFinanceBudgetAlerts(res?.budget_alerts);
        showBanner(res?.deduplicated ? "Giao dịch vừa được lưu (đã chống trùng lặp)." : "Đã lưu giao dịch tài chính (Ctrl+Z hoàn tác).");
      } catch (err) {
        showBanner(err.message, true);
      } finally {
        state.finTxSubmitting = false;
      }
    });
  });

  document.getElementById("btn-fin-quick-add")?.addEventListener("click", openFinanceQuickModal);
  document.getElementById("close-finance-quick-modal")?.addEventListener("click", closeFinanceQuickModal);
  document.getElementById("fq-tx-type")?.addEventListener("change", syncFinanceQuickModalFields);
  document.getElementById("fq-target-account")?.addEventListener("change", syncFinanceQuickModalFields);

  document.getElementById("btn-fin-open-settings")?.addEventListener("click", () => {
    openSettingsModal("finance");
    loadFinanceDashboard();
  });

  document.getElementById("btn-fin-toggle-privacy")?.addEventListener("click", async () => {
    state.financeHideAmounts = !state.financeHideAmounts;
    updatePrivacyButtonLabel();
    if (state.financeDashboard) renderFinanceDashboard(state.financeDashboard);
    try {
      const updated = await api("/api/preferences", {
        method: "PATCH",
        body: JSON.stringify({ finance: { hide_amounts: state.financeHideAmounts } }),
      });
      state.prefs = updated;
    } catch (_) {}
  });

  document.getElementById("btn-fin-refresh-stocks")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang tải...", async () => {
      try {
        const res = await api("/api/finance/stocks/refresh", { method: "POST" });
        await loadFinanceDashboard();
        showBanner(res.message || "Đã làm mới giá cổ phiếu.", Boolean(res.offline));
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("finance-quick-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
    const tx_type = document.getElementById("fq-tx-type")?.value || "expense_consumption";
    const amount = parseVnQuickAmount(document.getElementById("fq-amount")?.value || "");
    if (!amount || amount <= 0) return showBanner("Nhập số tiền hợp lệ (> 0).", true);
    const account_id = Number(document.getElementById("fq-account")?.value || 0) || null;
    const needTarget = tx_type === "transfer" || tx_type === "expense_asset";
    const target_account_id = needTarget ? (Number(document.getElementById("fq-target-account")?.value || 0) || null) : null;
    const stock_quantity = Number(document.getElementById("fq-stock-qty")?.value || 0) || 0;
    const counterparty = (document.getElementById("fq-counterparty")?.value || "").trim();
    const description = (document.getElementById("fq-desc")?.value || "").trim();
    const tx_date = document.getElementById("fq-date")?.value || getLocalDateStr();

    await withButtonBusy(submitBtn, "Đang lưu...", async () => {
      try {
        const res = await api("/api/finance/transactions", {
          method: "POST",
          body: JSON.stringify({
            tx_type,
            amount,
            account_id,
            target_account_id,
            stock_quantity,
            counterparty,
            description,
            tx_date,
            source: "quick_modal",
          }),
        });
        if (res?.transaction?.id) {
          pushUndoRecord({ kind: "finance_tx_created", id: res.transaction.id, label: description || FIN_TX_LABELS[tx_type] });
        }
        closeFinanceQuickModal();
        await loadFinanceDashboard();
        notifyFinanceBudgetAlerts(res?.budget_alerts);
        showBanner("Đã lưu giao dịch tài chính (Ctrl+Z hoàn tác).");
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });

  document.getElementById("fin-acc-subtype")?.addEventListener("change", (e) => {
    const isStock = e.target.value === "stock_vn";
    document.getElementById("fin-stock-fields")?.classList.toggle("hidden", !isStock);
  });

  document.getElementById("fin-add-account-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const formEl = e.currentTarget;
    const submitBtn = formEl.querySelector('button[type="submit"]');
    const name = (document.getElementById("fin-acc-name")?.value || "").trim();
    const account_group = document.getElementById("fin-acc-group")?.value || "bank";
    const asset_subtype = document.getElementById("fin-acc-subtype")?.value || "general";
    const balance = Number(document.getElementById("fin-acc-balance")?.value || 0) || 0;
    const stock_symbol = (document.getElementById("fin-acc-symbol")?.value || "").trim().toUpperCase();
    const quantity = Number(document.getElementById("fin-acc-qty")?.value || 0) || 0;
    const cost_price = Number(document.getElementById("fin-acc-cost")?.value || 0) || 0;

    await withButtonBusy(submitBtn, "Đang thêm...", async () => {
      try {
        await api("/api/finance/accounts", {
          method: "POST",
          body: JSON.stringify({ name, account_group, asset_subtype, balance, stock_symbol, quantity, cost_price }),
        });
        formEl.reset();
        document.getElementById("fin-stock-fields")?.classList.add("hidden");
        await loadFinanceDashboard();
        showBanner(`Đã thêm ví / tài sản "${name}".`);
      } catch (err) {
        showBanner(err.message, true);
      }
    });
  });

  document.getElementById("btn-save-fin-budgets")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lưu...", async () => {
      const cons = Math.max(0, Number(document.getElementById("pref-budget-consumption")?.value || 0) || 0);
      const liab = Math.max(0, Number(document.getElementById("pref-budget-liability")?.value || 0) || 0);
      try {
        const updated = await api("/api/preferences", {
          method: "PATCH",
          body: JSON.stringify({
            finance: {
              hide_amounts: Boolean(state.financeHideAmounts),
              monthly_budget: { expense_consumption: cons, expense_liability: liab },
            },
          }),
        });
        state.prefs = updated;
        await loadFinanceDashboard();
        showBanner("Đã lưu trần chi tiêu hàng tháng!");
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );
}

/* ==================== OFFICE SHORTCUT HELPERS & 0.5S HOVER TOOLTIP ==================== */
function triggerContextNewAction() {
  const activeTab = document.querySelector(".main-nav-tab.active")?.dataset?.mainTab || "schedule";
  if (activeTab === "schedule") {
    const inp = document.getElementById("qt-title");
    inp?.focus();
    inp?.select?.();
  } else if (activeTab === "analytics") {
    const sel = state.rulerSelection;
    const sMin = sel ? sel.startMin : 540;
    const eMin = sel ? sel.endMin : 600;
    window.__openRulerEditor?.(sMin, eMin, null, true);
  } else if (activeTab === "ai") {
    document.getElementById("quick-note-input")?.focus();
  } else if (activeTab === "finance") {
    document.getElementById("fin-qe-amount")?.focus();
  }
}

async function triggerContextSaveAction() {
  const openModalSave = [
    "#quick-edit-modal:not(.hidden) button[type='submit']",
    "#finance-quick-modal:not(.hidden) button[type='submit']",
    "#goals-modal:not(.hidden) #btn-save-onboarding",
    "#settings-modal:not(.hidden) .settings-pane.active .btn-primary",
  ];
  for (const sel of openModalSave) {
    const btn = document.querySelector(sel);
    if (btn) {
      btn.click();
      return;
    }
  }
  const activeTab = document.querySelector(".main-nav-tab.active")?.dataset?.mainTab || "schedule";
  if (activeTab === "schedule") {
    const qt = (document.getElementById("qt-title")?.value || "").trim();
    if (qt) {
      document.getElementById("quick-task-form")?.requestSubmit?.();
    } else {
      await generateAndShowDailySummary();
    }
  } else if (activeTab === "analytics") {
    const ed = document.getElementById("ruler-editor-box");
    if (ed && !ed.classList.contains("hidden")) {
      document.getElementById("btn-ruler-save-plan")?.click();
    } else {
      await loadTimeAnalytics();
      showBanner("Đã đồng bộ lại Trục 24h & Hiệu suất.");
    }
  } else if (activeTab === "ai") {
    const noteTxt = (document.getElementById("quick-note-input")?.value || "").trim();
    const krTxt = (document.getElementById("knowledge-review-input")?.value || "").trim();
    if (noteTxt) document.getElementById("btn-save-quick-note")?.click();
    else if (krTxt) document.getElementById("btn-generate-knowledge")?.click();
  } else if (activeTab === "finance") {
    const amt = (document.getElementById("fin-qe-amount")?.value || "").trim();
    if (amt) document.getElementById("fin-inline-quick-form")?.requestSubmit?.();
    else showBanner("Nhập số tiền vào ô Ghi nhanh để lưu (Ctrl+S).");
  } else if (activeTab === "plans") {
    const pInp = document.getElementById("plan-node-title");
    if ((pInp?.value || "").trim()) document.getElementById("plan-node-create-form")?.requestSubmit?.();
    else pInp?.focus();
  }
}

async function triggerContextRefreshAction() {
  const activeTab = document.querySelector(".main-nav-tab.active")?.dataset?.mainTab || "schedule";
  if (activeTab === "finance") {
    try {
      const res = await api("/api/finance/stocks/refresh", { method: "POST" });
      await loadFinanceDashboard();
      showBanner(res.message || "Đã làm mới dữ liệu Tài chính & cổ phiếu.", Boolean(res.offline));
    } catch (err) {
      showBanner(err.message, true);
    }
  } else if (activeTab === "analytics") {
    await Promise.all([loadTimeAnalytics(), loadAnalyticsHistory()]);
    showBanner("Đã làm mới dữ liệu Hiệu suất & Trục 24h.");
  } else if (activeTab === "ai") {
    await Promise.all([loadRecentCaptures(), loadDailyNotes(), loadKnowledgeReview()]);
    showBanner("Đã làm mới Ghi chú & Review 5W1H.");
  } else {
    await reloadCurrentScheduleScope();
    showBanner("Đã làm mới Lịch trình.");
  }
}

function hideOfficeTooltip() {
  const tipEl = document.getElementById("office-tooltip");
  if (!tipEl) return;
  tipEl.classList.remove("is-visible");
  tipEl.classList.add("hidden");
}

function setupOfficeTooltips() {
  const tipEl = document.getElementById("office-tooltip");
  if (!tipEl) return;
  let hoverTimer = null;
  let activeTarget = null;
  let lastX = 0;
  let lastY = 0;

  const resolveTipTarget = (node) => {
    const el = node?.closest?.("[data-tip], [data-shortcut], [title]");
    if (!el) return null;
    if (el.hasAttribute("title") && !el.dataset.tip) {
      const t = el.getAttribute("title") || "";
      if (t) {
        el.dataset.tip = t;
        el.removeAttribute("title");
      }
    }
    return el.dataset.tip || el.dataset.shortcut ? el : null;
  };

  const showForTarget = (el) => {
    if (!el || !document.body.contains(el)) return;
    const text = el.dataset.tip || "";
    const sc = el.dataset.shortcut || "";
    if (!text && !sc) return;
    tipEl.innerHTML = `${text ? `<span>${esc(text)}</span>` : ""}${sc ? `<kbd class="office-tooltip-kbd">${esc(sc)}</kbd>` : ""}`;
    tipEl.classList.remove("hidden");
    const pad = 10;
    const r = tipEl.getBoundingClientRect();
    let x = lastX + 12;
    let y = lastY + 18;
    if (x + r.width + pad > window.innerWidth) x = Math.max(pad, window.innerWidth - r.width - pad);
    if (y + r.height + pad > window.innerHeight) y = Math.max(pad, lastY - r.height - 10);
    tipEl.style.left = `${Math.round(x)}px`;
    tipEl.style.top = `${Math.round(y)}px`;
    tipEl.classList.add("is-visible");
  };

  const clearHover = () => {
    if (hoverTimer) {
      clearTimeout(hoverTimer);
      hoverTimer = null;
    }
    activeTarget = null;
    hideOfficeTooltip();
  };

  document.addEventListener("mouseover", (e) => {
    const tgt = resolveTipTarget(e.target);
    if (tgt === activeTarget) return;
    clearHover();
    if (!tgt) return;
    activeTarget = tgt;
    lastX = e.clientX;
    lastY = e.clientY;
    hoverTimer = setTimeout(() => showForTarget(activeTarget), 500);
  });

  document.addEventListener("mousemove", (e) => {
    lastX = e.clientX;
    lastY = e.clientY;
    if (activeTarget && !hoverTimer && tipEl.classList.contains("hidden")) {
      hoverTimer = setTimeout(() => showForTarget(activeTarget), 500);
    }
  });

  document.addEventListener("mouseout", (e) => {
    if (!activeTarget) return;
    if (!e.relatedTarget || !activeTarget.contains(e.relatedTarget)) {
      clearHover();
    }
  });
  document.addEventListener("pointerdown", clearHover, true);
  document.addEventListener("keydown", clearHover, true);
}

/* ==================== SCHOOL PORTAL SYNC (PYWEBVIEW + 100% DEDUP) ==================== */
function closePortalFallbackModal() {
  document.getElementById("portal-fallback-modal")?.classList.add("hidden");
}

function renderPortalApprovalBanner(scan) {
  const box = document.getElementById("portal-approval-banner");
  if (!box) return;
  if (!scan || (!scan.schedule_items?.length && !scan.announcements?.length && !scan.tuition_items?.length)) {
    state.pendingPortalScan = null;
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  state.pendingPortalScan = {
    ...scan,
    schedule_items: (scan.schedule_items || []).map((x, i) => ({ ...x, _keep: true, _idx: i })),
    announcements: (scan.announcements || []).map((x, i) => ({ ...x, _keep: true, _idx: i })),
    tuition_items: (scan.tuition_items || []).map((x, i) => ({ ...x, _keep: true, _idx: i })),
  };
  paintPortalApprovalBanner();
}

function paintPortalApprovalBanner() {
  const box = document.getElementById("portal-approval-banner");
  const pend = state.pendingPortalScan;
  if (!box || !pend) {
    if (box) {
      box.classList.add("hidden");
      box.innerHTML = "";
    }
    return;
  }
  const sched = pend.schedule_items || [];
  const notices = pend.announcements || [];
  const tuition = pend.tuition_items || [];
  const totalNew = sched.length + notices.length + tuition.length;
  if (!totalNew) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }

  const schedHtml = sched.length
    ? `<div class="portal-section-label">Lịch học &amp; Lịch thi (${sched.length})</div>` +
      sched
        .map((it, idx) => {
          const isEl = Boolean(it.is_elearning) || it.item_type === "elearning";
          const isExam = Boolean(it.is_exam) || it.item_type === "exam";
          const chip = isExam
            ? `<span class="portal-chip portal-chip-exam">Deadline • Thi</span>`
            : isEl
              ? `<span class="portal-chip portal-chip-el">E-learning (Lộ trình)</span>`
              : `<span class="portal-chip portal-chip-room">${esc(it.location || "Phòng học")} (Trục 24h)</span>`;
          const timeStr = isEl ? "Linh hoạt" : `${it.start_time || "--:--"}${it.end_time ? `–${it.end_time}` : ""}`;
          return `
            <div class="voice-approval-row">
              <span class="voice-approval-time">${esc(formatDayMonth(it.target_date))} • ${esc(timeStr)}</span>
              <span style="flex:1;min-width:0;font-weight:600;">${esc(it.title)}</span>
              ${chip}
              <button type="button" class="btn btn-ghost btn-xs" onclick="removePortalDraftItem('schedule_items', ${idx})">Vứt</button>
            </div>`;
        })
        .join("")
    : "";

  const noticeHtml = notices.length
    ? `<div class="portal-section-label">Thông báo mới (${notices.length} → Ghi chú)</div>` +
      notices
        .map(
          (n, idx) => `
          <div class="voice-approval-row">
            <span class="voice-approval-time">${esc(formatDayMonth(n.date || getLocalDateStr()))}</span>
            <span style="flex:1;min-width:0;">${esc(n.content || n.title)}</span>
            <button type="button" class="btn btn-ghost btn-xs" onclick="removePortalDraftItem('announcements', ${idx})">Vứt</button>
          </div>`
        )
        .join("")
    : "";

  const tuitionHtml = tuition.length
    ? `<div class="portal-section-label">Học phí (${tuition.length} → Tài chính)</div>` +
      tuition
        .map(
          (t, idx) => `
          <div class="voice-approval-row">
            <span class="fin-tx-badge fin-badge-neg">${formatMoneyVnd(t.amount, false)}</span>
            <span style="flex:1;min-width:0;">${esc(t.description)}</span>
            <button type="button" class="btn btn-ghost btn-xs" onclick="removePortalDraftItem('tuition_items', ${idx})">Vứt</button>
          </div>`
        )
        .join("")
    : "";

  const dupInfo = pend.duplicate_count > 0 ? ` • Đã lọc ${pend.duplicate_count} trùng 100%` : "";
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="voice-date-bar">
      <span class="voice-date-pill"><strong>Đồng bộ Portal trường</strong> • ${totalNew} mục mới${dupInfo}</span>
      <span class="muted-xs">${esc(pend.page_title || pend.page_url || "")}</span>
    </div>
    <div class="voice-approval-list">${schedHtml}${noticeHtml}${tuitionHtml}</div>
    <div class="voice-approval-footer">
      <div class="voice-approval-prompt">Duyệt lưu các mục mới từ Portal vào Thư ký?</div>
      <div class="row-actions" style="margin:0;">
        <button type="button" class="btn btn-success btn-sm" data-kbd-confirm="true" onclick="approvePortalScan()">Ôkê (${totalNew})</button>
        <button type="button" class="btn btn-danger btn-sm" onclick="dismissPortalScan()">Vứt</button>
      </div>
    </div>
  `;
}

window.removePortalDraftItem = (bucket, idx) => {
  const pend = state.pendingPortalScan;
  if (!pend || !Array.isArray(pend[bucket])) return;
  pend[bucket].splice(idx, 1);
  if (!(pend.schedule_items?.length || pend.announcements?.length || pend.tuition_items?.length)) {
    window.dismissPortalScan();
  } else {
    paintPortalApprovalBanner();
  }
};

window.approvePortalScan = async () => {
  const pend = state.pendingPortalScan;
  if (!pend) return;
  try {
    const res = await api("/api/portal/apply", {
      method: "POST",
      body: JSON.stringify({
        schedule_items: pend.schedule_items || [],
        announcements: pend.announcements || [],
        tuition_items: pend.tuition_items || [],
      }),
    });
    renderPortalApprovalBanner(null);
    await Promise.all([reloadCurrentScheduleScope(), loadDailyNotes(), loadFinanceDashboard()]);
    showBanner(
      `Đã lưu từ Portal: ${res.saved_schedule_count || 0} lịch, ${res.saved_notes_count || 0} thông báo, ${res.saved_tuition_count || 0} học phí.`
    );
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.dismissPortalScan = async () => {
  renderPortalApprovalBanner(null);
  await api("/api/portal/dismiss", { method: "POST" }).catch(() => {});
};

window.onPortalScanReady = (scan) => {
  if (!scan || typeof scan !== "object") return;
  const seq = Number(scan.scan_seq || 0);
  if (seq && seq <= (state.lastPortalScanSeq || 0)) return;
  if (seq) state.lastPortalScanSeq = seq;
  renderPortalApprovalBanner(scan);
  if (scan.message) showBanner(scan.message);
};

window.onPortalWindowState = (isOpen) => {
  state.portalWindowOpen = Boolean(isOpen);
  const scanBtn = document.getElementById("btn-portal-scan-open");
  if (scanBtn) scanBtn.classList.toggle("hidden", !state.portalWindowOpen);
};

async function pollPendingPortalScan() {
  try {
    const res = await api("/api/portal/pending");
    if (typeof res?.window_open === "boolean") {
      window.onPortalWindowState(res.window_open);
    }
    if (res?.scan_seq && res.scan_seq > (state.lastPortalScanSeq || 0) && res.pending) {
      window.onPortalScanReady(res.pending);
    }
  } catch (_) {}
}

function setupPortalSyncHandlers() {
  let portalRamImageBase64 = "";
  let portalRamImageMime = "image/png";

  const setFallbackStatus = (msg, isErr = false) => {
    const stEl = document.getElementById("portal-fallback-status");
    if (!stEl) return;
    stEl.textContent = msg;
    stEl.style.color = isErr ? "#fca5a5" : "#5eead4";
  };

  document.getElementById("btn-portal-scan-open")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang quét...", async () => {
      try {
        const res = await api("/api/portal/scan-open", { method: "POST" });
        if (typeof res?.window_open === "boolean") {
          window.onPortalWindowState(res.window_open);
        }
        if (res?.new_count > 0) {
          window.onPortalScanReady(res);
        } else {
          showBanner(res?.message || "Đã quét Portal đang mở.", res?.ok === false);
        }
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("btn-portal-sync")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang mở...", async () => {
      try {
        const res = await api("/api/portal/open", { method: "POST", body: JSON.stringify({}) });
        if (res.opened_native) {
          window.onPortalWindowState(true);
          showBanner("Đã mở cửa sổ Portal. Sau khi đăng nhập CAPTCHA, bấm «Quét Portal đang mở» ngay trên thanh đỉnh!");
        } else {
          const urlEl = document.getElementById("portal-fallback-url");
          const lnk = document.getElementById("portal-open-tab-link");
          const activeUrl = res.portal_url || "https://portal.ut.edu.vn";
          if (urlEl) urlEl.value = activeUrl;
          if (lnk) lnk.href = activeUrl;
          portalRamImageBase64 = "";
          setFallbackStatus("Sẵn sàng quét 2 tầng (DOM → Gemini Vision RAM).");
          document.getElementById("portal-fallback-modal")?.classList.remove("hidden");
        }
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );

  document.getElementById("portal-fallback-url")?.addEventListener("input", (e) => {
    const v = (e.target.value || "").trim() || "https://portal.ut.edu.vn";
    const lnk = document.getElementById("portal-open-tab-link");
    if (lnk) lnk.href = v;
  });

  document.getElementById("btn-portal-fallback-reload")?.addEventListener("click", async () => {
    const rawUrl = (document.getElementById("portal-fallback-url")?.value || "").trim() || "https://portal.ut.edu.vn";
    try {
      const saved = await api("/api/portal/config", {
        method: "POST",
        body: JSON.stringify({ portal_url: rawUrl }),
      });
      const finalUrl = saved.portal_url || rawUrl;
      setVal("pref-portal-url", finalUrl);
      const urlEl = document.getElementById("portal-fallback-url");
      if (urlEl) urlEl.value = finalUrl;
      const lnk = document.getElementById("portal-open-tab-link");
      if (lnk) lnk.href = finalUrl;
      window.open(finalUrl, "_blank", "noopener,noreferrer");
      setFallbackStatus(`Đã lưu & mở ${finalUrl}. Sau khi đăng nhập CAPTCHA, dán HTML hoặc ảnh chụp (Ctrl+V) vào dưới để quét.`);
    } catch (err) {
      setFallbackStatus(`Lỗi lưu link Portal: ${err.message}`, true);
    }
  });

  document.getElementById("portal-fallback-html")?.addEventListener("paste", (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const imgItem = items.find((it) => it.type && it.type.startsWith("image/"));
    if (!imgItem) return;
    const blob = imgItem.getAsFile();
    if (!blob) return;
    e.preventDefault();
    const reader = new FileReader();
    reader.onload = () => {
      portalRamImageBase64 = String(reader.result || "");
      portalRamImageMime = blob.type || "image/png";
      setFallbackStatus("Đã nạp ảnh chụp Portal lên RAM (0 ghi đĩa). Bấm «Quét về Thư ký» để chạy Tầng 2 Gemini Vision.");
    };
    reader.readAsDataURL(blob);
  });

  document.getElementById("close-portal-fallback-modal")?.addEventListener("click", closePortalFallbackModal);
  document.getElementById("portal-fallback-modal")?.addEventListener("click", (e) => {
    if (e.target?.id === "portal-fallback-modal") closePortalFallbackModal();
  });

  document.getElementById("btn-portal-fallback-scan")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang quét...", async () => {
      const raw = (document.getElementById("portal-fallback-html")?.value || "").trim();
      if (!raw && !portalRamImageBase64) {
        setFallbackStatus("Hãy dán HTML/chữ hoặc bấm Ctrl+V dán ảnh chụp màn hình Portal trước khi quét.", true);
        return showBanner("Dán HTML/nội dung hoặc ảnh chụp Portal (Ctrl+V) trước khi quét.", true);
      }
      const isHtml = /<[a-z][\s\S]*>/i.test(raw);
      const urlVal = (document.getElementById("portal-fallback-url")?.value || "").trim() || "https://portal.ut.edu.vn";
      setFallbackStatus(
        portalRamImageBase64 && !raw
          ? "Đang quét Tầng 2 (Gemini Vision trên RAM)..."
          : "Đang quét Tầng 1 (DOM) + dự phòng Tầng 2 (Gemini Vision RAM)..."
      );
      try {
        await api("/api/portal/config", { method: "POST", body: JSON.stringify({ portal_url: urlVal }) }).catch(() => {});
        const res = await api("/api/portal/scan-dom", {
          method: "POST",
          body: JSON.stringify({
            page_url: urlVal,
            page_title: "Portal trường",
            html: isHtml ? raw : "",
            text: isHtml ? "" : raw,
            image_base64: portalRamImageBase64 || null,
            mime_type: portalRamImageMime,
          }),
        });
        portalRamImageBase64 = "";
        if (res?.ok === false) {
          setFallbackStatus(res.message || "Không quét được dữ liệu Portal.", true);
          showBanner(res.message || "Không quét được dữ liệu Portal.", true);
          return;
        }
        closePortalFallbackModal();
        if (res?.new_count > 0) {
          window.onPortalScanReady(res);
        } else {
          showBanner(res?.message || "Không có mục mới hoặc toàn bộ đã trùng 100%.");
        }
      } catch (err) {
        setFallbackStatus(`Lỗi quét Portal: ${err.message}`, true);
        showBanner(err.message, true);
      }
    })
  );

  window.addEventListener("focus", pollPendingPortalScan);
  setTimeout(pollPendingPortalScan, 900);
}

/* ==================== FINANCE EDIT TX & ENTERPRISE REPORTS (MONTH/QUARTER) ==================== */
function syncFinanceEditModalFields() {
  const t = document.getElementById("fe-tx-type")?.value || "expense_consumption";
  const needTgt = t === "transfer" || t === "expense_asset";
  const needParty = t === "borrow" || t === "lend";
  document.getElementById("fe-target-wrap")?.classList.toggle("hidden", !needTgt);
  document.getElementById("fe-party-wrap")?.classList.toggle("hidden", !needParty);
}

function closeFinanceEditModal() {
  document.getElementById("finance-edit-modal")?.classList.add("hidden");
}

window.openFinanceEditModal = (txId) => {
  const tx = (state.financeDashboard?.transactions || []).find((x) => Number(x.id) === Number(txId));
  if (!tx) return;
  const accounts = state.financeDashboard?.accounts || [];
  const optsHtml = accounts.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  const accSel = document.getElementById("fe-account");
  const tgtSel = document.getElementById("fe-target-account");
  if (accSel) accSel.innerHTML = optsHtml;
  if (tgtSel) tgtSel.innerHTML = `<option value="">-- Chọn đích --</option>` + optsHtml;

  document.getElementById("fe-tx-id").value = String(tx.id);
  document.getElementById("fe-tx-type").value = tx.tx_type || "expense_consumption";
  document.getElementById("fe-amount").value = String(Math.round(Number(tx.amount || 0)));
  document.getElementById("fe-date").value = String(tx.tx_date || getLocalDateStr()).slice(0, 10);
  if (accSel && tx.account_id) accSel.value = String(tx.account_id);
  if (tgtSel && tx.target_account_id) tgtSel.value = String(tx.target_account_id);
  document.getElementById("fe-counterparty").value = tx.counterparty || "";
  document.getElementById("fe-desc").value = tx.description || "";
  syncFinanceEditModalFields();
  document.getElementById("finance-edit-modal")?.classList.remove("hidden");
  setTimeout(() => document.getElementById("fe-amount")?.focus(), 40);
};

function closeFinanceReportModal() {
  document.getElementById("finance-report-modal")?.classList.add("hidden");
}

function populateFinanceReportPeriodOptions(mode) {
  const sel = document.getElementById("fin-report-period-num");
  const yearInp = document.getElementById("fin-report-year");
  const now = new Date();
  if (yearInp && !yearInp.value) yearInp.value = String(now.getFullYear());
  if (!sel) return;
  if (mode === "quarter") {
    const curQ = Math.floor(now.getMonth() / 3) + 1;
    sel.innerHTML = [1, 2, 3, 4].map((q) => `<option value="${q}" ${q === curQ ? "selected" : ""}>Quý ${q}</option>`).join("");
  } else {
    const curM = now.getMonth() + 1;
    sel.innerHTML = Array.from({ length: 12 }, (_, i) => i + 1)
      .map((m) => `<option value="${m}" ${m === curM ? "selected" : ""}>Tháng ${m}</option>`)
      .join("");
  }
}

function renderFinanceReportDetail(rep) {
  const box = document.getElementById("fin-report-detail");
  if (!box) return;
  if (!rep) {
    box.innerHTML = `<div class="muted-xs" style="padding:18px 0;">Chọn kỳ Tháng hoặc Quý ở trên rồi bấm <strong>Lập &amp; Lưu báo cáo</strong> để tạo báo cáo doanh nghiệp gọn đẹp.</div>`;
    return;
  }
  const navDelta = Number(rep.nav_delta || 0);
  const navSign = navDelta > 0 ? "+" : "";
  const navCls = navDelta >= 0 ? "fin-pnl-pos" : "fin-pnl-neg";
  box.innerHTML = `
    <div class="section-row">
      <div>
        <span class="fin-eyebrow">${rep.period_type === "quarter" ? "QUARTERLY REPORT" : "MONTHLY REPORT"}</span>
        <strong style="font-size:1.05rem;">${esc(rep.period_label || rep.period_key)}</strong>
      </div>
      <span class="muted-xs">${esc(formatDayMonth(rep.start_date))} – ${esc(formatDayMonth(rep.end_date))}</span>
    </div>
    <div class="fin-report-kpis">
      <div class="fin-rep-kpi">
        <span class="muted-xs">Tổng thu nhập</span>
        <strong style="color:#6ee7b7;">${formatMoneyVnd(rep.total_income || 0)}</strong>
      </div>
      <div class="fin-rep-kpi">
        <span class="muted-xs">Tỷ lệ tích lũy tài sản</span>
        <strong style="color:#38bdf8;">${Number(rep.accumulation_rate_pct || 0).toFixed(1)}%</strong>
      </div>
      <div class="fin-rep-kpi">
        <span class="muted-xs">Chi 3 giỏ (Tiêu dùng / Tiêu sản / Mua TS)</span>
        <strong style="font-size:0.86rem;">${formatMoneyVnd(rep.expense_consumption || 0)} • ${formatMoneyVnd(rep.expense_liability || 0)} • ${formatMoneyVnd(rep.expense_asset || 0)}</strong>
      </div>
      <div class="fin-rep-kpi">
        <span class="muted-xs">Biến động NAV đầu → cuối kỳ</span>
        <strong style="font-size:0.88rem;">${formatMoneyVnd(rep.nav_start || 0)} → ${formatMoneyVnd(rep.nav_end || 0)} <span class="${navCls}">(${navSign}${formatMoneyVnd(navDelta, false)})</span></strong>
      </div>
    </div>
    <div class="fin-rep-ai-box">
      <div style="font-weight:700;margin-bottom:4px;">Nhận xét thẳng thắn từ AI (${esc(rep.source_engine || "local")})</div>
      <div>${renderSimpleMarkdown(rep.ai_commentary || "")}</div>
    </div>
  `;
}

async function loadFinanceReportsHistory(activeKey = "") {
  const listEl = document.getElementById("fin-report-history-list");
  if (!listEl) return;
  try {
    const res = await api("/api/finance/reports");
    const items = Array.isArray(res?.items) ? res.items : [];
    state.financeReports = items;
    if (!items.length) {
      listEl.innerHTML = `<div class="muted-xs">Chưa có báo cáo nào được lưu.</div>`;
      return;
    }
    listEl.innerHTML = items
      .map(
        (r) => `
        <button type="button" class="fin-rep-hist-item ${r.period_key === activeKey ? "active" : ""}" onclick="selectSavedFinanceReport('${esc(r.period_key)}')">
          <div class="section-row"><strong>${esc(r.period_label || r.period_key)}</strong><span class="muted-xs">${Number(r.accumulation_rate_pct || 0).toFixed(1)}%</span></div>
          <span class="muted-xs">Thu ${formatMoneyVnd(r.total_income || 0)} • Chi thực ${formatMoneyVnd(r.real_spend || 0)}</span>
        </button>`
      )
      .join("");
    if (!activeKey && items[0]) renderFinanceReportDetail(items[0]);
  } catch (_) {}
}

window.selectSavedFinanceReport = (periodKey) => {
  const found = (state.financeReports || []).find((r) => r.period_key === periodKey);
  if (found) renderFinanceReportDetail(found);
  document.querySelectorAll("#fin-report-history-list .fin-rep-hist-item").forEach((el) => {
    el.classList.toggle("active", el.getAttribute("onclick")?.includes(periodKey));
  });
};

/* ==================== TAB 5: HIERARCHICAL PLANS (4-WAY SYNC) ==================== */
async function loadPlansTree() {
  try {
    const data = await api("/api/plans/tree");
    state.plansTree = data;
    renderPlansTree(data);
  } catch (_) {}
}

function renderPlansTree(data) {
  const container = document.getElementById("plans-tree-container");
  const nudgesEl = document.getElementById("plans-missing-nudges");
  const parentSel = document.getElementById("plan-node-parent");
  const badgeEl = document.getElementById("plans-summary-badge");
  if (!container || !data) return;

  const sum = data.summary || {};
  if (badgeEl) {
    badgeEl.textContent = `${sum.year_count || 0} Năm • ${sum.month_count || 0} Tháng • ${sum.week_count || 0} Tuần • ${sum.total_steps || 0} bước`;
  }

  if (parentSel) {
    const prev = parentSel.value;
    const allNodes = (data.nodes || []).filter((n) => n.scope !== "day");
    parentSel.innerHTML =
      `<option value="">-- Gắn vào mục tiêu cha (tùy chọn) --</option>` +
      allNodes.map((n) => `<option value="${n.id}">[${scopeBadgeLabel(n.scope)}] ${esc(n.title)}</option>`).join("");
    if (prev && parentSel.querySelector(`option[value="${prev}"]`)) parentSel.value = prev;
  }

  const missing = Array.isArray(data.missing_prompts) ? data.missing_prompts : [];
  if (nudgesEl) {
    if (!missing.length) {
      nudgesEl.classList.add("hidden");
      nudgesEl.innerHTML = "";
    } else {
      nudgesEl.classList.remove("hidden");
      nudgesEl.innerHTML = missing
        .map(
          (m) => `
          <div class="plan-nudge-row">
            <span>${esc(m.message)}</span>
            <button type="button" class="btn btn-secondary btn-xs" onclick="quickFocusPlanScope('${esc(m.scope)}')">+ Đặt mục tiêu ${esc(m.scope_label)}</button>
          </div>`
        )
        .join("");
    }
  }

  const byScope = data.by_scope || {};
  const cols = [
    { key: "year", title: "Năm nay", items: byScope.year || [] },
    { key: "month", title: "Tháng này", items: byScope.month || [] },
    { key: "week", title: "Tuần này & Hành động", items: [...(byScope.week || []), ...(byScope.day || [])] },
  ];

  container.innerHTML = cols
    .map((col) => {
      const nodesHtml = col.items.length
        ? col.items
            .map((n) => {
              const pct = Number(n.progress_pct || 0);
              const steps = Array.isArray(n.steps) ? n.steps : [];
              const stepsHtml = steps
                .map((st) => {
                  const isDone = (st.effective_status || st.status) === "done";
                  const whenTxt = st.target_date ? `${formatDayMonth(st.target_date)}${st.start_time ? ` ${st.start_time}` : ""}` : "Chưa gán lịch";
                  const syncBadge = st.schedule_item_id ? `<span class="badge badge-info">Đã lên lịch</span>` : `<button type="button" class="btn btn-ghost btn-xs" onclick="pushPlanStepToSchedule(${st.id})">→ Lịch</button>`;
                  return `
                    <div class="plan-step-row ${isDone ? "is-done" : ""}">
                      <label style="display:flex;align-items:center;gap:6px;flex:1;min-width:0;cursor:pointer;">
                        <input type="checkbox" ${isDone ? "checked" : ""} onchange="togglePlanStepStatus(${st.id}, this.checked)" />
                        <span class="plan-step-txt">${esc(st.title)}</span>
                      </label>
                      <span class="muted-xs">${esc(whenTxt)}</span>
                      ${syncBadge}
                      <button type="button" class="btn-icon" onclick="deletePlanStep(${st.id})" title="Xóa bước">×</button>
                    </div>`;
                })
                .join("");

              return `
                <div class="plan-node-card">
                  <div class="plan-node-head">
                    <div class="plan-node-title">${esc(n.title)}</div>
                    <button type="button" class="btn-icon" onclick="deletePlanNode(${n.id})" title="Xóa kế hoạch">×</button>
                  </div>
                  <div class="plan-prog-row">
                    <div class="plan-prog-track"><div class="plan-prog-fill" style="width:${pct}%;"></div></div>
                    <span class="muted-xs"><strong>${pct}%</strong> (${n.done_steps || 0}/${n.total_steps || 0})</span>
                  </div>
                  <div class="plan-steps-list">${stepsHtml || `<span class="muted-xs">Chưa có bước hành động</span>`}</div>
                  <form class="plan-step-add-form" onsubmit="return submitAddPlanStep(event, ${n.id})">
                    <input type="text" name="title" placeholder="+ Bước hành động..." required />
                    <input type="date" name="target_date" value="${getLocalDateStr()}" style="width:124px;padding:4px 6px;font-size:0.78rem;" />
                    <input type="time" name="start_time" style="width:88px;padding:4px 6px;font-size:0.78rem;" title="Giờ (tự đẩy sang Lịch trình)" />
                    <button type="submit" class="btn btn-secondary btn-xs">+ Bước</button>
                  </form>
                </div>`;
            })
            .join("")
        : `<div class="muted-xs" style="padding:10px 2px;">Chưa có mục tiêu ${col.title.toLowerCase()}.</div>`;

      return `
        <div class="plan-scope-col">
          <div class="plan-scope-head">
            <span>${esc(col.title)}</span>
            <span class="badge">${col.items.length}</span>
          </div>
          ${nodesHtml}
        </div>`;
    })
    .join("");
}

window.submitAddPlanStep = async (ev, goalId) => {
  ev.preventDefault();
  const form = ev.target;
  const title = (form.querySelector("[name='title']")?.value || "").trim();
  const target_date = form.querySelector("[name='target_date']")?.value || getLocalDateStr();
  const start_time = form.querySelector("[name='start_time']")?.value || null;
  if (!title) return false;
  try {
    await api("/api/plans/steps", {
      method: "POST",
      body: JSON.stringify({
        goal_id: goalId,
        title,
        target_date,
        start_time,
        push_to_schedule: Boolean(start_time),
      }),
    });
    await Promise.all([loadPlansTree(), loadGoalsContext(), reloadCurrentScheduleScope()]);
    showBanner(start_time ? "Đã thêm bước & đẩy sang Lịch trình!" : "Đã thêm bước hành động!");
  } catch (err) {
    showBanner(err.message, true);
  }
  return false;
};

window.togglePlanStepStatus = async (stepId, checked) => {
  try {
    await api(`/api/plans/steps/${stepId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: checked ? "done" : "pending" }),
    });
    await Promise.all([loadPlansTree(), loadGoalsContext(), reloadCurrentScheduleScope()]);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.pushPlanStepToSchedule = async (stepId) => {
  try {
    await api(`/api/plans/steps/${stepId}/push-schedule`, {
      method: "POST",
      body: JSON.stringify({ target_date: state.selectedDate || getLocalDateStr() }),
    });
    await Promise.all([loadPlansTree(), reloadCurrentScheduleScope()]);
    showBanner("Đã đẩy bước hành động sang Lịch trình & Hiệu suất!");
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.deletePlanStep = async (stepId) => {
  try {
    await api(`/api/plans/steps/${stepId}`, { method: "DELETE" });
    await Promise.all([loadPlansTree(), loadGoalsContext()]);
  } catch (err) {
    showBanner(err.message, true);
  }
};

window.deletePlanNode = async (nodeId) => {
  try {
    await api(`/api/plans/nodes/${nodeId}`, { method: "DELETE" });
    await Promise.all([loadPlansTree(), loadGoalsContext()]);
    showBanner("Đã xóa kế hoạch.");
  } catch (err) {
    showBanner(err.message, true);
  }
};

function setupPlansHandlers() {
  document.getElementById("btn-plans-refresh")?.addEventListener("click", loadPlansTree);
  document.getElementById("plan-node-create-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const titleInp = document.getElementById("plan-node-title");
    const title = (titleInp?.value || "").trim();
    if (!title) return;
    const scope = document.getElementById("plan-node-scope")?.value || "week";
    const parentRaw = document.getElementById("plan-node-parent")?.value || "";
    const parent_id = parentRaw ? Number(parentRaw) : null;
    try {
      await api("/api/plans/nodes", {
        method: "POST",
        body: JSON.stringify({ title, scope, parent_id }),
      });
      if (titleInp) titleInp.value = "";
      await Promise.all([loadPlansTree(), loadGoalsContext()]);
      showBanner("Đã thêm kế hoạch mới!");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  // Finance edit modal & Report modal handlers
  document.getElementById("close-finance-edit-modal")?.addEventListener("click", closeFinanceEditModal);
  document.getElementById("finance-edit-modal")?.addEventListener("click", (e) => {
    if (e.target?.id === "finance-edit-modal") closeFinanceEditModal();
  });
  document.getElementById("fe-tx-type")?.addEventListener("change", syncFinanceEditModalFields);
  document.getElementById("finance-edit-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const txId = Number(document.getElementById("fe-tx-id")?.value || 0);
    if (!txId) return;
    const tx_type = document.getElementById("fe-tx-type")?.value || "expense_consumption";
    const amount = parseVnQuickAmount(document.getElementById("fe-amount")?.value || "");
    if (!amount || amount <= 0) return showBanner("Nhập số tiền hợp lệ (> 0).", true);
    const account_id = Number(document.getElementById("fe-account")?.value || 0) || null;
    const needTgt = tx_type === "transfer" || tx_type === "expense_asset";
    const target_account_id = needTgt ? (Number(document.getElementById("fe-target-account")?.value || 0) || null) : null;
    const counterparty = (document.getElementById("fe-counterparty")?.value || "").trim();
    const description = (document.getElementById("fe-desc")?.value || "").trim();
    const tx_date = document.getElementById("fe-date")?.value || getLocalDateStr();
    try {
      const res = await api(`/api/finance/transactions/${txId}`, {
        method: "PATCH",
        body: JSON.stringify({ tx_type, amount, account_id, target_account_id, counterparty, description, tx_date }),
      });
      if (res?.previous) {
        const p = res.previous;
        pushUndoRecord({
          kind: "finance_tx_edit",
          id: txId,
          patch: {
            tx_type: p.tx_type,
            amount: Number(p.amount),
            account_id: p.account_id,
            target_account_id: p.target_account_id,
            counterparty: p.counterparty || "",
            description: p.description || "",
            tx_date: p.tx_date,
          },
          redo_patch: { tx_type, amount, account_id, target_account_id, counterparty, description, tx_date },
          label: `Sửa: ${description || p.description}`,
        });
      }
      closeFinanceEditModal();
      await loadFinanceDashboard();
      showBanner("Đã sửa giao dịch & tính lại chuẩn số dư ví + NAV (Ctrl+Z hoàn tác).");
    } catch (err) {
      showBanner(err.message, true);
    }
  });

  document.getElementById("btn-fin-report")?.addEventListener("click", () => {
    const activeBtn = document.querySelector("#fin-report-mode-switch [data-rep-mode].active");
    const mode = activeBtn?.dataset?.repMode || "month";
    populateFinanceReportPeriodOptions(mode);
    document.getElementById("finance-report-modal")?.classList.remove("hidden");
    loadFinanceReportsHistory();
  });
  document.getElementById("close-finance-report-modal")?.addEventListener("click", closeFinanceReportModal);
  document.getElementById("finance-report-modal")?.addEventListener("click", (e) => {
    if (e.target?.id === "finance-report-modal") closeFinanceReportModal();
  });
  document.querySelectorAll("#fin-report-mode-switch [data-rep-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.repMode || "month";
      document.querySelectorAll("#fin-report-mode-switch [data-rep-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      populateFinanceReportPeriodOptions(mode);
    });
  });
  document.getElementById("btn-fin-generate-report")?.addEventListener("click", (e) =>
    withButtonBusy(e.currentTarget, "Đang lập...", async () => {
      const mode = document.querySelector("#fin-report-mode-switch [data-rep-mode].active")?.dataset?.repMode || "month";
      const period_num = Number(document.getElementById("fin-report-period-num")?.value || 1);
      const year = Number(document.getElementById("fin-report-year")?.value || new Date().getFullYear());
      try {
        const res = await api("/api/finance/reports/generate", {
          method: "POST",
          body: JSON.stringify({ period_type: mode, year, period_num }),
        });
        if (res?.report) {
          renderFinanceReportDetail(res.report);
          await loadFinanceReportsHistory(res.report.period_key);
          showBanner(`Đã lập & lưu Báo cáo Tài chính ${res.report.period_label}!`);
        }
      } catch (err) {
        showBanner(err.message, true);
      }
    })
  );
}
