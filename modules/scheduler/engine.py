"""Core scheduling algorithms: Timeline, Conflict Detection, Free-Slot Optimization, Next Action."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import date, datetime, time, timedelta
from typing import Any

from core.database import DatabaseManager, utc_now_iso
from core.plugin_manager import AppContext

DAY_ALIASES = {
    0: {"mon", "t2", "monday", "thu 2"},
    1: {"tue", "t3", "tuesday", "thu 3"},
    2: {"wed", "t4", "wednesday", "thu 4"},
    3: {"thu", "t5", "thursday", "thu 5"},
    4: {"fri", "t6", "friday", "thu 6"},
    5: {"sat", "t7", "saturday", "thu 7"},
    6: {"sun", "cn", "sunday", "chu nhat"},
}


_STALE_TIME_RANGE_RE = re.compile(
    r"\s*\(\s*\d{1,2}:\d{2}\s*[–\-]\s*\d{1,2}:\d{2}\s*\)\s*$"
)

_SLEEP_FIXED_KWS = (
    "ngủ", "sleep", "nghỉ trưa", "chợp mắt", "ăn sáng", "ăn trưa", "ăn tối", "ăn cơm", "bữa ",
    "di chuyển cố định", "xe bus", "xe buýt", "đi làm về", "cố định",
)
_FREE_LEISURE_KWS = (
    "thể dục", "tập gym", "gym", "chạy bộ", "yoga", "bơi", "đá bóng", "cầu lông", "thể thao",
    "giải trí", "xem phim", "chơi game", "game", "nghe nhạc", "đọc truyện", "lướt web", "youtube",
    "vệ sinh", "tắm", "đánh răng", "giặt", "dọn phòng", "dọn nhà", "nấu ăn", "rửa bát",
    "thư giãn", "nghỉ ngơi", "cà phê", "cafe", "đi chơi", "mua sắm", "việc vặt", "rảnh", "sinh hoạt",
)
_WORK_STUDY_KWS = (
    "học", "ôn tập", "ôn thi", "ôn bài", "làm việc", "họp", "standup", "code", "lập trình",
    "báo cáo", "bài tập", "làm bài", "đồ án", "nghiên cứu", "đọc tài liệu", "tài liệu", "viết",
    "thiết kế", "kiểm tra", "thi ", "deadline", "nộp", "dự án", "thực hành", "khóa học", "check mail",
    "đọc sách", "mục tiêu",
)


EDIT_WINDOW_DAYS = 5
_ELEARNING_RE = re.compile(r"\be[\s\-]?learning\b", re.IGNORECASE)


class DateLockedError(PermissionError):
    """Raised when attempting to modify a date older than EDIT_WINDOW_DAYS."""


def is_date_edit_locked(
    target_date: str,
    today: date | None = None,
    max_past_days: int = EDIT_WINDOW_DAYS,
) -> bool:
    """Return True if target_date is strictly more than max_past_days in the past."""
    try:
        td = date.fromisoformat(str(target_date)[:10])
    except Exception:
        return False
    ref = today or date.today()
    return (ref - td).days > max_past_days


def assert_date_editable(
    target_date: str,
    today: date | None = None,
    max_past_days: int = EDIT_WINDOW_DAYS,
) -> None:
    """Raise DateLockedError if target_date is past the 5-day edit window."""
    if is_date_edit_locked(target_date, today=today, max_past_days=max_past_days):
        raise DateLockedError(
            f"Ngày {target_date} đã quá {max_past_days} ngày nên bị khóa chỉnh sửa (chỉ xem)."
        )


def is_elearning_event(
    title: str = "",
    location: str = "",
    item_type: str = "",
    notes: str = "",
) -> bool:
    """Return True when a class/task is E-learning (flexible, no physical room commute or 24h ruler block)."""
    if (item_type or "").strip().lower() == "elearning":
        return True
    combined = f"{location or ''} {title or ''} {notes or ''}"
    return bool(_ELEARNING_RE.search(combined))


def default_title_for_category(category: str = "") -> str:
    """Return clean default title for quick ruler creation when user leaves title blank."""
    cat = (category or "").strip().lower()
    if cat in ("sleep", "fixed", "hygiene", "meal", "commute"):
        return "Cố định / Ngủ"
    if cat in ("free", "leisure", "health"):
        return "Sinh hoạt & Rảnh"
    return "Học tập & Làm việc"


def strip_stale_time_range(title: str) -> str:
    """Remove hardcoded trailing '(HH:MM – HH:MM)' from recurring titles so time moves never leave stale hours."""
    cleaned = _STALE_TIME_RANGE_RE.sub("", (title or "").strip()).strip()
    return cleaned or (title or "").strip()


def classify_time_group(
    title: str = "",
    item_type: str = "task",
    explicit_category: str = "",
    goal_id: Any = None,
    source: str = "",
) -> str:
    """Auto-classify any task/routine into one of 3 24h groups: 'sleep' (Cố định/Ngủ), 'work' (Học/Làm), or 'free' (Sinh hoạt/Rảnh)."""
    cat = (explicit_category or "").strip().lower()
    if cat in ("sleep", "fixed", "hygiene", "meal", "commute"):
        return "sleep"
    if cat in ("work", "study"):
        return "work"
    if cat in ("free", "leisure", "health"):
        return "free"

    low = (title or "").strip().lower()
    if source == "free_optimized":
        return "free"
    if any(kw in low for kw in _SLEEP_FIXED_KWS):
        return "sleep"
    if any(kw in low for kw in _WORK_STUDY_KWS):
        return "work"
    if any(kw in low for kw in _FREE_LEISURE_KWS):
        return "free"
    if item_type in ("deadline", "exam", "fixed_class") or goal_id:
        return "work"
    if item_type == "fixed_routine":
        return "sleep"
    return "work"


def time_to_minutes(hhmm: str) -> int:
    """Convert 'HH:MM' to minutes since 00:00."""
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def minutes_to_time(total_minutes: int) -> str:
    """Convert minutes since 00:00 to 'HH:MM'."""
    clamped = max(0, min(1440, int(total_minutes)))
    if clamped == 1440:
        return "24:00"
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def make_fingerprint(title: str, target_date: str, start_time: str | None) -> str:
    """Create deterministic hash to prevent duplicate schedule imports."""
    raw = f"{title.strip().lower()}|{target_date.strip()}|{(start_time or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def routine_applies_to_date(days_of_week: str, target_d: date) -> bool:
    """Check whether a routine pattern applies to the given date."""
    raw = (days_of_week or "daily").strip().lower()
    if raw in ("", "daily", "everyday", "hang ngay", "hằng ngày"):
        return True
    wd = target_d.weekday()
    if raw == "weekdays":
        return wd < 5
    if raw == "weekends":
        return wd >= 5
    tokens = {t.strip() for t in raw.replace(";", ",").split(",") if t.strip()}
    return bool(tokens & DAY_ALIASES[wd])


def classify_task_urgency(
    target_date_str: str,
    item_type: str = "task",
    reference_date: date | None = None,
    prefs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Auto-classify regular tasks by days remaining using user preferences or defaults."""
    groups_cfg = (prefs or {}).get("groups") or {}
    tiers_cfg = (prefs or {}).get("urgency_tiers") or {}

    if item_type in ("fixed_routine", "fixed_class"):
        lbl = str((groups_cfg.get("fixed") or {}).get("label") or "Hàng ngày")
        return {
            "urgency_code": "daily_fixed",
            "urgency_label": lbl,
            "color_group": "fixed",
            "urgency_level": 0,
        }
    if item_type in ("deadline", "exam"):
        lbl = str((groups_cfg.get("deadline") or {}).get("label") or "Deadline")
        return {
            "urgency_code": "deadline",
            "urgency_label": lbl,
            "color_group": "deadline",
            "urgency_level": 5,
        }
    ref = reference_date or date.today()
    try:
        days_left = (date.fromisoformat(target_date_str) - ref).days
    except Exception:
        days_left = 0

    t1 = tiers_cfg.get("tier_1") or {"label": "Cứ từ từ", "min_days": 16}
    t2 = tiers_cfg.get("tier_2") or {"label": "Chuẩn bị dần đi", "min_days": 8}
    t3 = tiers_cfg.get("tier_3") or {"label": "Sắp tới rồi, sắp tới rồi", "min_days": 4}
    t4 = tiers_cfg.get("tier_4") or {"label": "Em nhắc anh", "min_days": 0}

    if days_left >= int(t1.get("min_days", 16)):
        return {"urgency_code": "tier_1", "urgency_label": str(t1.get("label") or "Cứ từ từ"), "color_group": "tier_1", "urgency_level": 1}
    if days_left >= int(t2.get("min_days", 8)):
        return {"urgency_code": "tier_2", "urgency_label": str(t2.get("label") or "Chuẩn bị dần đi"), "color_group": "tier_2", "urgency_level": 2}
    if days_left >= int(t3.get("min_days", 4)):
        return {"urgency_code": "tier_3", "urgency_label": str(t3.get("label") or "Sắp tới rồi, sắp tới rồi"), "color_group": "tier_3", "urgency_level": 3}
    return {"urgency_code": "tier_4", "urgency_label": str(t4.get("label") or "Em nhắc anh"), "color_group": "tier_4", "urgency_level": 4}


class FixedConflictError(ValueError):
    """Raised when a schedule item overlaps a protected fixed routine or sleep window."""

    def __init__(self, message: str, conflict: dict[str, Any], suggested_slot: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.conflict = conflict
        self.suggested_slot = suggested_slot


class SchedulerService:
    """Builds daily schedules, detects conflicts, and optimizes free time strictly from current goals."""

    def __init__(self, db: DatabaseManager, ctx: AppContext | None = None) -> None:
        self.db = db
        self.ctx = ctx

    def _get_goals_context(self) -> dict[str, Any]:
        goals_svc = self.ctx.get_service("goals") if self.ctx else None
        if goals_svc is not None:
            return goals_svc.get_current_context()
        return {"onboarding_completed": False, "goals": [], "fixed_routines": [], "free_time_activities": []}

    def _get_preferences(self) -> dict[str, Any]:
        prefs_svc = self.ctx.get_service("preferences") if self.ctx else None
        if prefs_svc is not None:
            return prefs_svc.get_all()
        return {}

    def _emit_updated(self) -> None:
        if self.ctx:
            self.ctx.emit_event("schedule_updated", None)

    def _get_routine_overrides(self, target_date: str) -> dict[str, dict[str, Any]]:
        """Load per-date shifted/edited fixed routine intervals without altering recurring templates."""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ?",
                (target_date,),
            ).fetchall()
        return {str(r["routine_key"]): dict(r) for r in rows}

    def save_routine_override(
        self,
        override_date: str,
        routine_key: str,
        title: str,
        start_time: str,
        end_time: str,
        category: str = "routine",
    ) -> dict[str, Any]:
        """Store or update a single-date adjustment to a fixed routine (leaves all other dates untouched)."""
        assert_date_editable(override_date)
        now = utc_now_iso()
        clean_title = strip_stale_time_range(title) or "Lịch cố định"
        resolved_cat = category.strip().lower() if category else ""
        if resolved_cat in ("", "auto", "routine"):
            resolved_cat = classify_time_group(clean_title, item_type="fixed_routine")
        with self.db.session() as conn:
            prev = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ? AND routine_key = ?",
                (override_date, routine_key),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO daily_routine_overrides(override_date, routine_key, title, start_time, end_time, category, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(override_date, routine_key) DO UPDATE SET
                    title = excluded.title,
                    start_time = excluded.start_time,
                    end_time = excluded.end_time,
                    category = excluded.category,
                    updated_at = excluded.updated_at
                """,
                (override_date, routine_key, clean_title, start_time, end_time, resolved_cat, now),
            )
            saved = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ? AND routine_key = ?",
                (override_date, routine_key),
            ).fetchone()
        self._emit_updated()
        out = dict(saved)
        out["previous_override"] = dict(prev) if prev else None
        return out

    def delete_routine_override(self, override_date: str, routine_key: str) -> bool:
        """Revert a single-date routine adjustment back to the recurring template (used by Ctrl+Z Undo)."""
        assert_date_editable(override_date)
        with self.db.session() as conn:
            cur = conn.execute(
                "DELETE FROM daily_routine_overrides WHERE override_date = ? AND routine_key = ?",
                (override_date, routine_key),
            )
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def _protected_intervals_detailed(
        self, target_date: str, exclude_item_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Return active routine & sleep intervals for target_date (respecting single-date overrides)."""
        target_d = date.fromisoformat(target_date)
        goals_ctx = self._get_goals_context()
        routines = goals_ctx.get("fixed_routines", [])
        overrides = self._get_routine_overrides(target_date)
        protected: list[dict[str, Any]] = []
        has_sleep_routine = False

        for r in routines:
            if not routine_applies_to_date(r.get("days_of_week", "daily"), target_d):
                continue
            low_t = (r.get("title") or "").lower()
            if "ngủ" in low_t or "sleep" in low_t or r.get("category") == "sleep":
                has_sleep_routine = True
            for b in self._expand_routines_for_date(target_d, [r], overrides=overrides):
                protected.append(
                    {
                        "start_min": b["start_min"],
                        "end_min": b["end_min"],
                        "title": b["title"],
                        "routine_key": b["id"],
                        "category": b.get("category", "routine"),
                    }
                )

        with self.db.session() as conn:
            morning = conn.execute(
                "SELECT sleep_time, wake_time, sleep_minutes FROM daily_morning_logs WHERE log_date = ?",
                (target_date,),
            ).fetchone()

        sleep_ov = overrides.get("sleep-default")
        if sleep_ov is not None:
            s_m = time_to_minutes(sleep_ov["start_time"])
            e_m = time_to_minutes(sleep_ov["end_time"])
            if e_m > s_m:
                protected.append(
                    {
                        "start_min": s_m,
                        "end_min": e_m,
                        "title": sleep_ov["title"],
                        "routine_key": "sleep-default",
                        "category": "sleep",
                    }
                )
        elif morning and morning["sleep_time"] and morning["wake_time"] and int(morning["sleep_minutes"] or 0) > 0:
            ms = time_to_minutes(morning["sleep_time"])
            me = time_to_minutes(morning["wake_time"])
            if me > ms:
                protected.append({"start_min": ms, "end_min": me, "title": "Giờ ngủ cố định", "routine_key": "sleep-default", "category": "sleep"})
            elif me < ms and me > 0:
                protected.append({"start_min": 0, "end_min": me, "title": "Giờ ngủ cố định", "routine_key": "sleep-default", "category": "sleep"})
        elif not has_sleep_routine and morning is None:
            # Flexible recurring daily sleep window from user preferences (default 00:00 - 08:00, never hard-locked)
            prefs = self._get_preferences()
            m888 = prefs.get("model_888") or {}
            s_start = str(m888.get("sleep_start") or "00:00")
            s_end = str(m888.get("sleep_end") or "08:00")
            ss_m = time_to_minutes(s_start)
            se_m = time_to_minutes(s_end)
            if se_m > ss_m:
                protected.append({"start_min": ss_m, "end_min": se_m, "title": "Giờ ngủ", "routine_key": "sleep-default", "category": "sleep"})
            elif se_m < ss_m:
                if se_m > 0:
                    protected.append({"start_min": 0, "end_min": se_m, "title": "Giờ ngủ", "routine_key": "sleep-default", "category": "sleep"})
                if ss_m < 1440:
                    protected.append({"start_min": ss_m, "end_min": 1440, "title": "Giờ ngủ", "routine_key": "sleep-default-pm", "category": "sleep"})

        for split_rk, split_ov in sorted(overrides.items()):
            if split_rk.startswith(("sleep-default::", "sleep-overnight-pm")):
                sm = time_to_minutes(split_ov["start_time"])
                em = time_to_minutes(split_ov["end_time"])
                if em > sm:
                    protected.append(
                        {
                            "start_min": sm,
                            "end_min": em,
                            "title": split_ov["title"],
                            "routine_key": split_rk,
                            "category": split_ov.get("category", "sleep"),
                        }
                    )

        return protected

    def _protected_intervals_for_date(self, target_date: str, exclude_item_id: int | None = None) -> list[tuple[int, int, str]]:
        """Return fixed routines, fixed classes, and sleep intervals that regular tasks overlap."""
        return [
            (p["start_min"], p["end_min"], p["title"])
            for p in self._protected_intervals_detailed(target_date, exclude_item_id=exclude_item_id)
        ]

    @staticmethod
    def _next_split_override_key(base_key: str, existing: dict[str, dict[str, Any]]) -> str:
        root = base_key.split("::", 1)[0]
        candidate = f"{root}::tail"
        if candidate not in existing:
            return candidate
        idx = 2
        while f"{root}::tail{idx}" in existing:
            idx += 1
        return f"{root}::tail{idx}"

    def _carve_conflicting_routines_for_date(
        self,
        target_date: str,
        task_start_min: int,
        task_end_min: int,
        policy: str = "carve",
    ) -> list[dict[str, Any]]:
        """Automatically resolve overlapping fixed routine/sleep on target_date ('carve'/'split' cuts overlap; 'shift' moves after)."""
        detailed = self._protected_intervals_detailed(target_date)
        existing_overrides = self._get_routine_overrides(target_date)
        carved: list[dict[str, Any]] = []
        ts = max(0, min(1440, int(task_start_min)))
        te = max(0, min(1440, int(task_end_min)))
        if te <= ts:
            return carved

        cursor_end = te
        for p in sorted(detailed, key=lambda x: (x["start_min"], x["end_min"])):
            ps, pe = p["start_min"], p["end_min"]
            if max(ts, ps) >= min(cursor_end if policy == "shift" else te, pe):
                continue

            rk = p["routine_key"]
            prior_ov = existing_overrides.get(rk)
            if policy == "shift":
                dur = max(15, pe - ps)
                ns = min(1440, cursor_end)
                ne = min(1440, ns + dur)
                ns_str, ne_str = minutes_to_time(ns), minutes_to_time(ne)
                saved_s = self.save_routine_override(
                    override_date=target_date,
                    routine_key=rk,
                    title=p["title"],
                    start_time=ns_str,
                    end_time=ne_str,
                    category=p.get("category", "routine"),
                )
                existing_overrides[rk] = saved_s
                carved.append(
                    {
                        "routine_key": rk,
                        "title": p["title"],
                        "override_date": target_date,
                        "old_start": minutes_to_time(ps),
                        "old_end": minutes_to_time(pe),
                        "new_start": ns_str,
                        "new_end": ne_str,
                        "had_prior_override": prior_ov is not None,
                        "prior_override": prior_ov,
                    }
                )
                cursor_end = max(cursor_end, ne)
                continue
            remainders: list[tuple[int, int]] = []
            if ps < ts:
                remainders.append((ps, ts))
            if te < pe:
                remainders.append((te, pe))

            if not remainders:
                saved_empty = self.save_routine_override(
                    override_date=target_date,
                    routine_key=rk,
                    title=p["title"],
                    start_time="00:00",
                    end_time="00:00",
                    category=p.get("category", "routine"),
                )
                existing_overrides[rk] = saved_empty
                carved.append(
                    {
                        "routine_key": rk,
                        "title": p["title"],
                        "override_date": target_date,
                        "old_start": minutes_to_time(ps),
                        "old_end": minutes_to_time(pe),
                        "new_start": "00:00",
                        "new_end": "00:00",
                        "had_prior_override": prior_ov is not None,
                        "prior_override": prior_ov,
                    }
                )
            else:
                first_s, first_e = remainders[0]
                ns_str, ne_str = minutes_to_time(first_s), minutes_to_time(first_e)
                saved_primary = self.save_routine_override(
                    override_date=target_date,
                    routine_key=rk,
                    title=p["title"],
                    start_time=ns_str,
                    end_time=ne_str,
                    category=p.get("category", "routine"),
                )
                existing_overrides[rk] = saved_primary
                carved.append(
                    {
                        "routine_key": rk,
                        "title": p["title"],
                        "override_date": target_date,
                        "old_start": minutes_to_time(ps),
                        "old_end": minutes_to_time(pe),
                        "new_start": ns_str,
                        "new_end": ne_str,
                        "had_prior_override": prior_ov is not None,
                        "prior_override": prior_ov,
                    }
                )
                if len(remainders) > 1:
                    tail_s, tail_e = remainders[1]
                    tail_rk = self._next_split_override_key(rk, existing_overrides)
                    ts_str, te_str = minutes_to_time(tail_s), minutes_to_time(tail_e)
                    saved_tail = self.save_routine_override(
                        override_date=target_date,
                        routine_key=tail_rk,
                        title=p["title"],
                        start_time=ts_str,
                        end_time=te_str,
                        category=p.get("category", "routine"),
                    )
                    existing_overrides[tail_rk] = saved_tail
                    carved.append(
                        {
                            "routine_key": tail_rk,
                            "title": p["title"],
                            "override_date": target_date,
                            "old_start": minutes_to_time(ps),
                            "old_end": minutes_to_time(pe),
                            "new_start": ts_str,
                            "new_end": te_str,
                            "had_prior_override": False,
                            "prior_override": None,
                        }
                    )
        return carved

    def _shift_conflicting_routines_for_date(
        self,
        target_date: str,
        task_start_min: int,
        task_end_min: int,
    ) -> list[dict[str, Any]]:
        """Backward-compatible alias that now carves only the overlapped routine slice."""
        return self._carve_conflicting_routines_for_date(target_date, task_start_min, task_end_min)

    @staticmethod
    def _snap_up_15(minutes: int) -> int:
        return min(1440, ((max(0, int(minutes)) + 14) // 15) * 15)

    def _find_nearest_15m_free_slot(
        self,
        busy_intervals: list[tuple[int, int]],
        duration: int,
        preferred_start: int = 360,
    ) -> tuple[int, int] | None:
        """Find nearest 15-minute aligned free slot >= preferred_start, falling back to full day."""
        dur = max(15, int(duration))
        merged: list[tuple[int, int]] = []
        for s, e in sorted((max(0, a), min(1440, b)) for a, b in busy_intervals if b > a):
            if not merged or s > merged[-1][1]:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        def _scan(win_start: int, win_end: int) -> tuple[int, int] | None:
            cur = self._snap_up_15(win_start)
            for s, e in merged:
                if e <= cur:
                    continue
                if s >= win_end:
                    break
                if s - cur >= dur:
                    return (cur, cur + dur)
                cur = max(cur, self._snap_up_15(e))
            if win_end - cur >= dur:
                return (cur, cur + dur)
            return None

        return _scan(preferred_start, 1440) or _scan(360, 1440) or _scan(0, 1440)

    def _resolve_task_conflicts_for_date(
        self,
        target_date: str,
        task_start_min: int,
        task_end_min: int,
        exclude_item_id: int | None = None,
        policy: str = "carve",
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        """Auto-resolve overlaps with existing pending timed tasks on target_date (carve/split/shift to nearest 15m slot)."""
        ts = max(0, min(1440, int(task_start_min)))
        te = max(0, min(1440, int(task_end_min)))
        if te <= ts:
            return [], [], []

        existing_items = self.list_items(target_date=target_date, include_done=False)
        protected = self._protected_intervals_for_date(target_date, exclude_item_id=exclude_item_id)
        busy: list[tuple[int, int]] = [(ps, pe) for ps, pe, _ in protected] + [(ts, te)]
        overlapping: list[tuple[dict[str, Any], int, int]] = []

        for it in existing_items:
            if exclude_item_id is not None and it["id"] == exclude_item_id:
                continue
            if not it.get("start_time"):
                continue
            es = time_to_minutes(it["start_time"])
            ee = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, es + int(it.get("duration_minutes") or 60))
            if max(ts, es) < min(te, ee):
                overlapping.append((it, es, ee))
            else:
                busy.append((es, ee))

        if not overlapping:
            return [], [], []

        updated_items: list[dict[str, Any]] = []
        created_items: list[dict[str, Any]] = []
        notes: list[str] = []
        now = utc_now_iso()

        with self.db.session() as conn:
            for it, es, ee in sorted(overlapping, key=lambda x: (x[1], x[2])):
                orig_dur = max(15, ee - es)
                prior = {
                    "start_time": it["start_time"],
                    "end_time": it.get("end_time") or minutes_to_time(ee),
                    "duration_minutes": int(it.get("duration_minutes") or orig_dur),
                }
                remainders: list[tuple[int, int]] = []
                if es < ts and (ts - es) >= 15:
                    remainders.append((es, ts))
                if te < ee and (ee - te) >= 15:
                    remainders.append((te, ee))

                if policy == "shift" or not remainders:
                    slot = self._find_nearest_15m_free_slot(busy, orig_dur, preferred_start=te)
                    if not slot:
                        continue
                    ns, ne = slot
                    busy.append((ns, ne))
                    ns_str, ne_str = minutes_to_time(ns), minutes_to_time(ne)
                    new_fp = make_fingerprint(f"{it['title']}#r{it['id']}", target_date, ns_str)
                    conn.execute(
                        """
                        UPDATE schedule_items
                        SET start_time = ?, end_time = ?, duration_minutes = ?, fingerprint = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (ns_str, ne_str, ne - ns, new_fp, now, it["id"]),
                    )
                    updated_items.append(
                        {
                            "id": it["id"],
                            "title": it["title"],
                            "prior": prior,
                            "new_start": ns_str,
                            "new_end": ne_str,
                        }
                    )
                    notes.append(f"dời '{it['title']}' → {ns_str}–{ne_str}")
                elif len(remainders) == 1:
                    rs, re_m = remainders[0]
                    busy.append((rs, re_m))
                    ns_str, ne_str = minutes_to_time(rs), minutes_to_time(re_m)
                    new_fp = make_fingerprint(f"{it['title']}#c{it['id']}", target_date, ns_str)
                    conn.execute(
                        """
                        UPDATE schedule_items
                        SET start_time = ?, end_time = ?, duration_minutes = ?, fingerprint = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (ns_str, ne_str, re_m - rs, new_fp, now, it["id"]),
                    )
                    updated_items.append(
                        {
                            "id": it["id"],
                            "title": it["title"],
                            "prior": prior,
                            "new_start": ns_str,
                            "new_end": ne_str,
                        }
                    )
                    notes.append(f"cắt '{it['title']}' còn {ns_str}–{ne_str}")
                else:
                    # Split cleanly into left remainder on existing item + right remainder as continuation item
                    ls, le = remainders[0]
                    rs, re_m = remainders[1]
                    busy.extend([(ls, le), (rs, re_m)])
                    ls_str, le_str = minutes_to_time(ls), minutes_to_time(le)
                    rs_str, re_str = minutes_to_time(rs), minutes_to_time(re_m)
                    left_fp = make_fingerprint(f"{it['title']}#l{it['id']}", target_date, ls_str)
                    conn.execute(
                        """
                        UPDATE schedule_items
                        SET start_time = ?, end_time = ?, duration_minutes = ?, fingerprint = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (ls_str, le_str, le - ls, left_fp, now, it["id"]),
                    )
                    updated_items.append(
                        {
                            "id": it["id"],
                            "title": it["title"],
                            "prior": prior,
                            "new_start": ls_str,
                            "new_end": le_str,
                        }
                    )
                    tail_title = it["title"] if it["title"].endswith("(tiếp)") else f"{it['title']} (tiếp)"
                    tail_fp = make_fingerprint(f"{tail_title}#s{it['id']}_{rs_str}", target_date, rs_str)
                    cur = conn.execute(
                        """
                        INSERT INTO schedule_items(
                            title, item_type, target_date, start_time, end_time, duration_minutes,
                            priority, status, source, goal_id, location, notes, fingerprint, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tail_title,
                            it.get("item_type", "task"),
                            target_date,
                            rs_str,
                            re_str,
                            re_m - rs,
                            int(it.get("priority") or 3),
                            it.get("source", "manual"),
                            it.get("goal_id"),
                            it.get("location", ""),
                            it.get("notes", ""),
                            tail_fp,
                            now,
                            now,
                        ),
                    )
                    created_items.append(
                        {
                            "id": int(cur.lastrowid),
                            "title": tail_title,
                            "start_time": rs_str,
                            "end_time": re_str,
                        }
                    )
                    notes.append(f"tách '{it['title']}' ({ls_str}–{le_str} & {rs_str}–{re_str})")

        return updated_items, created_items, notes

    def _resolve_all_conflicts_for_date(
        self,
        target_date: str,
        task_start_min: int,
        task_end_min: int,
        exclude_item_id: int | None = None,
    ) -> dict[str, Any]:
        """Unified Smart Conflict Auto-Resolver for routines/sleep AND existing scheduled tasks."""
        prefs = self._get_preferences()
        policy = str(prefs.get("conflict_policy") or "carve")
        carved_routines = self._carve_conflicting_routines_for_date(target_date, task_start_min, task_end_min, policy=policy)
        updated_items, created_items, task_notes = self._resolve_task_conflicts_for_date(
            target_date=target_date,
            task_start_min=task_start_min,
            task_end_min=task_end_min,
            exclude_item_id=exclude_item_id,
            policy=policy,
        )
        summary_parts: list[str] = []
        if carved_routines:
            r_names = list(dict.fromkeys(r["title"] for r in carved_routines))
            summary_parts.append(f"tự cắt {', '.join(r_names[:2])}")
        summary_parts.extend(task_notes[:2])
        return {
            "policy": policy,
            "routines": carved_routines,
            "updated_items": updated_items,
            "created_items": created_items,
            "summary": "; ".join(summary_parts),
        }

    def suggest_valid_free_slot(self, target_date: str, duration_minutes: int, exclude_item_id: int | None = None) -> dict[str, str] | None:
        """Find the nearest valid non-overlapping free window on target_date."""
        protected = self._protected_intervals_for_date(target_date, exclude_item_id=exclude_item_id)
        existing_items = self.list_items(target_date=target_date, include_done=False)
        busy: list[dict[str, Any]] = [{"start_min": s, "end_min": e, "status": "fixed"} for s, e, _ in protected]
        for it in existing_items:
            if exclude_item_id is not None and it["id"] == exclude_item_id:
                continue
            if it.get("start_time"):
                s_m = time_to_minutes(it["start_time"])
                e_m = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, s_m + int(it.get("duration_minutes") or 60))
                busy.append({"start_min": s_m, "end_min": e_m, "status": it["status"]})

        dur = max(15, int(duration_minutes or 60))
        slots = self.compute_free_slots(busy, day_start_min=360, day_end_min=1410, min_slot_minutes=dur)
        if not slots:
            slots = self.compute_free_slots(busy, day_start_min=0, day_end_min=1440, min_slot_minutes=dur)
        if not slots:
            return None
        fs, _fe = slots[0]
        return {"start_time": minutes_to_time(fs), "end_time": minutes_to_time(min(1440, fs + dur))}

    def check_fixed_conflict(
        self,
        target_date: str,
        start_time: str | None,
        end_time: str | None,
        duration_minutes: int = 60,
        item_type: str = "task",
        exclude_item_id: int | None = None,
    ) -> dict[str, Any] | None:
        """Check whether [start_time, end_time) overlaps any protected fixed routine or sleep window."""
        if not start_time or item_type in ("fixed_class", "fixed_routine"):
            return None
        s_min = time_to_minutes(start_time)
        e_min = time_to_minutes(end_time) if end_time else min(1440, s_min + max(5, int(duration_minutes or 60)))
        if e_min <= s_min:
            e_min = min(1440, s_min + max(5, int(duration_minutes or 60)))
        protected = self._protected_intervals_detailed(target_date, exclude_item_id=exclude_item_id)
        for p in protected:
            # Sleep & default flexible 15m summary block are NEVER hard-locked
            p_rk = str(p.get("routine_key") or "")
            p_title_low = (p.get("title") or "").lower()
            if (
                p_rk.startswith("sleep-default")
                or p_rk.startswith("sleep-overnight")
                or p_rk.startswith("daily-summary-15m")
                or p.get("category") in ("sleep", "summary")
                or "ngủ" in p_title_low
                or "sleep" in p_title_low
            ):
                continue
            ps, pe, ptitle = p["start_min"], p["end_min"], p["title"]
            if max(s_min, ps) < min(e_min, pe):
                sug = self.suggest_valid_free_slot(target_date, e_min - s_min, exclude_item_id=exclude_item_id)
                sug_txt = f" Gợi ý khung trống: {sug['start_time']}–{sug['end_time']}." if sug else ""
                return {
                    "with_task": ptitle,
                    "window": f"{minutes_to_time(ps)}–{minutes_to_time(pe)}",
                    "message": f"Khung giờ {start_time}–{minutes_to_time(e_min)} bị trùng với '{ptitle}' ({minutes_to_time(ps)}–{minutes_to_time(pe)}).{sug_txt}",
                    "suggested_slot": sug,
                }
        return None

    def add_item(
        self,
        title: str,
        target_date: str,
        start_time: str | None = None,
        end_time: str | None = None,
        duration_minutes: int = 60,
        item_type: str = "task",
        priority: int = 3,
        source: str = "manual",
        goal_id: int | None = None,
        location: str = "",
        notes: str = "",
        time_category: str = "",
        skip_if_duplicate: bool = True,
        enforce_fixed_conflict: bool = True,
        allow_routine_override: bool = True,
        auto_resolve_conflicts: bool = True,
    ) -> dict[str, Any]:
        """Insert a schedule item, checking duplicates and auto-resolving any routine or task overlap on target_date."""
        assert_date_editable(target_date)
        now = utc_now_iso()
        clean_title = (title or "").strip()
        if not clean_title:
            clean_title = default_title_for_category(time_category)
        title = clean_title
        if is_elearning_event(title=title, location=location, item_type=item_type, notes=notes):
            item_type = "elearning"
            if not (location or "").strip():
                location = "E-learning"
            start_time = None
            end_time = None
        if end_time == "24:00":
            end_time = "23:59"
        resolved_time_cat = classify_time_group(
            title=title,
            item_type=item_type,
            explicit_category=time_category,
            goal_id=goal_id,
            source=source,
        )
        if start_time and not end_time:
            end_min = min(1440, time_to_minutes(start_time) + max(5, duration_minutes))
            end_time = minutes_to_time(end_min)
        elif start_time and end_time:
            duration_minutes = max(5, time_to_minutes(end_time) - time_to_minutes(start_time))

        fp = make_fingerprint(title, target_date, start_time)
        with self.db.session() as conn:
            existing = conn.execute(
                "SELECT * FROM schedule_items WHERE fingerprint = ? AND status != 'cancelled'",
                (fp,),
            ).fetchone()
            if existing:
                if skip_if_duplicate:
                    item = dict(existing)
                    item["duplicate_skipped"] = True
                    return item
                if auto_resolve_conflicts:
                    import time as _t
                    fp = make_fingerprint(f"{title}#{_t.time_ns()}", target_date, start_time)
                else:
                    raise ValueError(f"Sự kiện '{title}' vào {target_date} {start_time or ''} đã tồn tại.")

        shifted_routines: list[dict[str, Any]] = []
        resolved_changes: dict[str, Any] = {"policy": "carve", "routines": [], "updated_items": [], "created_items": [], "summary": ""}
        if start_time:
            s_m = time_to_minutes(start_time)
            e_m = time_to_minutes(end_time) if end_time else min(1440, s_m + duration_minutes)
            if enforce_fixed_conflict and not allow_routine_override:
                c_info = self.check_fixed_conflict(
                    target_date=target_date,
                    start_time=start_time,
                    end_time=end_time,
                    duration_minutes=duration_minutes,
                    item_type=item_type,
                )
                if c_info:
                    raise FixedConflictError(c_info["message"], c_info, c_info.get("suggested_slot"))
                if auto_resolve_conflicts and item_type not in ("fixed_routine", "fixed_class"):
                    # Sleep is unlocked: still auto-carve overlapping sleep flexibly even when allow_routine_override=False
                    resolved_changes = self._resolve_all_conflicts_for_date(target_date, s_m, e_m)
                    shifted_routines = resolved_changes["routines"]
            elif auto_resolve_conflicts and item_type not in ("fixed_routine", "fixed_class"):
                resolved_changes = self._resolve_all_conflicts_for_date(target_date, s_m, e_m)
                shifted_routines = resolved_changes["routines"]

        with self.db.session() as conn:
            # Reactivate a previously cancelled row in place (never DELETE schedule_items automatically)
            cancelled = conn.execute("SELECT id FROM schedule_items WHERE fingerprint = ?", (fp,)).fetchone()
            if cancelled:
                conn.execute(
                    """
                    UPDATE schedule_items
                    SET title = ?, item_type = ?, target_date = ?, start_time = ?, end_time = ?,
                        duration_minutes = ?, priority = ?, status = 'pending', source = ?,
                        goal_id = ?, location = ?, notes = ?, time_category = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        title.strip(),
                        item_type,
                        target_date,
                        start_time,
                        end_time,
                        duration_minutes,
                        priority,
                        source,
                        goal_id,
                        location.strip(),
                        notes.strip(),
                        resolved_time_cat,
                        now,
                        cancelled["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (cancelled["id"],)).fetchone()
            else:
                cur = conn.execute(
                    """
                    INSERT INTO schedule_items(
                        title, item_type, target_date, start_time, end_time, duration_minutes,
                        priority, status, source, goal_id, location, notes, time_category, fingerprint, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        title.strip(),
                        item_type,
                        target_date,
                        start_time,
                        end_time,
                        duration_minutes,
                        priority,
                        source,
                        goal_id,
                        location.strip(),
                        notes.strip(),
                        resolved_time_cat,
                        fp,
                        now,
                        now,
                    ),
                )
                row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (cur.lastrowid,)).fetchone()

        self._emit_updated()
        result = dict(row)
        result["duplicate_skipped"] = False
        if shifted_routines:
            result["shifted_routines"] = shifted_routines
        if resolved_changes.get("routines") or resolved_changes.get("updated_items") or resolved_changes.get("created_items"):
            result["resolved_changes"] = resolved_changes
        if self.ctx:
            urg = classify_task_urgency(result["target_date"], result.get("item_type", "task"), prefs=self._get_preferences())
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": "task_added",
                    "title": result["title"],
                    "details": f"{result.get('start_time') or 'Linh hoạt'} • {urg['urgency_label']}",
                    "log_date": result["target_date"],
                },
            )
        return result

    def build_period_view(
        self,
        scope: str = "week",
        target_date_str: str | None = None,
    ) -> dict[str, Any]:
        """Return scope-specific Goals and Schedule items for Week, Month, or Year tabs."""
        anchor = date.fromisoformat(target_date_str) if target_date_str else date.today()
        if scope == "year":
            start_d = anchor.replace(month=1, day=1)
            end_d = anchor.replace(month=12, day=31)
        elif scope == "month":
            start_d = anchor.replace(day=1)
            next_month = (start_d.replace(day=28) + timedelta(days=4)).replace(day=1)
            end_d = next_month - timedelta(days=1)
        else:
            start_d = anchor - timedelta(days=anchor.weekday())
            end_d = start_d + timedelta(days=6)

        start_s = start_d.isoformat()
        end_s = end_d.isoformat()

        with self.db.session() as conn:
            items = self.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT s.*, g.title AS goal_title
                    FROM schedule_items s
                    LEFT JOIN goals g ON s.goal_id = g.id AND g.is_active = 1
                    WHERE s.status != 'cancelled' AND s.target_date BETWEEN ? AND ?
                    ORDER BY s.target_date ASC, COALESCE(s.start_time, '99:99') ASC, s.priority DESC
                    """,
                    (start_s, end_s),
                ).fetchall()
            )
        ref_d = date.today()
        for it in items:
            urg = classify_task_urgency(it["target_date"], it.get("item_type", "task"), reference_date=ref_d)
            it.update(urg)
        goals_svc = self.ctx.get_service("goals") if self.ctx else None
        goals_ctx = goals_svc.get_current_context(scope=scope) if goals_svc else {"goals": [], "fixed_routines": []}
        goals = goals_ctx.get("goals", [])
        routines = goals_ctx.get("fixed_routines", [])
        return {
            "scope": scope,
            "start_date": start_s,
            "end_date": end_s,
            "goals": goals,
            "fixed_routines": routines,
            "items": items,
            "stats": {
                "total_tasks": len(items),
                "done_tasks": sum(1 for i in items if i["status"] == "done"),
                "pending_tasks": sum(1 for i in items if i["status"] != "done"),
            },
        }

    def get_item(self, item_id: int) -> dict[str, Any] | None:
        with self.db.session() as conn:
            row = conn.execute(
                """
                SELECT s.*, g.title AS goal_title
                FROM schedule_items s
                LEFT JOIN goals g ON s.goal_id = g.id
                WHERE s.id = ?
                """,
                (item_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_items(self, target_date: str | None = None, include_done: bool = True) -> list[dict[str, Any]]:
        query = """
            SELECT s.*, g.title AS goal_title
            FROM schedule_items s
            LEFT JOIN goals g ON s.goal_id = g.id AND g.is_active = 1
            WHERE s.status != 'cancelled'
        """
        params: list[Any] = []
        if target_date:
            query += " AND s.target_date = ?"
            params.append(target_date)
        if not include_done:
            query += " AND s.status != 'done'"
        query += " ORDER BY s.target_date ASC, COALESCE(s.start_time, '99:99') ASC, s.priority DESC"

        with self.db.session() as conn:
            rows = conn.execute(query, params).fetchall()
        out = self.db.rows_to_dicts(rows)
        ref_d = date.today()
        for it in out:
            it.update(classify_task_urgency(it["target_date"], it.get("item_type", "task"), reference_date=ref_d))
        return out

    def update_item(
        self,
        item_id: int,
        updates: dict[str, Any],
        allow_routine_override: bool = True,
        auto_resolve_conflicts: bool = True,
    ) -> dict[str, Any] | None:
        allowed = {"title", "item_type", "target_date", "start_time", "end_time", "duration_minutes", "priority", "status", "location", "notes", "goal_id", "time_category"}
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        if not fields:
            with self.db.session() as conn:
                row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (item_id,)).fetchone()
                return dict(row) if row else None

        with self.db.session() as conn:
            existing_row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (item_id,)).fetchone()
            if not existing_row:
                return None
            existing_d = dict(existing_row)
        assert_date_editable(str(existing_d["target_date"]))
        if fields.get("target_date"):
            assert_date_editable(str(fields["target_date"]))
        if fields.get("end_time") == "24:00":
            fields["end_time"] = "23:59"

        # Auto-reclassify 3-group category when title/item_type/goal changes unless manually overridden
        if "time_category" in fields:
            raw_tc = str(fields["time_category"]).strip().lower()
            if raw_tc in ("", "auto"):
                fields["time_category"] = classify_time_group(
                    title=str(fields.get("title") or existing_d.get("title") or ""),
                    item_type=str(fields.get("item_type") or existing_d.get("item_type") or "task"),
                    goal_id=fields.get("goal_id", existing_d.get("goal_id")),
                    source=str(existing_d.get("source") or ""),
                )
            else:
                fields["time_category"] = classify_time_group(
                    title=str(fields.get("title") or existing_d.get("title") or ""),
                    item_type=str(fields.get("item_type") or existing_d.get("item_type") or "task"),
                    explicit_category=raw_tc,
                    goal_id=fields.get("goal_id", existing_d.get("goal_id")),
                    source=str(existing_d.get("source") or ""),
                )
        elif any(k in fields for k in ("title", "item_type", "goal_id")):
            fields["time_category"] = classify_time_group(
                title=str(fields.get("title") or existing_d.get("title") or ""),
                item_type=str(fields.get("item_type") or existing_d.get("item_type") or "task"),
                goal_id=fields.get("goal_id", existing_d.get("goal_id")),
                source=str(existing_d.get("source") or ""),
            )

        shifted_routines: list[dict[str, Any]] = []
        resolved_changes: dict[str, Any] = {"policy": "carve", "routines": [], "updated_items": [], "created_items": [], "summary": ""}
        if any(k in fields for k in ("start_time", "end_time", "target_date")):
            eff_date = str(fields.get("target_date") or existing_d["target_date"])
            eff_start = fields.get("start_time", existing_d.get("start_time"))
            eff_end = fields.get("end_time", existing_d.get("end_time"))
            if eff_start and eff_end and "duration_minutes" not in fields:
                fields["duration_minutes"] = max(5, time_to_minutes(eff_end) - time_to_minutes(eff_start))
            eff_dur = int(fields.get("duration_minutes") or existing_d.get("duration_minutes") or 60)
            eff_type = str(fields.get("item_type") or existing_d.get("item_type") or "task")
            if eff_start:
                s_m = time_to_minutes(eff_start)
                e_m = time_to_minutes(eff_end) if eff_end else min(1440, s_m + eff_dur)
                if not allow_routine_override:
                    c_info = self.check_fixed_conflict(
                        target_date=eff_date,
                        start_time=eff_start,
                        end_time=eff_end,
                        duration_minutes=eff_dur,
                        item_type=eff_type,
                        exclude_item_id=item_id,
                    )
                    if c_info:
                        raise FixedConflictError(c_info["message"], c_info, c_info.get("suggested_slot"))
                elif auto_resolve_conflicts and eff_type not in ("fixed_routine", "fixed_class"):
                    resolved_changes = self._resolve_all_conflicts_for_date(eff_date, s_m, e_m, exclude_item_id=item_id)
                    shifted_routines = resolved_changes["routines"]

        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [item_id]

        with self.db.session() as conn:
            cur = conn.execute(f"UPDATE schedule_items SET {set_clause} WHERE id = ?", values)
            if cur.rowcount == 0:
                return None
            if "status" in fields:
                mapped_step_status = "done" if str(fields["status"]) == "done" else "pending"
                conn.execute(
                    "UPDATE plan_steps SET status = ?, updated_at = ? WHERE schedule_item_id = ?",
                    (mapped_step_status, fields["updated_at"], item_id),
                )
            row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (item_id,)).fetchone()

        self._emit_updated()
        res = dict(row)
        if shifted_routines:
            res["shifted_routines"] = shifted_routines
        if resolved_changes.get("routines") or resolved_changes.get("updated_items") or resolved_changes.get("created_items"):
            res["resolved_changes"] = resolved_changes
        if self.ctx:
            ev_type = "task_completed" if fields.get("status") == "done" else "task_updated"
            urg = classify_task_urgency(res["target_date"], res.get("item_type", "task"), prefs=self._get_preferences())
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": ev_type,
                    "title": res["title"],
                    "details": f"Trạng thái: {res['status']} • {urg['urgency_label']}",
                    "log_date": res["target_date"],
                },
            )
        return res

    def delete_item(self, item_id: int) -> bool:
        with self.db.session() as conn:
            existing_row = conn.execute("SELECT target_date FROM schedule_items WHERE id = ?", (item_id,)).fetchone()
            if not existing_row:
                return False
            assert_date_editable(str(existing_row["target_date"]))
            cur = conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def _expand_routines_for_date(
        self,
        target_d: date,
        routines: list[dict[str, Any]],
        overrides: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        ov_map = overrides if overrides is not None else {}
        blocks: list[dict[str, Any]] = []

        def _make_block(
            block_id: str,
            r: dict[str, Any],
            def_start: str,
            def_end: str,
        ) -> dict[str, Any] | None:
            ov = ov_map.get(block_id)
            st = ov["start_time"] if ov else def_start
            et = ov["end_time"] if ov else def_end
            s_m = time_to_minutes(st)
            e_m = time_to_minutes(et)
            if e_m <= s_m:
                return None
            clean_title = strip_stale_time_range(ov["title"] if ov else r["title"])
            raw_cat = (ov.get("category") if ov else r.get("category")) or "routine"
            return {
                "id": block_id,
                "routine_id": r["id"],
                "routine_key": block_id,
                "title": clean_title,
                "start_time": st,
                "end_time": et,
                "start_min": s_m,
                "end_min": e_m,
                "item_type": "fixed_routine",
                "color_group": "fixed",
                "urgency_label": "Hàng ngày",
                "urgency_level": 0,
                "priority": 5,
                "status": "fixed",
                "category": raw_cat,
                "time_category": classify_time_group(
                    clean_title,
                    item_type="fixed_routine",
                    explicit_category=raw_cat,
                ),
                "is_overridden": ov is not None,
            }

        for r in routines:
            if not routine_applies_to_date(r.get("days_of_week", "daily"), target_d):
                continue
            s_min = time_to_minutes(r["start_time"])
            e_min = time_to_minutes(r["end_time"])
            if e_min > s_min:
                blk = _make_block(f"routine-{r['id']}", r, r["start_time"], r["end_time"])
                if blk:
                    blocks.append(blk)
            elif e_min < s_min:
                # Overnight routine (e.g., Sleep 23:00 -> 06:30)
                blk_am = _make_block(f"routine-{r['id']}-am", r, "00:00", r["end_time"])
                if blk_am:
                    blocks.append(blk_am)
                blk_pm = _make_block(f"routine-{r['id']}-pm", r, r["start_time"], "24:00")
                if blk_pm:
                    blocks.append(blk_pm)
            prefixes = (f"routine-{r['id']}::", f"routine-{r['id']}-am::", f"routine-{r['id']}-pm::")
            for split_rk in sorted(ov_map.keys()):
                if split_rk.startswith(prefixes):
                    ov = ov_map[split_rk]
                    blk_split = _make_block(split_rk, r, ov["start_time"], ov["end_time"])
                    if blk_split:
                        blocks.append(blk_split)
        return blocks

    @staticmethod
    def _color_group_for_item(item_type: str) -> str:
        if item_type in ("fixed_class", "fixed_routine"):
            return "fixed"
        if item_type in ("deadline", "exam"):
            return "deadline"
        return "task"

    def find_conflicts(self, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Detect overlapping active timed blocks (excluding completed tasks)."""
        active = [b for b in blocks if b.get("status") != "done"]
        sorted_blocks = sorted(active, key=lambda b: (b["start_min"], b["end_min"]))
        conflicts: list[dict[str, Any]] = []
        for i in range(len(sorted_blocks)):
            a = sorted_blocks[i]
            for j in range(i + 1, len(sorted_blocks)):
                b = sorted_blocks[j]
                if b["start_min"] >= a["end_min"]:
                    break
                # Overlap detected
                overlap_start = max(a["start_min"], b["start_min"])
                overlap_end = min(a["end_min"], b["end_min"])
                if overlap_end > overlap_start:
                    conflicts.append(
                        {
                            "block_a": a["title"],
                            "block_b": b["title"],
                            "start_time": minutes_to_time(overlap_start),
                            "end_time": minutes_to_time(overlap_end),
                            "overlap_minutes": overlap_end - overlap_start,
                            "message": (
                                f"Xung đột {minutes_to_time(overlap_start)}–{minutes_to_time(overlap_end)}: "
                                f"'{a['title']}' trùng với '{b['title']}'."
                            ),
                        }
                    )
        return conflicts

    def compute_free_slots(
        self,
        busy_blocks: list[dict[str, Any]],
        day_start_min: int = 360,  # 06:00
        day_end_min: int = 1410,   # 23:30
        min_slot_minutes: int = 15,
    ) -> list[tuple[int, int]]:
        """Compute uncovered intervals within the waking window."""
        relevant = [
            (max(day_start_min, b["start_min"]), min(day_end_min, b["end_min"]))
            for b in busy_blocks
            if b.get("status") != "done" and b["end_min"] > day_start_min and b["start_min"] < day_end_min
        ]
        if not relevant:
            return [(day_start_min, day_end_min)]

        relevant.sort()
        merged: list[tuple[int, int]] = []
        for s, e in relevant:
            if not merged or s > merged[-1][1]:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        free: list[tuple[int, int]] = []
        cursor = day_start_min
        for s, e in merged:
            if s - cursor >= min_slot_minutes:
                free.append((cursor, s))
            cursor = max(cursor, e)
        if day_end_min - cursor >= min_slot_minutes:
            free.append((cursor, day_end_min))
        return free

    def _suggest_for_free_slot(
        self,
        slot_minutes: int,
        goals_ctx: dict[str, Any],
        rotation_idx: int,
    ) -> dict[str, Any] | None:
        """Pick an activity strictly from the user's current free_time_activities or active goals."""
        free_acts = goals_ctx.get("free_time_activities", [])
        goals = goals_ctx.get("goals", [])

        fitting = [a for a in free_acts if int(a.get("est_minutes", 30)) <= slot_minutes]
        candidates = fitting if fitting else free_acts
        if candidates:
            picked = candidates[rotation_idx % len(candidates)]
            return {
                "title": picked["title"],
                "goal_id": picked.get("goal_id"),
                "goal_title": picked.get("goal_title") or "Mục tiêu hiện tại",
                "est_minutes": min(slot_minutes, int(picked.get("est_minutes", 30))),
                "priority": int(picked.get("priority", 3)),
                "source": "free_time_activity",
            }
        return None

    def build_daily_timeline(
        self,
        target_date_str: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Build full day timeline with fixed blocks, tasks, conflicts, optimized free slots, and Next Action."""
        now = now_dt or datetime.now()
        target_date_str = target_date_str or now.strftime("%Y-%m-%d")
        target_d = date.fromisoformat(target_date_str)
        goals_ctx = self._get_goals_context()

        overrides = self._get_routine_overrides(target_date_str)
        routines_blocks = self._expand_routines_for_date(target_d, goals_ctx.get("fixed_routines", []), overrides=overrides)
        has_custom_sleep = any(
            "ngủ" in (b.get("title") or "").lower() or "sleep" in (b.get("title") or "").lower() or b.get("category") == "sleep"
            for b in routines_blocks
        )
        prefs_for_sleep = self._get_preferences()
        fixed_lbl = str(((prefs_for_sleep.get("groups") or {}).get("fixed") or {}).get("label") or "Hàng ngày")
        sleep_ov = overrides.get("sleep-default")
        if sleep_ov is not None:
            s_m = time_to_minutes(sleep_ov["start_time"])
            e_m = time_to_minutes(sleep_ov["end_time"])
            if e_m > s_m:
                clean_sleep_title = strip_stale_time_range(sleep_ov["title"]) or "Giờ ngủ"
                sleep_cat = classify_time_group(
                    clean_sleep_title,
                    "fixed_routine",
                    explicit_category=sleep_ov.get("category", ""),
                )
                routines_blocks.append(
                    {
                        "id": "sleep-default",
                        "routine_id": None,
                        "routine_key": "sleep-default",
                        "title": clean_sleep_title,
                        "start_time": sleep_ov["start_time"],
                        "end_time": sleep_ov["end_time"],
                        "start_min": s_m,
                        "end_min": e_m,
                        "item_type": "fixed_routine",
                        "color_group": "fixed",
                        "urgency_label": fixed_lbl,
                        "urgency_level": 0,
                        "priority": 5,
                        "status": "fixed",
                        "category": sleep_cat,
                        "time_category": sleep_cat,
                        "is_overridden": True,
                        "is_unlocked_sleep": True,
                    }
                )
        elif not has_custom_sleep:
            m888 = prefs_for_sleep.get("model_888") or {}
            s_start = str(m888.get("sleep_start") or "00:00")
            s_end = str(m888.get("sleep_end") or "08:00")
            ss_m = time_to_minutes(s_start)
            se_m = time_to_minutes(s_end)
            sleep_segs: list[tuple[str, int, int]] = []
            if se_m > ss_m:
                sleep_segs.append(("sleep-default", ss_m, se_m))
            elif se_m < ss_m:
                if se_m > 0:
                    sleep_segs.append(("sleep-default", 0, se_m))
                if ss_m < 1440:
                    sleep_segs.append(("sleep-default-pm", ss_m, 1440))
            for rk_s, sm_s, em_s in sleep_segs:
                ov_s = overrides.get(rk_s)
                st_s = ov_s["start_time"] if ov_s else minutes_to_time(sm_s)
                et_s = ov_s["end_time"] if ov_s else minutes_to_time(em_s)
                sm_eff, em_eff = time_to_minutes(st_s), time_to_minutes(et_s)
                if em_eff > sm_eff:
                    clean_seg_title = strip_stale_time_range(ov_s["title"]) if ov_s else "Giờ ngủ"
                    seg_cat = classify_time_group(
                        clean_seg_title,
                        "fixed_routine",
                        explicit_category=ov_s.get("category", "") if ov_s else "sleep",
                    )
                    routines_blocks.append(
                        {
                            "id": rk_s,
                            "routine_id": None,
                            "routine_key": rk_s,
                            "title": clean_seg_title or "Giờ ngủ",
                            "start_time": st_s,
                            "end_time": et_s,
                            "start_min": sm_eff,
                            "end_min": em_eff,
                            "item_type": "fixed_routine",
                            "color_group": "fixed",
                            "urgency_label": fixed_lbl,
                            "urgency_level": 0,
                            "priority": 5,
                            "status": "fixed",
                            "category": seg_cat,
                            "time_category": seg_cat,
                            "is_overridden": ov_s is not None,
                            "is_unlocked_sleep": True,
                        }
                    )
        for split_rk, split_ov in sorted(overrides.items()):
            if split_rk.startswith(("sleep-default::", "sleep-overnight-pm")):
                s_m = time_to_minutes(split_ov["start_time"])
                e_m = time_to_minutes(split_ov["end_time"])
                if e_m > s_m:
                    clean_split_title = strip_stale_time_range(split_ov["title"]) or "Giờ ngủ"
                    split_cat = classify_time_group(
                        clean_split_title,
                        "fixed_routine",
                        explicit_category=split_ov.get("category", ""),
                    )
                    routines_blocks.append(
                        {
                            "id": split_rk,
                            "routine_id": None,
                            "routine_key": split_rk,
                            "title": clean_split_title,
                            "start_time": split_ov["start_time"],
                            "end_time": split_ov["end_time"],
                            "start_min": s_m,
                            "end_min": e_m,
                            "item_type": "fixed_routine",
                            "color_group": "fixed",
                            "urgency_label": fixed_lbl,
                            "urgency_level": 0,
                            "priority": 5,
                            "status": "fixed",
                            "category": split_cat,
                            "time_category": split_cat,
                            "is_overridden": True,
                        }
                    )

        # Default flexible 15-min daily summary & tomorrow planning block (never hard-locked)
        sum_ov = overrides.get("daily-summary-15m")
        sum_s = sum_ov["start_time"] if sum_ov else "21:00"
        sum_e = sum_ov["end_time"] if sum_ov else "21:15"
        sum_sm, sum_em = time_to_minutes(sum_s), time_to_minutes(sum_e)
        if sum_em > sum_sm:
            sum_title = strip_stale_time_range(sum_ov["title"]) if sum_ov else "Tổng kết hôm nay & Lên kế hoạch ngày mai"
            with self.db.session() as conn:
                has_done_summary = (
                    conn.execute(
                        "SELECT 1 FROM daily_summaries WHERE summary_date = ?",
                        (target_date_str,),
                    ).fetchone()
                    is not None
                )
            routines_blocks.append(
                {
                    "id": "daily-summary-15m",
                    "routine_id": None,
                    "routine_key": "daily-summary-15m",
                    "title": sum_title or "Tổng kết hôm nay & Lên kế hoạch ngày mai",
                    "start_time": sum_s,
                    "end_time": sum_e,
                    "start_min": sum_sm,
                    "end_min": sum_em,
                    "item_type": "fixed_routine",
                    "color_group": "fixed",
                    "urgency_label": "Tổng kết 15p",
                    "urgency_level": 0,
                    "priority": 4,
                    "status": "done" if has_done_summary else "fixed",
                    "category": (sum_ov.get("category") if sum_ov else "summary") or "summary",
                    "time_category": "work" if has_done_summary else "free",
                    "is_overridden": sum_ov is not None,
                    "is_flexible_default": True,
                }
            )
        db_items = self.list_items(target_date=target_date_str, include_done=True)

        timed_blocks: list[dict[str, Any]] = list(routines_blocks)
        untimed_tasks: list[dict[str, Any]] = []

        ref_d = now.date()
        prefs = self._get_preferences()
        for item in db_items:
            urg = classify_task_urgency(item["target_date"], item.get("item_type", "task"), reference_date=ref_d, prefs=prefs)
            elearning_flag = is_elearning_event(
                title=item.get("title", ""),
                location=item.get("location", ""),
                item_type=item.get("item_type", ""),
                notes=item.get("notes", ""),
            )
            if item.get("start_time") and not elearning_flag:
                s_min = time_to_minutes(item["start_time"])
                e_min = (
                    time_to_minutes(item["end_time"])
                    if item.get("end_time")
                    else min(1440, s_min + int(item.get("duration_minutes", 60)))
                )
                timed_blocks.append(
                    {
                        "id": f"item-{item['id']}",
                        "item_id": item["id"],
                        "title": item["title"],
                        "start_time": item["start_time"],
                        "end_time": minutes_to_time(e_min),
                        "start_min": s_min,
                        "end_min": e_min,
                        "item_type": item["item_type"],
                        "is_elearning": False,
                        "time_category": classify_time_group(
                            item["title"],
                            item["item_type"],
                            explicit_category=item.get("time_category", ""),
                            goal_id=item.get("goal_id"),
                            source=item.get("source", ""),
                        ),
                        "color_group": urg["color_group"],
                        "urgency_label": urg["urgency_label"],
                        "urgency_level": urg["urgency_level"],
                        "priority": item["priority"],
                        "status": item["status"],
                        "source": item["source"],
                        "goal_id": item.get("goal_id"),
                        "goal_title": item.get("goal_title"),
                        "location": item.get("location", ""),
                        "notes": item.get("notes", ""),
                    }
                )
            else:
                item.update(urg)
                item["is_elearning"] = elearning_flag
                untimed_tasks.append(item)

        conflicts = self.find_conflicts(timed_blocks)
        free_intervals = self.compute_free_slots(timed_blocks)

        optimized_free_blocks: list[dict[str, Any]] = []
        for idx, (s_min, e_min) in enumerate(free_intervals):
            slot_len = e_min - s_min
            suggestion = self._suggest_for_free_slot(slot_len, goals_ctx, idx)
            optimized_free_blocks.append(
                {
                    "id": f"free-{idx}",
                    "title": suggestion["title"] if suggestion else f"Khoảng trống ({slot_len} phút)",
                    "start_time": minutes_to_time(s_min),
                    "end_time": minutes_to_time(e_min),
                    "start_min": s_min,
                    "end_min": e_min,
                    "duration_minutes": slot_len,
                    "item_type": "free_optimized",
                    "color_group": "free_optimized",
                    "status": "suggested",
                    "suggestion": suggestion,
                }
            )

        timeline = sorted(timed_blocks, key=lambda b: (b["start_min"], b["end_min"]))
        next_action = self._compute_next_action(
            target_date_str=target_date_str,
            now=now,
            timed_blocks=timed_blocks,
            untimed_tasks=untimed_tasks,
            optimized_free_blocks=optimized_free_blocks,
            goals_ctx=goals_ctx,
        )

        with self.db.session() as conn:
            overdue_rows = self.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT id, title, target_date, start_time, end_time, duration_minutes, item_type, priority, status
                    FROM schedule_items
                    WHERE target_date < ? AND status NOT IN ('done', 'cancelled')
                    ORDER BY target_date DESC, COALESCE(start_time, '99:99') ASC
                    LIMIT 30
                    """,
                    (now.strftime("%Y-%m-%d"),),
                ).fetchall()
            )

        return {
            "date": target_date_str,
            "is_locked": is_date_edit_locked(target_date_str, today=now.date()),
            "onboarding_completed": goals_ctx.get("onboarding_completed", False),
            "timeline": timeline,
            "untimed_tasks": untimed_tasks,
            "overdue_pending": overdue_rows,
            "conflicts": conflicts,
            "free_slots": optimized_free_blocks,
            "next_action": next_action,
            "stats": {
                "total_tasks": len(db_items),
                "done_tasks": sum(1 for i in db_items if i["status"] == "done"),
                "pending_tasks": sum(1 for i in db_items if i["status"] != "done"),
                "overdue_count": len(overdue_rows),
                "conflict_count": len(conflicts),
                "free_minutes": sum(b["duration_minutes"] for b in optimized_free_blocks),
            },
        }

    def _compute_next_action(
        self,
        target_date_str: str,
        now: datetime,
        timed_blocks: list[dict[str, Any]],
        untimed_tasks: list[dict[str, Any]],
        optimized_free_blocks: list[dict[str, Any]],
        goals_ctx: dict[str, Any],
    ) -> dict[str, Any]:
        """Determine the single most important Next Action right now."""
        if not goals_ctx.get("onboarding_completed"):
            return {
                "kind": "onboarding_required",
                "title": "Thiết lập 'Mục tiêu hiện tại' để bắt đầu",
                "reason": "Ứng dụng cần mục tiêu hiện tại và khung giờ cố định của bạn trước khi tối ưu lịch.",
                "action_label": "Mở tab Mục tiêu hiện tại",
            }

        now_min = now.hour * 60 + now.minute
        is_today = target_date_str == now.strftime("%Y-%m-%d")

        pending_timed = [
            b for b in timed_blocks
            if b.get("item_id") and b.get("status") != "done"
        ]
        pending_timed.sort(key=lambda b: (b["start_min"], -int(b.get("priority", 3))))

        if is_today:
            # 1. Happening right now
            for b in pending_timed:
                if b["start_min"] <= now_min < b["end_min"]:
                    return {
                        "kind": "active_task",
                        "item_id": b["item_id"],
                        "title": b["title"],
                        "time_window": f"{b['start_time']} – {b['end_time']}",
                        "remaining_minutes": b["end_min"] - now_min,
                        "priority": b["priority"],
                        "color_group": b["color_group"],
                        "reason": "Đang trong khung giờ thực hiện.",
                    }

            # 2. Starting within next 30 minutes
            for b in pending_timed:
                if 0 < b["start_min"] - now_min <= 30:
                    return {
                        "kind": "upcoming_task",
                        "item_id": b["item_id"],
                        "title": b["title"],
                        "time_window": f"{b['start_time']} – {b['end_time']}",
                        "starts_in_minutes": b["start_min"] - now_min,
                        "priority": b["priority"],
                        "color_group": b["color_group"],
                        "reason": f"Sắp bắt đầu sau {b['start_min'] - now_min} phút.",
                    }

            # 3. Currently in an optimized free slot -> suggest goal-aligned activity or untimed task
            for free_b in optimized_free_blocks:
                if free_b["start_min"] <= now_min < free_b["end_min"]:
                    pending_untimed = [t for t in untimed_tasks if t["status"] != "done"]
                    if pending_untimed:
                        top_t = sorted(pending_untimed, key=lambda x: -int(x.get("priority", 3)))[0]
                        return {
                            "kind": "untimed_task",
                            "item_id": top_t["id"],
                            "title": top_t["title"],
                            "time_window": f"Rảnh đến {free_b['end_time']}",
                            "priority": top_t["priority"],
                            "color_group": "task",
                            "reason": "Bạn đang có thời gian trống; ưu tiên xử lý việc chưa gán giờ.",
                        }
                    if free_b.get("suggestion"):
                        sug = free_b["suggestion"]
                        return {
                            "kind": "free_time_suggestion",
                            "title": sug["title"],
                            "time_window": f"{minutes_to_time(now_min)} – {free_b['end_time']}",
                            "priority": sug["priority"],
                            "color_group": "free_optimized",
                            "reason": f"Khung giờ trống ({free_b['end_min'] - now_min} phút) gắn với: {sug['goal_title']}.",
                        }

        # 4. Next upcoming timed task today/target_date
        future_timed = [b for b in pending_timed if not is_today or b["end_min"] > now_min]
        if future_timed:
            nxt = future_timed[0]
            return {
                "kind": "scheduled_task",
                "item_id": nxt["item_id"],
                "title": nxt["title"],
                "time_window": f"{nxt['start_time']} – {nxt['end_time']}",
                "priority": nxt["priority"],
                "color_group": nxt["color_group"],
                "reason": "Công việc có giờ gần nhất trong ngày.",
            }

        # 5. Highest priority untimed task
        pending_untimed = [t for t in untimed_tasks if t["status"] != "done"]
        if pending_untimed:
            top_t = sorted(pending_untimed, key=lambda x: -int(x.get("priority", 3)))[0]
            return {
                "kind": "untimed_task",
                "item_id": top_t["id"],
                "title": top_t["title"],
                "time_window": "Linh hoạt trong ngày",
                "priority": top_t["priority"],
                "color_group": "task",
                "reason": "Việc ưu tiên cao nhất chưa xếp giờ.",
            }

        return {
            "kind": "all_clear",
            "title": "Không còn việc tồn đọng trong lịch!",
            "reason": "Bạn có thể dùng giọng nói hoặc Ctrl+Shift+S để thêm kế hoạch mới.",
        }
