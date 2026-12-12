"""FastAPI routes for Proactive Flow Assistant, Windows Toast 3-button callbacks, Idle Gap Splitter & Moods."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from modules.proactive.service import ProactiveService
from modules.scheduler.engine import DateLockedError


class HeartbeatPayload(BaseModel):
    idle_seconds: float | None = Field(default=None, ge=0)


class StatusResponsePayload(BaseModel):
    category: str = Field(..., pattern=r"^(sleep|work|free)$")
    channel: str = Field(default="in_app", pattern=r"^(in_app|toast)$")
    ping_id: int | None = None
    note: str = Field(default="", max_length=240)


class GapSegmentItem(BaseModel):
    start_time: str = Field(..., pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(..., pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
    category: str = Field(..., pattern=r"^(sleep|work|free)$")
    note: str = Field(default="", max_length=200)


class ResolveGapPayload(BaseModel):
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    segments: list[GapSegmentItem] = Field(..., min_length=1)


class MarkIgnoredPayload(BaseModel):
    start_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")


class TaskCheckRespondPayload(BaseModel):
    task_id: int
    decision: str = Field(..., pattern=r"^(done|partial|not_done)$")
    completed_minutes: int | None = Field(default=None, ge=5, le=720)
    move_to_tomorrow: bool = False


class MoodPayload(BaseModel):
    mood_label: str = Field(default="", max_length=64)
    words: list[str] = Field(default_factory=list, max_length=2)
    intensity: str = Field(default="", max_length=24)
    note: str = Field(default="", max_length=300)
    score: int | None = Field(default=None, ge=1, le=5)


class PersonalQAPayload(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


class ActualLogCreatePayload(BaseModel):
    log_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(..., pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(..., pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
    category: str = Field(..., pattern=r"^(sleep|work|free)$")
    note: str = Field(default="", max_length=240)


class ActualLogUpdatePayload(BaseModel):
    start_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
    category: str | None = Field(default=None, pattern=r"^(sleep|work|free)$")
    note: str | None = Field(default=None, max_length=240)


class UndoBundlePayload(BaseModel):
    log_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    actual_rows: list[dict[str, Any]] = Field(default_factory=list)
    restore_schedule_items: list[dict[str, Any]] = Field(default_factory=list)
    delete_schedule_ids: list[int] = Field(default_factory=list)


class NapSuggestionRespondPayload(BaseModel):
    action: str = Field(..., pattern=r"^(accept|dismiss|reject|vut)$")
    duration_minutes: int = Field(default=45, ge=15, le=120)
    start_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ShutdownSleepRespondPayload(BaseModel):
    action: str = Field(..., pattern=r"^(confirm|adjust|dismiss)$")
    start_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ExpenseCheckinRespondPayload(BaseModel):
    decision: str = Field(default="submit", pattern=r"^(submit|no_spend|already_entered)$")
    text: str = Field(default="", max_length=2000)
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    channel: str = Field(default="in_app", pattern=r"^(in_app|toast)$")


def create_proactive_router(service: ProactiveService) -> APIRouter:
    router = APIRouter(prefix="/api/proactive", tags=["proactive"])

    @router.get("/cadence")
    def get_cadence() -> dict[str, Any]:
        return service.compute_cadence()

    @router.post("/heartbeat")
    def post_heartbeat(payload: HeartbeatPayload) -> dict[str, Any]:
        return service.heartbeat(idle_seconds=payload.idle_seconds)

    @router.get("/poll")
    def poll_prompt(
        idle_seconds: float | None = Query(default=None, ge=0),
        client_idle_seconds: float | None = Query(default=None, ge=0),
        force_status: bool = Query(default=False),
    ) -> dict[str, Any]:
        return service.poll_next_prompt(
            idle_seconds=idle_seconds,
            client_idle_seconds=client_idle_seconds,
            force_status=force_status,
        )

    @router.post("/respond")
    def respond_status(payload: StatusResponsePayload) -> dict[str, Any]:
        try:
            return service.respond_status_checkin(
                category=payload.category,
                channel=payload.channel,
                ping_id=payload.ping_id,
                note=payload.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.api_route("/toast-action", methods=["GET", "POST"])
    def toast_action_callback(
        category: str = Query(..., pattern=r"^(sleep|work|free)$"),
        channel: str = Query(default="toast"),
        ping_id: int | None = Query(default=None),
        silent: int = Query(default=0),
    ) -> Any:
        """Silent loopback callback invoked directly by the 3 Windows Toast buttons."""
        try:
            res = service.respond_status_checkin(
                category=category,
                channel=channel,
                ping_id=ping_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if silent == 1:
            app_title = service._addr()["app_title"]
            html = (
                "<!doctype html><html><head><meta charset='utf-8'><title>Đã cập nhật</title></head>"
                "<body style='background:#0f172a;color:#e2e8f0;font-family:Segoe UI,sans-serif;padding:16px;'>"
                f"<p>Đã ghi nhận trạng thái vào {app_title}.</p>"
                "<script>window.close();</script></body></html>"
            )
            return HTMLResponse(content=html, status_code=200)
        return JSONResponse(content=res, status_code=200)

    @router.post("/dispatch-toast")
    def trigger_toast_checkin(force: bool = Query(default=False)) -> dict[str, Any]:
        return service.dispatch_windows_toast_checkin(force=force)

    @router.post("/mark-ignored")
    def mark_ignored(payload: MarkIgnoredPayload) -> dict[str, Any]:
        return service.mark_ping_ignored(start_time=payload.start_time, end_time=payload.end_time)

    @router.post("/resolve-gap")
    def resolve_gap(payload: ResolveGapPayload) -> dict[str, Any]:
        return service.resolve_gap_segments(
            segments=[s.model_dump() for s in payload.segments],
            target_date=payload.target_date,
        )

    @router.post("/task-check")
    def task_check(payload: TaskCheckRespondPayload) -> dict[str, Any]:
        try:
            return service.respond_task_check(
                task_id=payload.task_id,
                decision=payload.decision,
                completed_minutes=payload.completed_minutes,
                move_to_tomorrow=payload.move_to_tomorrow,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/task-push-tomorrow/{task_id}")
    def push_tomorrow(task_id: int) -> dict[str, Any]:
        try:
            return service.push_task_to_tomorrow(task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/summary-reminder")
    def get_summary_reminder(consume: bool = Query(default=False)) -> dict[str, Any]:
        rem = service.check_summary_reminder(consume=consume)
        return {"reminder": rem}

    @router.get("/expense-reminder")
    def get_expense_reminder(consume: bool = Query(default=False)) -> dict[str, Any]:
        rem = service.check_evening_expense_reminder(consume=consume, channel="in_app")
        return {"reminder": rem}

    @router.post("/expense-checkin")
    def respond_expense_checkin(payload: ExpenseCheckinRespondPayload) -> dict[str, Any]:
        return service.respond_expense_checkin(
            decision=payload.decision,
            text=payload.text,
            target_date=payload.target_date,
            channel=payload.channel,
        )

    @router.get("/mood-catalog")
    def get_mood_catalog() -> dict[str, Any]:
        return service.get_mood_catalog()

    @router.post("/mood")
    def post_mood(payload: MoodPayload) -> dict[str, Any]:
        return service.record_mood(
            mood_label=payload.mood_label,
            words=payload.words,
            intensity=payload.intensity,
            note=payload.note,
            score=payload.score,
        )

    @router.get("/moods")
    def get_moods(
        start_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        end_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        limit: int = Query(default=30, ge=1, le=90),
    ) -> list[dict[str, Any]]:
        return service.list_moods(start_date=start_date, end_date=end_date, limit=limit)

    @router.post("/ask-self")
    def ask_self(payload: PersonalQAPayload) -> dict[str, Any]:
        return service.answer_personal_question(payload.question)

    @router.get("/wake-anchor")
    def get_wake_anchor() -> dict[str, Any]:
        return service.compute_tomorrow_wake_anchor()

    @router.post("/actual")
    def create_actual(payload: ActualLogCreatePayload) -> dict[str, Any]:
        try:
            return service.create_actual_log(
                log_date=payload.log_date,
                start_time=payload.start_time,
                end_time=payload.end_time,
                category=payload.category,
                note=payload.note,
            )
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/actual/{log_id}")
    def patch_actual(log_id: int, payload: ActualLogUpdatePayload) -> dict[str, Any]:
        try:
            return service.update_actual_log(
                log_id=log_id,
                start_time=payload.start_time,
                end_time=payload.end_time,
                category=payload.category,
                note=payload.note,
            )
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/actual/{log_id}")
    def remove_actual(log_id: int) -> dict[str, Any]:
        try:
            return service.delete_actual_log(log_id)
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/undo-bundle")
    def apply_undo_bundle(payload: UndoBundlePayload) -> dict[str, Any]:
        try:
            return service.restore_undo_bundle(
                log_date=payload.log_date,
                actual_rows=payload.actual_rows,
                restore_schedule_items=payload.restore_schedule_items,
                delete_schedule_ids=payload.delete_schedule_ids,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/nap-suggestion")
    def respond_nap(payload: NapSuggestionRespondPayload) -> dict[str, Any]:
        try:
            return service.respond_nap_suggestion(
                action=payload.action,
                duration_minutes=payload.duration_minutes,
                start_time=payload.start_time,
                target_date=payload.target_date,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/shutdown-sleep")
    def respond_shutdown_sleep(payload: ShutdownSleepRespondPayload) -> dict[str, Any]:
        try:
            return service.respond_shutdown_sleep(
                action=payload.action,
                start_time=payload.start_time,
                end_time=payload.end_time,
                target_date=payload.target_date,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
