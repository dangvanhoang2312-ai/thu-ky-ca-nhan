/* Local IndexedDB storage & 2-way lossless JSON sync compatible 100% with Laptop SQLite PreferencesManager */
(function (root) {
  "use strict";

  const DB_NAME = "ThuKyCuaHoangMobileDB";
  const DB_VERSION = 1;

  const BACKUP_TABLES = [
    "goals",
    "fixed_routines",
    "daily_routine_overrides",
    "free_time_activities",
    "schedule_items",
    "notes",
    "daily_notes",
    "qa_categories",
    "qa_items",
    "daily_knowledge_reviews",
    "daily_summaries",
    "daily_morning_logs",
    "time_checkins",
    "user_preferences",
    "voice_lexicon",
    "actual_time_logs",
    "discipline_events",
    "mood_entries",
    "proactive_pings",
    "finance_accounts",
    "finance_debts",
    "finance_transactions",
    "finance_nav_snapshots"
  ];

  const DEFAULT_PREFERENCES = {
    urgency_tiers: {
      tier_1: { label: "Cứ từ từ", color: "#94a3b8", min_days: 16 },
      tier_2: { label: "Chuẩn bị dần đi", color: "#2dd4bf", min_days: 8 },
      tier_3: { label: "Sắp tới rồi, sắp tới rồi", color: "#38bdf8", min_days: 4 },
      tier_4: { label: "Em nhắc anh", color: "#f59e0b", min_days: 0 }
    },
    groups: {
      fixed: { label: "Hàng ngày", color: "#a78bfa" },
      deadline: { label: "Deadline", color: "#ef4444" }
    },
    model_888: {
      sleep_hours: 8.0,
      work_hours: 8.0,
      free_hours: 8.0,
      sleep_start: "00:00",
      sleep_end: "08:00"
    },
    ruler: { step_minutes: 5 },
    conflict_policy: "carve",
    display: {
      font_scale: "normal",
      density: "normal",
      zoom_pct: 100,
      show_weekly_goals: true,
      show_zigzag: true,
      show_history: true,
      show_knowledge_review: true,
      show_finish_estimate: true
    },
    sleep_causal: { prep_minutes: 15, commute_minutes: 25, target_sleep_hours: 8.0 },
    proactive: {
      enabled: true,
      base_interval_minutes: 10,
      toast_multiplier: 2.0,
      work_flow_multiplier: 2.0,
      free_nudge_multiplier: 1.2,
      idle_threshold_minutes: 5,
      mood_every_n_pings: 4
    },
    system: { run_on_windows_startup: false },
    profile: { user_name: "Bạn", gender: "male", pronoun: "bạn", setup_completed: false },
    finance: {
      hide_amounts: false,
      monthly_budget: { expense_consumption: 0.0, expense_liability: 0.0 }
    },
    portal: { url: "https://portal.ut.edu.vn" }
  };

  function utcNowIso() {
    return new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00");
  }

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function deepMerge(base, override) {
    const out = deepClone(base || {});
    if (!override || typeof override !== "object") return out;
    for (const k of Object.keys(override)) {
      const v = override[k];
      if (v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" && !Array.isArray(out[k])) {
        out[k] = deepMerge(out[k], v);
      } else {
        out[k] = deepClone(v);
      }
    }
    return out;
  }

  function foldVn(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim();
  }

  function makeFingerprint(title, targetDate, startTime) {
    const raw = `${foldVn(title)}|${String(targetDate || "").trim()}|${String(startTime || "").trim()}`;
    let h1 = 0xdeadbeef ^ raw.length;
    let h2 = 0x41c6ce57 ^ raw.length;
    for (let i = 0; i < raw.length; i++) {
      const ch = raw.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return "mob_" + (h2 >>> 0).toString(16).padStart(8, "0") + (h1 >>> 0).toString(16).padStart(8, "0");
  }

  function createEmptySnapshot() {
    const tables = {};
    for (const t of BACKUP_TABLES) tables[t] = [];
    const now = utcNowIso();
    tables.finance_accounts = [
      {
        id: 1,
        name: "Tiền tài khoản",
        account_group: "bank",
        asset_subtype: "general",
        balance: 0,
        stock_symbol: "",
        quantity: 0,
        cost_price: 0,
        current_price: 0,
        last_price_at: "",
        is_active: 1,
        created_at: now,
        updated_at: now
      },
      {
        id: 2,
        name: "Tiền mặt",
        account_group: "cash",
        asset_subtype: "general",
        balance: 0,
        stock_symbol: "",
        quantity: 0,
        cost_price: 0,
        current_price: 0,
        last_price_at: "",
        is_active: 1,
        created_at: now,
        updated_at: now
      }
    ];
    const prefs = deepClone(DEFAULT_PREFERENCES);
    tables.user_preferences = [
      { pref_key: "ui_and_rules", pref_json: JSON.stringify(prefs), updated_at: now }
    ];
    return { preferences: prefs, tables };
  }

  function nextId(rows) {
    let maxId = 0;
    for (const r of rows || []) {
      const n = Number(r && r.id);
      if (Number.isFinite(n) && n > maxId) maxId = n;
    }
    return maxId + 1;
  }

  /**
   * Pure, deterministic safe-merge of Laptop/Mobile backup JSON (never deletes existing records, full FK remapping).
   */
  function mergeBackupIntoSnapshot(currentSnap, payload) {
    if (!payload || typeof payload !== "object" || !payload.tables || typeof payload.tables !== "object") {
      throw new Error("Tệp JSON không đúng định dạng Thư ký (thiếu trường 'tables').");
    }
    const snap = deepClone(currentSnap || createEmptySnapshot());
    for (const t of BACKUP_TABLES) {
      if (!Array.isArray(snap.tables[t])) snap.tables[t] = [];
    }
    const tablesIn = payload.tables;
    const restoredCounts = {};
    for (const t of BACKUP_TABLES) restoredCounts[t] = 0;

    const goalIdMap = new Map();
    const schedIdMap = new Map();
    const qaCatIdMap = new Map();
    const finAccIdMap = new Map();
    const finDebtIdMap = new Map();

    // 1. goals
    for (const rec of tablesIn.goals || []) {
      if (!rec || typeof rec !== "object") continue;
      const oldId = rec.id;
      const ex = snap.tables.goals.find(
        (g) =>
          String(g.title || "") === String(rec.title || "") &&
          String(g.scope || "day") === String(rec.scope || "day") &&
          String(g.created_at || "") === String(rec.created_at || "")
      );
      if (ex) {
        if (oldId != null) goalIdMap.set(Number(oldId), Number(ex.id));
        continue;
      }
      const newId = nextId(snap.tables.goals);
      const copy = deepClone(rec);
      copy.id = newId;
      snap.tables.goals.push(copy);
      restoredCounts.goals += 1;
      if (oldId != null) goalIdMap.set(Number(oldId), newId);
    }

    // 2. free_time_activities
    for (const rec of tablesIn.free_time_activities || []) {
      if (!rec || typeof rec !== "object") continue;
      const ex = snap.tables.free_time_activities.find(
        (x) =>
          String(x.title || "") === String(rec.title || "") &&
          Number(x.est_minutes || 30) === Number(rec.est_minutes || 30) &&
          String(x.created_at || "") === String(rec.created_at || "")
      );
      if (ex) continue;
      const copy = deepClone(rec);
      copy.id = nextId(snap.tables.free_time_activities);
      if (copy.goal_id != null) copy.goal_id = goalIdMap.get(Number(copy.goal_id)) ?? null;
      snap.tables.free_time_activities.push(copy);
      restoredCounts.free_time_activities += 1;
    }

    // 3. schedule_items
    for (const rec of tablesIn.schedule_items || []) {
      if (!rec || typeof rec !== "object") continue;
      const oldId = rec.id;
      let ex = null;
      if (rec.fingerprint) {
        ex = snap.tables.schedule_items.find((s) => s.fingerprint && s.fingerprint === rec.fingerprint);
      }
      if (!ex) {
        ex = snap.tables.schedule_items.find(
          (s) =>
            String(s.title || "") === String(rec.title || "") &&
            String(s.target_date || "") === String(rec.target_date || "") &&
            String(s.start_time || "") === String(rec.start_time || "") &&
            String(s.end_time || "") === String(rec.end_time || "") &&
            String(s.created_at || "") === String(rec.created_at || "")
        );
      }
      if (ex) {
        if (oldId != null) schedIdMap.set(Number(oldId), Number(ex.id));
        continue;
      }
      const newId = nextId(snap.tables.schedule_items);
      const copy = deepClone(rec);
      copy.id = newId;
      if (!copy.fingerprint) {
        copy.fingerprint = makeFingerprint(copy.title, copy.target_date, copy.start_time);
      }
      if (copy.goal_id != null) copy.goal_id = goalIdMap.get(Number(copy.goal_id)) ?? null;
      snap.tables.schedule_items.push(copy);
      restoredCounts.schedule_items += 1;
      if (oldId != null) schedIdMap.set(Number(oldId), newId);
    }

    // 4. qa_categories & qa_items
    for (const rec of tablesIn.qa_categories || []) {
      if (!rec || typeof rec !== "object") continue;
      const oldId = rec.id;
      const ex = snap.tables.qa_categories.find((c) => String(c.name || "") === String(rec.name || ""));
      if (ex) {
        if (oldId != null) qaCatIdMap.set(Number(oldId), Number(ex.id));
        continue;
      }
      const newId = nextId(snap.tables.qa_categories);
      const copy = deepClone(rec);
      copy.id = newId;
      snap.tables.qa_categories.push(copy);
      restoredCounts.qa_categories += 1;
      if (oldId != null) qaCatIdMap.set(Number(oldId), newId);
    }
    for (const rec of tablesIn.qa_items || []) {
      if (!rec || typeof rec !== "object") continue;
      const mappedCid = rec.category_id != null ? qaCatIdMap.get(Number(rec.category_id)) : null;
      if (mappedCid == null) continue;
      const ex = snap.tables.qa_items.find(
        (q) =>
          Number(q.category_id) === mappedCid &&
          String(q.question || "") === String(rec.question || "") &&
          String(q.created_at || "") === String(rec.created_at || "")
      );
      if (ex) continue;
      const copy = deepClone(rec);
      copy.id = nextId(snap.tables.qa_items);
      copy.category_id = mappedCid;
      snap.tables.qa_items.push(copy);
      restoredCounts.qa_items += 1;
    }

    // 5. finance_accounts
    for (const rec of tablesIn.finance_accounts || []) {
      if (!rec || typeof rec !== "object") continue;
      const oldId = rec.id;
      const name = String(rec.name || "").trim();
      if (!name) continue;
      const ex = snap.tables.finance_accounts.find((a) => String(a.name || "").toLowerCase() === name.toLowerCase());
      if (ex) {
        if (oldId != null) finAccIdMap.set(Number(oldId), Number(ex.id));
        const txCnt = snap.tables.finance_transactions.filter(
          (t) => Number(t.account_id) === Number(ex.id) || Number(t.target_account_id) === Number(ex.id)
        ).length;
        const debtCnt = snap.tables.finance_debts.filter((d) => Number(d.account_id) === Number(ex.id)).length;
        const isBlank = Number(ex.balance || 0) === 0 && Number(ex.quantity || 0) === 0 && txCnt === 0 && debtCnt === 0;
        if (isBlank && (Number(rec.balance || 0) !== 0 || Number(rec.quantity || 0) !== 0)) {
          ex.account_group = rec.account_group || ex.account_group;
          ex.asset_subtype = rec.asset_subtype || ex.asset_subtype;
          ex.balance = Number(rec.balance || 0);
          ex.stock_symbol = String(rec.stock_symbol || "");
          ex.quantity = Number(rec.quantity || 0);
          ex.cost_price = Number(rec.cost_price || 0);
          ex.current_price = Number(rec.current_price || 0);
          ex.last_price_at = String(rec.last_price_at || "");
          ex.is_active = rec.is_active != null ? Number(rec.is_active) : 1;
          ex.updated_at = rec.updated_at || utcNowIso();
          restoredCounts.finance_accounts += 1;
        }
        continue;
      }
      const newId = nextId(snap.tables.finance_accounts);
      const copy = deepClone(rec);
      copy.id = newId;
      snap.tables.finance_accounts.push(copy);
      restoredCounts.finance_accounts += 1;
      if (oldId != null) finAccIdMap.set(Number(oldId), newId);
    }

    // 6. finance_debts
    for (const rec of tablesIn.finance_debts || []) {
      if (!rec || typeof rec !== "object") continue;
      const oldId = rec.id;
      const ex = snap.tables.finance_debts.find(
        (d) =>
          String(d.debt_type || "") === String(rec.debt_type || "") &&
          String(d.counterparty || "") === String(rec.counterparty || "") &&
          Number(d.principal || 0) === Number(rec.principal || 0) &&
          String(d.debt_date || "") === String(rec.debt_date || "") &&
          String(d.created_at || "") === String(rec.created_at || "")
      );
      if (ex) {
        if (oldId != null) finDebtIdMap.set(Number(oldId), Number(ex.id));
        continue;
      }
      const newId = nextId(snap.tables.finance_debts);
      const copy = deepClone(rec);
      copy.id = newId;
      if (copy.account_id != null) copy.account_id = finAccIdMap.get(Number(copy.account_id)) ?? null;
      snap.tables.finance_debts.push(copy);
      restoredCounts.finance_debts += 1;
      if (oldId != null) finDebtIdMap.set(Number(oldId), newId);
    }

    // 7. finance_transactions
    for (const rec of tablesIn.finance_transactions || []) {
      if (!rec || typeof rec !== "object") continue;
      const ex = snap.tables.finance_transactions.find(
        (t) =>
          String(t.tx_date || "") === String(rec.tx_date || "") &&
          String(t.tx_type || "") === String(rec.tx_type || "") &&
          Number(t.amount || 0) === Number(rec.amount || 0) &&
          String(t.description || "") === String(rec.description || "") &&
          String(t.created_at || "") === String(rec.created_at || "")
      );
      if (ex) continue;
      const copy = deepClone(rec);
      copy.id = nextId(snap.tables.finance_transactions);
      if (copy.account_id != null) copy.account_id = finAccIdMap.get(Number(copy.account_id)) ?? copy.account_id;
      if (copy.target_account_id != null) {
        copy.target_account_id = finAccIdMap.get(Number(copy.target_account_id)) ?? copy.target_account_id;
      }
      if (copy.debt_id != null) copy.debt_id = finDebtIdMap.get(Number(copy.debt_id)) ?? null;
      snap.tables.finance_transactions.push(copy);
      restoredCounts.finance_transactions += 1;
    }

    // 8. actual_time_logs & discipline_events
    for (const rec of tablesIn.actual_time_logs || []) {
      if (!rec || typeof rec !== "object") continue;
      const ex = snap.tables.actual_time_logs.find(
        (a) =>
          String(a.log_date || "") === String(rec.log_date || "") &&
          Number(a.start_min || 0) === Number(rec.start_min || 0) &&
          Number(a.end_min || 0) === Number(rec.end_min || 0) &&
          String(a.category || "") === String(rec.category || "") &&
          String(a.created_at || "") === String(rec.created_at || "")
      );
      if (ex) continue;
      const copy = deepClone(rec);
      copy.id = nextId(snap.tables.actual_time_logs);
      if (copy.task_id != null) copy.task_id = schedIdMap.get(Number(copy.task_id)) ?? null;
      snap.tables.actual_time_logs.push(copy);
      restoredCounts.actual_time_logs += 1;
    }

    for (const rec of tablesIn.discipline_events || []) {
      if (!rec || typeof rec !== "object") continue;
      const ex = snap.tables.discipline_events.find(
        (d) =>
          String(d.event_date || "") === String(rec.event_date || "") &&
          String(d.event_type || "") === String(rec.event_type || "") &&
          String(d.title || "") === String(rec.title || "") &&
          String(d.created_at || "") === String(rec.created_at || "")
      );
      if (ex) continue;
      const copy = deepClone(rec);
      copy.id = nextId(snap.tables.discipline_events);
      if (copy.task_id != null) copy.task_id = schedIdMap.get(Number(copy.task_id)) ?? null;
      snap.tables.discipline_events.push(copy);
      restoredCounts.discipline_events += 1;
    }

    // 9. Natural-key deduped tables
    const naturalSpecs = [
      ["fixed_routines", ["title", "start_time", "end_time", "created_at"]],
      ["notes", ["title", "created_at"]],
      ["daily_notes", ["note_date", "content", "created_at"]],
      ["time_checkins", ["log_date", "checkin_time", "category", "created_at"]],
      ["mood_entries", ["entry_date", "entry_time", "compact_note", "created_at"]],
      ["proactive_pings", ["ping_date", "ping_time", "ping_min", "created_at"]]
    ];
    for (const [tbl, keys] of naturalSpecs) {
      for (const rec of tablesIn[tbl] || []) {
        if (!rec || typeof rec !== "object") continue;
        const ex = snap.tables[tbl].find((row) => keys.every((k) => String(row[k] ?? "") === String(rec[k] ?? "")));
        if (ex) continue;
        const copy = deepClone(rec);
        copy.id = nextId(snap.tables[tbl]);
        snap.tables[tbl].push(copy);
        restoredCounts[tbl] += 1;
      }
    }

    // 10. Unique-keyed tables
    const uniqueSpecs = [
      ["daily_routine_overrides", ["override_date", "routine_key"], false],
      ["daily_knowledge_reviews", ["review_date"], false],
      ["daily_summaries", ["summary_date"], false],
      ["daily_morning_logs", ["log_date"], false],
      ["voice_lexicon", ["wrong_phrase"], false],
      ["finance_nav_snapshots", ["snapshot_date"], true]
    ];
    for (const [tbl, ukeys, replaceExisting] of uniqueSpecs) {
      for (const rec of tablesIn[tbl] || []) {
        if (!rec || typeof rec !== "object") continue;
        const idx = snap.tables[tbl].findIndex((row) => ukeys.every((k) => String(row[k] ?? "") === String(rec[k] ?? "")));
        if (idx >= 0) {
          if (replaceExisting) {
            snap.tables[tbl][idx] = deepClone(rec);
            restoredCounts[tbl] += 1;
          }
          continue;
        }
        const copy = deepClone(rec);
        if (!("snapshot_date" in copy)) copy.id = nextId(snap.tables[tbl]);
        snap.tables[tbl].push(copy);
        restoredCounts[tbl] += 1;
      }
    }

    if (payload.preferences && typeof payload.preferences === "object") {
      snap.preferences = deepMerge(snap.preferences || DEFAULT_PREFERENCES, payload.preferences);
    }
    snap.tables.user_preferences = [
      {
        pref_key: "ui_and_rules",
        pref_json: JSON.stringify(snap.preferences),
        updated_at: utcNowIso()
      }
    ];

    const totalRestored = Object.values(restoredCounts).reduce((a, b) => a + b, 0);
    return { snapshot: snap, restoredCounts, totalRestored };
  }

  function buildExportPayloadFromSnapshot(snap) {
    const cleanTables = {};
    for (const t of BACKUP_TABLES) {
      cleanTables[t] = deepClone((snap.tables && snap.tables[t]) || []);
    }
    const prefs = deepMerge(DEFAULT_PREFERENCES, snap.preferences || {});
    cleanTables.user_preferences = [
      { pref_key: "ui_and_rules", pref_json: JSON.stringify(prefs), updated_at: utcNowIso() }
    ];
    return {
      schema_version: 2,
      app: "ThuKyCuaHoang",
      exported_at: utcNowIso(),
      preferences: prefs,
      tables: cleanTables
    };
  }

  // IndexedDB Driver for Mobile Browser / PWA / Capacitor WebView
  class MobileIndexedDBStore {
    constructor() {
      this.db = null;
      this.memoryFallback = null;
    }

    async open() {
      if (this.db) return this.db;
      if (typeof indexedDB === "undefined") {
        if (!this.memoryFallback) {
          this.memoryFallback = {
            snapshot: createEmptySnapshot(),
            secrets: { gemini_api_key: "", gemini_model: "gemini-3.5-flash-lite" }
          };
        }
        return null;
      }
      return new Promise((resolve, reject) => {
        const req = indexedDB.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = (ev) => {
          const db = ev.target.result;
          if (!db.objectStoreNames.contains("app_state")) {
            db.createObjectStore("app_state", { keyPath: "key" });
          }
          if (!db.objectStoreNames.contains("device_secrets")) {
            db.createObjectStore("device_secrets", { keyPath: "key" });
          }
        };
        req.onsuccess = () => {
          this.db = req.result;
          resolve(this.db);
        };
        req.onerror = () => reject(req.error || new Error("Không mở được IndexedDB."));
      });
    }

    async _getRecord(storeName, key) {
      const db = await this.open();
      if (!db) {
        if (storeName === "device_secrets") return { key, value: this.memoryFallback.secrets };
        return { key, value: this.memoryFallback.snapshot };
      }
      return new Promise((resolve, reject) => {
        const tx = db.transaction(storeName, "readonly");
        const req = tx.objectStore(storeName).get(key);
        req.onsuccess = () => resolve(req.result || null);
        req.onerror = () => reject(req.error);
      });
    }

    async _putRecord(storeName, key, value) {
      const db = await this.open();
      if (!db) {
        if (storeName === "device_secrets") this.memoryFallback.secrets = deepClone(value);
        else this.memoryFallback.snapshot = deepClone(value);
        return;
      }
      return new Promise((resolve, reject) => {
        const tx = db.transaction(storeName, "readwrite");
        tx.objectStore(storeName).put({ key, value, updated_at: utcNowIso() });
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    }

    async loadSnapshot() {
      const rec = await this._getRecord("app_state", "main_snapshot");
      if (rec && rec.value && rec.value.tables) {
        const snap = rec.value;
        for (const t of BACKUP_TABLES) {
          if (!Array.isArray(snap.tables[t])) snap.tables[t] = [];
        }
        snap.preferences = deepMerge(DEFAULT_PREFERENCES, snap.preferences || {});
        return snap;
      }
      const fresh = createEmptySnapshot();
      await this.saveSnapshot(fresh);
      return fresh;
    }

    async saveSnapshot(snap) {
      snap.preferences = deepMerge(DEFAULT_PREFERENCES, snap.preferences || {});
      snap.tables.user_preferences = [
        {
          pref_key: "ui_and_rules",
          pref_json: JSON.stringify(snap.preferences),
          updated_at: utcNowIso()
        }
      ];
      await this._putRecord("app_state", "main_snapshot", snap);
      return snap;
    }

    async loadSecrets() {
      const rec = await this._getRecord("device_secrets", "gemini");
      const val = (rec && rec.value) || {};
      return {
        gemini_api_key: String(val.gemini_api_key || "").trim(),
        gemini_model: String(val.gemini_model || "gemini-3.5-flash-lite").trim() || "gemini-3.5-flash-lite"
      };
    }

    async saveSecrets(partial) {
      const cur = await this.loadSecrets();
      const next = {
        gemini_api_key: partial.gemini_api_key != null ? String(partial.gemini_api_key).trim() : cur.gemini_api_key,
        gemini_model: partial.gemini_model != null ? String(partial.gemini_model).trim() : cur.gemini_model
      };
      await this._putRecord("device_secrets", "gemini", next);
      return next;
    }

    async exportBackupJson() {
      const snap = await this.loadSnapshot();
      return buildExportPayloadFromSnapshot(snap);
    }

    async importBackupJson(payload) {
      const cur = await this.loadSnapshot();
      const merged = mergeBackupIntoSnapshot(cur, payload);
      await this.saveSnapshot(merged.snapshot);
      return merged;
    }
  }

  const api = {
    BACKUP_TABLES,
    DEFAULT_PREFERENCES,
    utcNowIso,
    deepClone,
    deepMerge,
    foldVn,
    makeFingerprint,
    nextId,
    createEmptySnapshot,
    mergeBackupIntoSnapshot,
    buildExportPayloadFromSnapshot,
    MobileIndexedDBStore
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.ThuKyDB = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
