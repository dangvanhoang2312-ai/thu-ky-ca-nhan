"""Daily Progress Logging & End-of-Day Summary module (`modules/journal/`)."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from core.database import utc_now_iso
from core.plugin_manager import AppContext, BaseModule
from core.preferences import get_user_addressing
from modules.capture.gemini_client import (
    GeminiConfigStore,
    _extract_json_block,
    post_generate_content_with_fallback,
)
from modules.scheduler.engine import (
    DateLockedError,
    assert_date_editable,
    classify_task_urgency,
    classify_time_group,
    is_date_edit_locked,
    is_elearning_event,
    minutes_to_time,
    routine_applies_to_date,
    strip_stale_time_range,
    time_to_minutes,
)

_GENERIC_RULER_TITLES = {
    "cố định / ngủ",
    "học tập & làm việc",
    "học tập / làm việc",
    "sinh hoạt & rảnh",
    "thực tế: ngủ / cố định",
    "thực tế: học / làm",
    "thực tế: rảnh / sinh hoạt",
}

OVERNIGHT_TAIL_START_MIN = 1080  # 18:00 — symmetric threshold for D-1 late tail -> D
MIDNIGHT_SNAP_MIN = 1435         # 23:55 — snap near-midnight sleep end to 24:00 (1440)


def _merge_adjacent_ruler_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge consecutive or overlapping ruler blocks sharing the same 3-group category into 1 block."""
    if not blocks:
        return []
    ordered = sorted(
        (dict(b) for b in blocks if int(b.get("end_min", 0)) > int(b.get("start_min", 0))),
        key=lambda b: (int(b["start_min"]), int(b["end_min"])),
    )
    merged: list[dict[str, Any]] = []
    for cur in ordered:
        cur_cat = str(cur.get("category") or "")
        if (
            merged
            and cur_cat in ("sleep", "work", "free")
            and str(merged[-1].get("category") or "") == cur_cat
            and int(cur["start_min"]) <= int(merged[-1]["end_min"])
        ):
            prev = merged[-1]
            prev["end_min"] = max(int(prev["end_min"]), int(cur["end_min"]))
            prev["end_time"] = "24:00" if prev["end_min"] >= 1440 else minutes_to_time(prev["end_min"])

            p_title = str(prev.get("title") or "").strip()
            c_title = str(cur.get("title") or "").strip()
            p_low, c_low = p_title.lower(), c_title.lower()
            if not c_title or c_low == p_low:
                pass
            elif not p_title or (p_low in _GENERIC_RULER_TITLES and c_low not in _GENERIC_RULER_TITLES):
                prev["title"] = c_title
            elif c_low in _GENERIC_RULER_TITLES and p_low not in _GENERIC_RULER_TITLES:
                pass
            elif c_title not in p_title:
                parts = [p.strip() for p in p_title.split(" • ") if p.strip()]
                if c_title not in parts:
                    parts.append(c_title)
                prev["title"] = " • ".join(parts)[:110]

            prev["merged_count"] = int(prev.get("merged_count") or 1) + int(cur.get("merged_count") or 1)
            if cur.get("item_id") and not prev.get("item_id"):
                prev["item_id"] = cur["item_id"]
                prev["kind"] = cur.get("kind") or prev.get("kind")
            if cur.get("actual_id") and not prev.get("actual_id"):
                prev["actual_id"] = cur["actual_id"]
            if cur.get("routine_key") and not prev.get("routine_key"):
                prev["routine_key"] = cur["routine_key"]
            continue

        cur["merged_count"] = int(cur.get("merged_count") or 1)
        merged.append(cur)
    return merged


class GenerateSummaryPayload(BaseModel):
    target_date: str | None = None


class KnowledgeReviewPayload(BaseModel):
    content: str = Field(default="", max_length=6000)
    target_date: str | None = None
    use_gemini: bool = True


class KnowledgeReviewUpdatePayload(BaseModel):
    core: str = Field(..., min_length=1, max_length=1200)
    application: str = Field(default="", max_length=1200)
    review_points: str = Field(default="", max_length=1200)


class KnowledgeReviewRestorePayload(BaseModel):
    review_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    raw_input: str = Field(default="", max_length=2000)
    core_points: list[str] = Field(default_factory=list)
    condensed_text: str = Field(default="", max_length=4000)
    source_engine: str = Field(default="local-condensed", max_length=80)
    updated_at: str = Field(default="", max_length=64)
    is_locked: int = 0


class SleepHoursPayload(BaseModel):
    sleep_hours: float = Field(..., ge=0.0, le=24.0)
    target_date: str | None = None
    sleep_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    sleep_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class TimeAllocationPayload(BaseModel):
    changed_field: str = Field(..., pattern=r"^(sleep|work|free)$")
    sleep_hours: float = Field(..., ge=0.0, le=24.0)
    work_hours: float = Field(..., ge=0.0, le=24.0)
    free_hours: float = Field(..., ge=0.0, le=24.0)
    target_date: str | None = None


class MorningLogPayload(BaseModel):
    sleep_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    wake_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    morning_summary: str = Field(default="", max_length=500)
    hygiene_minutes: int = Field(default=45, ge=5, le=180)
    target_date: str | None = None


class TimeCheckinPayload(BaseModel):
    status: str = Field(default="work", pattern=r"^(work|free|busy)$")
    duration_minutes: int = Field(default=30, ge=5, le=480)
    note: str = Field(default="", max_length=200)
    target_date: str | None = None


class DailyNoteCreatePayload(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    note_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class DailyNoteUpdatePayload(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)


class JournalService:
    """Automatically records daily progress events, 24h time analytics, check-ins, and summaries."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._busy_deferred_boot_nonce: str | None = None

    def _addr(self) -> dict[str, str]:
        prefs_mgr = self.ctx.get_service("preferences")
        return get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})

    def _current_boot_nonce(self) -> str:
        sec = getattr(self.ctx, "security", None) or self.ctx.get_service("security")
        return getattr(sec, "boot_nonce", "default-boot") if sec else "default-boot"

    def get_morning_log(self, target_date: str | None = None) -> dict[str, Any]:
        resolved_date = target_date or date.today().isoformat()
        with self.ctx.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM daily_morning_logs WHERE log_date = ?",
                (resolved_date,),
            ).fetchone()
        return {"asked_today": row is not None, "date": resolved_date, "record": dict(row) if row else None}

    def save_morning_log(
        self,
        sleep_time: str,
        wake_time: str,
        morning_summary: str = "",
        hygiene_minutes: int = 45,
        target_date: str | None = None,
    ) -> dict[str, Any]:
        resolved_date = target_date or date.today().isoformat()
        s_min = time_to_minutes(sleep_time)
        w_min = time_to_minutes(wake_time)
        sleep_mins = (1440 - s_min + w_min) if s_min > w_min else max(15, w_min - s_min)
        now = utc_now_iso()
        summary_clean = " ".join((morning_summary or "").split()).strip()[:200]

        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_morning_logs(
                    log_date, sleep_time, wake_time, morning_summary, sleep_minutes, hygiene_minutes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(log_date) DO UPDATE SET
                    sleep_time = excluded.sleep_time,
                    wake_time = excluded.wake_time,
                    morning_summary = excluded.morning_summary,
                    sleep_minutes = excluded.sleep_minutes,
                    hygiene_minutes = excluded.hygiene_minutes
                """,
                (resolved_date, sleep_time, wake_time, summary_clean, sleep_mins, hygiene_minutes, now),
            )
            row = conn.execute("SELECT * FROM daily_morning_logs WHERE log_date = ?", (resolved_date,)).fetchone()

        if summary_clean:
            self.record_event("morning_checkin", f"Dậy lúc {wake_time}", f"Ngủ {sleep_time}–{wake_time} • {summary_clean}", resolved_date)
        return {
            "ok": True,
            "record": dict(row),
            "analytics": self.compute_daily_time_analytics(resolved_date),
        }

    def get_checkin_status(self, target_date: str | None = None, now_dt: datetime | None = None) -> dict[str, Any]:
        resolved_date = target_date or (now_dt.strftime("%Y-%m-%d") if now_dt else date.today().isoformat())
        deferred = self._busy_deferred_boot_nonce == self._current_boot_nonce()
        with self.ctx.db.session() as conn:
            last_row = conn.execute(
                "SELECT * FROM time_checkins WHERE log_date = ? ORDER BY id DESC LIMIT 1",
                (resolved_date,),
            ).fetchone()
        return {
            "date": resolved_date,
            "busy_deferred": deferred,
            "last_checkin": dict(last_row) if last_row else None,
            "analytics": self.compute_daily_time_analytics(resolved_date, now_dt=now_dt),
        }

    def record_time_checkin(
        self,
        status: str,
        duration_minutes: int = 30,
        note: str = "",
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        now_obj = now_dt or datetime.now()
        resolved_date = target_date or now_obj.strftime("%Y-%m-%d")
        assert_date_editable(resolved_date)
        hhmm = now_obj.strftime("%H:%M")

        if status == "busy":
            self._busy_deferred_boot_nonce = self._current_boot_nonce()
            return {
                "ok": True,
                "status": "busy",
                "busy_deferred": True,
                "analytics": self.compute_daily_time_analytics(resolved_date, now_dt=now_obj),
            }

        self._busy_deferred_boot_nonce = None
        now_iso = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO time_checkins(log_date, checkin_time, category, duration_minutes, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (resolved_date, hhmm, status, duration_minutes, note.strip()[:180], now_iso),
            )
            row = conn.execute("SELECT * FROM time_checkins WHERE id = ?", (cur.lastrowid,)).fetchone()
        label = "Đang học / làm việc" if status == "work" else "Đang rảnh / giải trí"
        self.record_event("time_checkin", f"Check-in {hhmm}: {label}", note.strip(), resolved_date)
        return {
            "ok": True,
            "status": status,
            "busy_deferred": False,
            "checkin": dict(row),
            "analytics": self.compute_daily_time_analytics(resolved_date, now_dt=now_obj),
        }

    def delete_time_checkin(self, checkin_id: int, target_date: str | None = None) -> dict[str, Any]:
        """Remove a quick time check-in (e.g., Ctrl+Z undo for +30p/+60p/+90p)."""
        resolved_date = target_date or date.today().isoformat()
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT log_date FROM time_checkins WHERE id = ?", (checkin_id,)).fetchone()
            if row:
                resolved_date = row["log_date"]
            assert_date_editable(resolved_date)
            cur = conn.execute("DELETE FROM time_checkins WHERE id = ?", (checkin_id,))
        return {
            "ok": True,
            "deleted": cur.rowcount > 0,
            "analytics": self.compute_daily_time_analytics(resolved_date),
        }

    def save_sleep_hours(
        self,
        sleep_hours: float,
        target_date: str | None = None,
        sleep_start: str | None = None,
        sleep_end: str | None = None,
    ) -> dict[str, Any]:
        """Store quick-entered daily sleep hours (and optional sleep/wake window) with clean D-1 -> D overnight split."""
        resolved_date = target_date or date.today().isoformat()
        assert_date_editable(resolved_date)
        now = utc_now_iso()

        if sleep_start and sleep_end:
            ms = time_to_minutes(sleep_start)
            me = time_to_minutes(sleep_end)
            if ms > me:
                sleep_mins = max(0, min(960, (1440 - ms) + me))
            elif me > ms:
                sleep_mins = max(0, min(960, me - ms))
            else:
                sleep_mins = max(0, min(960, round(float(sleep_hours) * 60)))
            s_time = sleep_start
            e_time = sleep_end
        else:
            sleep_mins = max(0, min(960, round(float(sleep_hours) * 60)))
            s_time = sleep_start or "23:00"
            e_time = sleep_end or "07:00"

        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_morning_logs(
                    log_date, sleep_time, wake_time, morning_summary, sleep_minutes, hygiene_minutes, created_at
                )
                VALUES (?, ?, ?, '', ?, 45, ?)
                ON CONFLICT(log_date) DO UPDATE SET
                    sleep_minutes = excluded.sleep_minutes,
                    sleep_time = COALESCE(?, daily_morning_logs.sleep_time),
                    wake_time = COALESCE(?, daily_morning_logs.wake_time)
                """,
                (resolved_date, s_time, e_time, sleep_mins, now, sleep_start, sleep_end),
            )
            if sleep_start and sleep_end:
                ms = time_to_minutes(sleep_start)
                me = time_to_minutes(sleep_end)
                prev_date = (date.fromisoformat(resolved_date) - timedelta(days=1)).isoformat()
                prev_editable = not is_date_edit_locked(prev_date)
                if ms > me:
                    # Overnight D-1 [ms, 1440) -> D [0, me)
                    if me > 0:
                        end_d_str = "24:00" if me >= 1440 else minutes_to_time(me)
                        conn.execute(
                            """
                            INSERT INTO daily_routine_overrides(override_date, routine_key, title, start_time, end_time, category, updated_at)
                            VALUES (?, 'sleep-default', 'Giờ ngủ', '00:00', ?, 'sleep', ?)
                            ON CONFLICT(override_date, routine_key) DO UPDATE SET
                                title = excluded.title, start_time = excluded.start_time, end_time = excluded.end_time,
                                category = excluded.category, updated_at = excluded.updated_at
                            """,
                            (resolved_date, end_d_str, now),
                        )
                    else:
                        conn.execute(
                            "DELETE FROM daily_routine_overrides WHERE override_date = ? AND routine_key = 'sleep-default'",
                            (resolved_date,),
                        )
                    if prev_editable and ms < 1440:
                        conn.execute(
                            """
                            INSERT INTO daily_routine_overrides(override_date, routine_key, title, start_time, end_time, category, updated_at)
                            VALUES (?, 'sleep-overnight-pm', 'Giờ ngủ đêm', ?, '24:00', 'sleep', ?)
                            ON CONFLICT(override_date, routine_key) DO UPDATE SET
                                title = excluded.title, start_time = excluded.start_time, end_time = excluded.end_time,
                                category = excluded.category, updated_at = excluded.updated_at
                            """,
                            (prev_date, minutes_to_time(ms), now),
                        )
                elif me > ms:
                    # Same-day sleep (including late sleep after 00:00 e.g. 01:00 -> 06:30)
                    end_d_str = "24:00" if me >= 1440 else minutes_to_time(me)
                    conn.execute(
                        """
                        INSERT INTO daily_routine_overrides(override_date, routine_key, title, start_time, end_time, category, updated_at)
                        VALUES (?, 'sleep-default', 'Giờ ngủ', ?, ?, 'sleep', ?)
                        ON CONFLICT(override_date, routine_key) DO UPDATE SET
                            title = excluded.title, start_time = excluded.start_time, end_time = excluded.end_time,
                            category = excluded.category, updated_at = excluded.updated_at
                        """,
                        (resolved_date, minutes_to_time(ms), end_d_str, now),
                    )
                    if prev_editable:
                        conn.execute(
                            "DELETE FROM daily_routine_overrides WHERE override_date = ? AND routine_key = 'sleep-overnight-pm'",
                            (prev_date,),
                        )
        self.record_event("sleep_updated", f"Ngủ {round(sleep_mins / 60.0, 1)}h", "", resolved_date)
        return {"ok": True, "sleep_hours": round(sleep_mins / 60.0, 1), "analytics": self.compute_daily_time_analytics(resolved_date)}

    def save_time_allocation(
        self,
        changed_field: str,
        sleep_hours: float,
        work_hours: float,
        free_hours: float,
        target_date: str | None = None,
    ) -> dict[str, Any]:
        """Persist 24h-balanced allocation across Sleep/Fixed, Study/Work, and Leisure/Free."""
        resolved_date = target_date or date.today().isoformat()
        assert_date_editable(resolved_date)
        s = max(0, min(1440, round(float(sleep_hours) * 60)))
        w = max(0, min(1440, round(float(work_hours) * 60)))
        f = max(0, min(1440, round(float(free_hours) * 60)))

        if changed_field == "sleep":
            w = min(w, 1440 - s)
            f = 1440 - s - w
        elif changed_field == "work":
            s = min(s, 1440 - w)
            f = 1440 - s - w
        else:  # free
            if s + f > 1440:
                s = 1440 - f
                w = 0
            else:
                w = 1440 - s - f

        with self.ctx.db.session() as conn:
            cur_morning = conn.execute(
                "SELECT work_offset_minutes FROM daily_morning_logs WHERE log_date = ?",
                (resolved_date,),
            ).fetchone()
            prev_offset = int(cur_morning["work_offset_minutes"] or 0) if cur_morning else 0
        cur_an = self.compute_daily_time_analytics(resolved_date)
        base_work = max(0, int(cur_an.get("actual_work_minutes") or 0) - prev_offset)
        work_offset = w - base_work
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_morning_logs(
                    log_date, sleep_time, wake_time, morning_summary, sleep_minutes, hygiene_minutes, work_offset_minutes, created_at
                )
                VALUES (?, '23:00', '07:00', '', ?, 45, ?, ?)
                ON CONFLICT(log_date) DO UPDATE SET
                    sleep_minutes = excluded.sleep_minutes,
                    work_offset_minutes = excluded.work_offset_minutes
                """,
                (resolved_date, s, work_offset, now),
            )
            # If a single-date sleep-default override exists, sync its end_time cleanly so slot sum matches stepper
            ov_sleep = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ? AND routine_key = 'sleep-default'",
                (resolved_date,),
            ).fetchone()
            if ov_sleep is not None:
                st_m = time_to_minutes(ov_sleep["start_time"])
                new_end_m = min(1440, st_m + s)
                end_str = "24:00" if new_end_m == 1440 else f"{new_end_m // 60:02d}:{new_end_m % 60:02d}"
                conn.execute(
                    "UPDATE daily_routine_overrides SET end_time = ?, updated_at = ? WHERE override_date = ? AND routine_key = 'sleep-default'",
                    (end_str, now, resolved_date),
                )
        self.record_event(
            "time_allocation_updated",
            f"Cân đối 24h: Ngủ {round(s / 60.0, 1)}h • Học/Làm {round(w / 60.0, 1)}h • Rảnh {round(f / 60.0, 1)}h",
            "",
            resolved_date,
        )
        return {
            "ok": True,
            "sleep_hours": round(s / 60.0, 1),
            "work_hours": round(w / 60.0, 1),
            "free_hours": round(f / 60.0, 1),
            "analytics": self.compute_daily_time_analytics(resolved_date),
        }

    def list_analytics_history(self, limit: int = 14) -> list[dict[str, Any]]:
        """List recent dates' 24h performance stats for quick history inspection & 2-way navigation."""
        today = date.today()
        candidate_dates = {(today - timedelta(days=i)).isoformat() for i in range(7)}
        with self.ctx.db.session() as conn:
            for sql in (
                "SELECT DISTINCT target_date AS d FROM schedule_items WHERE status != 'cancelled'",
                "SELECT DISTINCT log_date AS d FROM daily_morning_logs",
                "SELECT DISTINCT log_date AS d FROM time_checkins",
                "SELECT DISTINCT summary_date AS d FROM daily_summaries",
            ):
                for row in conn.execute(sql).fetchall():
                    if row["d"]:
                        candidate_dates.add(str(row["d"])[:10])
            task_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT s.id, s.target_date, s.title, s.status, s.start_time, s.end_time,
                           s.duration_minutes, s.goal_id, g.title AS goal_title
                    FROM schedule_items s
                    LEFT JOIN goals g ON s.goal_id = g.id
                    WHERE s.status != 'cancelled'
                    ORDER BY s.target_date DESC, COALESCE(s.start_time, '99:99') ASC
                    """
                ).fetchall()
            )

        counts_by_date: dict[str, dict[str, Any]] = {}
        for tr in task_rows:
            d = str(tr["target_date"])
            entry = counts_by_date.setdefault(
                d, {"completed": 0, "total": 0, "completed_minutes": 0, "completed_tasks": [], "goal_map": {}}
            )
            entry["total"] += 1
            if tr["status"] == "done":
                dur = max(5, int(tr.get("duration_minutes") or 60))
                entry["completed"] += 1
                entry["completed_minutes"] += dur
                entry["completed_tasks"].append(
                    {
                        "id": tr["id"],
                        "title": tr["title"],
                        "start_time": tr.get("start_time") or "",
                        "end_time": tr.get("end_time") or "",
                        "duration_minutes": dur,
                        "goal_title": tr.get("goal_title") or "",
                    }
                )
                g_key = tr.get("goal_title") or "Học tập & Làm việc chung"
                gm = entry["goal_map"].setdefault(g_key, {"goal_title": g_key, "done_count": 0, "minutes": 0})
                gm["done_count"] += 1
                gm["minutes"] += dur

        ordered = sorted(
            [d for d in candidate_dates if re.match(r"^\d{4}-\d{2}-\d{2}$", d) and d <= today.isoformat()],
            reverse=True,
        )[:limit]

        out: list[dict[str, Any]] = []
        for d_str in ordered:
            d_obj = date.fromisoformat(d_str)
            da = self.compute_daily_time_analytics(
                d_str,
                now_dt=datetime.now() if d_str == today.isoformat() else datetime.combine(d_obj, datetime.max.time()),
            )
            c = counts_by_date.get(
                d_str, {"completed": 0, "total": 0, "completed_minutes": 0, "completed_tasks": [], "goal_map": {}}
            )
            out.append(
                {
                    "date": d_str,
                    "is_locked": da.get("is_locked", is_date_edit_locked(d_str, today=today)),
                    "sleep_hours": da.get("overnight_sleep_hours", da["sleep_hours"]),
                    "overnight_sleep_hours": da.get("overnight_sleep_hours", da["sleep_hours"]),
                    "chart_sleep_hours": da["sleep_hours"],
                    "work_hours": da["work_hours"],
                    "free_hours": da["free_hours"],
                    "work_vs_8h": da["percentages"]["work_vs_8h"],
                    "actual_real_work_hours": da.get("actual_real_work_hours", 0.0),
                    "actual_efficiency_pct": da.get("actual_efficiency_pct", 0.0),
                    "laziness_count": da.get("laziness_count", 0),
                    "plan_conflict_count": da.get("plan_conflict_count", 0),
                    "has_daily_summary": da.get("has_daily_summary", False),
                    "completed_count": c["completed"],
                    "total_count": c["total"],
                    "completed_minutes": c["completed_minutes"],
                    "completed_tasks": c["completed_tasks"][:12],
                    "goal_contributions": list(c["goal_map"].values()),
                }
            )
        return out

    def compute_period_performance(
        self,
        scope: str = "day",
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Aggregate real Actual-based performance across Day, Week (Mon-Sun), or Month."""
        now = now_dt or datetime.now()
        ref_d = date.fromisoformat(target_date) if target_date else now.date()
        sc = (scope or "day").strip().lower()
        if sc not in ("day", "week", "month"):
            sc = "day"

        if sc == "day":
            start_d = ref_d
            end_d = ref_d
        elif sc == "week":
            start_d = ref_d - timedelta(days=ref_d.weekday())
            end_d = start_d + timedelta(days=6)
        else:
            start_d = ref_d.replace(day=1)
            next_m = (start_d.replace(day=28) + timedelta(days=4)).replace(day=1)
            end_d = next_m - timedelta(days=1)

        today_d = now.date()
        eff_end = min(end_d, today_d) if start_d <= today_d else end_d
        elapsed_days = max(1, (eff_end - start_d).days + 1)

        prefs_mgr = self.ctx.get_service("preferences")
        prefs = prefs_mgr.get_all() if prefs_mgr else {}
        m888 = prefs.get("model_888") or {}
        daily_target_mins = max(60, round(float(m888.get("work_hours", 8.0)) * 60))

        total_actual_work_mins = 0
        total_planned_work_mins = 0
        total_sleep_mins = 0
        total_free_mins = 0
        total_laziness = 0
        total_plan_conflicts = 0
        total_done_tasks = 0
        total_tasks = 0
        daily_rows: list[dict[str, Any]] = []

        with self.ctx.db.session() as conn:
            task_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT target_date, status, duration_minutes, goal_id
                    FROM schedule_items
                    WHERE target_date BETWEEN ? AND ? AND status != 'cancelled'
                    """,
                    (start_d.isoformat(), end_d.isoformat()),
                ).fetchall()
            )
            goals_rows = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT id, title, scope, priority FROM goals WHERE is_active = 1 ORDER BY priority DESC, id ASC").fetchall()
            )

        task_stats_by_d: dict[str, dict[str, int]] = {}
        goal_done_map: dict[int, dict[str, int]] = {}
        for tr in task_rows:
            d_k = str(tr["target_date"])
            st_d = task_stats_by_d.setdefault(d_k, {"done": 0, "total": 0})
            st_d["total"] += 1
            total_tasks += 1
            if tr["status"] == "done":
                st_d["done"] += 1
                total_done_tasks += 1
            if tr.get("goal_id"):
                gm = goal_done_map.setdefault(int(tr["goal_id"]), {"done": 0, "total": 0, "minutes": 0})
                gm["total"] += 1
                if tr["status"] == "done":
                    gm["done"] += 1
                    gm["minutes"] += max(5, int(tr.get("duration_minutes") or 60))

        cur_d = start_d
        while cur_d <= eff_end:
            d_iso = cur_d.isoformat()
            da = self.compute_daily_time_analytics(
                d_iso,
                now_dt=now if cur_d == today_d else datetime.combine(cur_d, datetime.max.time()),
            )
            total_actual_work_mins += int(da.get("actual_real_work_minutes") or 0)
            total_planned_work_mins += int(da.get("work_minutes") or 0)
            total_sleep_mins += int(da.get("overnight_sleep_minutes") if da.get("overnight_sleep_minutes") is not None else (da.get("sleep_minutes") or 0))
            total_free_mins += int(da.get("free_minutes") or 0)
            total_laziness += int(da.get("laziness_count") or 0)
            total_plan_conflicts += int(da.get("plan_conflict_count") or 0)
            ts = task_stats_by_d.get(d_iso, {"done": 0, "total": 0})
            daily_rows.append(
                {
                    "date": d_iso,
                    "actual_work_hours": da.get("actual_real_work_hours", 0.0),
                    "planned_work_hours": da.get("work_hours", 0.0),
                    "efficiency_pct": da.get("actual_efficiency_pct", 0.0),
                    "sleep_hours": da.get("overnight_sleep_hours", da.get("sleep_hours", 0.0)),
                    "free_hours": da.get("free_hours", 0.0),
                    "laziness_count": da.get("laziness_count", 0),
                    "completed_count": ts["done"],
                    "total_count": ts["total"],
                    "has_daily_summary": da.get("has_daily_summary", False),
                }
            )
            cur_d += timedelta(days=1)

        target_work_mins = daily_target_mins * elapsed_days
        efficiency_pct = round(total_actual_work_mins * 100.0 / float(max(1, target_work_mins)), 1)

        goal_progress = []
        for g in goals_rows:
            gm = goal_done_map.get(g["id"], {"done": 0, "total": 0, "minutes": 0})
            pct_g = round(gm["done"] * 100.0 / gm["total"], 1) if gm["total"] > 0 else 0.0
            goal_progress.append(
                {
                    "id": g["id"],
                    "title": g["title"],
                    "scope": g.get("scope", "day"),
                    "done_tasks": gm["done"],
                    "total_tasks": gm["total"],
                    "done_minutes": gm["minutes"],
                    "progress_pct": pct_g,
                }
            )

        return {
            "scope": sc,
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "elapsed_days": elapsed_days,
            "actual_work_minutes": total_actual_work_mins,
            "actual_work_hours": round(total_actual_work_mins / 60.0, 2),
            "planned_work_minutes": total_planned_work_mins,
            "planned_work_hours": round(total_planned_work_mins / 60.0, 2),
            "target_work_minutes": target_work_mins,
            "target_work_hours": round(target_work_mins / 60.0, 1),
            "efficiency_pct": efficiency_pct,
            "sleep_hours": round(total_sleep_mins / 60.0, 2),
            "free_hours": round(total_free_mins / 60.0, 2),
            "completed_tasks_count": total_done_tasks,
            "total_tasks_count": total_tasks,
            "laziness_count": total_laziness,
            "plan_conflict_count": total_plan_conflicts,
            "goal_progress": goal_progress,
            "daily_breakdown": list(reversed(daily_rows)),
        }

    @staticmethod
    def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
        cleaned = sorted(
            (max(0, int(s)), min(1440, 1440 if int(e) >= 1439 and int(s) >= 1080 else int(e)))
            for s, e in intervals
            if int(e) > int(s)
        )
        merged: list[tuple[int, int]] = []
        for s, e in cleaned:
            if merged and s <= merged[-1][1] + 5:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        return merged

    def _collect_sleep_intervals_for_date(
        self,
        conn: Any,
        d_str: str,
        actual_only: bool = False,
        fallback_default: bool = False,
    ) -> list[tuple[int, int]]:
        """Collect sleep intervals [start_min, end_min) for a single calendar day."""
        actual_rows = self.ctx.db.rows_to_dicts(
            conn.execute(
                "SELECT start_min, end_min, category FROM actual_time_logs WHERE log_date = ? ORDER BY start_min ASC",
                (d_str,),
            ).fetchall()
        )
        actual_sleep = [(int(r["start_min"]), int(r["end_min"])) for r in actual_rows if r.get("category") == "sleep"]
        if actual_only:
            return self._merge_intervals(actual_sleep)

        non_sleep_actual = [(int(r["start_min"]), int(r["end_min"])) for r in actual_rows if r.get("category") != "sleep"]
        planned_sleep: list[tuple[int, int]] = []

        sched_rows = self.ctx.db.rows_to_dicts(
            conn.execute(
                "SELECT title, item_type, start_time, end_time, duration_minutes, time_category, goal_id, source FROM schedule_items WHERE target_date = ? AND status != 'cancelled' AND start_time IS NOT NULL",
                (d_str,),
            ).fetchall()
        )
        for it in sched_rows:
            grp = classify_time_group(
                title=it["title"],
                item_type=it.get("item_type", "task"),
                explicit_category=it.get("time_category", ""),
                goal_id=it.get("goal_id"),
                source=it.get("source", ""),
            )
            low_t = (it["title"] or "").lower()
            if grp == "sleep" and (
                it.get("time_category") == "sleep"
                or any(k in low_t for k in ("ngủ", "sleep", "chợp mắt"))
            ):
                s_m = time_to_minutes(it["start_time"])
                dur = max(5, int(it.get("duration_minutes") or 60))
                e_m = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, s_m + dur)
                if e_m > s_m:
                    planned_sleep.append((s_m, e_m))

        ov_rows = self.ctx.db.rows_to_dicts(
            conn.execute(
                "SELECT routine_key, title, start_time, end_time, category FROM daily_routine_overrides WHERE override_date = ?",
                (d_str,),
            ).fetchall()
        )
        ov_map = {str(r["routine_key"]): r for r in ov_rows}
        has_sleep_ov = (
            "sleep-default" in ov_map
            or "sleep-overnight-pm" in ov_map
            or any(k.startswith(("sleep-default::", "sleep-overnight-pm::")) for k in ov_map)
        )
        for rk, ov in ov_map.items():
            low_t = (ov.get("title") or "").lower()
            if (
                rk.startswith("sleep-default")
                or rk.startswith("sleep-overnight")
                or (ov.get("category") == "sleep" and ("ngủ" in low_t or "sleep" in low_t))
            ):
                ms, me = time_to_minutes(ov["start_time"]), time_to_minutes(ov["end_time"])
                if me > ms:
                    planned_sleep.append((ms, me))

        routines = self.ctx.db.rows_to_dicts(
            conn.execute("SELECT * FROM fixed_routines WHERE is_active = 1").fetchall()
        )
        target_d = date.fromisoformat(d_str)
        has_sleep_rt = False
        for r in routines:
            if not routine_applies_to_date(r.get("days_of_week", "daily"), target_d):
                continue
            r_low = (r.get("title") or "").lower()
            if not ("ngủ" in r_low or "sleep" in r_low or r.get("category") == "sleep"):
                continue
            has_sleep_rt = True
            s_m, e_m = time_to_minutes(r["start_time"]), time_to_minutes(r["end_time"])
            if e_m > s_m:
                ov = ov_map.get(f"routine-{r['id']}")
                rs = time_to_minutes(ov["start_time"]) if ov else s_m
                re_m = time_to_minutes(ov["end_time"]) if ov else e_m
                if re_m > rs:
                    planned_sleep.append((rs, re_m))
            elif e_m < s_m:
                for rk, ds, de in ((f"routine-{r['id']}-am", "00:00", r["end_time"]), (f"routine-{r['id']}-pm", r["start_time"], "24:00")):
                    ov = ov_map.get(rk)
                    rs = time_to_minutes(ov["start_time"] if ov else ds)
                    re_m = time_to_minutes(ov["end_time"] if ov else de)
                    if re_m > rs:
                        planned_sleep.append((rs, re_m))

        morning = conn.execute("SELECT * FROM daily_morning_logs WHERE log_date = ?", (d_str,)).fetchone()
        if not has_sleep_ov and not has_sleep_rt and morning:
            if morning["sleep_time"] and morning["wake_time"] and (morning["sleep_time"] != "23:00" or morning["wake_time"] != "07:00"):
                ms, me = time_to_minutes(morning["sleep_time"]), time_to_minutes(morning["wake_time"])
                if me > ms:
                    planned_sleep.append((ms, me))
                elif me < ms:
                    # Only morning part [0, me) belongs to day D; [ms, 1440) belongs to D-1
                    if me > 0:
                        planned_sleep.append((0, me))
            elif not actual_sleep and morning["sleep_minutes"] is not None:
                sm_val = max(0, min(1440, int(morning["sleep_minutes"])))
                if sm_val > 0:
                    planned_sleep.append((0, sm_val))
        elif fallback_default and not actual_sleep and not planned_sleep and not has_sleep_ov and not has_sleep_rt:
            prefs_svc = self.ctx.get_service("preferences") if self.ctx else None
            prefs = prefs_svc.get_all() if prefs_svc else {}
            m888 = prefs.get("model_888") or {}
            def_m = max(60, min(960, round(float(m888.get("sleep_hours", 8.0)) * 60)))
            planned_sleep.append((0, def_m))

        # Carve planned sleep by non-sleep actuals so awake actual blocks never inflate sleep
        carved_planned: list[tuple[int, int]] = []
        for ps, pe in planned_sleep:
            slices = [(ps, pe)]
            for ns, ne in non_sleep_actual:
                nxt: list[tuple[int, int]] = []
                for ss, se in slices:
                    if ne <= ss or ns >= se:
                        nxt.append((ss, se))
                    else:
                        if ss < ns:
                            nxt.append((ss, ns))
                        if ne < se:
                            nxt.append((ne, se))
                slices = nxt
            carved_planned.extend(slices)

        return self._merge_intervals(actual_sleep + carved_planned)

    def compute_overnight_sleep_minutes(
        self,
        resolved_date: str,
        conn: Any | None = None,
        actual_only: bool = False,
    ) -> dict[str, Any]:
        """Compute continuous overnight sleep for day D: (D-1 late night -> 24:00) + (D non-tail sleep).
        Uses symmetric midnight-tail bounds so late-night intervals are never double-counted or dropped."""
        d_obj = date.fromisoformat(resolved_date)
        prev_str = (d_obj - timedelta(days=1)).isoformat()

        def _calc(c: Any) -> dict[str, Any]:
            prev_ivs = self._collect_sleep_intervals_for_date(c, prev_str, actual_only=actual_only, fallback_default=False)
            curr_ivs = self._collect_sleep_intervals_for_date(c, resolved_date, actual_only=actual_only, fallback_default=not actual_only)

            # D-1 late night tail reaching midnight (end >= 1435, starting >= 18:00 / 1080)
            prev_tail = 0
            if prev_ivs and prev_ivs[-1][1] >= MIDNIGHT_SNAP_MIN and prev_ivs[-1][0] >= OVERNIGHT_TAIL_START_MIN:
                tail_s, tail_e = prev_ivs[-1]
                prev_tail = (1440 if tail_e >= MIDNIGHT_SNAP_MIN else tail_e) - tail_s

            # Legacy fallback: if D has morning_log with sleep_time > wake_time and D-1 had no sleep interval
            if not actual_only and prev_tail == 0:
                m_row = c.execute("SELECT sleep_time, wake_time FROM daily_morning_logs WHERE log_date = ?", (resolved_date,)).fetchone()
                if m_row and m_row["sleep_time"] and m_row["wake_time"]:
                    ms = time_to_minutes(m_row["sleep_time"])
                    me = time_to_minutes(m_row["wake_time"])
                    if ms > me and ms >= OVERNIGHT_TAIL_START_MIN and (m_row["sleep_time"] != "23:00" or m_row["wake_time"] != "07:00"):
                        has_prev_ov = c.execute(
                            "SELECT 1 FROM daily_routine_overrides WHERE override_date = ? AND routine_key LIKE 'sleep-%'",
                            (prev_str,),
                        ).fetchone()
                        if not has_prev_ov:
                            prev_tail = 1440 - ms

            # D's own late night tail reaching midnight (end >= 1435, starting >= 18:00 / 1080) belongs to D+1
            curr_tail = 0
            morning_sleep = 0
            daytime_nap = 0
            for idx, (s_m, e_m) in enumerate(curr_ivs):
                if idx == len(curr_ivs) - 1 and e_m >= MIDNIGHT_SNAP_MIN and s_m >= OVERNIGHT_TAIL_START_MIN:
                    curr_tail = (1440 if e_m >= MIDNIGHT_SNAP_MIN else e_m) - s_m
                else:
                    seg_m = max(0, e_m - s_m)
                    if s_m < 660:
                        morning_sleep += seg_m
                    else:
                        daytime_nap += seg_m

            day_sleep = morning_sleep + daytime_nap
            night_sleep = prev_tail + morning_sleep
            total_m = prev_tail + day_sleep
            return {
                "total_minutes": total_m,
                "total_hours": round(total_m / 60.0, 2),
                "prev_night_tail_minutes": prev_tail,
                "morning_sleep_minutes": morning_sleep,
                "daytime_nap_minutes": daytime_nap,
                "day_sleep_minutes": day_sleep,
                "night_sleep_minutes": night_sleep,
                "night_sleep_hours": round(night_sleep / 60.0, 2),
                "excluded_late_tail_minutes": curr_tail,
            }

        if conn is not None:
            return _calc(conn)
        with self.ctx.db.session() as c:
            return _calc(c)

    def compute_daily_time_analytics(
        self,
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute 24h (1440m) breakdown using the 8-8-8 model (8h Sleep - 8h Work - 8h Leisure/Routine)."""
        now_obj = now_dt or datetime.now()
        today_str = now_obj.strftime("%Y-%m-%d")
        resolved_date = target_date or today_str
        target_d = date.fromisoformat(resolved_date)

        slots: list[str | None] = [None] * 1440

        with self.ctx.db.session() as conn:
            routines = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT * FROM fixed_routines WHERE is_active = 1").fetchall()
            )
            morning = conn.execute(
                "SELECT * FROM daily_morning_logs WHERE log_date = ?",
                (resolved_date,),
            ).fetchone()
            schedule_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM schedule_items WHERE target_date = ? AND status != 'cancelled'",
                    (resolved_date,),
                ).fetchall()
            )
            checkin_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM time_checkins WHERE log_date = ? ORDER BY id ASC",
                    (resolved_date,),
                ).fetchall()
            )
            routine_ov_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM daily_routine_overrides WHERE override_date = ?",
                    (resolved_date,),
                ).fetchall()
            )
            actual_log_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM actual_time_logs WHERE log_date = ? ORDER BY start_min ASC, id ASC",
                    (resolved_date,),
                ).fetchall()
            )
            discipline_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM discipline_events WHERE event_date = ? ORDER BY id ASC",
                    (resolved_date,),
                ).fetchall()
            )
            has_daily_summary = (
                conn.execute(
                    "SELECT 1 FROM daily_summaries WHERE summary_date = ?",
                    (resolved_date,),
                ).fetchone()
                is not None
            )
        routine_overrides = {str(r["routine_key"]): r for r in routine_ov_rows}

        def _fill_range(s_m: int, e_m: int, cat: str) -> None:
            for m in range(max(0, s_m), min(1440, e_m)):
                slots[m] = cat

        # 8-8-8 Sleep: user-entered sleep_minutes or custom 8-8-8 preference default (480m)
        prefs_svc = self.ctx.get_service("preferences") if self.ctx else None
        prefs = prefs_svc.get_all() if prefs_svc else {}
        m888 = prefs.get("model_888") or {}
        default_sleep_mins = max(60, min(960, round(float(m888.get("sleep_hours", 8.0)) * 60)))
        target_work_mins = max(60, min(1200, round(float(m888.get("work_hours", 8.0)) * 60)))
        sleep_minutes = int(morning["sleep_minutes"]) if morning and morning["sleep_minutes"] is not None else default_sleep_mins
        sleep_minutes = max(0, min(1440, sleep_minutes))
        work_offset_minutes = (
            int(morning["work_offset_minutes"])
            if morning and "work_offset_minutes" in morning.keys() and morning["work_offset_minutes"] is not None
            else 0
        )
        def _slot_cat(group_key: str) -> str:
            return "hygiene" if group_key == "sleep" else ("free" if group_key == "free" else "work")

        has_sleep_routine = any(
            routine_applies_to_date(r.get("days_of_week", "daily"), target_d)
            and ("ngủ" in (r.get("title") or "").lower() or "sleep" in (r.get("title") or "").lower() or r.get("category") == "sleep")
            for r in routines
        )
        sleep_ov = routine_overrides.get("sleep-default")
        ruler_blocks: list[dict[str, Any]] = []
        has_sleep_override = (
            sleep_ov is not None
            or "sleep-overnight-pm" in routine_overrides
            or any(k.startswith(("sleep-default::", "sleep-overnight-pm::")) for k in routine_overrides)
        )
        has_actual_night_sleep = any(
            str(al.get("category") or "") == "sleep" and int(al.get("start_min", 0)) < 660
            for al in actual_log_rows
        )
        if sleep_ov is not None:
            ms = time_to_minutes(sleep_ov["start_time"])
            me = time_to_minutes(sleep_ov["end_time"])
            if me > ms:
                clean_st = strip_stale_time_range(sleep_ov["title"]) or "Giờ ngủ"
                grp = classify_time_group(clean_st, item_type="fixed_routine", explicit_category=sleep_ov.get("category", "sleep"))
                _fill_range(ms, me, _slot_cat(grp))
                ruler_blocks.append(
                    {
                        "kind": "routine",
                        "routine_key": "sleep-default",
                        "title": clean_st,
                        "start_time": sleep_ov["start_time"],
                        "end_time": sleep_ov["end_time"],
                        "start_min": ms,
                        "end_min": me,
                        "category": grp,
                    }
                )
        elif morning and morning["sleep_time"] and morning["wake_time"] and (
            morning["sleep_time"] != "23:00" or morning["wake_time"] != "07:00"
        ):
            ms = time_to_minutes(morning["sleep_time"])
            me = time_to_minutes(morning["wake_time"])
            if me > ms:
                _fill_range(ms, me, "hygiene")
                ruler_blocks.append(
                    {
                        "kind": "routine",
                        "routine_key": "sleep-default",
                        "title": "Giờ ngủ",
                        "start_time": morning["sleep_time"],
                        "end_time": morning["wake_time"],
                        "start_min": ms,
                        "end_min": me,
                        "category": "sleep",
                    }
                )
            elif me < ms:
                # Morning portion [0, me) belongs to today; [ms, 24:00) belongs to D-1
                _fill_range(0, me, "hygiene")
                if me > 0:
                    ruler_blocks.append(
                        {
                            "kind": "routine",
                            "routine_key": "sleep-default",
                            "title": "Giờ ngủ",
                            "start_time": "00:00",
                            "end_time": morning["wake_time"],
                            "start_min": 0,
                            "end_min": me,
                            "category": "sleep",
                        }
                    )
        else:
            def_sleep_end = min(1440, sleep_minutes)
            if not has_sleep_routine and def_sleep_end > 0 and not has_sleep_override and not has_actual_night_sleep:
                _fill_range(0, def_sleep_end, "hygiene")
                end_hhmm = "24:00" if def_sleep_end == 1440 else f"{def_sleep_end // 60:02d}:{def_sleep_end % 60:02d}"
                ruler_blocks.append(
                    {
                        "kind": "routine",
                        "routine_key": "sleep-default",
                        "title": "Giờ ngủ",
                        "start_time": "00:00",
                        "end_time": end_hhmm,
                        "start_min": 0,
                        "end_min": def_sleep_end,
                        "category": "sleep",
                    }
                )

        for split_rk, split_ov in sorted(routine_overrides.items()):
            if (
                split_rk.startswith("sleep-default::")
                or split_rk in ("sleep-overnight-pm", "sleep-default-pm")
                or split_rk.startswith("sleep-overnight-pm::")
            ):
                ms = time_to_minutes(split_ov["start_time"])
                me = time_to_minutes(split_ov["end_time"])
                if me > ms:
                    clean_st = strip_stale_time_range(split_ov["title"]) or "Giờ ngủ"
                    grp = classify_time_group(clean_st, item_type="fixed_routine", explicit_category=split_ov.get("category", "sleep"))
                    _fill_range(ms, me, _slot_cat(grp))
                    ruler_blocks.append(
                        {
                            "kind": "routine",
                            "routine_key": split_rk,
                            "title": clean_st,
                            "start_time": split_ov["start_time"],
                            "end_time": split_ov["end_time"],
                            "start_min": ms,
                            "end_min": me,
                            "category": grp,
                        }
                    )

        for r in routines:
            if not routine_applies_to_date(r.get("days_of_week", "daily"), target_d):
                continue
            s_m = time_to_minutes(r["start_time"])
            e_m = time_to_minutes(r["end_time"])
            if e_m > s_m:
                rk = f"routine-{r['id']}"
                ov = routine_overrides.get(rk)
                rs_m = time_to_minutes(ov["start_time"]) if ov else s_m
                re_m = time_to_minutes(ov["end_time"]) if ov else e_m
                if re_m > rs_m:
                    r_title = strip_stale_time_range(ov["title"] if ov else r["title"])
                    r_grp = classify_time_group(r_title, item_type="fixed_routine", explicit_category=(ov.get("category", "") if ov else r.get("category", "")))
                    _fill_range(rs_m, re_m, _slot_cat(r_grp))
                    ruler_blocks.append(
                        {
                            "kind": "routine",
                            "routine_key": rk,
                            "title": r_title,
                            "start_time": ov["start_time"] if ov else r["start_time"],
                            "end_time": ov["end_time"] if ov else r["end_time"],
                            "start_min": rs_m,
                            "end_min": re_m,
                            "category": r_grp,
                        }
                    )
            elif e_m < s_m:
                for rk, def_s, def_e in (
                    (f"routine-{r['id']}-am", "00:00", r["end_time"]),
                    (f"routine-{r['id']}-pm", r["start_time"], "24:00"),
                ):
                    ov = routine_overrides.get(rk)
                    st = ov["start_time"] if ov else def_s
                    et = ov["end_time"] if ov else def_e
                    rs_m = time_to_minutes(st)
                    re_m = time_to_minutes(et)
                    if re_m > rs_m:
                        r_title = strip_stale_time_range(ov["title"] if ov else r["title"])
                        r_grp = classify_time_group(r_title, item_type="fixed_routine", explicit_category=(ov.get("category", "") if ov else r.get("category", "")))
                        _fill_range(rs_m, re_m, _slot_cat(r_grp))
                        ruler_blocks.append(
                            {
                                "kind": "routine",
                                "routine_key": rk,
                                "title": r_title,
                                "start_time": st,
                                "end_time": et,
                                "start_min": rs_m,
                                "end_min": re_m,
                                "category": r_grp,
                            }
                        )
            prefixes = (f"routine-{r['id']}::", f"routine-{r['id']}-am::", f"routine-{r['id']}-pm::")
            for split_rk in sorted(routine_overrides.keys()):
                if split_rk.startswith(prefixes):
                    ov = routine_overrides[split_rk]
                    rs_m = time_to_minutes(ov["start_time"])
                    re_m = time_to_minutes(ov["end_time"])
                    if re_m > rs_m:
                        r_title = strip_stale_time_range(ov["title"])
                        r_grp = classify_time_group(r_title, item_type="fixed_routine", explicit_category=ov.get("category", r.get("category", "")))
                        _fill_range(rs_m, re_m, _slot_cat(r_grp))
                        ruler_blocks.append(
                            {
                                "kind": "routine",
                                "routine_key": split_rk,
                                "title": r_title,
                                "start_time": ov["start_time"],
                                "end_time": ov["end_time"],
                                "start_min": rs_m,
                                "end_min": re_m,
                                "category": r_grp,
                            }
                        )

        # Real-time 24h classification & slot filling for all scheduled items (zero overlap double-counting)
        completed_task_minutes = 0
        untimed_done_work_minutes = 0
        for it in schedule_rows:
            dur = max(5, int(it.get("duration_minutes") or 60))
            grp = classify_time_group(
                title=it["title"],
                item_type=it.get("item_type", "task"),
                explicit_category=it.get("time_category", ""),
                goal_id=it.get("goal_id"),
                source=it.get("source", ""),
            )
            if it["status"] == "done" and grp == "work":
                completed_task_minutes += dur
                if not it.get("start_time"):
                    untimed_done_work_minutes += dur
            if is_elearning_event(
                title=it["title"],
                location=it.get("location") or "",
                item_type=it.get("item_type") or "",
                notes=it.get("notes") or "",
            ):
                continue
            if it.get("start_time"):
                s_m = time_to_minutes(it["start_time"])
                e_m = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, s_m + dur)
                _fill_range(s_m, e_m, _slot_cat(grp))
                ruler_blocks.append(
                    {
                        "kind": "task",
                        "item_id": it["id"],
                        "title": it["title"],
                        "start_time": it["start_time"],
                        "end_time": it.get("end_time") or f"{e_m // 60:02d}:{e_m % 60:02d}",
                        "start_min": s_m,
                        "end_min": e_m,
                        "category": grp,
                    }
                )

        quick_work_minutes = 0
        for ck in checkin_rows:
            if ck["category"] == "work":
                dur = max(5, int(ck.get("duration_minutes") or 30))
                quick_work_minutes += dur
                c_m = time_to_minutes(ck["checkin_time"])
                _fill_range(c_m - dur, c_m, "work")

        # Reflect Actual blocks immediately onto 24h Donut slots & single-lane 24h ruler blocks
        existing_task_spans = {
            (int(rb["start_min"]), int(rb["end_min"]), str(rb.get("category") or ""))
            for rb in ruler_blocks
            if rb.get("kind") == "task"
        }
        actual_ruler_blocks: list[dict[str, Any]] = []
        for al in actual_log_rows:
            al_s = int(al["start_min"])
            al_e = int(al["end_min"])
            al_cat = str(al.get("category") or "work")
            if al_e <= al_s:
                continue
            _fill_range(al_s, al_e, _slot_cat(al_cat))
            al_src = str(al.get("source") or "")
            if al_src not in ("task_done", "task_partial") or (al_s, al_e, al_cat) not in existing_task_spans:
                cat_lbl = (
                    "Ngủ / Cố định"
                    if al_cat == "sleep"
                    else "Rảnh / Sinh hoạt"
                    if al_cat == "free"
                    else "Học / Làm"
                )
                raw_note = str(al.get("note") or "").strip()
                blk_title = (
                    raw_note
                    if al_src in ("nap_recovery", "shutdown_sleep") and raw_note
                    else f"Thực tế: {cat_lbl}"
                )
                actual_ruler_blocks.append(
                    {
                        "kind": "actual",
                        "actual_id": al["id"],
                        "title": blk_title,
                        "start_time": al["start_time"],
                        "end_time": al["end_time"],
                        "start_min": al_s,
                        "end_min": al_e,
                        "category": al_cat,
                        "source": al_src,
                        "is_actual": True,
                        "plan_conflict": int(al.get("plan_conflict") or 0),
                    }
                )

        # Real-time non-overlapping totals directly from the 1440-minute 24h ruler slots (always sums to 24.0h)
        sleep_minutes = sum(1 for x in slots if x == "hygiene")
        slot_work_minutes = sum(1 for x in slots if x == "work")
        actual_work_minutes = max(0, slot_work_minutes + untimed_done_work_minutes + work_offset_minutes)
        capped_work_minutes = min(max(0, 1440 - sleep_minutes), actual_work_minutes)
        free_minutes = max(0, 1440 - sleep_minutes - capped_work_minutes)

        # Reflect manual stepper offset cleanly onto empty ruler slots
        if capped_work_minutes > slot_work_minutes:
            need = capped_work_minutes - slot_work_minutes
            for m in list(range(480, 1440)) + list(range(0, 480)):
                if need <= 0:
                    break
                if slots[m] is None:
                    slots[m] = "work"
                    need -= 1
        elif capped_work_minutes < slot_work_minutes and work_offset_minutes < 0:
            excess = slot_work_minutes - capped_work_minutes
            for m in range(1439, -1, -1):
                if excess <= 0:
                    break
                if slots[m] == "work":
                    slots[m] = "free"
                    excess -= 1

        for m in range(1440):
            if slots[m] is None:
                slots[m] = "free"

        sleep_hours_val = round(sleep_minutes / 60.0, 2)
        work_hours_val = round(capped_work_minutes / 60.0, 2)
        free_hours_val = round(max(0.0, 24.0 - sleep_hours_val - work_hours_val), 2)

        pct_sleep = round(sleep_minutes * 100.0 / 1440.0, 1)
        pct_work = round(capped_work_minutes * 100.0 / 1440.0, 1)
        pct_free = round(max(0.0, 100.0 - pct_sleep - pct_work), 1)
        work_vs_8h_pct = round(actual_work_minutes * 100.0 / float(target_work_mins), 1)
        ruler_step_minutes = int((prefs.get("ruler") or {}).get("step_minutes", 5))

        # Default flexible 15-min Summary & Tomorrow Planning block (visible on ruler, never inflates phantom work)
        sum_ov = routine_overrides.get("daily-summary-15m")
        sum_s = sum_ov["start_time"] if sum_ov else "21:00"
        sum_e = sum_ov["end_time"] if sum_ov else "21:15"
        sum_sm, sum_em = time_to_minutes(sum_s), time_to_minutes(sum_e)
        if sum_em > sum_sm:
            sum_title = strip_stale_time_range(sum_ov["title"]) if sum_ov else "Tổng kết hôm nay & Lên kế hoạch ngày mai"
            ruler_blocks.append(
                {
                    "kind": "routine",
                    "routine_key": "daily-summary-15m",
                    "title": sum_title or "Tổng kết hôm nay & Lên kế hoạch ngày mai",
                    "start_time": sum_s,
                    "end_time": sum_e,
                    "start_min": sum_sm,
                    "end_min": sum_em,
                    "category": "work" if has_daily_summary else "summary",
                }
            )

        # Single-lane enforcement: Actual blocks cleanly carve/trim/split overlapping Plan/Routine blocks
        if actual_ruler_blocks:
            carved_plan_blocks: list[dict[str, Any]] = []
            for blk in ruler_blocks:
                slices: list[tuple[int, int]] = [(int(blk["start_min"]), int(blk["end_min"]))]
                for ab in actual_ruler_blocks:
                    ab_s, ab_e = int(ab["start_min"]), int(ab["end_min"])
                    next_slices: list[tuple[int, int]] = []
                    for sl_s, sl_e in slices:
                        if ab_e <= sl_s or ab_s >= sl_e:
                            next_slices.append((sl_s, sl_e))
                        else:
                            if sl_s < ab_s and (ab_s - sl_s) >= 5:
                                next_slices.append((sl_s, ab_s))
                            if ab_e < sl_e and (sl_e - ab_e) >= 5:
                                next_slices.append((ab_e, sl_e))
                    slices = next_slices
                    if not slices:
                        break
                for sl_s, sl_e in slices:
                    if (sl_e - sl_s) < 5:
                        continue
                    carved_blk = dict(blk)
                    carved_blk["start_min"] = sl_s
                    carved_blk["end_min"] = sl_e
                    carved_blk["start_time"] = minutes_to_time(sl_s)
                    carved_blk["end_time"] = "24:00" if sl_e >= 1440 else minutes_to_time(sl_e)
                    carved_plan_blocks.append(carved_blk)
            ruler_blocks = carved_plan_blocks + actual_ruler_blocks

        # Compute separate ACTUAL (Thực tế) non-overlapping layer for true Efficiency % (never phantom scheduled hours!)
        actual_slots: list[str | None] = [None] * 1440
        def _fill_actual(s_m: int, e_m: int, cat: str) -> None:
            for m in range(max(0, s_m), min(1440, e_m)):
                actual_slots[m] = cat

        for it in schedule_rows:
            if it["status"] != "done":
                continue
            grp = classify_time_group(
                title=it["title"],
                item_type=it.get("item_type", "task"),
                explicit_category=it.get("time_category", ""),
                goal_id=it.get("goal_id"),
                source=it.get("source", ""),
            )
            if grp == "work" and it.get("start_time"):
                s_m = time_to_minutes(it["start_time"])
                dur = max(5, int(it.get("duration_minutes") or 60))
                e_m = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, s_m + dur)
                if e_m > s_m:
                    _fill_actual(s_m, e_m, "work")
        for chk in checkin_rows:
            if chk["category"] == "work":
                dur = max(5, int(chk.get("duration_minutes") or 30))
                c_m = time_to_minutes(chk.get("checkin_time") or "09:00")
                _fill_actual(c_m - dur, c_m, "work")
        for al in actual_log_rows:
            _fill_actual(int(al["start_min"]), int(al["end_min"]), str(al["category"]))
        if has_daily_summary and sum_em > sum_sm:
            _fill_actual(sum_sm, sum_em, "work")

        actual_real_work_minutes = sum(1 for x in actual_slots if x == "work") + untimed_done_work_minutes
        actual_real_work_hours = round(actual_real_work_minutes / 60.0, 2)
        actual_efficiency_pct = round(actual_real_work_minutes * 100.0 / float(target_work_mins), 1)
        laziness_count = sum(1 for d in discipline_rows if d["event_type"] in ("laziness", "plan_conflict"))
        plan_conflict_count = sum(1 for d in discipline_rows if d["event_type"] == "plan_conflict")

        cutoff_min = (now_obj.hour * 60 + now_obj.minute) if resolved_date == today_str else (1440 if resolved_date < today_str else 0)

        ruler_segments: list[dict[str, Any]] = []
        cur_cat: str | None = None
        seg_start = 0
        for m in range(1440):
            if slots[m] != cur_cat:
                if cur_cat is not None:
                    ruler_segments.append({"start_min": seg_start, "end_min": m, "category": cur_cat})
                cur_cat = slots[m]
                seg_start = m
        if cur_cat is not None:
            ruler_segments.append({"start_min": seg_start, "end_min": 1440, "category": cur_cat})

        proactive_svc = self.ctx.get_service("proactive")
        wake_anchor = proactive_svc.compute_tomorrow_wake_anchor(now_dt=now_obj) if proactive_svc else None
        overnight_sleep = self.compute_overnight_sleep_minutes(resolved_date)
        merged_ruler_blocks = _merge_adjacent_ruler_blocks(ruler_blocks)

        return {
            "date": resolved_date,
            "is_locked": is_date_edit_locked(resolved_date, today=now_obj.date()),
            "model": "8-8-8",
            "now_hhmm": now_obj.strftime("%H:%M"),
            "now_min": cutoff_min,
            "sleep_minutes": sleep_minutes,
            "sleep_hours": sleep_hours_val,
            "overnight_sleep_minutes": overnight_sleep["total_minutes"],
            "overnight_sleep_hours": overnight_sleep["total_hours"],
            "overnight_sleep_breakdown": overnight_sleep,
            "hygiene_minutes": sleep_minutes,
            "work_minutes": capped_work_minutes,
            "actual_work_minutes": actual_work_minutes,
            "actual_real_work_minutes": actual_real_work_minutes,
            "actual_real_work_hours": actual_real_work_hours,
            "actual_efficiency_pct": actual_efficiency_pct,
            "laziness_count": laziness_count,
            "plan_conflict_count": plan_conflict_count,
            "has_daily_summary": has_daily_summary,
            "completed_task_minutes": completed_task_minutes,
            "quick_work_minutes": quick_work_minutes,
            "work_hours": work_hours_val,
            "free_minutes": free_minutes,
            "free_hours": free_hours_val,
            "unused_minutes": 0,
            "percentages": {
                "sleep": pct_sleep,
                "hygiene": pct_sleep,
                "work": pct_work,
                "free": pct_free,
                "unused": 0.0,
                "work_vs_8h": work_vs_8h_pct,
                "actual_efficiency": actual_efficiency_pct,
                "useful_tasks": round(capped_work_minutes * 100.0 / max(1, capped_work_minutes + free_minutes), 1),
                "leisure_tasks": round(free_minutes * 100.0 / max(1, capped_work_minutes + free_minutes), 1),
            },
            "ruler_step_minutes": ruler_step_minutes,
            "target_work_hours": round(target_work_mins / 60.0, 1),
            "ruler_segments": ruler_segments,
            "ruler_blocks": merged_ruler_blocks,
            "actual_blocks": actual_log_rows,
            "wake_anchor": wake_anchor,
        }

    def record_event(
        self,
        event_type: str,
        title: str,
        details: str = "",
        log_date: str | None = None,
    ) -> dict[str, Any]:
        """Persist a single daily activity log entry into SQLite."""
        resolved_date = log_date or date.today().isoformat()
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO activity_logs(log_date, event_type, title, details, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (resolved_date, event_type, title.strip()[:220], details.strip()[:400], now),
            )
            row = conn.execute("SELECT * FROM activity_logs WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)

    def list_activity(self, target_date: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        resolved_date = target_date or date.today().isoformat()
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM activity_logs WHERE log_date = ? ORDER BY id DESC LIMIT ?",
                (resolved_date, limit),
            ).fetchall()
        return self.ctx.db.rows_to_dicts(rows)

    def compute_comparative_stats(self, resolved_date: str) -> dict[str, Any]:
        """Compare today vs yesterday, last week, monthly progress, and task repetition frequency."""
        anchor = date.fromisoformat(resolved_date)
        yesterday_str = (anchor - timedelta(days=1)).isoformat()
        yesterday_analytics = self.compute_daily_time_analytics(yesterday_str, now_dt=datetime.combine(anchor - timedelta(days=1), datetime.max.time()))

        # Last week same-length 7-day window average (days -7..-1)
        prev_week_pcts: list[float] = []
        prev_week_mins: list[int] = []
        for offset in range(1, 8):
            d_obj = anchor - timedelta(days=offset)
            d_str = d_obj.isoformat()
            da = self.compute_daily_time_analytics(d_str, now_dt=datetime.combine(d_obj, datetime.max.time()))
            prev_week_pcts.append(float(da["percentages"]["work_vs_8h"]))
            prev_week_mins.append(int(da["actual_work_minutes"]))
        avg_week_pct = round(sum(prev_week_pcts) / 7.0, 1) if prev_week_pcts else 0.0
        avg_week_mins = round(sum(prev_week_mins) / 7.0) if prev_week_mins else 0

        # Monthly cumulative stats
        month_prefix = resolved_date[:7]
        month_start = f"{month_prefix}-01"
        thirty_days_ago = (anchor - timedelta(days=30)).isoformat()

        with self.ctx.db.session() as conn:
            month_items = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT title, status, duration_minutes, target_date
                    FROM schedule_items
                    WHERE status != 'cancelled' AND target_date >= ? AND target_date <= ?
                    """,
                    (month_start, resolved_date),
                ).fetchall()
            )
            month_checkins = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT duration_minutes, log_date FROM time_checkins
                    WHERE category = 'work' AND log_date >= ? AND log_date <= ?
                    """,
                    (month_start, resolved_date),
                ).fetchall()
            )
            recent_30_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT title FROM schedule_items
                    WHERE status != 'cancelled' AND target_date >= ? AND target_date <= ?
                    """,
                    (thirty_days_ago, resolved_date),
                ).fetchall()
            )
            active_routines = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT title, days_of_week FROM fixed_routines WHERE is_active = 1").fetchall()
            )

        month_done = [it for it in month_items if it["status"] == "done"]
        month_work_mins = sum(max(5, int(it.get("duration_minutes") or 60)) for it in month_done) + sum(
            max(5, int(c.get("duration_minutes") or 30)) for c in month_checkins
        )
        active_days = len({it["target_date"] for it in month_done} | {c["log_date"] for c in month_checkins}) or 1

        # Task & fixed routine repetition frequencies
        freq_map: dict[str, dict[str, Any]] = {}
        for r in active_routines:
            key = r["title"].strip().lower()
            freq_map[key] = {"title": r["title"], "count": 30 if r.get("days_of_week", "daily") == "daily" else 12, "kind": "Cố định"}
        for it in recent_30_rows:
            key = it["title"].strip().lower()
            if key in freq_map:
                freq_map[key]["count"] += 1
            else:
                freq_map[key] = {"title": it["title"], "count": 1, "kind": "Phát sinh"}

        top_recurring = sorted(freq_map.values(), key=lambda x: -x["count"])[:5]

        return {
            "yesterday": {
                "date": yesterday_str,
                "work_minutes": yesterday_analytics["actual_work_minutes"],
                "work_vs_8h": yesterday_analytics["percentages"]["work_vs_8h"],
            },
            "last_week_avg": {
                "work_minutes": avg_week_mins,
                "work_vs_8h": avg_week_pct,
            },
            "month_progress": {
                "month": month_prefix,
                "completed_tasks": len(month_done),
                "total_tasks": len(month_items),
                "total_work_hours": round(month_work_mins / 60.0, 1),
                "avg_daily_work_hours": round((month_work_mins / 60.0) / active_days, 1),
                "completion_rate_pct": round(len(month_done) * 100.0 / max(1, len(month_items)), 1),
            },
            "top_recurring": top_recurring,
        }

    def _local_condense_knowledge(self, raw_text: str) -> dict[str, str]:
        """Distill raw study text into strictly 3 specific 5W1H sections without vague filler."""
        cleaned = re.sub(r"^(?:xin chào|chào bạn|hôm nay|tóm lại|nói chung)[\s,:-]*", "", raw_text or "", flags=re.IGNORECASE)
        chunks = [re.sub(r"\s+", " ", c).strip(" -•*\t\r\n") for c in re.split(r"[\r\n;]+|(?<=[.!?])\s+", cleaned) if c.strip(" -•*\t\r\n")]
        chunks = [c for c in chunks if len(c) >= 6]

        core = "; ".join(chunks[:2])[:180] if chunks else cleaned[:180]
        app_hits = [c for c in chunks if any(k in c.lower() for k in ("áp dụng", "dùng", "làm", "dự án", "bài", "thi", "thực tế", "code", "app", "báo cáo"))]
        review_hits = [c for c in chunks if any(k in c.lower() for k in ("chưa", "nhầm", "khó", "xem lại", "ôn", "quên", "cẩn thận", "lưu ý", "lỗi", "kiểm tra"))]

        application = app_hits[0][:150] if app_hits else (
            f"Áp dụng trực tiếp nội dung '{chunks[0][:65]}' vào bài tập/dự án thực tế đang theo." if chunks else "Đưa vào đầu việc thực hành gần nhất."
        )
        review_pts = review_hits[0][:150] if review_hits else (
            f"Kiểm tra lại điều kiện biên và ví dụ thực hành của '{(chunks[-1] if chunks else core)[:65]}'."
        )
        return {
            "core_5w1h": core,
            "application": application,
            "review_points": review_pts,
        }

    def _format_knowledge_row(self, row: Any, conn: Any | None = None) -> dict[str, Any]:
        d = dict(row)
        pts = json.loads(d.pop("core_points_json", "[]") or "[]")
        d["core_points"] = pts
        core_val = pts[0].split(":", 1)[-1].strip() if len(pts) >= 1 else ""
        app_val = pts[1].split(":", 1)[-1].strip() if len(pts) >= 2 else ""
        rev_val = pts[2].split(":", 1)[-1].strip() if len(pts) >= 3 else ""
        d["sections"] = {
            "core": core_val,
            "core_5w1h": core_val,
            "application": app_val,
            "review_points": rev_val,
        }

        ref_str = (str(d.get("updated_at") or "").strip()[:10]) or str(d.get("review_date") or "").strip()[:10]
        days_since = 0
        try:
            if ref_str:
                days_since = (date.today() - date.fromisoformat(ref_str)).days
        except ValueError:
            days_since = 0

        persisted_lock = bool(int(d.get("is_locked") or 0))
        if days_since > 3 and not persisted_lock:
            persisted_lock = True
            d["is_locked"] = 1
            if conn is not None and d.get("id"):
                conn.execute("UPDATE daily_knowledge_reviews SET is_locked = 1 WHERE id = ?", (d["id"],))
            else:
                with self.ctx.db.session() as write_conn:
                    if d.get("id"):
                        write_conn.execute("UPDATE daily_knowledge_reviews SET is_locked = 1 WHERE id = ?", (d["id"],))

        locked = persisted_lock or (days_since > 3)
        d["locked"] = locked
        d["is_locked"] = 1 if locked else 0
        d["days_since_edit"] = max(0, days_since)
        d["days_remaining_editable"] = 0 if locked else max(0, 3 - max(0, days_since))
        return d

    def get_knowledge_review(self, target_date: str | None = None) -> dict[str, Any]:
        resolved_date = target_date or date.today().isoformat()
        with self.ctx.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM daily_knowledge_reviews WHERE review_date = ?",
                (resolved_date,),
            ).fetchone()
            if not row:
                return {
                    "id": None,
                    "review_date": resolved_date,
                    "core_points": [],
                    "sections": {},
                    "condensed_text": "",
                    "source_engine": "none",
                    "updated_at": "",
                    "locked": False,
                    "is_locked": 0,
                    "days_since_edit": 0,
                    "days_remaining_editable": 3,
                }
            return self._format_knowledge_row(row, conn=conn)

    def list_knowledge_reviews(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_knowledge_reviews ORDER BY review_date DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._format_knowledge_row(r, conn=conn) for r in rows]

    def update_knowledge_review(
        self,
        review_id: int,
        core: str,
        application: str = "",
        review_points: str = "",
    ) -> dict[str, Any] | None:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM daily_knowledge_reviews WHERE id = ?", (review_id,)).fetchone()
            if not row:
                return None
            formatted = self._format_knowledge_row(row, conn=conn)
            if formatted["locked"]:
                raise PermissionError("Bản review kiến thức đã quá 3 ngày không sửa và đã bị khóa vĩnh viễn.")

            clean_core = re.sub(r"\s+", " ", core).strip()[:600]
            if not clean_core:
                raise ValueError("Ý cốt lõi không được để trống.")
            clean_app = re.sub(r"\s+", " ", application).strip()[:600]
            clean_rev = re.sub(r"\s+", " ", review_points).strip()[:600]

            points = [
                f"Ý cốt lõi: {clean_core}",
                f"Ứng dụng vào đâu: {clean_app}",
                f"Điểm cần xem lại: {clean_rev}",
            ]
            condensed_text = f"- **Cốt lõi:** {clean_core}\n- **Ứng dụng:** {clean_app}\n- **Xem lại:** {clean_rev}"
            now = utc_now_iso()
            conn.execute(
                """
                UPDATE daily_knowledge_reviews
                SET core_points_json = ?, condensed_text = ?, updated_at = ?, is_locked = 0
                WHERE id = ?
                """,
                (json.dumps(points, ensure_ascii=False), condensed_text, now, review_id),
            )
            updated_row = conn.execute("SELECT * FROM daily_knowledge_reviews WHERE id = ?", (review_id,)).fetchone()
            out = self._format_knowledge_row(updated_row, conn=conn)
        self.record_event("knowledge_updated", "Cập nhật review kiến thức", clean_core[:120], out["review_date"])
        out["ok"] = True
        return out

    def delete_knowledge_review(self, review_id: int) -> dict[str, Any] | None:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM daily_knowledge_reviews WHERE id = ?", (review_id,)).fetchone()
            if not row:
                return None
            formatted = self._format_knowledge_row(row, conn=conn)
            if formatted["locked"]:
                raise PermissionError("Bản review kiến thức đã quá 3 ngày không sửa và đã bị khóa vĩnh viễn.")
            conn.execute("DELETE FROM daily_knowledge_reviews WHERE id = ?", (review_id,))
        self.record_event("knowledge_deleted", "Xóa review kiến thức", formatted["review_date"], formatted["review_date"])
        return {"ok": True, "deleted": formatted}

    def restore_knowledge_review(self, payload: dict[str, Any]) -> dict[str, Any]:
        review_date = payload["review_date"]
        pts = list(payload.get("core_points") or [])
        condensed = payload.get("condensed_text") or "\n".join(pts)
        now = payload.get("updated_at") or utc_now_iso()
        is_locked = 1 if payload.get("is_locked") else 0
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_knowledge_reviews(
                    review_date, raw_input, core_points_json, condensed_text, source_engine, updated_at, is_locked
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(review_date) DO UPDATE SET
                    raw_input = excluded.raw_input,
                    core_points_json = excluded.core_points_json,
                    condensed_text = excluded.condensed_text,
                    source_engine = excluded.source_engine,
                    updated_at = excluded.updated_at,
                    is_locked = excluded.is_locked
                """,
                (
                    review_date,
                    payload.get("raw_input", ""),
                    json.dumps(pts, ensure_ascii=False),
                    condensed,
                    payload.get("source_engine", "local-condensed"),
                    now,
                    is_locked,
                ),
            )
            row = conn.execute("SELECT * FROM daily_knowledge_reviews WHERE review_date = ?", (review_date,)).fetchone()
            out = self._format_knowledge_row(row, conn=conn)
        out["ok"] = True
        return out

    def generate_knowledge_review(
        self,
        content: str = "",
        target_date: str | None = None,
        use_gemini: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        """Condense today's learned knowledge using Gemini (or compact local fallback) and persist in SQLite."""
        resolved_date = target_date or date.today().isoformat()
        with self.ctx.db.session() as conn:
            existing = conn.execute(
                "SELECT * FROM daily_knowledge_reviews WHERE review_date = ?",
                (resolved_date,),
            ).fetchone()
            if existing:
                fmt_existing = self._format_knowledge_row(existing, conn=conn)
                if fmt_existing["locked"]:
                    raise PermissionError("Bản review kiến thức ngày này đã quá 3 ngày và bị khóa vĩnh viễn.")
        from modules.voice.parser import normalize_vietnamese_voice_text

        raw_parts: list[str] = []
        if (content or "").strip():
            raw_parts.append(normalize_vietnamese_voice_text(content.strip()))

        # Supplement with today's notes & Q&A topics if input is empty or brief
        with self.ctx.db.session() as conn:
            notes_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT title, summary FROM notes WHERE substr(created_at, 1, 10) = ? ORDER BY id DESC LIMIT 6",
                    (resolved_date,),
                ).fetchall()
            )
            qa_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT question, answer FROM qa_items WHERE substr(created_at, 1, 10) = ? ORDER BY id DESC LIMIT 6",
                    (resolved_date,),
                ).fetchall()
            )
        if not raw_parts:
            for n in notes_rows:
                raw_parts.append(f"{n['title']}: {n.get('summary') or ''}")
            for q in qa_rows:
                raw_parts.append(f"{q['question']} -> {(q.get('answer') or '')[:140]}")

        combined = "\n".join(p for p in raw_parts if p).strip()
        if not combined:
            raise ValueError("Hãy nhập hoặc dán nội dung kiến thức đã học hôm nay trước.")

        sections: dict[str, str] | None = None
        source_engine = "local-condensed"
        store = GeminiConfigStore(self.ctx.config.gemini_secret_path)
        cfg = store.load()

        if use_gemini and cfg.get("enabled") and cfg.get("api_key"):
            addr = self._addr()
            prompt = (
                f"Bạn là trợ lý học tập tối giản của {addr['full_address']} (xưng 'em' và gọi '{addr['full_address']}'). Dựa đúng vào nội dung bên dưới, chắt lọc thành ĐÚNG 3 phần CỤ THỂ (tuyệt đối không viết chung chung/mơ hồ):\n"
                "1) core_5w1h: Ý cốt lõi sắc nét nêu rõ các yếu tố 5W1H (Cái gì, Ai, Tại sao, Khi nào, Cơ chế/Cách làm) có thật trong bài.\n"
                "2) application: Ứng dụng vào đâu (chỉ rõ môn học, dự án hoặc công việc thực tế).\n"
                "3) review_points: Điểm cần xem lại (lỗ hổng, công thức hoặc khái niệm cần ôn tiếp).\n"
                'Trả về JSON duy nhất: {"core_5w1h": "...", "application": "...", "review_points": "..."}\n\n'
                f"NỘI DUNG:\n{combined[:3500]}"
            )
            body = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.15, "maxOutputTokens": 500},
            }
            try:
                resp_json, used_model = post_generate_content_with_fallback(
                    store, body, transport=transport, timeout_seconds=20.0
                )
                cand_text = (
                    resp_json.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                parsed = _extract_json_block(cand_text)
                if isinstance(parsed, dict) and parsed.get("core_5w1h"):
                    c5 = re.sub(r"\s+", " ", str(parsed.get("core_5w1h", ""))).strip()[:200]
                    app_to = re.sub(r"\s+", " ", str(parsed.get("application", ""))).strip()[:160]
                    rev = re.sub(r"\s+", " ", str(parsed.get("review_points", ""))).strip()[:160]
                    if c5 and app_to and rev:
                        sections = {"core_5w1h": c5, "application": app_to, "review_points": rev}
                        source_engine = f"gemini:{used_model}"
                elif isinstance(parsed, dict) and isinstance(parsed.get("points"), list) and parsed["points"]:
                    raw_l = [re.sub(r"\s+", " ", str(x)).strip()[:160] for x in parsed["points"] if str(x).strip()]
                    sections = {
                        "core_5w1h": raw_l[0],
                        "application": raw_l[1] if len(raw_l) > 1 else "Áp dụng trực tiếp vào bài học/dự án hiện tại.",
                        "review_points": raw_l[2] if len(raw_l) > 2 else "Ôn lại các khái niệm cốt lõi vừa ghi nhận.",
                    }
                    source_engine = f"gemini:{used_model}"
            except Exception:
                sections = None

        if not sections:
            sections = self._local_condense_knowledge(combined)
            source_engine = "local-condensed"

        points = [
            f"Ý cốt lõi: {sections['core_5w1h']}",
            f"Ứng dụng vào đâu: {sections['application']}",
            f"Điểm cần xem lại: {sections['review_points']}",
        ]
        # Ultra-compact Markdown storage (never bloat SQLite with verbose raw transcript)
        condensed_text = (
            f"- **Cốt lõi:** {sections['core_5w1h']}\n"
            f"- **Ứng dụng:** {sections['application']}\n"
            f"- **Xem lại:** {sections['review_points']}"
        )
        now = utc_now_iso()
        compact_raw = ""

        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_knowledge_reviews(
                    review_date, raw_input, core_points_json, condensed_text, source_engine, updated_at, is_locked
                )
                VALUES (?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(review_date) DO UPDATE SET
                    raw_input = excluded.raw_input,
                    core_points_json = excluded.core_points_json,
                    condensed_text = excluded.condensed_text,
                    source_engine = excluded.source_engine,
                    updated_at = excluded.updated_at,
                    is_locked = 0
                """,
                (resolved_date, compact_raw, json.dumps(points, ensure_ascii=False), condensed_text, source_engine, now),
            )
            saved_row = conn.execute("SELECT * FROM daily_knowledge_reviews WHERE review_date = ?", (resolved_date,)).fetchone()
            saved_out = self._format_knowledge_row(saved_row, conn=conn)
        self.record_event("knowledge_reviewed", "Cô đặc kiến thức trong ngày", f"3 phần ({source_engine})", resolved_date)
        saved_out["ok"] = True
        return saved_out

    def _generate_daily_ai_commentary(
        self,
        resolved_date: str,
        completed_tasks: list[dict[str, Any]],
        pending_tasks: list[dict[str, Any]],
        total_completed_minutes: int,
        analytics: dict[str, Any],
        knowledge_review: dict[str, Any],
        transport: httpx.BaseTransport | None = None,
    ) -> str:
        """Write a concise, candid end-of-day commentary (good points, plan drift, next-day tip)."""
        pcts = analytics.get("percentages") or {}
        eff = float(pcts.get("work_vs_8h") or 0.0)
        sleep_h = float(analytics.get("overnight_sleep_hours") or analytics.get("sleep_hours") or 8.0)

        store = GeminiConfigStore(self.ctx.config.gemini_secret_path)
        cfg = store.load()
        if cfg.get("enabled") and cfg.get("api_key"):
            addr = self._addr()
            done_titles = ", ".join(t["title"] for t in completed_tasks[:5]) or "Không có"
            pend_titles = ", ".join(t["title"] for t in pending_tasks[:5]) or "Không có"
            kr_txt = "; ".join(knowledge_review.get("core_points") or [])[:320] or "Chưa ghi nhận"
            prompt = (
                f"Viết 1 đoạn nhận xét thẳng thắn, ngắn gọn (tối đa 3 câu) bằng tiếng Việt về ngày hôm nay (xưng 'em', gọi '{addr['full_address']}'):\n"
                "- Câu 1: Điểm làm tốt thực tế.\n"
                "- Câu 2: Điểm bị lệch kế hoạch hoặc chưa xong.\n"
                "- Câu 3: Gợi ý cụ thể cho ngày mai.\n"
                "Không mở bài xã giao, đi thẳng vào số liệu.\n"
                f"Số liệu: Xong {len(completed_tasks)} việc ({total_completed_minutes} phút, hiệu suất {eff}% chuẩn 8h, ngủ {sleep_h}h). "
                f"Đã xong: {done_titles}. Chưa xong: {pend_titles}. Kiến thức: {kr_txt}."
            )
            body = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.25, "maxOutputTokens": 240},
            }
            try:
                resp_json, _m = post_generate_content_with_fallback(store, body, transport=transport, timeout_seconds=15.0)
                txt = (
                    resp_json.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                ).strip()
                if len(txt) >= 15:
                    return re.sub(r"\s+", " ", txt)[:450]
            except Exception:
                pass

        # Honest, data-grounded local commentary fallback
        if completed_tasks:
            good = f"Điểm tốt: Đã hoàn thành {len(completed_tasks)} việc ({total_completed_minutes} phút, đạt {eff}% mốc 8h)"
            if knowledge_review.get("core_points"):
                good += " và đã cô đặc được kiến thức cốt lõi trong ngày."
            else:
                good += "."
        else:
            good = f"Hôm nay chưa ghi nhận đầu việc hoàn thành (hiệu suất {eff}%)."

        if pending_tasks:
            top_p = sorted(pending_tasks, key=lambda x: -int(x.get("priority", 3)))[0]
            drift = f"Lệch kế hoạch: Còn {len(pending_tasks)} việc dang dở, đáng chú ý nhất là '{top_p['title']}'."
            tip = f"Gợi ý ngày mai: Đặt '{top_p['title']}' vào khung giờ trống đầu buổi sáng và hạn chế nhận thêm việc chen ngang."
        elif eff < 50:
            drift = f"Nhịp làm việc hôm nay mới đạt {eff}% mục tiêu 8h."
            tip = "Gợi ý ngày mai: Chốt 1–2 việc trọng tâm có khung giờ cố định trên Lịch trình ngay từ đầu ngày."
        else:
            drift = "Kế hoạch bám sát mục tiêu, không bị trễ hạn tồn đọng."
            tip = "Gợi ý ngày mai: Giữ nguyên nhịp độ hiện tại và dành 10 phút tối để Review 5W1H."
        return f"{good} {drift} {tip}"

    def get_progress_table(self, limit: int = 30, target_date: str | None = None) -> dict[str, Any]:
        """Return day-by-day saved summary metrics plus week & month progress rollups."""
        resolved_date = target_date or date.today().isoformat()
        anchor = date.fromisoformat(resolved_date)
        week_start = (anchor - timedelta(days=anchor.weekday())).isoformat()
        month_prefix = resolved_date[:7]

        summaries = self.list_summaries(limit=limit)
        with self.ctx.db.session() as conn:
            kr_rows = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT review_date, core_points_json FROM daily_knowledge_reviews").fetchall()
            )
        kr_map = {r["review_date"]: len(json.loads(r.get("core_points_json") or "[]")) for r in kr_rows}

        rows: list[dict[str, Any]] = []
        week_mins = 0
        week_done = 0
        month_mins = 0
        month_done = 0
        for s in summaries:
            d_str = s["summary_date"]
            det = s.get("details") or {}
            ta = det.get("time_analytics") or {}
            eff_pct = float((ta.get("percentages") or {}).get("work_vs_8h") or 0.0)
            actual_mins = int(ta.get("actual_work_minutes") or s.get("total_completed_minutes") or 0)
            kr_pts = det.get("knowledge_review", {}).get("core_points") or []
            k_count = len(kr_pts) if kr_pts else kr_map.get(d_str, 0)
            rows.append(
                {
                    "summary_date": d_str,
                    "completed_count": int(s.get("completed_count") or 0),
                    "pending_count": int(s.get("pending_count") or 0),
                    "total_completed_minutes": actual_mins,
                    "work_vs_8h_pct": eff_pct,
                    "knowledge_count": k_count,
                }
            )
            if week_start <= d_str <= resolved_date:
                week_mins += actual_mins
                week_done += int(s.get("completed_count") or 0)
            if d_str.startswith(month_prefix):
                month_mins += actual_mins
                month_done += int(s.get("completed_count") or 0)

        return {
            "rows": rows,
            "week_summary": {"completed_tasks": week_done, "total_minutes": week_mins},
            "month_summary": {"completed_tasks": month_done, "total_minutes": month_mins},
        }

    def generate_daily_summary(
        self,
        target_date: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        """Aggregate completed tasks, pending tasks, duration, core knowledge, AI commentary, and logs."""
        resolved_date = target_date or date.today().isoformat()

        with self.ctx.db.session() as conn:
            schedule_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT s.*, g.title AS goal_title
                    FROM schedule_items s
                    LEFT JOIN goals g ON s.goal_id = g.id
                    WHERE s.target_date = ? AND s.status != 'cancelled'
                    ORDER BY COALESCE(s.start_time, '99:99') ASC, s.priority DESC
                    """,
                    (resolved_date,),
                ).fetchall()
            )
            notes_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT id, title, summary, created_at FROM notes WHERE substr(created_at, 1, 10) = ? ORDER BY id DESC",
                    (resolved_date,),
                ).fetchall()
            )
            qa_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT q.id, q.question, q.answer, q.subtopic, c.name AS category_name, q.created_at
                    FROM qa_items q
                    JOIN qa_categories c ON q.category_id = c.id
                    WHERE substr(q.created_at, 1, 10) = ?
                    ORDER BY q.id DESC
                    """,
                    (resolved_date,),
                ).fetchall()
            )
            capture_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT id, input_type, inferred_category, status, created_at FROM captures WHERE substr(created_at, 1, 10) = ? ORDER BY id DESC",
                    (resolved_date,),
                ).fetchall()
            )
            activity_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM activity_logs WHERE log_date = ? ORDER BY id ASC",
                    (resolved_date,),
                ).fetchall()
            )

        completed_tasks = [t for t in schedule_rows if t["status"] == "done"]
        pending_tasks = [t for t in schedule_rows if t["status"] != "done"]
        analytics = self.compute_daily_time_analytics(resolved_date)
        total_completed_minutes = int(
            (analytics.get("completed_task_minutes") or sum(int(t.get("duration_minutes") or 0) for t in completed_tasks))
            + int(analytics.get("quick_work_minutes") or 0)
        )
        comparative = self.compute_comparative_stats(resolved_date)
        knowledge_review = self.get_knowledge_review(resolved_date)
        pcts = analytics["percentages"]

        # Task-type share breakdown (%)
        type_labels = {
            "task": "Công việc",
            "voice_plan": "Kế hoạch nói/nhập",
            "deadline": "Deadline",
            "exam": "Kiểm tra / Thi",
            "fixed_class": "Lịch học cố định",
        }
        type_mins: dict[str, int] = {}
        for t in schedule_rows:
            k = type_labels.get(t.get("item_type", "task"), "Công việc")
            type_mins[k] = type_mins.get(k, 0) + max(15, int(t.get("duration_minutes") or 60))
        total_type_m = sum(type_mins.values()) or 1
        type_percentages = {k: round(v * 100.0 / total_type_m, 1) for k, v in type_mins.items()}

        ov_sleep_h = analytics.get("overnight_sleep_hours", analytics["sleep_hours"])
        ov_sleep_m = int(analytics.get("overnight_sleep_minutes") if analytics.get("overnight_sleep_minutes") is not None else analytics.get("sleep_minutes", 0))
        ov_sleep_pct = round(ov_sleep_m * 100.0 / 1440.0, 1)
        lines: list[str] = [f"Tổng kết ngày {resolved_date} (Mô hình 8-8-8)"]
        lines.append(
            f"• Hoàn thành: {len(completed_tasks)} việc (~{total_completed_minutes} phút) | Còn dang dở: {len(pending_tasks)} việc"
        )
        lines.append(
            f"• Quy chuẩn 8-8-8: Ngủ xuyên đêm {ov_sleep_h}h ({ov_sleep_pct}%) | Học/Làm {analytics['work_hours']}h/{8}h (đạt {pcts['work_vs_8h']}% mục tiêu 8h) | Sinh hoạt & Rảnh {analytics['free_hours']}h ({pcts['free']}%)"
        )
        lines.append(
            f"• Tỷ lệ việc có ích (Học/Làm): {pcts['useful_tasks']}% — Sinh hoạt & Rảnh: {pcts['leisure_tasks']}%"
        )
        if type_percentages:
            type_str = " | ".join(f"{k}: {v}%" for k, v in type_percentages.items())
            lines.append(f"• Theo loại việc: {type_str}")

        goal_contrib: dict[str, dict[str, Any]] = {}
        if completed_tasks:
            lines.append("\nViệc đã hoàn thành:")
            for t in completed_tasks:
                dur = max(5, int(t.get("duration_minutes") or 60))
                win = f"{t['start_time']}–{t['end_time']}" if t.get("start_time") else f"~{dur}p"
                g_lbl = f" • Mục tiêu: {t['goal_title']}" if t.get("goal_title") else ""
                lines.append(f"  ✓ {t['title']} ({win} • {dur}p{g_lbl})")
                g_key = t.get("goal_title") or "Học tập & Làm việc chung"
                gc = goal_contrib.setdefault(g_key, {"goal_title": g_key, "done_count": 0, "minutes": 0})
                gc["done_count"] += 1
                gc["minutes"] += dur

        if goal_contrib:
            lines.append("\nĐóng góp vào Mục tiêu:")
            for gc in goal_contrib.values():
                lines.append(f"  • {gc['goal_title']}: {gc['done_count']} việc ({gc['minutes']}p)")

        if pending_tasks:
            lines.append("\nViệc còn dang dở / cần tiếp tục:")
            for t in pending_tasks:
                win = f"{t['start_time']}–{t['end_time']}" if t.get("start_time") else "Linh hoạt"
                urg = classify_task_urgency(t["target_date"], t.get("item_type", "task"))
                lines.append(f"  • [{urg['urgency_label']}] {t['title']} ({win})")

        if qa_rows:
            lines.append(f"\nCâu hỏi đã giải đáp ({len(qa_rows)}):")
            for q in qa_rows[:5]:
                lines.append(f"  • [{q['category_name']}] {q['question']}")

        if notes_rows:
            lines.append(f"\nGhi chú nổi bật ({len(notes_rows)}):")
            for n in notes_rows[:5]:
                lines.append(f"  • {n['title']}: {(n.get('summary') or '')[:120]}")

        if knowledge_review.get("core_points"):
            lines.append(f"\nKiến thức cốt lõi đã học được ({len(knowledge_review['core_points'])}):")
            for pt in knowledge_review["core_points"]:
                lines.append(f"  • {pt}")

        fin_svc = self.ctx.get_service("finance")
        finance_today = fin_svc.get_daily_summary_snippet(resolved_date) if fin_svc else None
        if finance_today and finance_today.get("line"):
            lines.append(f"\n{finance_today['line']}")

        ai_commentary = self._generate_daily_ai_commentary(
            resolved_date=resolved_date,
            completed_tasks=completed_tasks,
            pending_tasks=pending_tasks,
            total_completed_minutes=total_completed_minutes,
            analytics=analytics,
            knowledge_review=knowledge_review,
            transport=transport,
        )
        lines.append(f"\nNhận xét cuối ngày:\n  {ai_commentary}")

        if not completed_tasks and not pending_tasks and not qa_rows and not notes_rows and not knowledge_review.get("core_points"):
            lines.append("\nChưa có đầu việc, câu hỏi hay ghi chú nào được ghi nhận trong ngày này.")

        summary_text = "\n".join(lines)
        payload_data = {
            "date": resolved_date,
            "completed_tasks": [
                {
                    "id": t["id"],
                    "title": t["title"],
                    "start_time": t.get("start_time"),
                    "end_time": t.get("end_time"),
                    "duration_minutes": t.get("duration_minutes", 60),
                    "goal_id": t.get("goal_id"),
                    "goal_title": t.get("goal_title") or "",
                }
                for t in completed_tasks
            ],
            "goal_contributions": list(goal_contrib.values()),
            "pending_tasks": [
                {
                    "id": t["id"],
                    "title": t["title"],
                    "priority": t["priority"],
                    "start_time": t.get("start_time"),
                    "end_time": t.get("end_time"),
                }
                for t in pending_tasks
            ],
            "notes": notes_rows,
            "qa_items": qa_rows,
            "knowledge_review": knowledge_review,
            "finance_today": finance_today,
            "ai_commentary": ai_commentary,
            "captures_count": len(capture_rows),
            "activity_count": len(activity_rows),
            "total_completed_minutes": total_completed_minutes,
            "time_analytics": analytics,
            "type_percentages": type_percentages,
            "comparative_stats": comparative,
        }

        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO daily_summaries(
                    summary_date, completed_count, pending_count, total_completed_minutes,
                    summary_text, summary_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(summary_date) DO UPDATE SET
                    completed_count = excluded.completed_count,
                    pending_count = excluded.pending_count,
                    total_completed_minutes = excluded.total_completed_minutes,
                    summary_text = excluded.summary_text,
                    summary_json = excluded.summary_json,
                    updated_at = excluded.updated_at
                """,
                (
                    resolved_date,
                    len(completed_tasks),
                    len(pending_tasks),
                    total_completed_minutes,
                    summary_text,
                    json.dumps(payload_data, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM daily_summaries WHERE summary_date = ?", (resolved_date,)).fetchone()

        result = dict(row)
        result["details"] = json.loads(result.pop("summary_json", "{}") or "{}")
        return result

    def list_summaries(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_summaries ORDER BY summary_date DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["details"] = json.loads(d.pop("summary_json", "{}") or "{}")
            out.append(d)
        return out

    def get_summary(self, summary_date: str) -> dict[str, Any] | None:
        with self.ctx.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM daily_summaries WHERE summary_date = ?",
                (summary_date,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["details"] = json.loads(d.pop("summary_json", "{}") or "{}")
        return d

    # ==================== MINIMALIST DAILY NOTES (DEDICATED TABLE, NEVER AUTO-DELETED) ====================
    def create_daily_note(self, content: str, note_date: str | None = None) -> dict[str, Any]:
        """Save a minimalist daily note auto-tagged with the recorded date + detect planning intent for 1-tap Kế hoạch suggestion."""
        clean = (content or "").strip()
        if not clean:
            raise ValueError("Nội dung ghi chú không được để trống.")
        resolved_date = note_date or date.today().isoformat()
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_notes(note_date, content, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (resolved_date, clean, now, now),
            )
            row = conn.execute("SELECT * FROM daily_notes WHERE id = ?", (cur.lastrowid,)).fetchone()
        note_dict = dict(row)
        plan_suggestion = None
        try:
            from modules.plans.service import detect_plan_intent_from_note

            plan_suggestion = detect_plan_intent_from_note(clean, note_date=resolved_date)
            if plan_suggestion is not None:
                plan_suggestion["note_id"] = int(note_dict["id"])
        except Exception:
            plan_suggestion = None
        return {"ok": True, "note": note_dict, "plan_suggestion": plan_suggestion}

    def list_daily_notes(self, note_date: str | None = None, limit: int = 200) -> dict[str, Any]:
        """List minimalist daily notes grouped by note_date (descending)."""
        with self.ctx.db.session() as conn:
            if note_date:
                rows = conn.execute(
                    "SELECT * FROM daily_notes WHERE note_date = ? ORDER BY id DESC LIMIT ?",
                    (note_date, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM daily_notes ORDER BY note_date DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        items = self.ctx.db.rows_to_dicts(rows)
        grouped: list[dict[str, Any]] = []
        bucket: dict[str, list[dict[str, Any]]] = {}
        for it in items:
            nd = str(it.get("note_date") or "")
            if nd not in bucket:
                bucket[nd] = []
                grouped.append({"note_date": nd, "notes": bucket[nd]})
            bucket[nd].append(it)
        return {"items": items, "grouped": grouped}

    def update_daily_note(self, note_id: int, content: str) -> dict[str, Any] | None:
        """Manually update content of a daily note (preserves note_date)."""
        clean = (content or "").strip()
        if not clean:
            raise ValueError("Nội dung ghi chú không được để trống.")
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM daily_notes WHERE id = ?", (note_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE daily_notes SET content = ?, updated_at = ? WHERE id = ?",
                (clean, now, note_id),
            )
            updated = conn.execute("SELECT * FROM daily_notes WHERE id = ?", (note_id,)).fetchone()
        return {"ok": True, "note": dict(updated)}

    def delete_daily_note(self, note_id: int) -> dict[str, Any] | None:
        """Manually delete a daily note (only when user explicitly clicks delete)."""
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM daily_notes WHERE id = ?", (note_id,)).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM daily_notes WHERE id = ?", (note_id,))
        return {"ok": True, "deleted_id": note_id}


def create_journal_router(service: JournalService) -> APIRouter:
    router = APIRouter(prefix="/api/journal", tags=["journal"])

    @router.get("/activity")
    def get_activity(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> list[dict[str, Any]]:
        return service.list_activity(target_date=target_date)

    @router.post("/summary")
    def create_summary(payload: GenerateSummaryPayload) -> dict[str, Any]:
        return service.generate_daily_summary(target_date=payload.target_date)

    @router.get("/summaries")
    def list_summaries() -> list[dict[str, Any]]:
        return service.list_summaries()

    @router.get("/summaries/{summary_date}")
    def get_summary(summary_date: str) -> dict[str, Any]:
        res = service.get_summary(summary_date)
        if not res:
            raise HTTPException(status_code=404, detail="Chưa có bản tổng kết cho ngày này.")
        return res

    @router.get("/time-analytics")
    def get_time_analytics(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        return service.compute_daily_time_analytics(target_date=target_date)

    @router.get("/morning")
    def get_morning_status(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        return service.get_morning_log(target_date=target_date)

    @router.post("/morning")
    def save_morning(payload: MorningLogPayload) -> dict[str, Any]:
        return service.save_morning_log(**payload.model_dump())

    @router.get("/checkin-status")
    def checkin_status(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        return service.get_checkin_status(target_date=target_date)

    @router.post("/checkin")
    def post_checkin(payload: TimeCheckinPayload) -> dict[str, Any]:
        try:
            return service.record_time_checkin(**payload.model_dump())
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.delete("/checkin/{checkin_id}")
    def remove_checkin(checkin_id: int, target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        try:
            return service.delete_time_checkin(checkin_id=checkin_id, target_date=target_date)
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/sleep-hours")
    def set_sleep_hours(payload: SleepHoursPayload) -> dict[str, Any]:
        try:
            return service.save_sleep_hours(
                sleep_hours=payload.sleep_hours,
                target_date=payload.target_date,
                sleep_start=payload.sleep_start,
                sleep_end=payload.sleep_end,
            )
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/time-allocation")
    def set_time_allocation(payload: TimeAllocationPayload) -> dict[str, Any]:
        try:
            return service.save_time_allocation(
                changed_field=payload.changed_field,
                sleep_hours=payload.sleep_hours,
                work_hours=payload.work_hours,
                free_hours=payload.free_hours,
                target_date=payload.target_date,
            )
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.get("/analytics-history")
    def get_analytics_history(limit: int = Query(default=14, ge=1, le=60)) -> list[dict[str, Any]]:
        return service.list_analytics_history(limit=limit)

    @router.get("/performance")
    def get_period_performance(
        scope: str = Query(default="day", pattern=r"^(day|week|month)$"),
        target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        return service.compute_period_performance(scope=scope, target_date=target_date)

    @router.get("/knowledge-review")
    def get_knowledge_review(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        return service.get_knowledge_review(target_date=target_date)

    @router.get("/knowledge-reviews")
    def list_knowledge_reviews(limit: int = Query(default=30, ge=1, le=90)) -> list[dict[str, Any]]:
        return service.list_knowledge_reviews(limit=limit)

    @router.post("/knowledge-review")
    def post_knowledge_review(payload: KnowledgeReviewPayload) -> dict[str, Any]:
        try:
            return service.generate_knowledge_review(
                content=payload.content,
                target_date=payload.target_date,
                use_gemini=payload.use_gemini,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/knowledge-review/{review_id}")
    def patch_knowledge_review(review_id: int, payload: KnowledgeReviewUpdatePayload) -> dict[str, Any]:
        try:
            updated = service.update_knowledge_review(
                review_id=review_id,
                core=payload.core,
                application=payload.application,
                review_points=payload.review_points,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy bản review kiến thức.")
        return updated

    @router.delete("/knowledge-review/{review_id}")
    def delete_knowledge_review(review_id: int) -> dict[str, Any]:
        try:
            res = service.delete_knowledge_review(review_id=review_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not res:
            raise HTTPException(status_code=404, detail="Không tìm thấy bản review kiến thức.")
        return res

    @router.post("/knowledge-review/restore")
    def restore_knowledge_review(payload: KnowledgeReviewRestorePayload) -> dict[str, Any]:
        return service.restore_knowledge_review(payload.model_dump())

    @router.get("/daily-notes")
    def list_daily_notes(
        note_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        limit: int = Query(default=200, ge=1, le=500),
    ) -> dict[str, Any]:
        return service.list_daily_notes(note_date=note_date, limit=limit)

    @router.post("/daily-notes")
    def create_daily_note(payload: DailyNoteCreatePayload) -> dict[str, Any]:
        try:
            return service.create_daily_note(content=payload.content, note_date=payload.note_date)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/daily-notes/{note_id}")
    def patch_daily_note(note_id: int, payload: DailyNoteUpdatePayload) -> dict[str, Any]:
        try:
            updated = service.update_daily_note(note_id=note_id, content=payload.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy ghi chú.")
        return updated

    @router.delete("/daily-notes/{note_id}")
    def delete_daily_note(note_id: int) -> dict[str, Any]:
        res = service.delete_daily_note(note_id=note_id)
        if not res:
            raise HTTPException(status_code=404, detail="Không tìm thấy ghi chú.")
        return res

    @router.get("/progress")
    def get_progress_table(
        limit: int = Query(default=30, ge=1, le=90),
        target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        return service.get_progress_table(limit=limit, target_date=target_date)

    return router


class JournalModule(BaseModule):
    name = "journal"
    version = "1.0.0"
    description = "Ghi nhận tiến trình hoạt động hàng ngày và tạo bản Tổng kết cuối ngày."

    def __init__(self) -> None:
        self.service: JournalService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = JournalService(ctx)
        ctx.register_service("journal", self.service)
        self._router = create_journal_router(self.service)

        # Subscribe automatically to cross-module progress events
        def _on_activity(payload: Any) -> None:
            if isinstance(payload, dict) and payload.get("event_type") and payload.get("title"):
                self.service.record_event(
                    event_type=str(payload["event_type"]),
                    title=str(payload["title"]),
                    details=str(payload.get("details", "")),
                    log_date=payload.get("log_date"),
                )

        ctx.subscribe_event("activity_recorded", _on_activity)

    def get_router(self) -> APIRouter | None:
        return self._router
