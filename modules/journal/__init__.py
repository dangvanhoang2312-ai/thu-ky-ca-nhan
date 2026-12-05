"""Daily Progress Logging & End-of-Day Summary module (`modules/journal/`)."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from core.database import utc_now_iso
from core.plugin_manager import AppContext, BaseModule


class GenerateSummaryPayload(BaseModel):
    target_date: str | None = None


class JournalService:
    """Automatically records daily progress events and builds end-of-day summaries."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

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

    def generate_daily_summary(self, target_date: str | None = None) -> dict[str, Any]:
        """Aggregate completed tasks, pending tasks, duration, notes, captures, Q&As, and logs for a date."""
        resolved_date = target_date or date.today().isoformat()

        with self.ctx.db.session() as conn:
            schedule_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT * FROM schedule_items
                    WHERE target_date = ? AND status != 'cancelled'
                    ORDER BY COALESCE(start_time, '99:99') ASC, priority DESC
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
        total_completed_minutes = sum(int(t.get("duration_minutes") or 0) for t in completed_tasks)

        lines: list[str] = [f"Tổng kết ngày {resolved_date}"]
        lines.append(
            f"• Hoàn thành: {len(completed_tasks)} việc (~{total_completed_minutes} phút) | Còn dang dở: {len(pending_tasks)} việc"
        )

        if completed_tasks:
            lines.append("\nViệc đã hoàn thành:")
            for t in completed_tasks:
                win = f"{t['start_time']}–{t['end_time']}" if t.get("start_time") else f"~{t.get('duration_minutes', 60)}p"
                lines.append(f"  ✓ {t['title']} ({win})")

        if pending_tasks:
            lines.append("\nViệc còn dang dở / cần tiếp tục:")
            for t in pending_tasks:
                win = f"{t['start_time']}–{t['end_time']}" if t.get("start_time") else "Linh hoạt"
                lines.append(f"  • [Ưu tiên mức {min(4, max(1, int(t['priority'])))}] {t['title']} ({win})")

        if qa_rows:
            lines.append(f"\nCâu hỏi đã giải đáp ({len(qa_rows)}):")
            for q in qa_rows[:5]:
                lines.append(f"  • [{q['category_name']}] {q['question']}")

        if notes_rows:
            lines.append(f"\nGhi chú nổi bật ({len(notes_rows)}):")
            for n in notes_rows[:5]:
                lines.append(f"  • {n['title']}: {(n.get('summary') or '')[:120]}")

        if not completed_tasks and not pending_tasks and not qa_rows and not notes_rows:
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
                }
                for t in completed_tasks
            ],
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
            "captures_count": len(capture_rows),
            "activity_count": len(activity_rows),
            "total_completed_minutes": total_completed_minutes,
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
