"""User customization preferences & safe JSON Backup/Restore stored in SQLite user_preferences."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from core.database import DatabaseManager, utc_now_iso

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")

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
        "gender": "male",  # "male" -> "anh", "female" -> "chị"
    },
    "finance": {
        "hide_amounts": False,
        "monthly_budget": {
            "expense_consumption": 0.0,
            "expense_liability": 0.0,
        },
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

    # 10. User profile & dynamic addressing
    prof = merged.get("profile") if isinstance(merged.get("profile"), dict) else {}
    user_name = str(prof.get("user_name") or "Hoàng").strip()[:40] or "Hoàng"
    g_raw = str(prof.get("gender") or "male").strip().lower()
    gender = "female" if g_raw in ("female", "nữ", "nu", "chi", "chị") else "male"
    merged["profile"] = {
        "user_name": user_name,
        "gender": gender,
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
    return merged


def get_user_addressing(prefs: dict[str, Any] | None = None) -> dict[str, str]:
    """Return dynamic Vietnamese addressing tokens built from user profile (default: anh Hoàng)."""
    raw_prof = (prefs.get("profile") if isinstance(prefs, dict) and "profile" in prefs else prefs) or {}
    if not isinstance(raw_prof, dict):
        raw_prof = {}
    user_name = str(raw_prof.get("user_name") or "Hoàng").strip()[:40] or "Hoàng"
    g_raw = str(raw_prof.get("gender") or "male").strip().lower()
    gender = "female" if g_raw in ("female", "nữ", "nu", "chi", "chị") else "male"
    pronoun = "chị" if gender == "female" else "anh"
    pronoun_cap = "Chị" if gender == "female" else "Anh"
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
        merged = sanitize_preferences(_deep_merge(current, partial or {}))
        if isinstance(partial, dict) and "profile" in partial:
            tiers_partial = partial.get("urgency_tiers") if isinstance(partial.get("urgency_tiers"), dict) else {}
            if "tier_4" not in tiers_partial:
                cur_t4_lbl = str((current.get("urgency_tiers") or {}).get("tier_4", {}).get("label") or "").strip()
                if cur_t4_lbl in ("Em nhắc anh", "Em nhắc chị", ""):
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
        """Safely merge-restore backup JSON without ever deleting existing user records."""
        if not isinstance(payload, dict) or not isinstance(payload.get("tables"), dict):
            raise ValueError("Tệp sao lưu JSON không đúng định dạng (thiếu trường 'tables').")

        tables_in: dict[str, Any] = payload["tables"]
        restored_counts: dict[str, int] = {}

        with self.db.session() as conn:
            for tbl in BACKUP_TABLES:
                rows = tables_in.get(tbl)
                if not isinstance(rows, list) or not rows:
                    restored_counts[tbl] = 0
                    continue
                valid_cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                inserted = 0
                for rec in rows:
                    if not isinstance(rec, dict):
                        continue
                    # Drop auto-increment id on non-keyed merges so existing IDs never collide/overwrite
                    filtered = {k: v for k, v in rec.items() if k in valid_cols and (k != "id" or tbl == "qa_categories")}
                    if not filtered:
                        continue
                    cols = list(filtered.keys())
                    placeholders = ", ".join("?" for _ in cols)
                    col_sql = ", ".join(cols)
                    verb = "INSERT OR REPLACE" if tbl == "user_preferences" else "INSERT OR IGNORE"
                    try:
                        cur = conn.execute(
                            f"{verb} INTO {tbl} ({col_sql}) VALUES ({placeholders})",
                            [filtered[c] for c in cols],
                        )
                        if cur.rowcount > 0:
                            inserted += 1
                    except Exception:
                        continue
                restored_counts[tbl] = inserted

        if isinstance(payload.get("preferences"), dict):
            self.update(payload["preferences"])

        return {
            "ok": True,
            "mode": "safe_merge",
            "restored_counts": restored_counts,
            "total_restored": sum(restored_counts.values()),
            "preferences": self.get_all(),
        }
