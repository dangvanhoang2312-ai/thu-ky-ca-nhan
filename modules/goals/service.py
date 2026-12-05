"""Business logic for Current Goals, Fixed Routines, Free-Time Activities, and Onboarding."""

from __future__ import annotations

from typing import Any

from core.database import DatabaseManager, utc_now_iso
from core.plugin_manager import AppContext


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

    def get_current_context(self) -> dict[str, Any]:
        """Return ONLY currently active goals, routines, and free-time activities."""
        with self.db.session() as conn:
            goals = self.db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM goals WHERE is_active = 1 ORDER BY priority DESC, id ASC"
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
        return {
            "onboarding_completed": self.is_onboarding_completed(),
            "goals": goals,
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
                cur = conn.execute(
                    """
                    INSERT INTO goals(title, description, priority, keywords, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        title,
                        str(g.get("description", "")).strip(),
                        int(g.get("priority", 3)),
                        str(g.get("keywords", "")).strip(),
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
    def add_goal(self, title: str, description: str = "", priority: int = 3, keywords: str = "") -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO goals(title, description, priority, keywords, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (title.strip(), description.strip(), priority, keywords.strip(), now, now),
            )
            row = conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone()
        self.db.set_setting("onboarding_completed", "1")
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
