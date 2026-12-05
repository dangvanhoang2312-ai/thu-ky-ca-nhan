"""Core scheduling algorithms: Timeline, Conflict Detection, Free-Slot Optimization, Next Action."""

from __future__ import annotations

import hashlib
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

    def _emit_updated(self) -> None:
        if self.ctx:
            self.ctx.emit_event("schedule_updated", None)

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
        skip_if_duplicate: bool = True,
    ) -> dict[str, Any]:
        """Insert a schedule item, guarding against duplicates via fingerprint."""
        now = utc_now_iso()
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
                raise ValueError(f"Sự kiện '{title}' vào {target_date} {start_time or ''} đã tồn tại.")

            # If a cancelled row previously had this fingerprint, refresh its fingerprint or update it
            cancelled = conn.execute("SELECT id FROM schedule_items WHERE fingerprint = ?", (fp,)).fetchone()
            if cancelled:
                conn.execute("DELETE FROM schedule_items WHERE id = ?", (cancelled["id"],))

            cur = conn.execute(
                """
                INSERT INTO schedule_items(
                    title, item_type, target_date, start_time, end_time, duration_minutes,
                    priority, status, source, goal_id, location, notes, fingerprint, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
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
                    fp,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (cur.lastrowid,)).fetchone()

        self._emit_updated()
        result = dict(row)
        result["duplicate_skipped"] = False
        if self.ctx:
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": "task_added",
                    "title": result["title"],
                    "details": f"{result.get('start_time') or 'Linh hoạt'} • P{result['priority']}",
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
        return self.db.rows_to_dicts(rows)

    def update_item(self, item_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "item_type", "target_date", "start_time", "end_time", "duration_minutes", "priority", "status", "location", "notes", "goal_id"}
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        if not fields:
            with self.db.session() as conn:
                row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (item_id,)).fetchone()
                return dict(row) if row else None

        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [item_id]

        with self.db.session() as conn:
            cur = conn.execute(f"UPDATE schedule_items SET {set_clause} WHERE id = ?", values)
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM schedule_items WHERE id = ?", (item_id,)).fetchone()

        self._emit_updated()
        res = dict(row)
        if self.ctx:
            ev_type = "task_completed" if fields.get("status") == "done" else "task_updated"
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": ev_type,
                    "title": res["title"],
                    "details": f"Trạng thái: {res['status']} • Ưu tiên mức {min(4, max(1, int(res['priority'])))}",
                    "log_date": res["target_date"],
                },
            )
        return res

    def delete_item(self, item_id: int) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def _expand_routines_for_date(self, target_d: date, routines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        for r in routines:
            if not routine_applies_to_date(r.get("days_of_week", "daily"), target_d):
                continue
            s_min = time_to_minutes(r["start_time"])
            e_min = time_to_minutes(r["end_time"])
            if e_min > s_min:
                blocks.append(
                    {
                        "id": f"routine-{r['id']}",
                        "routine_id": r["id"],
                        "title": r["title"],
                        "start_time": r["start_time"],
                        "end_time": r["end_time"],
                        "start_min": s_min,
                        "end_min": e_min,
                        "item_type": "fixed_routine",
                        "color_group": "fixed",
                        "priority": 5,
                        "status": "fixed",
                        "category": r.get("category", "routine"),
                    }
                )
            elif e_min < s_min:
                # Overnight routine (e.g., Sleep 23:00 -> 06:30)
                blocks.append(
                    {
                        "id": f"routine-{r['id']}-am",
                        "routine_id": r["id"],
                        "title": r["title"],
                        "start_time": "00:00",
                        "end_time": r["end_time"],
                        "start_min": 0,
                        "end_min": e_min,
                        "item_type": "fixed_routine",
                        "color_group": "fixed",
                        "priority": 5,
                        "status": "fixed",
                        "category": r.get("category", "routine"),
                    }
                )
                blocks.append(
                    {
                        "id": f"routine-{r['id']}-pm",
                        "routine_id": r["id"],
                        "title": r["title"],
                        "start_time": r["start_time"],
                        "end_time": "24:00",
                        "start_min": s_min,
                        "end_min": 1440,
                        "item_type": "fixed_routine",
                        "color_group": "fixed",
                        "priority": 5,
                        "status": "fixed",
                        "category": r.get("category", "routine"),
                    }
                )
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

        if goals:
            picked_goal = goals[rotation_idx % len(goals)]
            return {
                "title": f"Dành {min(slot_minutes, 45)} phút cho mục tiêu: {picked_goal['title']}",
                "goal_id": picked_goal["id"],
                "goal_title": picked_goal["title"],
                "est_minutes": min(slot_minutes, 45),
                "priority": int(picked_goal.get("priority", 3)),
                "source": "current_goal",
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

        routines_blocks = self._expand_routines_for_date(target_d, goals_ctx.get("fixed_routines", []))
        db_items = self.list_items(target_date=target_date_str, include_done=True)

        timed_blocks: list[dict[str, Any]] = list(routines_blocks)
        untimed_tasks: list[dict[str, Any]] = []

        for item in db_items:
            if item.get("start_time"):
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
                        "color_group": self._color_group_for_item(item["item_type"]),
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

        timeline = sorted(timed_blocks + optimized_free_blocks, key=lambda b: (b["start_min"], b["end_min"]))
        next_action = self._compute_next_action(
            target_date_str=target_date_str,
            now=now,
            timed_blocks=timed_blocks,
            untimed_tasks=untimed_tasks,
            optimized_free_blocks=optimized_free_blocks,
            goals_ctx=goals_ctx,
        )

        return {
            "date": target_date_str,
            "onboarding_completed": goals_ctx.get("onboarding_completed", False),
            "timeline": timeline,
            "untimed_tasks": untimed_tasks,
            "conflicts": conflicts,
            "free_slots": optimized_free_blocks,
            "next_action": next_action,
            "stats": {
                "total_tasks": len(db_items),
                "done_tasks": sum(1 for i in db_items if i["status"] == "done"),
                "pending_tasks": sum(1 for i in db_items if i["status"] != "done"),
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
