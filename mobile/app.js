/* Standalone Mobile PWA Logic for Thư ký của Hoàng (IndexedDB + Direct Gemini API + 4 Tabs + Undo + 2-Way JSON Sync) */
(function () {
  "use strict";

  const store = new window.ThuKyDB.MobileIndexedDBStore();
  const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models";
  const FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-2.5-flash"];

  const state = {
    activeTab: "schedule",
    selectedDate: localTodayStr(),
    perfScope: "day",
    snap: null,
    secrets: { gemini_api_key: "", gemini_model: "gemini-3.5-flash-lite" },
    undoStack: []
  };

  function localTodayStr(offsetDays = 0) {
    const d = new Date();
    d.setDate(d.getDate() + offsetDays);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function shiftDateStr(isoDate, deltaDays) {
    const [y, m, d] = isoDate.split("-").map(Number);
    const dt = new Date(y, m - 1, d + deltaDays);
    return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
  }

  function fmtShortDate(isoDate) {
    if (!isoDate) return "";
    const parts = String(isoDate).slice(0, 10).split("-");
    return parts.length === 3 ? `${parts[2]}/${parts[1]}` : isoDate;
  }

  function fmtMoney(val) {
    const hide = Boolean(state.snap?.preferences?.finance?.hide_amounts);
    if (hide) return "••••••đ";
    const n = Math.round(Number(val || 0));
    return n.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".") + "đ";
  }

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function getAddressing() {
    const prof = state.snap?.preferences?.profile || {};
    const rawName = String(prof.user_name || "Bạn").trim() || "Bạn";
    const isFemale = prof.gender === "female";
    const pronoun = String(prof.pronoun || "").trim() || (isFemale ? "chị" : "bạn");
    const pronounCap = pronoun.charAt(0).toUpperCase() + pronoun.slice(1);
    const title = rawName === "Bạn" ? "Thư ký cá nhân" : `Thư ký của ${rawName}`;
    return {
      name: rawName,
      pronoun,
      pronounCap,
      full: `${pronoun} ${rawName}`,
      title
    };
  }

  let toastTimer = null;
  function showToast(msg, isErr = false) {
    const el = document.getElementById("m-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle("is-err", Boolean(isErr));
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  async function pushUndoSnapshot(label) {
    if (!state.snap) return;
    state.undoStack.push({
      label,
      snapCopy: window.ThuKyDB.deepClone(state.snap)
    });
    if (state.undoStack.length > 25) state.undoStack.shift();
  }

  async function performUndo() {
    const last = state.undoStack.pop();
    if (!last) return showToast("Không còn thao tác nào để hoàn tác.");
    state.snap = await store.saveSnapshot(last.snapCopy);
    renderAll();
    showToast(`Đã hoàn tác: ${last.label}`);
  }

  // ==================== DIRECT GEMINI REST API CALLER ====================
  async function callGeminiJson(promptText) {
    const apiKey = (state.secrets.gemini_api_key || "").trim();
    if (!apiKey) throw new Error("NO_API_KEY");
    const candidates = [state.secrets.gemini_model, ...FALLBACK_MODELS.filter((m) => m !== state.secrets.gemini_model)];
    let lastErr = "Lỗi kết nối Gemini";
    for (const model of candidates) {
      const resp = await fetch(`${GEMINI_BASE}/${encodeURIComponent(model)}:generateContent`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-goog-api-key": apiKey },
        body: JSON.stringify({
          contents: [{ role: "user", parts: [{ text: promptText }] }],
          generationConfig: { temperature: 0.15, responseMimeType: "application/json" }
        })
      });
      if (resp.ok) {
        if (model !== state.secrets.gemini_model) {
          state.secrets = await store.saveSecrets({ gemini_model: model });
        }
        const data = await resp.json();
        const txt = (data.candidates?.[0]?.content?.parts || []).map((p) => p.text || "").join("\n").trim();
        return JSON.parse(txt.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, ""));
      }
      lastErr = `HTTP ${resp.status} (${model})`;
      if (resp.status !== 404 && resp.status !== 400) break;
    }
    throw new Error(lastErr);
  }

  // ==================== URGENCY TIER & LOCAL VIETNAMESE PARSERS ====================
  function computeUrgencyBadge(item) {
    const prefs = state.snap.preferences;
    if (item.item_type === "deadline" || item.item_type === "exam") {
      return { label: prefs.groups.deadline.label, color: prefs.groups.deadline.color };
    }
    if (item.item_type === "fixed_class") {
      return { label: prefs.groups.fixed.label, color: prefs.groups.fixed.color };
    }
    const today = new Date(localTodayStr() + "T00:00:00");
    const tgt = new Date((item.target_date || localTodayStr()) + "T00:00:00");
    const daysLeft = Math.round((tgt - today) / 86400000);
    const t = prefs.urgency_tiers;
    if (daysLeft >= t.tier_1.min_days) return t.tier_1;
    if (daysLeft >= t.tier_2.min_days) return t.tier_2;
    if (daysLeft >= t.tier_3.min_days) return t.tier_3;
    return t.tier_4;
  }

  function parseVnMoneyClauses(text) {
    const clauses = String(text || "").split(/[,;\n]+|\bvà\b/i).map((s) => s.trim()).filter(Boolean);
    const out = [];
    const moneyRe = /(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|củ|k|nghìn|ngàn|đ|đồng|vnd)?/i;
    for (const cl of clauses) {
      const cleaned = cl.replace(/\b\d{1,2}\s*(?:h|giờ|:)\s*\d{0,2}\b/gi, " ");
      const m = cleaned.match(moneyRe);
      if (!m) continue;
      const numRaw = m[1];
      const unit = (m[2] || "").toLowerCase();
      let amt = 0;
      if (["triệu", "trieu", "tr", "củ"].includes(unit)) {
        amt = parseFloat(numRaw.replace(",", ".")) * 1000000;
      } else if (["k", "nghìn", "ngàn"].includes(unit)) {
        amt = parseFloat(numRaw.replace(",", ".")) * 1000;
      } else {
        const digits = numRaw.replace(/[.,]/g, "");
        if (digits.length >= 4) amt = parseFloat(digits);
      }
      if (amt < 1000) continue;
      const low = cl.toLowerCase();
      let txType = "expense_consumption";
      if (/lương|thưởng|thu nhập|nhận tiền|bán/.test(low)) txType = "income";
      else if (/cổ phiếu|trái phiếu|tiết kiệm|đầu tư|vàng/.test(low)) txType = "expense_asset";
      else if (/tiêu sản|iphone|điện thoại|game|xe máy|du lịch/.test(low)) txType = "expense_liability";
      const isCash = /tiền mặt|ví mặt|cash/.test(low);
      out.push({ tx_type: txType, amount: Math.round(amt), preferCash: isCash, description: cl });
    }
    return out;
  }

  function applyTransactionToSnap(txInput) {
    const now = window.ThuKyDB.utcNowIso();
    const accs = state.snap.tables.finance_accounts.filter((a) => Number(a.is_active ?? 1) === 1);
    let acc = accs.find((a) => Number(a.id) === Number(txInput.account_id));
    if (!acc && txInput.preferCash) acc = accs.find((a) => a.account_group === "cash");
    if (!acc) acc = accs[0];
    const amt = Math.round(Number(txInput.amount || 0));
    if (amt <= 0) return null;

    const txType = txInput.tx_type || "expense_consumption";
    if (acc) {
      if (txType === "income" || txType === "borrow") acc.balance = Number(acc.balance || 0) + amt;
      else acc.balance = Number(acc.balance || 0) - amt;
      acc.updated_at = now;
    }

    let debtId = null;
    if (txType === "borrow" || txType === "lend") {
      debtId = window.ThuKyDB.nextId(state.snap.tables.finance_debts);
      state.snap.tables.finance_debts.push({
        id: debtId,
        debt_type: txType,
        counterparty: txInput.description || "Đối tác",
        principal: amt,
        remaining: amt,
        account_id: acc ? acc.id : null,
        debt_date: txInput.tx_date || state.selectedDate,
        status: "open",
        created_at: now,
        updated_at: now
      });
    }

    const rec = {
      id: window.ThuKyDB.nextId(state.snap.tables.finance_transactions),
      tx_date: txInput.tx_date || state.selectedDate,
      tx_type: txType,
      amount: amt,
      account_id: acc ? acc.id : null,
      target_account_id: null,
      debt_id: debtId,
      description: String(txInput.description || "Giao dịch trên điện thoại").slice(0, 200),
      source: "mobile_pwa",
      undo_meta_json: "",
      created_at: now
    };
    state.snap.tables.finance_transactions.push(rec);
    return rec;
  }

  // ==================== RENDERING ALL 4 TABS ====================
  function renderHeader() {
    const addr = getAddressing();
    const titleEl = document.getElementById("m-app-title");
    if (titleEl) titleEl.textContent = addr.title;
    document.title = addr.title;
  }

  function renderScheduleTab() {
    const dStr = state.selectedDate;
    const isToday = dStr === localTodayStr();
    document.getElementById("m-date-display").textContent = isToday
      ? `Hôm nay • ${fmtShortDate(dStr)}`
      : fmtShortDate(dStr);

    // Goals & dropdown
    const activeGoals = state.snap.tables.goals.filter((g) => Number(g.is_active ?? 1) === 1);
    const goalSel = document.getElementById("m-task-goal");
    goalSel.innerHTML =
      `<option value="">-- Gắn mục tiêu --</option>` +
      activeGoals.map((g) => `<option value="${g.id}">${esc(g.title)}</option>`).join("");

    const allSched = state.snap.tables.schedule_items.filter((s) => s.status !== "cancelled");
    const goalsBox = document.getElementById("m-goals-list");
    if (!activeGoals.length) {
      goalsBox.innerHTML = `<div class="m-muted">Chưa có mục tiêu tuần. Bấm «+ Mục tiêu» để thêm.</div>`;
    } else {
      goalsBox.innerHTML = activeGoals
        .map((g) => {
          const linked = allSched.filter((s) => Number(s.goal_id) === Number(g.id));
          const doneCnt = linked.filter((s) => s.status === "done").length;
          const pct = linked.length ? Math.round((doneCnt / linked.length) * 100) : 0;
          return `
            <div class="m-item" style="flex-direction:column;align-items:stretch;">
              <div style="display:flex;justify-content:space-between;gap:8px;">
                <span class="m-item-title">${esc(g.title)}</span>
                <span class="m-muted">${doneCnt}/${linked.length} việc (${pct}%)</span>
              </div>
              <div class="m-prog-track"><div class="m-prog-fill" style="width:${pct}%"></div></div>
            </div>
          `;
        })
        .join("");
    }

    const dayItems = allSched
      .filter((s) => s.target_date === dStr)
      .sort((a, b) => String(a.start_time || "99:99").localeCompare(String(b.start_time || "99:99")));

    const pendingItems = dayItems.filter((s) => s.status !== "done");
    const nextBox = document.getElementById("m-next-action-body");
    if (pendingItems.length > 0) {
      const nx = pendingItems[0];
      const timeStr = nx.start_time ? `${nx.start_time}${nx.end_time ? "–" + nx.end_time : ""}` : "Linh hoạt / E-learning";
      nextBox.innerHTML = `<strong style="color:var(--text);">${esc(nx.title)}</strong> <span class="m-chip">${esc(timeStr)}</span>`;
    } else {
      nextBox.textContent = dayItems.length ? "Tuyệt vời! Đã hoàn thành toàn bộ việc trong ngày." : "Chưa có việc nào trong ngày này.";
    }

    const listBox = document.getElementById("m-schedule-list");
    if (!dayItems.length) {
      listBox.innerHTML = `<div class="m-muted">Danh sách trống. Thêm nhanh ở khung trên hoặc nhập thanh AI.</div>`;
      return;
    }
    listBox.innerHTML = dayItems
      .map((it) => {
        const badge = computeUrgencyBadge(it);
        const isEl = it.item_type === "elearning" || /e-?learning/i.test(it.location || "");
        const timeBadge = isEl
          ? `<span class="m-chip" style="color:#a78bfa;">E-learning • Lộ trình</span>`
          : it.start_time
            ? `<span class="m-chip">${esc(it.start_time)}${it.end_time ? "–" + esc(it.end_time) : ""}</span>`
            : `<span class="m-chip">Chưa gắn giờ</span>`;
        const locChip = it.location && !isEl ? `<span class="m-chip">Phòng ${esc(it.location)}</span>` : "";
        return `
          <div class="m-item ${it.status === "done" ? "is-done" : ""}">
            <div class="m-item-left">
              <input type="checkbox" class="m-check" data-toggle-task="${it.id}" ${it.status === "done" ? "checked" : ""} />
              <div>
                <div class="m-item-title">${esc(it.title)}</div>
                <div class="m-chips">
                  ${timeBadge}
                  ${locChip}
                  <span class="m-chip" style="color:${esc(badge.color)};">${esc(badge.label)}</span>
                </div>
              </div>
            </div>
            <button type="button" class="m-btn m-btn-xs m-btn-danger" data-del-task="${it.id}">✕</button>
          </div>
        `;
      })
      .join("");
  }

  function renderPerformanceTab() {
    const dStr = state.selectedDate;
    const scope = state.perfScope;
    let startD = dStr;
    let daysSpan = 1;
    if (scope === "week") {
      startD = shiftDateStr(dStr, -6);
      daysSpan = 7;
    } else if (scope === "month") {
      startD = dStr.slice(0, 8) + "01";
      daysSpan = Math.max(1, Number(dStr.slice(8, 10)));
    }

    const actuals = state.snap.tables.actual_time_logs.filter((a) => a.log_date >= startD && a.log_date <= dStr);
    const workMins = actuals
      .filter((a) => a.category === "work")
      .reduce((s, a) => s + Math.max(0, Number(a.end_min || 0) - Number(a.start_min || 0)), 0);
    const targetWorkH = (Number(state.snap.preferences?.model_888?.work_hours || 8) || 8) * daysSpan;
    const actualWorkH = Math.round((workMins / 60) * 10) / 10;
    const effPct = targetWorkH > 0 ? Math.min(100, Math.round(((workMins / 60) / targetWorkH) * 100)) : 0;

    const doneCnt = state.snap.tables.schedule_items.filter(
      (s) => s.target_date >= startD && s.target_date <= dStr && s.status === "done"
    ).length;

    document.getElementById("m-perf-pct").textContent = `${effPct}%`;
    document.getElementById("m-perf-hours").textContent = `${actualWorkH}h`;
    document.getElementById("m-perf-done").textContent = String(doneCnt);

    // 24h day breakdown
    const dayActuals = state.snap.tables.actual_time_logs.filter((a) => a.log_date === dStr);
    let sleepM = dayActuals.filter((a) => a.category === "sleep").reduce((s, a) => s + (a.end_min - a.start_min), 0);
    let workDayM = dayActuals.filter((a) => a.category === "work").reduce((s, a) => s + (a.end_min - a.start_min), 0);
    if (sleepM === 0 && workDayM === 0) {
      sleepM = 480; // Default 8h sleep baseline
      const timedWork = state.snap.tables.schedule_items
        .filter((s) => s.target_date === dStr && s.start_time && s.item_type !== "elearning" && s.status !== "cancelled")
        .reduce((acc, s) => acc + Number(s.duration_minutes || 60), 0);
      workDayM = Math.min(960, timedWork);
    }
    const freeM = Math.max(0, 1440 - Math.min(1440, sleepM + workDayM));
    const sPct = ((sleepM / 1440) * 100).toFixed(1);
    const wPct = ((workDayM / 1440) * 100).toFixed(1);
    const fPct = ((freeM / 1440) * 100).toFixed(1);

    document.getElementById("m-bar-24h").innerHTML = `
      <div style="width:${sPct}%;background:#6366f1;"></div>
      <div style="width:${wPct}%;background:#10b981;"></div>
      <div style="width:${fPct}%;background:#f59e0b;"></div>
    `;
    document.getElementById("m-24h-legend").innerHTML = `
      <span class="m-chip" style="color:#a5b4fc;">Ngủ ${(sleepM / 60).toFixed(1)}h</span>
      <span class="m-chip" style="color:#6ee7b7;">Học &amp; Làm ${(workDayM / 60).toFixed(1)}h</span>
      <span class="m-chip" style="color:#fcd34d;">Rảnh ${(freeM / 60).toFixed(1)}h</span>
    `;

    const daySched = state.snap.tables.schedule_items
      .filter((s) => s.target_date === dStr && s.status !== "cancelled")
      .sort((a, b) => String(a.start_time || "99:99").localeCompare(String(b.start_time || "99:99")));
    const rmBox = document.getElementById("m-roadmap-list");
    if (!daySched.length) {
      rmBox.innerHTML = `<div class="m-muted">Chưa có chặng nào trên trục 24h &amp; sơ đồ lộ trình hôm nay.</div>`;
    } else {
      rmBox.innerHTML = daySched
        .map((it) => {
          const isEl = it.item_type === "elearning" || /e-?learning/i.test(it.location || "");
          const slotLbl = isEl ? "Sơ đồ lộ trình (E-learning)" : `${it.start_time || "--:--"} – ${it.end_time || "--:--"}`;
          return `
            <div class="m-item">
              <div>
                <div class="m-item-title">${esc(it.title)}</div>
                <div class="m-chips"><span class="m-chip">${esc(slotLbl)}</span></div>
              </div>
              <span class="m-chip">${it.status === "done" ? "✓ Xong" : "Đang chờ"}</span>
            </div>
          `;
        })
        .join("");
    }
  }

  function renderNotesTab() {
    const q = window.ThuKyDB.foldVn(document.getElementById("m-note-search")?.value || "");
    const notes = [...state.snap.tables.daily_notes]
      .reverse()
      .filter((n) => !q || window.ThuKyDB.foldVn(n.content).includes(q));
    const nBox = document.getElementById("m-notes-list");
    if (!notes.length) {
      nBox.innerHTML = `<div class="m-muted">Chưa có ghi chú phù hợp.</div>`;
    } else {
      nBox.innerHTML = notes
        .slice(0, 30)
        .map(
          (n) => `
          <div class="m-item">
            <div style="flex:1;min-width:0;">
              <div class="m-muted">${fmtShortDate(n.note_date)}</div>
              <div style="white-space:pre-wrap;word-break:break-word;">${esc(n.content)}</div>
            </div>
            <button type="button" class="m-btn m-btn-xs m-btn-danger" data-del-note="${n.id}">✕</button>
          </div>`
        )
        .join("");
    }

    const reviews = [...state.snap.tables.daily_knowledge_reviews].sort((a, b) =>
      String(b.review_date || "").localeCompare(String(a.review_date || ""))
    );
    const krBox = document.getElementById("m-kr-list");
    if (!reviews.length) {
      krBox.innerHTML = `<div class="m-muted">Chưa có bản Review 5W1H nào.</div>`;
    } else {
      krBox.innerHTML = reviews
        .slice(0, 15)
        .map(
          (r) => `
          <div class="m-item" style="flex-direction:column;">
            <div class="m-muted" style="font-weight:700;color:var(--accent);">Ngày ${fmtShortDate(r.review_date)}</div>
            <div style="white-space:pre-wrap;font-size:13px;">${esc(r.condensed_text || r.raw_input)}</div>
          </div>`
        )
        .join("");
    }
  }

  function renderFinanceTab() {
    const accs = state.snap.tables.finance_accounts.filter((a) => Number(a.is_active ?? 1) === 1);
    const debts = state.snap.tables.finance_debts.filter((d) => d.status !== "settled");
    const totalWalletAssets = accs.reduce((sum, a) => {
      if (a.asset_subtype === "stock_vn" && Number(a.quantity || 0) > 0) {
        const px = Number(a.current_price || a.cost_price || 0);
        return sum + Number(a.quantity) * px;
      }
      return sum + Number(a.balance || 0);
    }, 0);
    const receivables = debts.filter((d) => d.debt_type === "lend").reduce((s, d) => s + Number(d.remaining || 0), 0);
    const liabilities = debts.filter((d) => d.debt_type === "borrow").reduce((s, d) => s + Number(d.remaining || 0), 0);
    const nav = totalWalletAssets + receivables - liabilities;

    document.getElementById("m-fin-assets").textContent = fmtMoney(totalWalletAssets + receivables);
    document.getElementById("m-fin-liab").textContent = fmtMoney(liabilities);
    document.getElementById("m-fin-nav").textContent = fmtMoney(nav);

    const accSel = document.getElementById("m-fin-account");
    accSel.innerHTML = accs.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");

    // Monthly 3 buckets
    const monthPrefix = state.selectedDate.slice(0, 7);
    const monthTxs = state.snap.tables.finance_transactions.filter((t) => String(t.tx_date || "").startsWith(monthPrefix));
    const sumBy = (tp) => monthTxs.filter((t) => t.tx_type === tp).reduce((s, t) => s + Number(t.amount || 0), 0);
    document.getElementById("m-fin-buckets").innerHTML = `
      <div class="m-kpi-box">
        <div class="m-muted">Tiêu dùng</div>
        <div class="m-kpi-val" style="font-size:13px;color:#fcd34d;">${fmtMoney(sumBy("expense_consumption"))}</div>
      </div>
      <div class="m-kpi-box">
        <div class="m-muted">Tiêu sản</div>
        <div class="m-kpi-val" style="font-size:13px;color:#fca5a5;">${fmtMoney(sumBy("expense_liability"))}</div>
      </div>
      <div class="m-kpi-box">
        <div class="m-muted">Mua tài sản</div>
        <div class="m-kpi-val" style="font-size:13px;color:#6ee7b7;">${fmtMoney(sumBy("expense_asset"))}</div>
      </div>
    `;

    document.getElementById("m-wallets-list").innerHTML = accs
      .map(
        (a) => `
        <div class="m-item">
          <div>
            <div class="m-item-title">${esc(a.name)}</div>
            <div class="m-muted">${a.account_group === "cash" ? "Tiền mặt" : a.account_group === "bank" ? "Tài khoản" : "Tài sản"}</div>
          </div>
          <strong>${fmtMoney(a.balance)}</strong>
        </div>`
      )
      .join("");

    const recentTxs = [...state.snap.tables.finance_transactions].reverse().slice(0, 25);
    const txBox = document.getElementById("m-tx-list");
    if (!recentTxs.length) {
      txBox.innerHTML = `<div class="m-muted">Chưa có giao dịch tài chính nào.</div>`;
    } else {
      const labels = {
        expense_consumption: "Chi tiêu dùng",
        expense_liability: "Chi tiêu sản",
        expense_asset: "Mua tài sản",
        income: "Thu nhập",
        borrow: "Đi vay",
        lend: "Cho vay",
        transfer: "Chuyển khoản"
      };
      txBox.innerHTML = recentTxs
        .map(
          (t) => `
          <div class="m-item">
            <div style="min-width:0;flex:1;">
              <div class="m-item-title">${esc(t.description || labels[t.tx_type] || t.tx_type)}</div>
              <div class="m-chips">
                <span class="m-chip">${fmtShortDate(t.tx_date)}</span>
                <span class="m-chip">${esc(labels[t.tx_type] || t.tx_type)}</span>
              </div>
            </div>
            <strong style="color:${t.tx_type === "income" ? "var(--emerald)" : "#f8fafc"};">${fmtMoney(t.amount)}</strong>
          </div>`
        )
        .join("");
    }
  }

  function renderAll() {
    if (!state.snap) return;
    renderHeader();
    renderScheduleTab();
    renderPerformanceTab();
    renderNotesTab();
    renderFinanceTab();
  }

  // ==================== INTERACTIONS & EVENTS ====================
  function switchTab(tabName) {
    state.activeTab = tabName;
    for (const name of ["schedule", "performance", "notes", "finance"]) {
      document.getElementById(`tab-${name}`)?.classList.toggle("hidden", name !== tabName);
    }
    document.querySelectorAll(".m-tab-btn").forEach((b) => {
      b.classList.toggle("is-active", b.getAttribute("data-tab") === tabName);
    });
  }

  async function handleSmartCommand(rawText) {
    const txt = rawText.trim();
    if (!txt) return;

    // 1. Check quick money / expense utterance first (offline-instant or Gemini)
    const moneyClauses = parseVnMoneyClauses(txt);
    if (moneyClauses.length > 0) {
      await pushUndoSnapshot("Ghi giao dịch nhanh");
      for (const mc of moneyClauses) applyTransactionToSnap(mc);
      await store.saveSnapshot(state.snap);
      renderAll();
      const tot = moneyClauses.reduce((s, x) => s + x.amount, 0);
      showToast(`Đã lưu ${moneyClauses.length} giao dịch (${fmtMoney(tot)}) vào Tài chính.`);
      return;
    }

    // 2. If Gemini API Key is configured, let Gemini parse complex Vietnamese schedule/notes/Q&A
    if (state.secrets.gemini_api_key) {
      try {
        showToast("Đang phân tích bằng Gemini AI...");
        const parsed = await callGeminiJson(
          `Hôm nay là ${state.selectedDate}. Phân tích câu tiếng Việt sau của ${getAddressing().full}: "${txt}".
Trả về JSON:
{
  "kind": "schedule" | "note",
  "tasks": [{"title": "...", "target_date": "YYYY-MM-DD", "start_time": "HH:MM hoặc null", "end_time": "HH:MM hoặc null", "is_elearning": false}],
  "note_reply": "Ghi chú hoặc câu trả lời ngắn gọn nếu kind=note"
}`
        );
        await pushUndoSnapshot("Lệnh AI");
        const now = window.ThuKyDB.utcNowIso();
        if (parsed.kind === "schedule" && Array.isArray(parsed.tasks) && parsed.tasks.length) {
          for (const t of parsed.tasks) {
            const isEl = Boolean(t.is_elearning) || /e-?learning/i.test(t.title || "");
            state.snap.tables.schedule_items.push({
              id: window.ThuKyDB.nextId(state.snap.tables.schedule_items),
              title: String(t.title || txt).slice(0, 180),
              item_type: isEl ? "elearning" : "task",
              target_date: t.target_date || state.selectedDate,
              start_time: isEl ? null : t.start_time || null,
              end_time: isEl ? null : t.end_time || null,
              duration_minutes: 60,
              priority: 3,
              status: "pending",
              source: "mobile_ai",
              goal_id: null,
              location: isEl ? "E-learning" : "",
              notes: "",
              fingerprint: window.ThuKyDB.makeFingerprint(t.title || txt, t.target_date || state.selectedDate, t.start_time),
              created_at: now,
              updated_at: now
            });
          }
          await store.saveSnapshot(state.snap);
          renderAll();
          showToast(`Gemini đã thêm ${parsed.tasks.length} việc vào Lịch trình.`);
          return;
        }
        if (parsed.note_reply) {
          state.snap.tables.daily_notes.push({
            id: window.ThuKyDB.nextId(state.snap.tables.daily_notes),
            note_date: state.selectedDate,
            content: `[AI] ${parsed.note_reply}`,
            created_at: now,
            updated_at: now
          });
          await store.saveSnapshot(state.snap);
          renderAll();
          switchTab("notes");
          showToast("Đã lưu phản hồi Gemini vào Ghi chú.");
          return;
        }
      } catch (_) {
        // Fallback smoothly to offline task parser below
      }
    }

    // 3. Offline heuristic schedule parser
    await pushUndoSnapshot("Thêm việc nhanh");
    const now = window.ThuKyDB.utcNowIso();
    const tm = txt.match(/\b(\d{1,2})\s*(?:h|:)\s*(\d{2})?(?:\s*(?:-|đến)\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})?)?/i);
    let st = null;
    let et = null;
    if (tm) {
      const h1 = Math.min(23, Number(tm[1]));
      const m1 = Math.min(59, Number(tm[2] || 0));
      st = `${String(h1).padStart(2, "0")}:${String(m1).padStart(2, "0")}`;
      if (tm[3] != null) {
        const h2 = Math.min(23, Number(tm[3]));
        const m2 = Math.min(59, Number(tm[4] || 0));
        et = `${String(h2).padStart(2, "0")}:${String(m2).padStart(2, "0")}`;
      }
    }
    const isEl = /e-?learning/i.test(txt);
    state.snap.tables.schedule_items.push({
      id: window.ThuKyDB.nextId(state.snap.tables.schedule_items),
      title: txt.slice(0, 180),
      item_type: isEl ? "elearning" : "task",
      target_date: state.selectedDate,
      start_time: isEl ? null : st,
      end_time: isEl ? null : et,
      duration_minutes: 60,
      priority: 3,
      status: "pending",
      source: "mobile_quick",
      goal_id: null,
      location: isEl ? "E-learning" : "",
      notes: "",
      fingerprint: window.ThuKyDB.makeFingerprint(txt, state.selectedDate, st),
      created_at: now,
      updated_at: now
    });
    await store.saveSnapshot(state.snap);
    renderAll();
    showToast("Đã thêm vào Lịch trình.");
  }

  function wireEvents() {
    document.querySelectorAll(".m-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });

    document.getElementById("btn-m-undo")?.addEventListener("click", performUndo);
    window.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        performUndo();
      }
    });

    const openSettings = () => {
      const prof = state.snap.preferences.profile || {};
      document.getElementById("m-user-name").value = prof.user_name || "Bạn";
      const prEl = document.getElementById("m-user-pronoun");
      if (prEl) prEl.value = getAddressing().pronoun;
      document.getElementById("m-gemini-key").value = state.secrets.gemini_api_key || "";
      document.getElementById("m-gemini-model").value = state.secrets.gemini_model || "gemini-3.5-flash-lite";
      document.getElementById("m-gemini-status").textContent = state.secrets.gemini_api_key
        ? `Đã lưu Gemini Key (${state.secrets.gemini_model}).`
        : "Chưa cấu hình khóa API (vẫn chạy offline 100%).";
      document.getElementById("m-settings-modal").classList.remove("hidden");
    };
    document.getElementById("btn-m-settings")?.addEventListener("click", openSettings);
    document.getElementById("btn-m-sync")?.addEventListener("click", openSettings);
    document.getElementById("btn-close-settings")?.addEventListener("click", () => {
      document.getElementById("m-settings-modal").classList.add("hidden");
    });

    document.getElementById("m-smart-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inp = document.getElementById("m-smart-input");
      const val = inp.value;
      inp.value = "";
      await handleSmartCommand(val);
    });

    // Date navigation
    document.getElementById("btn-prev-day")?.addEventListener("click", () => {
      state.selectedDate = shiftDateStr(state.selectedDate, -1);
      renderAll();
    });
    document.getElementById("btn-next-day")?.addEventListener("click", () => {
      state.selectedDate = shiftDateStr(state.selectedDate, 1);
      renderAll();
    });
    document.getElementById("btn-today-jump")?.addEventListener("click", () => {
      state.selectedDate = localTodayStr();
      renderAll();
    });

    // Goals & Tasks
    document.getElementById("btn-toggle-goal-form")?.addEventListener("click", () => {
      document.getElementById("m-goal-form").classList.toggle("hidden");
    });
    document.getElementById("m-goal-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inp = document.getElementById("m-goal-title");
      const title = inp.value.trim();
      if (!title) return;
      await pushUndoSnapshot("Thêm mục tiêu");
      const now = window.ThuKyDB.utcNowIso();
      state.snap.tables.goals.push({
        id: window.ThuKyDB.nextId(state.snap.tables.goals),
        title,
        description: "",
        scope: "week",
        priority: 4,
        keywords: "",
        is_active: 1,
        created_at: now,
        updated_at: now
      });
      inp.value = "";
      document.getElementById("m-goal-form").classList.add("hidden");
      await store.saveSnapshot(state.snap);
      renderAll();
      showToast("Đã lưu mục tiêu tuần.");
    });

    document.getElementById("m-task-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const title = document.getElementById("m-task-title").value.trim();
      if (!title) return;
      await pushUndoSnapshot("Thêm việc");
      const itemType = document.getElementById("m-task-type").value;
      const isEl = itemType === "elearning";
      const st = isEl ? null : document.getElementById("m-task-start").value || null;
      const et = isEl ? null : document.getElementById("m-task-end").value || null;
      const gidRaw = document.getElementById("m-task-goal").value;
      const now = window.ThuKyDB.utcNowIso();
      state.snap.tables.schedule_items.push({
        id: window.ThuKyDB.nextId(state.snap.tables.schedule_items),
        title,
        item_type: itemType,
        target_date: state.selectedDate,
        start_time: st,
        end_time: et,
        duration_minutes: 60,
        priority: itemType === "deadline" ? 5 : 3,
        status: "pending",
        source: "mobile_manual",
        goal_id: gidRaw ? Number(gidRaw) : null,
        location: isEl ? "E-learning" : "",
        notes: "",
        fingerprint: window.ThuKyDB.makeFingerprint(title, state.selectedDate, st),
        created_at: now,
        updated_at: now
      });
      document.getElementById("m-task-title").value = "";
      await store.saveSnapshot(state.snap);
      renderAll();
      showToast("Đã thêm việc vào lịch.");
    });

    document.getElementById("m-schedule-list")?.addEventListener("click", async (e) => {
      const toggleId = e.target.getAttribute("data-toggle-task");
      if (toggleId) {
        await pushUndoSnapshot("Đổi trạng thái việc");
        const it = state.snap.tables.schedule_items.find((x) => Number(x.id) === Number(toggleId));
        if (it) {
          it.status = it.status === "done" ? "pending" : "done";
          it.updated_at = window.ThuKyDB.utcNowIso();
          await store.saveSnapshot(state.snap);
          renderAll();
        }
        return;
      }
      const delId = e.target.getAttribute("data-del-task");
      if (delId) {
        await pushUndoSnapshot("Xóa việc");
        state.snap.tables.schedule_items = state.snap.tables.schedule_items.filter(
          (x) => Number(x.id) !== Number(delId)
        );
        await store.saveSnapshot(state.snap);
        renderAll();
        showToast("Đã xóa việc (bấm ↶ để hoàn tác).");
      }
    });

    // Performance scope & quick +30m actual logs
    document.querySelectorAll("#m-perf-scope button").forEach((b) => {
      b.addEventListener("click", () => {
        state.perfScope = b.getAttribute("data-scope");
        document.querySelectorAll("#m-perf-scope button").forEach((x) => x.classList.toggle("is-active", x === b));
        renderPerformanceTab();
      });
    });

    document.querySelectorAll("[data-actual-cat]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const cat = btn.getAttribute("data-actual-cat");
        await pushUndoSnapshot("Ghi giờ thực tế");
        const dayLogs = state.snap.tables.actual_time_logs.filter((a) => a.log_date === state.selectedDate);
        const lastEnd = dayLogs.reduce((m, a) => Math.max(m, Number(a.end_min || 0)), 480);
        const startMin = Math.min(1410, lastEnd);
        state.snap.tables.actual_time_logs.push({
          id: window.ThuKyDB.nextId(state.snap.tables.actual_time_logs),
          log_date: state.selectedDate,
          start_min: startMin,
          end_min: Math.min(1440, startMin + 30),
          category: cat,
          source: "mobile_quick",
          note: "",
          created_at: window.ThuKyDB.utcNowIso()
        });
        await store.saveSnapshot(state.snap);
        renderPerformanceTab();
        showToast("Đã cộng +30p Thực tế.");
      });
    });

    // Notes & 5W1H Review
    document.getElementById("m-note-search")?.addEventListener("input", renderNotesTab);
    document.getElementById("m-note-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inp = document.getElementById("m-note-content");
      const content = inp.value.trim();
      if (!content) return;
      await pushUndoSnapshot("Lưu ghi chú");
      const now = window.ThuKyDB.utcNowIso();
      state.snap.tables.daily_notes.push({
        id: window.ThuKyDB.nextId(state.snap.tables.daily_notes),
        note_date: state.selectedDate,
        content,
        created_at: now,
        updated_at: now
      });
      inp.value = "";
      await store.saveSnapshot(state.snap);
      renderNotesTab();
      showToast("Đã lưu ghi chú.");
    });

    document.getElementById("m-notes-list")?.addEventListener("click", async (e) => {
      const delId = e.target.getAttribute("data-del-note");
      if (!delId) return;
      await pushUndoSnapshot("Xóa ghi chú");
      state.snap.tables.daily_notes = state.snap.tables.daily_notes.filter((n) => Number(n.id) !== Number(delId));
      await store.saveSnapshot(state.snap);
      renderNotesTab();
      showToast("Đã xóa ghi chú (bấm ↶ để hoàn tác).");
    });

    document.getElementById("m-kr-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inp = document.getElementById("m-kr-input");
      const raw = inp.value.trim();
      if (!raw) return;
      let condensed = `- **Cốt lõi:** ${raw}\n- **Ứng dụng:** Áp dụng vào mục tiêu hiện tại.\n- **Xem lại:** Ôn lại sau 3 ngày.`;
      let engine = "local";
      if (state.secrets.gemini_api_key) {
        try {
          const res = await callGeminiJson(
            `Chắt lọc nội dung kiến thức sau thành 3 ý 5W1H ngắn gọn tiếng Việt: "${raw}".
Trả về JSON: {"core": "...", "apply": "...", "review": "..."}`
          );
          condensed = `- **Cốt lõi:** ${res.core || raw}\n- **Ứng dụng:** ${res.apply || ""}\n- **Xem lại:** ${res.review || ""}`;
          engine = "gemini";
        } catch (_) {}
      }
      await pushUndoSnapshot("Lưu Review 5W1H");
      const now = window.ThuKyDB.utcNowIso();
      const idx = state.snap.tables.daily_knowledge_reviews.findIndex((r) => r.review_date === state.selectedDate);
      const rec = {
        id: idx >= 0 ? state.snap.tables.daily_knowledge_reviews[idx].id : window.ThuKyDB.nextId(state.snap.tables.daily_knowledge_reviews),
        review_date: state.selectedDate,
        raw_input: "",
        core_points_json: "[]",
        condensed_text: condensed,
        source_engine: engine,
        updated_at: now,
        is_locked: 0
      };
      if (idx >= 0) state.snap.tables.daily_knowledge_reviews[idx] = rec;
      else state.snap.tables.daily_knowledge_reviews.push(rec);
      inp.value = "";
      await store.saveSnapshot(state.snap);
      renderNotesTab();
      showToast("Đã lưu Review 5W1H.");
    });

    // Finance
    document.getElementById("btn-m-hide-money")?.addEventListener("click", async () => {
      state.snap.preferences.finance.hide_amounts = !state.snap.preferences.finance.hide_amounts;
      await store.saveSnapshot(state.snap);
      renderFinanceTab();
    });

    document.getElementById("btn-toggle-wallet-form")?.addEventListener("click", () => {
      document.getElementById("m-wallet-form").classList.toggle("hidden");
    });

    document.getElementById("m-wallet-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = document.getElementById("m-wallet-name").value.trim();
      if (!name) return;
      await pushUndoSnapshot("Tạo ví mới");
      const now = window.ThuKyDB.utcNowIso();
      state.snap.tables.finance_accounts.push({
        id: window.ThuKyDB.nextId(state.snap.tables.finance_accounts),
        name,
        account_group: document.getElementById("m-wallet-group").value,
        asset_subtype: "general",
        balance: Number(document.getElementById("m-wallet-balance").value || 0),
        stock_symbol: "",
        quantity: 0,
        cost_price: 0,
        current_price: 0,
        last_price_at: "",
        is_active: 1,
        created_at: now,
        updated_at: now
      });
      document.getElementById("m-wallet-name").value = "";
      document.getElementById("m-wallet-form").classList.add("hidden");
      await store.saveSnapshot(state.snap);
      renderFinanceTab();
      showToast("Đã thêm ví mới.");
    });

    document.getElementById("m-fin-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const amt = Number(document.getElementById("m-fin-amount").value || 0);
      if (amt <= 0) return;
      await pushUndoSnapshot("Ghi giao dịch");
      applyTransactionToSnap({
        tx_type: document.getElementById("m-fin-type").value,
        amount: amt,
        account_id: Number(document.getElementById("m-fin-account").value),
        description: document.getElementById("m-fin-desc").value.trim() || "Giao dịch",
        tx_date: state.selectedDate
      });
      document.getElementById("m-fin-amount").value = "";
      document.getElementById("m-fin-desc").value = "";
      await store.saveSnapshot(state.snap);
      renderFinanceTab();
      showToast("Đã lưu giao dịch tài chính.");
    });

    // Settings: Profile, Gemini Key & 2-Way JSON Export/Import
    document.querySelectorAll("#m-pronoun-chips [data-m-pronoun]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const prEl = document.getElementById("m-user-pronoun");
        if (prEl) prEl.value = btn.dataset.mPronoun || "anh";
      });
    });
    document.getElementById("btn-save-profile")?.addEventListener("click", async () => {
      const name = document.getElementById("m-user-name").value.trim() || "Bạn";
      const pronoun = (document.getElementById("m-user-pronoun")?.value || "bạn").trim() || "bạn";
      const gender = ["chị", "chi", "cô", "co", "dì", "di", "bà", "ba"].includes(pronoun.toLowerCase()) ? "female" : "male";
      state.snap.preferences.profile = { user_name: name, gender, pronoun, setup_completed: true };
      state.snap.preferences.urgency_tiers.tier_4.label = `Em nhắc ${pronoun}`;
      await store.saveSnapshot(state.snap);
      renderAll();
      showToast(`Đã lưu hồ sơ: ${getAddressing().title}`);
    });

    document.getElementById("btn-test-gemini")?.addEventListener("click", async () => {
      const key = document.getElementById("m-gemini-key").value.trim();
      const model = document.getElementById("m-gemini-model").value;
      state.secrets = await store.saveSecrets({ gemini_api_key: key, gemini_model: model });
      const stEl = document.getElementById("m-gemini-status");
      if (!key) {
        stEl.textContent = "Đã xóa khóa Gemini (chạy chế độ Offline).";
        return showToast("Đã lưu chế độ Offline.");
      }
      stEl.textContent = "Đang kiểm tra kết nối Gemini...";
      try {
        await callGeminiJson('Trả về JSON: {"ok": true}');
        stEl.textContent = `Kết nối thành công (${state.secrets.gemini_model})!`;
        showToast("Kết nối Gemini thành công!");
      } catch (err) {
        stEl.textContent = `Lỗi kết nối: ${err.message}`;
        showToast(`Lỗi Gemini: ${err.message}`, true);
      }
    });

    document.getElementById("btn-export-json")?.addEventListener("click", async () => {
      const payload = await store.exportBackupJson();
      const jsonStr = JSON.stringify(payload, null, 2);
      const fname = `thuky_sync_${localTodayStr().replace(/-/g, "")}.json`;
      const blob = new Blob([jsonStr], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      showToast(`Đã xuất tệp ${fname} tương thích 100% với Laptop.`);
    });

    document.getElementById("input-import-json")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        await pushUndoSnapshot("Nhập JSON từ Laptop");
        const res = await store.importBackupJson(parsed);
        state.snap = res.snapshot;
        renderAll();
        showToast(`Đồng bộ thành công (+${res.totalRestored} bản ghi mới, giữ nguyên 100% dữ liệu cũ).`);
      } catch (err) {
        showToast(`Lỗi nhập JSON: ${err.message}`, true);
      } finally {
        e.target.value = "";
      }
    });
    // First-run welcome onboarding modal
    document.querySelectorAll("#m-welcome-pronoun-chips [data-mw-pronoun]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const el = document.getElementById("m-welcome-pronoun");
        if (el) el.value = btn.dataset.mwPronoun || "bạn";
      });
    });

    const finishMobileWelcome = async (saveInputs) => {
      const rawName = (document.getElementById("m-welcome-name")?.value || "").trim();
      const rawPronoun = (document.getElementById("m-welcome-pronoun")?.value || "").trim() || "bạn";
      const apiKey = (document.getElementById("m-welcome-gemini-key")?.value || "").trim();
      const name = saveInputs && rawName ? rawName : "Bạn";
      const pronoun = saveInputs ? rawPronoun : "bạn";
      const gender = ["chị", "chi", "cô", "co", "dì", "di", "bà", "ba"].includes(pronoun.toLowerCase()) ? "female" : "male";
      state.snap.preferences.profile = { user_name: name, gender, pronoun, setup_completed: true };
      state.snap.preferences.urgency_tiers.tier_4.label = `Em nhắc ${pronoun}`;
      await store.saveSnapshot(state.snap);
      if (saveInputs && apiKey) {
        state.secrets = await store.saveSecrets({ gemini_api_key: apiKey, gemini_model: state.secrets.gemini_model || "gemini-3.5-flash-lite" });
      }
      document.getElementById("m-welcome-modal")?.classList.add("hidden");
      renderAll();
      showToast(saveInputs ? `Xin chào ${getAddressing().full}!` : "Đã sẵn sàng sử dụng!");
    };

    document.getElementById("m-welcome-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      await finishMobileWelcome(true);
    });
    document.getElementById("btn-m-welcome-skip")?.addEventListener("click", async () => {
      await finishMobileWelcome(false);
    });
  }

  function needsMobileFirstRunSetup() {
    const prof = state.snap?.preferences?.profile || {};
    if (prof.setup_completed) return false;
    const hasGoals = (state.snap?.tables?.goals || []).length > 0;
    const hasSched = (state.snap?.tables?.schedule_items || []).length > 0;
    const hasKey = Boolean((state.secrets?.gemini_api_key || "").trim());
    return !hasGoals && !hasSched && !hasKey;
  }

  async function boot() {
    state.snap = await store.loadSnapshot();
    state.secrets = await store.loadSecrets();
    wireEvents();
    renderAll();
    if (needsMobileFirstRunSetup()) {
      document.getElementById("m-welcome-modal")?.classList.remove("hidden");
    }
    if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
      navigator.serviceWorker.register("./service-worker.js").catch(() => {});
    }
  }

  boot();
})();
