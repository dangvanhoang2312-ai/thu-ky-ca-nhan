"""Business logic for Current Goals, Fixed Routines, Free-Time Activities, and Onboarding."""

from __future__ import annotations

import re
from typing import Any

from core.database import DatabaseManager, utc_now_iso
from core.plugin_manager import AppContext


def _norm_hhmm(h_str: str, m_str: str | None, period: str = "") -> str:
    h = int(h_str)
    mins = 30 if m_str == "rưỡi" else (int(m_str) if m_str else 0)
    p = (period or "").lower().strip()
    if p in ("chiều", "tối", "đêm") and h < 12:
        h += 12
    elif p == "trưa" and 1 <= h <= 10:
        h += 12
    h = max(0, min(23, h))
    mins = max(0, min(59, mins))
    return f"{h:02d}:{mins:02d}"


class GoalsService:
    """Provides strict Current-Goals-Only context and CRUD operations."""

    def __init__(self, db: DatabaseManager, ctx: AppContext | None = None) -> None:
        self.db = db
        self.ctx = ctx

    def _emit_updated(self) -> None:
        if self.ctx:
            self.ctx.emit_event("goals_updated", None)

    def is_onboarding_completed(self) -> bool:
        """Return True once the user has explicitly saved their current goals setup."""
        if self.db.get_setting("onboarding_completed", "0") == "1":
            return True
        with self.db.session() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM goals WHERE is_active = 1").fetchone()
            return bool(row and row["cnt"] > 0)

    def mark_onboarding_completed(self, completed: bool = True) -> None:
        self.db.set_setting("onboarding_completed", "1" if completed else "0")
        self._emit_updated()

    def get_current_context(self, scope: str | None = None) -> dict[str, Any]:
        """Return ONLY currently active goals, routines, and free-time activities."""
        with self.db.session() as conn:
            if scope in ("day", "week", "month", "year"):
                goals = self.db.rows_to_dicts(
                    conn.execute(
                        "SELECT * FROM goals WHERE is_active = 1 AND COALESCE(scope, 'day') = ? ORDER BY priority DESC, id ASC",
                        (scope,),
                    ).fetchall()
                )
            else:
                goals = self.db.rows_to_dicts(
                    conn.execute(
                        "SELECT * FROM goals WHERE is_active = 1 ORDER BY priority DESC, id ASC"
                    ).fetchall()
                )
            all_active_goals = self.db.rows_to_dicts(
                conn.execute("SELECT * FROM goals WHERE is_active = 1 ORDER BY priority DESC, id ASC").fetchall()
            )
            linked_rows = self.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT goal_id, status, duration_minutes
                    FROM schedule_items
                    WHERE goal_id IS NOT NULL AND status != 'cancelled'
                    """
                ).fetchall()
            )
            routines = self.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM fixed_routines WHERE is_active = 1 ORDER BY start_time ASC, id ASC"
                ).fetchall()
            )
            free_activities = self.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT f.*, g.title AS goal_title
                    FROM free_time_activities f
                    LEFT JOIN goals g ON f.goal_id = g.id AND g.is_active = 1
                    WHERE f.is_active = 1
                    ORDER BY f.priority DESC, f.id ASC
                    """
                ).fetchall()
            )
        prog_by_goal: dict[int, dict[str, int]] = {}
        for lr in linked_rows:
            gid = int(lr["goal_id"])
            st = prog_by_goal.setdefault(gid, {"done_tasks": 0, "total_tasks": 0, "done_minutes": 0, "planned_minutes": 0})
            dur = max(5, int(lr.get("duration_minutes") or 60))
            st["total_tasks"] += 1
            st["planned_minutes"] += dur
            if lr.get("status") == "done":
                st["done_tasks"] += 1
                st["done_minutes"] += dur

        for g_list in (goals, all_active_goals):
            for g in g_list:
                st = prog_by_goal.get(int(g["id"]), {"done_tasks": 0, "total_tasks": 0, "done_minutes": 0, "planned_minutes": 0})
                g["done_tasks"] = st["done_tasks"]
                g["total_tasks"] = st["total_tasks"]
                g["done_minutes"] = st["done_minutes"]
                g["planned_minutes"] = st["planned_minutes"]
                g["progress_pct"] = round(st["done_tasks"] * 100.0 / st["total_tasks"]) if st["total_tasks"] > 0 else 0

        by_scope = {
            "day": [g for g in all_active_goals if (g.get("scope") or "day") == "day"],
            "week": [g for g in all_active_goals if g.get("scope") == "week"],
            "month": [g for g in all_active_goals if g.get("scope") == "month"],
            "year": [g for g in all_active_goals if g.get("scope") == "year"],
        }
        return {
            "onboarding_completed": self.is_onboarding_completed(),
            "goals": goals,
            "goals_by_scope": by_scope,
            "fixed_routines": routines,
            "free_time_activities": free_activities,
        }

    def save_onboarding_bundle(
        self,
        goals: list[dict[str, Any]],
        routines: list[dict[str, Any]],
        free_activities: list[dict[str, Any]],
        replace_existing: bool = True,
    ) -> dict[str, Any]:
        """Replace or append current goals setup in a single atomic transaction."""
        now = utc_now_iso()
        goal_title_to_id: dict[str, int] = {}

        with self.db.session() as conn:
            if replace_existing:
                # Deactivate old data so future suggestions NEVER assume from stale goals
                conn.execute("UPDATE goals SET is_active = 0, updated_at = ?", (now,))
                conn.execute("UPDATE fixed_routines SET is_active = 0")
                conn.execute("UPDATE free_time_activities SET is_active = 0")

            for g in goals:
                title = str(g.get("title", "")).strip()
                if not title:
                    continue
                g_scope = str(g.get("scope", "day")).strip() or "day"
                if g_scope not in ("day", "week", "month", "year"):
                    g_scope = "day"
                cur = conn.execute(
                    """
                    INSERT INTO goals(title, description, priority, keywords, scope, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        title,
                        str(g.get("description", "")).strip(),
                        int(g.get("priority", 3)),
                        str(g.get("keywords", "")).strip(),
                        g_scope,
                        now,
                        now,
                    ),
                )
                goal_title_to_id[title.lower()] = int(cur.lastrowid)

            for r in routines:
                title = str(r.get("title", "")).strip()
                start_time = str(r.get("start_time", "")).strip()
                end_time = str(r.get("end_time", "")).strip()
                if not title or not start_time or not end_time:
                    continue
                conn.execute(
                    """
                    INSERT INTO fixed_routines(title, start_time, end_time, days_of_week, category, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        title,
                        start_time,
                        end_time,
                        str(r.get("days_of_week", "daily")).strip() or "daily",
                        str(r.get("category", "routine")).strip() or "routine",
                        now,
                    ),
                )

            for act in free_activities:
                title = str(act.get("title", "")).strip()
                if not title:
                    continue
                goal_id = act.get("goal_id")
                if not goal_id and act.get("goal_title"):
                    goal_id = goal_title_to_id.get(str(act["goal_title"]).strip().lower())
                conn.execute(
                    """
                    INSERT INTO free_time_activities(title, goal_id, est_minutes, priority, is_active, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (
                        title,
                        goal_id,
                        max(5, int(act.get("est_minutes", 30))),
                        int(act.get("priority", 3)),
                        now,
                    ),
                )

        self.db.set_setting("onboarding_completed", "1")
        self._emit_updated()
        return self.get_current_context()

    # Individual CRUD helpers
    def add_goal(self, title: str, description: str = "", priority: int = 3, keywords: str = "", scope: str = "day", est_minutes: int = 60) -> dict[str, Any]:
        now = utc_now_iso()
        norm_scope = scope if scope in ("day", "week", "month", "year") else "day"
        norm_est = max(5, min(1440, int(est_minutes or 60)))
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO goals(title, description, priority, keywords, scope, est_minutes, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (title.strip(), description.strip(), priority, keywords.strip(), norm_scope, norm_est, now, now),
            )
            row = conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone()
        self.db.set_setting("onboarding_completed", "1")
        self._emit_updated()
        return dict(row)

    def update_goal(self, goal_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "priority", "scope", "description", "est_minutes"}
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        if "scope" in fields and fields["scope"] not in ("day", "week", "month", "year"):
            fields.pop("scope")
        if not fields:
            with self.db.session() as conn:
                row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
                return dict(row) if row else None
        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [goal_id]
        with self.db.session() as conn:
            cur = conn.execute(f"UPDATE goals SET {set_clause} WHERE id = ? AND is_active = 1", values)
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
        self._emit_updated()
        return dict(row)

    def delete_goal(self, goal_id: int) -> bool:
        now = utc_now_iso()
        with self.db.session() as conn:
            cur = conn.execute("UPDATE goals SET is_active = 0, updated_at = ? WHERE id = ?", (now, goal_id))
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def add_routine(
        self,
        title: str,
        start_time: str,
        end_time: str,
        days_of_week: str = "daily",
        category: str = "routine",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO fixed_routines(title, start_time, end_time, days_of_week, category, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (title.strip(), start_time.strip(), end_time.strip(), days_of_week.strip(), category.strip(), now),
            )
            row = conn.execute("SELECT * FROM fixed_routines WHERE id = ?", (cur.lastrowid,)).fetchone()
        self._emit_updated()
        return dict(row)

    def delete_routine(self, routine_id: int) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("UPDATE fixed_routines SET is_active = 0 WHERE id = ?", (routine_id,))
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def add_free_activity(
        self,
        title: str,
        est_minutes: int = 30,
        priority: int = 3,
        goal_id: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO free_time_activities(title, goal_id, est_minutes, priority, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (title.strip(), goal_id, max(5, est_minutes), priority, now),
            )
            row = conn.execute("SELECT * FROM free_time_activities WHERE id = ?", (cur.lastrowid,)).fetchone()
        self._emit_updated()
        return dict(row)

    def delete_free_activity(self, activity_id: int) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("UPDATE free_time_activities SET is_active = 0 WHERE id = ?", (activity_id,))
            changed = cur.rowcount > 0
        self._emit_updated()
        return changed

    def parse_spoken_goals(self, transcript: str, apply_immediately: bool = False) -> dict[str, Any]:
        """Parse Vietnamese spoken goals/routines/free-time updates and optionally persist immediately."""
        text = (transcript or "").strip()
        if not text:
            raise ValueError("Nội dung giọng nói đang trống.")

        clauses = [c.strip() for c in re.split(r"[,;\n]+|\b(?:và|rồi|sau đó)\b", text, flags=re.I) if c.strip()]
        range_pat = re.compile(
            r"(?:từ\s+)?(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?\s*"
            r"(?:đến|tới|-|–)\s*(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?",
            re.I,
        )

        parsed_goals: list[dict[str, Any]] = []
        parsed_routines: list[dict[str, Any]] = []
        parsed_free: list[dict[str, Any]] = []

        for cl in clauses:
            low = cl.lower()
            m_range = range_pat.search(cl)
            if m_range:
                p1 = m_range.group(3) or m_range.group(6) or ""
                p2 = m_range.group(6) or m_range.group(3) or ""
                s_t = _norm_hhmm(m_range.group(1), m_range.group(2), p1)
                e_t = _norm_hhmm(m_range.group(4), m_range.group(5), p2)
                if e_t <= s_t and int(m_range.group(4)) < 12 and not m_range.group(6):
                    e_t = _norm_hhmm(m_range.group(4), m_range.group(5), "chiều")
                title = (cl[: m_range.start()] + " " + cl[m_range.end() :]).strip(" ,.;:-")
                title = re.sub(r"^(?:lịch cố định|khung giờ cố định|cố định)\s*(?:là|:)?\s*", "", title, flags=re.I).strip()
                parsed_routines.append(
                    {
                        "title": (title or cl)[:120],
                        "start_time": s_t,
                        "end_time": e_t,
                        "days_of_week": "daily",
                        "category": "routine",
                    }
                )
            elif any(k in low for k in ("rảnh", "lúc rảnh", "thời gian rảnh", "khi rảnh")):
                title = re.sub(
                    r"^(?:khi|lúc|nếu có)?\s*(?:thời gian)?\s*rảnh\s*(?:thì|sẽ|muốn|làm)?\s*",
                    "",
                    cl,
                    flags=re.I,
                ).strip(" ,.;:-")
                if title:
                    parsed_free.append({"title": title[0].upper() + title[1:], "est_minutes": 30, "priority": 3})
            else:
                prio = 4 if any(k in low for k in ("ưu tiên cao", "quan trọng nhất", "hàng đầu", "mức 4")) else 3
                title = re.sub(
                    r"^(?:mục tiêu(?:\s+ưu tiên|\s+hiện tại)?\s*(?:là|:)?|tôi muốn|cần)\s*",
                    "",
                    cl,
                    flags=re.I,
                ).strip(" ,.;:-")
                if title:
                    parsed_goals.append(
                        {"title": title[0].upper() + title[1:], "priority": prio, "keywords": "", "description": ""}
                    )

        if apply_immediately:
            for g in parsed_goals:
                self.add_goal(title=g["title"], priority=g["priority"], keywords=g["keywords"])
            for r in parsed_routines:
                self.add_routine(**r)
            for f in parsed_free:
                self.add_free_activity(title=f["title"], est_minutes=f["est_minutes"], priority=f["priority"])

        return {
            "goals": parsed_goals,
            "fixed_routines": parsed_routines,
            "free_time_activities": parsed_free,
            "applied": apply_immediately,
        }
