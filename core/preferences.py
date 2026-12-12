"""User customization preferences & safe JSON Backup/Restore stored in SQLite user_preferences."""

from __future__ import annotations

import copy
from datetime import datetime
import json
import os
from pathlib import Path
import re
from typing import Any

from core.database import DatabaseManager, utc_now_iso

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
AUTO_BACKUP_MAX_FILES = 5
AUTO_BACKUP_FILENAME_RE = re.compile(r"^auto_backup_\d{8}_\d{6}(?:_\d+)?\.json$")

DEFAULT_PREFERENCES: dict[str, Any] = {
    "urgency_tiers": {
        "tier_1": {"label": "Cứ từ từ", "color": "#94a3b8", "min_days": 16},
        "tier_2": {"label": "Chuẩn bị dần đi", "color": "#2dd4bf", "min_days": 8},
        "tier_3": {"label": "Sắp tới rồi, sắp tới rồi", "color": "#38bdf8", "min_days": 4},
        "tier_4": {"label": "Em nhắc anh", "color": "#f59e0b", "min_days": 0},
    },
    "groups": {
        "fixed": {"label": "Hàng ngày", "color": "#a78bfa"},
        "deadline": {"label": "Deadline", "color": "#ef4444"},
    },
    "model_888": {
        "sleep_hours": 8.0,
        "work_hours": 8.0,
        "free_hours": 8.0,
        "sleep_start": "00:00",
        "sleep_end": "08:00",
    },
    "ruler": {
        "step_minutes": 5,
    },
    "conflict_policy": "carve",  # "carve" | "shift" | "split"
    "display": {
        "font_scale": "normal",     # "compact" | "normal" | "large"
        "density": "normal",        # "compact" | "normal" | "comfortable"
        "zoom_pct": 100,            # 75..150 (%) via Ctrl + Scroll / Ctrl + +/-/0
        "show_weekly_goals": True,
        "show_zigzag": True,
        "show_history": True,
        "show_knowledge_review": True,
        "show_finish_estimate": True,
    },
    "sleep_causal": {
        "prep_minutes": 15,         # Vệ sinh cá nhân & chuẩn bị buổi sáng
        "commute_minutes": 25,      # Thời gian di chuyển tới trường / địa điểm
        "target_sleep_hours": 8.0,  # Chuẩn ngủ mục tiêu cho Neo dậy ngày mai
    },
    "proactive": {
        "enabled": True,
        "base_interval_minutes": 10,     # 5..60m in-app (default 10p, editable in Settings)
        "toast_multiplier": 2.0,         # Windows Toast interval = 2x in-app (half frequency)
        "work_flow_multiplier": 2.0,     # Working -> halve frequency (2x interval to protect Flow)
        "free_nudge_multiplier": 1.2,    # Free/Playing -> 1.2x frequency (interval / 1.2)
        "idle_threshold_minutes": 5,     # Pause accumulation after 5m idle
        "mood_every_n_pings": 4,         # Periodic brief emotion check-in
    },
    "system": {
        "run_on_windows_startup": False,
    },
    "profile": {
        "user_name": "Hoàng",
        "gender": "male",  # "male" -> "anh", "female" -> "chị" (legacy fallback)
        "pronoun": "anh",  # Preset (anh/chị/cô/dì/chú/bác/bạn) or any custom title (ông chủ, sếp, ký chủ...)
    },
    "finance": {
        "hide_amounts": False,
        "monthly_budget": {
            "expense_consumption": 0.0,
            "expense_liability": 0.0,
        },
    },
    "portal": {
        "url": "https://portal.ut.edu.vn",
    },
}

BACKUP_TABLES: tuple[str, ...] = (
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
    "finance_nav_snapshots",
    "finance_reports",
    "plan_steps",
)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _sanitize_hex(val: Any, fallback: str) -> str:
    s = str(val or "").strip()
    return s if HEX_COLOR_RE.match(s) else fallback


def _sanitize_hhmm(val: Any, fallback: str) -> str:
    s = str(val or "").strip()
    return s if HHMM_RE.match(s) else fallback


def sanitize_preferences(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and clamp user preferences while keeping every field complete."""
    merged = _deep_merge(DEFAULT_PREFERENCES, raw or {})

    # 1. Urgency tiers
    tiers = merged["urgency_tiers"]
    defaults_t = DEFAULT_PREFERENCES["urgency_tiers"]
    for key in ("tier_1", "tier_2", "tier_3", "tier_4"):
        t = tiers.get(key) if isinstance(tiers.get(key), dict) else {}
        d = defaults_t[key]
        lbl = str(t.get("label") or d["label"]).strip()[:48] or d["label"]
        col = _sanitize_hex(t.get("color"), d["color"])
        try:
            md = max(0, min(365, int(t.get("min_days", d["min_days"]))))
        except (TypeError, ValueError):
            md = d["min_days"]
        tiers[key] = {"label": lbl, "color": col, "min_days": md}
    # Ensure monotonic descending thresholds: tier_1 > tier_2 > tier_3 >= 1, tier_4 = 0
    tiers["tier_4"]["min_days"] = 0
    tiers["tier_3"]["min_days"] = max(1, tiers["tier_3"]["min_days"])
    tiers["tier_2"]["min_days"] = max(tiers["tier_3"]["min_days"] + 1, tiers["tier_2"]["min_days"])
    tiers["tier_1"]["min_days"] = max(tiers["tier_2"]["min_days"] + 1, tiers["tier_1"]["min_days"])

    # 2. Groups (Hàng ngày / Deadline)
    groups = merged["groups"]
    for key in ("fixed", "deadline"):
        g = groups.get(key) if isinstance(groups.get(key), dict) else {}
        d = DEFAULT_PREFERENCES["groups"][key]
        groups[key] = {
            "label": str(g.get("label") or d["label"]).strip()[:32] or d["label"],
            "color": _sanitize_hex(g.get("color"), d["color"]),
        }

    # 3. 8-8-8 default ratios & sleep window
    m888 = merged["model_888"]
    try:
        sh = round(max(1.0, min(16.0, float(m888.get("sleep_hours", 8.0)))), 1)
    except (TypeError, ValueError):
        sh = 8.0
    try:
        wh = round(max(1.0, min(24.0 - sh, float(m888.get("work_hours", 8.0)))), 1)
    except (TypeError, ValueError):
        wh = min(8.0, round(24.0 - sh, 1))
    fh = round(max(0.0, 24.0 - sh - wh), 1)
    merged["model_888"] = {
        "sleep_hours": sh,
        "work_hours": wh,
        "free_hours": fh,
        "sleep_start": _sanitize_hhmm(m888.get("sleep_start"), "00:00"),
        "sleep_end": _sanitize_hhmm(m888.get("sleep_end"), "08:00"),
    }

    # 4. Ruler step (5 / 15 / 30 / 60 minutes)
    step = merged.get("ruler", {}).get("step_minutes", 5)
    try:
        step = int(step)
    except (TypeError, ValueError):
        step = 5
    if step not in (5, 15, 30, 60):
        step = 5
    merged["ruler"] = {"step_minutes": step}

    # 5. Conflict policy
    pol = str(merged.get("conflict_policy") or "carve").strip().lower()
    merged["conflict_policy"] = pol if pol in ("carve", "shift", "split") else "carve"

    # 6. Display options
    disp = merged.get("display") if isinstance(merged.get("display"), dict) else {}
    fs = str(disp.get("font_scale") or "normal").strip().lower()
    dens = str(disp.get("density") or "normal").strip().lower()
    try:
        zoom_raw = int(round(float(disp.get("zoom_pct", 100)) / 5.0) * 5)
    except (TypeError, ValueError):
        zoom_raw = 100
    zoom_pct = max(75, min(150, zoom_raw))
    merged["display"] = {
        "font_scale": fs if fs in ("compact", "normal", "large") else "normal",
        "density": dens if dens in ("compact", "normal", "comfortable") else "normal",
        "zoom_pct": zoom_pct,
        "show_weekly_goals": bool(disp.get("show_weekly_goals", True)),
        "show_zigzag": bool(disp.get("show_zigzag", True)),
        "show_history": bool(disp.get("show_history", True)),
        "show_knowledge_review": bool(disp.get("show_knowledge_review", True)),
        "show_finish_estimate": bool(disp.get("show_finish_estimate", True)),
    }

    # 7. Causal Sleep / Tomorrow Wake Anchor preferences
    sc = merged.get("sleep_causal") if isinstance(merged.get("sleep_causal"), dict) else {}
    def _clamp_f(val: Any, lo: float, hi: float, default: float) -> float:
        try:
            return round(max(lo, min(hi, float(val))), 2)
        except (TypeError, ValueError):
            return default
    def _clamp_i(val: Any, lo: int, hi: int, default: int) -> int:
        try:
            return max(lo, min(hi, int(val)))
        except (TypeError, ValueError):
            return default
    merged["sleep_causal"] = {
        "prep_minutes": _clamp_i(sc.get("prep_minutes", 15), 0, 120, 15),
        "commute_minutes": _clamp_i(sc.get("commute_minutes", 25), 0, 180, 25),
        "target_sleep_hours": round(_clamp_f(sc.get("target_sleep_hours", 8.0), 4.0, 12.0, 8.0), 1),
    }

    # 8. Proactive Assistant & Flow Cadence
    pro = merged.get("proactive") if isinstance(merged.get("proactive"), dict) else {}
    merged["proactive"] = {
        "enabled": bool(pro.get("enabled", True)),
        "base_interval_minutes": _clamp_i(pro.get("base_interval_minutes", 10), 1, 60, 10),
        "toast_multiplier": _clamp_f(pro.get("toast_multiplier", 2.0), 1.0, 4.0, 2.0),
        "work_flow_multiplier": _clamp_f(pro.get("work_flow_multiplier", 2.0), 1.2, 4.0, 2.0),
        "free_nudge_multiplier": _clamp_f(pro.get("free_nudge_multiplier", 1.2), 1.0, 2.5, 1.2),
        "idle_threshold_minutes": _clamp_i(pro.get("idle_threshold_minutes", 5), 1, 60, 5),
        "mood_every_n_pings": _clamp_i(pro.get("mood_every_n_pings", 4), 2, 20, 4),
    }

    # 9. System / Windows Startup
    sys_cfg = merged.get("system") if isinstance(merged.get("system"), dict) else {}
    merged["system"] = {
        "run_on_windows_startup": bool(sys_cfg.get("run_on_windows_startup", False)),
    }

    # 10. User profile & dynamic addressing (supports presets + arbitrary custom pronoun)
    prof = merged.get("profile") if isinstance(merged.get("profile"), dict) else {}
    user_name = str(prof.get("user_name") or "Hoàng").strip()[:40] or "Hoàng"
    g_raw = str(prof.get("gender") or "male").strip().lower()
    gender = "female" if g_raw in ("female", "nữ", "nu", "chi", "chị") else "male"
    raw_pronoun = str(prof.get("pronoun") or "").strip()[:32]
    if not raw_pronoun:
        raw_pronoun = "chị" if gender == "female" else "anh"
    merged["profile"] = {
        "user_name": user_name,
        "gender": gender,
        "pronoun": raw_pronoun,
    }

    # 11. Finance privacy & monthly ceiling budgets
    fin = merged.get("finance") if isinstance(merged.get("finance"), dict) else {}
    mb = fin.get("monthly_budget") if isinstance(fin.get("monthly_budget"), dict) else {}
    def _nonneg(v: Any) -> float:
        try:
            return round(max(0.0, float(v)), 0)
        except (TypeError, ValueError):
            return 0.0
    merged["finance"] = {
        "hide_amounts": bool(fin.get("hide_amounts", False)),
        "monthly_budget": {
            "expense_consumption": _nonneg(mb.get("expense_consumption", 0.0)),
            "expense_liability": _nonneg(mb.get("expense_liability", 0.0)),
        },
    }

    # 12. School Portal URL (auto-migrate legacy broken default subdomain to https://portal.ut.edu.vn)
    portal_cfg = merged.get("portal") if isinstance(merged.get("portal"), dict) else {}
    raw_portal_url = str(portal_cfg.get("url") or "https://portal.ut.edu.vn").strip()[:300]
    if raw_portal_url.rstrip("/").lower() == "https://portal.edu.ut.edu.vn":
        raw_portal_url = "https://portal.ut.edu.vn"
    if not re.match(r"^https?://[^\s]+$", raw_portal_url, re.IGNORECASE):
        raw_portal_url = "https://portal.ut.edu.vn"
    merged["portal"] = {
        "url": raw_portal_url,
    }
    return merged


PRESET_PRONOUNS: tuple[str, ...] = ("anh", "chị", "cô", "dì", "chú", "bác", "bạn")


def _cap_first(s: str) -> str:
    txt = str(s or "").strip()
    if not txt:
        return ""
    return txt[0].upper() + txt[1:]


def get_user_addressing(prefs: dict[str, Any] | None = None) -> dict[str, str]:
    """Return dynamic Vietnamese addressing tokens built from user profile (default: anh Hoàng)."""
    raw_prof = (prefs.get("profile") if isinstance(prefs, dict) and "profile" in prefs else prefs) or {}
    if not isinstance(raw_prof, dict):
        raw_prof = {}
    user_name = str(raw_prof.get("user_name") or "Hoàng").strip()[:40] or "Hoàng"
    g_raw = str(raw_prof.get("gender") or "male").strip().lower()
    gender = "female" if g_raw in ("female", "nữ", "nu", "chi", "chị") else "male"
    pronoun = str(raw_prof.get("pronoun") or "").strip()[:32]
    if not pronoun:
        pronoun = "chị" if gender == "female" else "anh"
    pronoun_cap = _cap_first(pronoun)
    return {
        "user_name": user_name,
        "gender": gender,
        "pronoun": pronoun,
        "pronoun_cap": pronoun_cap,
        "full_address": f"{pronoun} {user_name}",
        "full_address_cap": f"{pronoun_cap} {user_name}",
        "app_title": f"Thư ký của {user_name}",
    }


def format_user_address(
    prefs: dict[str, Any] | None = None,
    *,
    capitalize: bool = False,
    include_name: bool = True,
) -> str:
    """Format user addressing phrase dynamically from profile."""
    addr = get_user_addressing(prefs)
    if include_name:
        return addr["full_address_cap"] if capitalize else addr["full_address"]
    return addr["pronoun_cap"] if capitalize else addr["pronoun"]


class PreferencesManager:
    """Manages persistent customization in `user_preferences` and non-destructive JSON Backup/Restore."""

    PREF_KEY = "ui_and_rules"

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_all(self) -> dict[str, Any]:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT pref_json FROM user_preferences WHERE pref_key = ?",
                (self.PREF_KEY,),
            ).fetchone()
        if not row:
            return copy.deepcopy(DEFAULT_PREFERENCES)
        try:
            loaded = json.loads(row["pref_json"] or "{}")
        except Exception:
            loaded = {}
        return sanitize_preferences(loaded if isinstance(loaded, dict) else {})

    def get_addressing(self) -> dict[str, str]:
        """Return resolved dynamic addressing dict for the current user profile."""
        return get_user_addressing(self.get_all())

    def update(self, partial: dict[str, Any]) -> dict[str, Any]:
        current = self.get_all()
        clean_partial = copy.deepcopy(partial or {})
        if isinstance(clean_partial.get("profile"), dict):
            prof_p = clean_partial["profile"]
            if "pronoun" not in prof_p and "gender" in prof_p:
                g_val = str(prof_p.get("gender") or "").strip().lower()
                prof_p["pronoun"] = "chị" if g_val in ("female", "nữ", "nu", "chi", "chị") else "anh"
        merged = sanitize_preferences(_deep_merge(current, clean_partial))
        if isinstance(clean_partial, dict) and "profile" in clean_partial:
            tiers_partial = clean_partial.get("urgency_tiers") if isinstance(clean_partial.get("urgency_tiers"), dict) else {}
            if "tier_4" not in tiers_partial:
                cur_t4_lbl = str((current.get("urgency_tiers") or {}).get("tier_4", {}).get("label") or "").strip()
                old_pronoun = get_user_addressing(current)["pronoun"]
                if cur_t4_lbl in ("Em nhắc anh", "Em nhắc chị", f"Em nhắc {old_pronoun}", ""):
                    new_pronoun = get_user_addressing(merged)["pronoun"]
                    merged["urgency_tiers"]["tier_4"]["label"] = f"Em nhắc {new_pronoun}"
        now = utc_now_iso()
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences(pref_key, pref_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(pref_key) DO UPDATE SET pref_json = excluded.pref_json, updated_at = excluded.updated_at
                """,
                (self.PREF_KEY, json.dumps(merged, ensure_ascii=False), now),
            )
        return merged

    def reset_defaults(self) -> dict[str, Any]:
        """Reset ONLY UI/rule preferences to defaults — strictly preserves 100% of user data."""
        defaults = copy.deepcopy(DEFAULT_PREFERENCES)
        now = utc_now_iso()
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences(pref_key, pref_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(pref_key) DO UPDATE SET pref_json = excluded.pref_json, updated_at = excluded.updated_at
                """,
                (self.PREF_KEY, json.dumps(defaults, ensure_ascii=False), now),
            )
        return defaults

    def export_backup(self) -> dict[str, Any]:
        """Export portable JSON backup of all user data & preferences (excluding PIN hashes and API keys)."""
        tables_data: dict[str, list[dict[str, Any]]] = {}
        with self.db.session() as conn:
            for tbl in BACKUP_TABLES:
                rows = conn.execute(f"SELECT * FROM {tbl}").fetchall()
                tables_data[tbl] = [dict(r) for r in rows]
        return {
            "schema_version": 2,
            "app": "ThuKyCuaHoang",
            "exported_at": utc_now_iso(),
            "preferences": self.get_all(),
            "tables": tables_data,
        }

    def restore_backup(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Safely merge-restore backup JSON with full FK remapping and idempotency (never deletes existing data)."""
        if not isinstance(payload, dict) or not isinstance(payload.get("tables"), dict):
            raise ValueError("Tệp sao lưu JSON không đúng định dạng (thiếu trường 'tables').")

        tables_in: dict[str, Any] = payload["tables"]
        restored_counts: dict[str, int] = {tbl: 0 for tbl in BACKUP_TABLES}

        goal_id_map: dict[int, int] = {}
        schedule_id_map: dict[int, int] = {}
        qa_cat_id_map: dict[int, int] = {}
        fin_acc_id_map: dict[int, int] = {}
        fin_debt_id_map: dict[int, int] = {}

        def _valid_cols(conn: Any, tbl: str) -> set[str]:
            return {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}

        def _insert_row(conn: Any, tbl: str, rec: dict[str, Any], valid_cols: set[str], verb: str = "INSERT OR IGNORE") -> int | None:
            cols = [k for k in rec.keys() if k in valid_cols]
            if not cols:
                return None
            placeholders = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            cur = conn.execute(
                f"{verb} INTO {tbl} ({col_sql}) VALUES ({placeholders})",
                [rec[c] for c in cols],
            )
            if cur.rowcount > 0:
                return int(cur.lastrowid) if cur.lastrowid else 0
            return None

        with self.db.session() as conn:
            # 1. goals (parent of free_time_activities & schedule_items)
            vcols = _valid_cols(conn, "goals")
            for rec in (tables_in.get("goals") or []):
                if not isinstance(rec, dict):
                    continue
                old_id = rec.get("id")
                existing = conn.execute(
                    "SELECT id FROM goals WHERE title = ? AND scope = ? AND created_at = ?",
                    (str(rec.get("title") or ""), str(rec.get("scope") or "day"), str(rec.get("created_at") or "")),
                ).fetchone()
                if existing:
                    if old_id is not None:
                        goal_id_map[int(old_id)] = int(existing["id"])
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                try:
                    new_id = _insert_row(conn, "goals", filtered, vcols, "INSERT")
                    if new_id:
                        restored_counts["goals"] += 1
                        if old_id is not None:
                            goal_id_map[int(old_id)] = int(new_id)
                except Exception:
                    continue

            # 2. free_time_activities
            vcols = _valid_cols(conn, "free_time_activities")
            for rec in (tables_in.get("free_time_activities") or []):
                if not isinstance(rec, dict):
                    continue
                existing = conn.execute(
                    "SELECT id FROM free_time_activities WHERE title = ? AND est_minutes = ? AND created_at = ?",
                    (str(rec.get("title") or ""), int(rec.get("est_minutes") or 30), str(rec.get("created_at") or "")),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                raw_gid = filtered.get("goal_id")
                if raw_gid is not None:
                    filtered["goal_id"] = goal_id_map.get(int(raw_gid))
                try:
                    if _insert_row(conn, "free_time_activities", filtered, vcols, "INSERT") is not None:
                        restored_counts["free_time_activities"] += 1
                except Exception:
                    continue

            # 3. schedule_items (parent of actual_time_logs & discipline_events)
            vcols = _valid_cols(conn, "schedule_items")
            for rec in (tables_in.get("schedule_items") or []):
                if not isinstance(rec, dict):
                    continue
                old_id = rec.get("id")
                fp = rec.get("fingerprint")
                existing = None
                if fp:
                    existing = conn.execute("SELECT id FROM schedule_items WHERE fingerprint = ?", (fp,)).fetchone()
                if not existing:
                    existing = conn.execute(
                        """
                        SELECT id FROM schedule_items
                        WHERE title = ? AND target_date = ?
                          AND COALESCE(start_time, '') = ? AND COALESCE(end_time, '') = ?
                          AND created_at = ?
                        """,
                        (
                            str(rec.get("title") or ""),
                            str(rec.get("target_date") or ""),
                            str(rec.get("start_time") or ""),
                            str(rec.get("end_time") or ""),
                            str(rec.get("created_at") or ""),
                        ),
                    ).fetchone()
                if existing:
                    if old_id is not None:
                        schedule_id_map[int(old_id)] = int(existing["id"])
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                raw_gid = filtered.get("goal_id")
                if raw_gid is not None:
                    filtered["goal_id"] = goal_id_map.get(int(raw_gid))
                try:
                    new_id = _insert_row(conn, "schedule_items", filtered, vcols, "INSERT OR IGNORE")
                    if new_id:
                        restored_counts["schedule_items"] += 1
                        if old_id is not None:
                            schedule_id_map[int(old_id)] = int(new_id)
                except Exception:
                    continue

            # 4. qa_categories & qa_items
            vcols = _valid_cols(conn, "qa_categories")
            for rec in (tables_in.get("qa_categories") or []):
                if not isinstance(rec, dict):
                    continue
                old_id = rec.get("id")
                name = str(rec.get("name") or "")
                existing = conn.execute("SELECT id FROM qa_categories WHERE name = ?", (name,)).fetchone()
                if existing:
                    if old_id is not None:
                        qa_cat_id_map[int(old_id)] = int(existing["id"])
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                try:
                    new_id = _insert_row(conn, "qa_categories", filtered, vcols, "INSERT OR IGNORE")
                    if new_id:
                        restored_counts["qa_categories"] += 1
                        if old_id is not None:
                            qa_cat_id_map[int(old_id)] = int(new_id)
                except Exception:
                    continue

            vcols = _valid_cols(conn, "qa_items")
            for rec in (tables_in.get("qa_items") or []):
                if not isinstance(rec, dict):
                    continue
                raw_cid = rec.get("category_id")
                mapped_cid = qa_cat_id_map.get(int(raw_cid)) if raw_cid is not None else None
                if mapped_cid is None:
                    continue
                existing = conn.execute(
                    "SELECT id FROM qa_items WHERE category_id = ? AND question = ? AND created_at = ?",
                    (mapped_cid, str(rec.get("question") or ""), str(rec.get("created_at") or "")),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                filtered["category_id"] = mapped_cid
                try:
                    if _insert_row(conn, "qa_items", filtered, vcols, "INSERT") is not None:
                        restored_counts["qa_items"] += 1
                except Exception:
                    continue

            # 5. finance_accounts (merge cleanly with seeded empty defaults if target DB is fresh)
            vcols = _valid_cols(conn, "finance_accounts")
            for rec in (tables_in.get("finance_accounts") or []):
                if not isinstance(rec, dict):
                    continue
                old_id = rec.get("id")
                name = str(rec.get("name") or "").strip()
                if not name:
                    continue
                existing = conn.execute(
                    "SELECT * FROM finance_accounts WHERE LOWER(name) = LOWER(?)",
                    (name,),
                ).fetchone()
                if existing:
                    ex_id = int(existing["id"])
                    if old_id is not None:
                        fin_acc_id_map[int(old_id)] = ex_id
                    # If target account is a blank seeded default with no transactions, hydrate its values from backup
                    tx_cnt = conn.execute(
                        "SELECT COUNT(*) AS c FROM finance_transactions WHERE account_id = ? OR target_account_id = ?",
                        (ex_id, ex_id),
                    ).fetchone()["c"]
                    debt_cnt = conn.execute(
                        "SELECT COUNT(*) AS c FROM finance_debts WHERE account_id = ?",
                        (ex_id,),
                    ).fetchone()["c"]
                    is_blank = (
                        float(existing["balance"] or 0.0) == 0.0
                        and float(existing["quantity"] or 0.0) == 0.0
                        and tx_cnt == 0
                        and debt_cnt == 0
                    )
                    if is_blank and (
                        float(rec.get("balance") or 0.0) != 0.0
                        or float(rec.get("quantity") or 0.0) != 0.0
                        or int(rec.get("is_active", 1)) != int(existing["is_active"])
                    ):
                        conn.execute(
                            """
                            UPDATE finance_accounts
                            SET account_group = ?, asset_subtype = ?, balance = ?,
                                stock_symbol = ?, quantity = ?, cost_price = ?, current_price = ?,
                                last_price_at = ?, is_active = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                str(rec.get("account_group") or existing["account_group"]),
                                str(rec.get("asset_subtype") or existing["asset_subtype"]),
                                float(rec.get("balance") or 0.0),
                                str(rec.get("stock_symbol") or ""),
                                float(rec.get("quantity") or 0.0),
                                float(rec.get("cost_price") or 0.0),
                                float(rec.get("current_price") or 0.0),
                                str(rec.get("last_price_at") or ""),
                                int(rec.get("is_active", 1)),
                                str(rec.get("updated_at") or utc_now_iso()),
                                ex_id,
                            ),
                        )
                        restored_counts["finance_accounts"] += 1
                    continue

                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                try:
                    new_id = _insert_row(conn, "finance_accounts", filtered, vcols, "INSERT")
                    if new_id:
                        restored_counts["finance_accounts"] += 1
                        if old_id is not None:
                            fin_acc_id_map[int(old_id)] = int(new_id)
                except Exception:
                    continue

            # 6. finance_debts
            vcols = _valid_cols(conn, "finance_debts")
            for rec in (tables_in.get("finance_debts") or []):
                if not isinstance(rec, dict):
                    continue
                old_id = rec.get("id")
                existing = conn.execute(
                    """
                    SELECT id FROM finance_debts
                    WHERE debt_type = ? AND counterparty = ? AND principal = ? AND debt_date = ? AND created_at = ?
                    """,
                    (
                        str(rec.get("debt_type") or ""),
                        str(rec.get("counterparty") or ""),
                        float(rec.get("principal") or 0.0),
                        str(rec.get("debt_date") or ""),
                        str(rec.get("created_at") or ""),
                    ),
                ).fetchone()
                if existing:
                    if old_id is not None:
                        fin_debt_id_map[int(old_id)] = int(existing["id"])
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                raw_aid = filtered.get("account_id")
                if raw_aid is not None:
                    filtered["account_id"] = fin_acc_id_map.get(int(raw_aid))
                try:
                    new_id = _insert_row(conn, "finance_debts", filtered, vcols, "INSERT")
                    if new_id:
                        restored_counts["finance_debts"] += 1
                        if old_id is not None:
                            fin_debt_id_map[int(old_id)] = int(new_id)
                except Exception:
                    continue

            # 7. finance_transactions (remap account_id, target_account_id, debt_id & undo_meta_json)
            vcols = _valid_cols(conn, "finance_transactions")
            for rec in (tables_in.get("finance_transactions") or []):
                if not isinstance(rec, dict):
                    continue
                existing = conn.execute(
                    """
                    SELECT id FROM finance_transactions
                    WHERE tx_date = ? AND tx_type = ? AND amount = ? AND description = ? AND created_at = ?
                    """,
                    (
                        str(rec.get("tx_date") or ""),
                        str(rec.get("tx_type") or ""),
                        float(rec.get("amount") or 0.0),
                        str(rec.get("description") or ""),
                        str(rec.get("created_at") or ""),
                    ),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                if filtered.get("account_id") is not None:
                    filtered["account_id"] = fin_acc_id_map.get(int(filtered["account_id"]))
                if filtered.get("target_account_id") is not None:
                    filtered["target_account_id"] = fin_acc_id_map.get(int(filtered["target_account_id"]))
                if filtered.get("debt_id") is not None:
                    filtered["debt_id"] = fin_debt_id_map.get(int(filtered["debt_id"]))
                raw_meta = filtered.get("undo_meta_json")
                if isinstance(raw_meta, str) and raw_meta.strip():
                    try:
                        meta = json.loads(raw_meta)
                        if isinstance(meta, dict):
                            if isinstance(meta.get("src"), dict) and meta["src"].get("id") in fin_acc_id_map:
                                meta["src"]["id"] = fin_acc_id_map[meta["src"]["id"]]
                            if isinstance(meta.get("tgt"), dict) and meta["tgt"].get("id") in fin_acc_id_map:
                                meta["tgt"]["id"] = fin_acc_id_map[meta["tgt"]["id"]]
                            if meta.get("created_debt_id") in fin_debt_id_map:
                                meta["created_debt_id"] = fin_debt_id_map[meta["created_debt_id"]]
                            if isinstance(meta.get("prev_debt"), dict) and meta["prev_debt"].get("id") in fin_debt_id_map:
                                meta["prev_debt"]["id"] = fin_debt_id_map[meta["prev_debt"]["id"]]
                            filtered["undo_meta_json"] = json.dumps(meta, ensure_ascii=False)
                    except Exception:
                        pass
                try:
                    if _insert_row(conn, "finance_transactions", filtered, vcols, "INSERT") is not None:
                        restored_counts["finance_transactions"] += 1
                except Exception:
                    continue

            # 8. Tables referencing schedule_items (actual_time_logs, discipline_events)
            vcols = _valid_cols(conn, "actual_time_logs")
            for rec in (tables_in.get("actual_time_logs") or []):
                if not isinstance(rec, dict):
                    continue
                existing = conn.execute(
                    """
                    SELECT id FROM actual_time_logs
                    WHERE log_date = ? AND start_min = ? AND end_min = ? AND category = ? AND created_at = ?
                    """,
                    (
                        str(rec.get("log_date") or ""),
                        int(rec.get("start_min") or 0),
                        int(rec.get("end_min") or 0),
                        str(rec.get("category") or ""),
                        str(rec.get("created_at") or ""),
                    ),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                if filtered.get("task_id") is not None:
                    filtered["task_id"] = schedule_id_map.get(int(filtered["task_id"]))
                try:
                    if _insert_row(conn, "actual_time_logs", filtered, vcols, "INSERT") is not None:
                        restored_counts["actual_time_logs"] += 1
                except Exception:
                    continue

            vcols = _valid_cols(conn, "discipline_events")
            for rec in (tables_in.get("discipline_events") or []):
                if not isinstance(rec, dict):
                    continue
                existing = conn.execute(
                    "SELECT id FROM discipline_events WHERE event_date = ? AND event_type = ? AND title = ? AND created_at = ?",
                    (
                        str(rec.get("event_date") or ""),
                        str(rec.get("event_type") or ""),
                        str(rec.get("title") or ""),
                        str(rec.get("created_at") or ""),
                    ),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                if filtered.get("task_id") is not None:
                    filtered["task_id"] = schedule_id_map.get(int(filtered["task_id"]))
                try:
                    if _insert_row(conn, "discipline_events", filtered, vcols, "INSERT") is not None:
                        restored_counts["discipline_events"] += 1
                except Exception:
                    continue

            # 9. Natural-key deduped tables without UNIQUE constraints
            natural_dedup_specs: dict[str, tuple[str, tuple[str, ...]]] = {
                "fixed_routines": ("title = ? AND start_time = ? AND end_time = ? AND created_at = ?", ("title", "start_time", "end_time", "created_at")),
                "notes": ("title = ? AND created_at = ?", ("title", "created_at")),
                "daily_notes": ("note_date = ? AND content = ? AND created_at = ?", ("note_date", "content", "created_at")),
                "time_checkins": ("log_date = ? AND checkin_time = ? AND category = ? AND created_at = ?", ("log_date", "checkin_time", "category", "created_at")),
                "mood_entries": ("entry_date = ? AND entry_time = ? AND compact_note = ? AND created_at = ?", ("entry_date", "entry_time", "compact_note", "created_at")),
                "proactive_pings": ("ping_date = ? AND ping_time = ? AND ping_min = ? AND created_at = ?", ("ping_date", "ping_time", "ping_min", "created_at")),
            }
            for tbl, (where_sql, key_cols) in natural_dedup_specs.items():
                vcols = _valid_cols(conn, tbl)
                for rec in (tables_in.get(tbl) or []):
                    if not isinstance(rec, dict):
                        continue
                    vals = [rec.get(c, "") for c in key_cols]
                    if conn.execute(f"SELECT id FROM {tbl} WHERE {where_sql}", vals).fetchone():
                        continue
                    filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                    try:
                        if _insert_row(conn, tbl, filtered, vcols, "INSERT") is not None:
                            restored_counts[tbl] += 1
                    except Exception:
                        continue

            # 10. Remaining tables with UNIQUE/PK keys
            keyed_tables = (
                "daily_routine_overrides",
                "daily_knowledge_reviews",
                "daily_summaries",
                "daily_morning_logs",
                "voice_lexicon",
                "finance_nav_snapshots",
                "finance_reports",
                "user_preferences",
            )
            for tbl in keyed_tables:
                rows = tables_in.get(tbl)
                if not isinstance(rows, list) or not rows:
                    continue
                vcols = _valid_cols(conn, tbl)
                verb = "INSERT OR REPLACE" if tbl in ("user_preferences", "finance_nav_snapshots") else "INSERT OR IGNORE"
                for rec in rows:
                    if not isinstance(rec, dict):
                        continue
                    filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                    try:
                        if _insert_row(conn, tbl, filtered, vcols, verb) is not None:
                            restored_counts[tbl] += 1
                    except Exception:
                        continue

            # 11. plan_steps (references goals & schedule_items)
            vcols = _valid_cols(conn, "plan_steps")
            for rec in (tables_in.get("plan_steps") or []):
                if not isinstance(rec, dict):
                    continue
                raw_gid = rec.get("goal_id")
                mapped_gid = goal_id_map.get(int(raw_gid)) if raw_gid is not None else None
                if mapped_gid is None:
                    continue
                existing = conn.execute(
                    "SELECT id FROM plan_steps WHERE goal_id = ? AND title = ? AND created_at = ?",
                    (mapped_gid, str(rec.get("title") or ""), str(rec.get("created_at") or "")),
                ).fetchone()
                if existing:
                    continue
                filtered = {k: v for k, v in rec.items() if k in vcols and k != "id"}
                filtered["goal_id"] = mapped_gid
                if filtered.get("schedule_item_id") is not None:
                    filtered["schedule_item_id"] = schedule_id_map.get(int(filtered["schedule_item_id"]))
                try:
                    if _insert_row(conn, "plan_steps", filtered, vcols, "INSERT") is not None:
                        restored_counts["plan_steps"] += 1
                except Exception:
                    continue

        if isinstance(payload.get("preferences"), dict):
            self.update(payload["preferences"])

        return {
            "ok": True,
            "mode": "safe_merge",
            "restored_counts": restored_counts,
            "total_restored": sum(restored_counts.values()),
            "preferences": self.get_all(),
        }

    def get_auto_backup_dir(self) -> Path:
        """Return local backup directory next to the active SQLite file (e.g. data/backups or %TEMP%/.../backups)."""
        return self.db.db_path.parent / "backups"

    def list_auto_backups(self) -> list[dict[str, Any]]:
        """List rotating JSON auto-backups sorted newest-first (max 5 kept)."""
        bdir = self.get_auto_backup_dir()
        if not bdir.exists():
            return []
        files = sorted(
            (p for p in bdir.iterdir() if p.is_file() and AUTO_BACKUP_FILENAME_RE.match(p.name)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        out: list[dict[str, Any]] = []
        for p in files:
            st = p.stat()
            out.append({
                "filename": p.name,
                "size_bytes": int(st.st_size),
                "created_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            })
        return out

    def create_auto_backup(
        self,
        max_keep: int = AUTO_BACKUP_MAX_FILES,
        min_interval_seconds: int = 0,
    ) -> dict[str, Any]:
        """Write an atomic rotating JSON auto-backup and keep at most `max_keep` newest files."""
        bdir = self.get_auto_backup_dir()
        bdir.mkdir(parents=True, exist_ok=True)
        now_dt = datetime.now()
        existing = self.list_auto_backups()
        if min_interval_seconds > 0 and existing:
            newest_path = bdir / existing[0]["filename"]
            age_s = now_dt.timestamp() - newest_path.stat().st_mtime
            if age_s < float(min_interval_seconds):
                return {
                    "ok": True,
                    "created": False,
                    "skipped": True,
                    "filename": existing[0]["filename"],
                    "backups": existing,
                }

        payload = self.export_backup()
        stamp = now_dt.strftime("%Y%m%d_%H%M%S")
        target = bdir / f"auto_backup_{stamp}.json"
        suffix = 1
        while target.exists():
            target = bdir / f"auto_backup_{stamp}_{suffix}.json"
            suffix += 1
        tmp_path = bdir / f".{target.name}.tmp"
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, target)

        keep_limit = max(1, int(max_keep or AUTO_BACKUP_MAX_FILES))
        all_files = sorted(
            (p for p in bdir.iterdir() if p.is_file() and AUTO_BACKUP_FILENAME_RE.match(p.name)),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        removed: list[str] = []
        for old_file in all_files[keep_limit:]:
            try:
                old_file.unlink()
                removed.append(old_file.name)
            except OSError:
                continue

        return {
            "ok": True,
            "created": True,
            "skipped": False,
            "filename": target.name,
            "removed": removed,
            "backups": self.list_auto_backups(),
        }

    def restore_auto_backup(self, filename: str) -> dict[str, Any]:
        """Validate filename strictly and restore from a rotating auto-backup JSON file."""
        clean_name = str(filename or "").strip()
        if not AUTO_BACKUP_FILENAME_RE.match(clean_name):
            raise ValueError("Tên tệp sao lưu tự động không hợp lệ.")
        target = self.get_auto_backup_dir() / clean_name
        if not target.is_file():
            raise FileNotFoundError(f"Không tìm thấy bản sao lưu '{clean_name}'.")
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"Không đọc được tệp sao lưu JSON: {exc}") from exc
        res = self.restore_backup(payload)
        res["filename"] = clean_name
        return res
