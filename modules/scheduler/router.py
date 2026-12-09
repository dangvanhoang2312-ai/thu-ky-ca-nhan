"""FastAPI routes for Timeline, Next Action, and Schedule CRUD."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from modules.scheduler.engine import DateLockedError, FixedConflictError, SchedulerService


class ScheduleCreatePayload(BaseModel):
    title: str = Field(default="", max_length=250)
    target_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
    duration_minutes: int = Field(default=60, ge=5, le=1440)
    item_type: str = "task"
    priority: int = Field(default=3, ge=1, le=5)
    source: str = "manual"
    goal_id: int | None = None
    location: str = ""
    notes: str = ""
    time_category: str = ""
    allow_routine_override: bool = True
    auto_resolve_conflicts: bool = True


class ScheduleUpdatePayload(BaseModel):
    title: str | None = None
    item_type: str | None = None
    target_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    priority: int | None = Field(default=None, ge=1, le=5)
    status: str | None = None
    location: str | None = None
    notes: str | None = None
    goal_id: int | None = None
    time_category: str | None = None
    allow_routine_override: bool = True
    auto_resolve_conflicts: bool = True


class RoutineOverridePayload(BaseModel):
    override_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    routine_key: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=160)
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^(?:[01]\d:\d{2}|2[0-3]:\d{2}|24:00)$")
    category: str = "routine"


def create_scheduler_router(service: SchedulerService) -> APIRouter:
    router = APIRouter(prefix="/api/scheduler", tags=["scheduler"])

    @router.get("/timeline")
    def get_timeline(target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        return service.build_daily_timeline(target_date_str=target_date)

    @router.get("/period")
    def get_period_view(
        scope: str = Query(default="week", pattern=r"^(week|month|year)$"),
        target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        return service.build_period_view(scope=scope, target_date_str=target_date)

    @router.get("/items")
    def list_items(target_date: str | None = None, include_done: bool = True) -> list[dict[str, Any]]:
        return service.list_items(target_date=target_date, include_done=include_done)

    @router.post("/items")
    def create_item(payload: ScheduleCreatePayload) -> dict[str, Any]:
        try:
            data = payload.model_dump()
            allow_override = bool(data.pop("allow_routine_override", True))
            auto_resolve = bool(data.pop("auto_resolve_conflicts", True))
            return service.add_item(**data, skip_if_duplicate=False, allow_routine_override=allow_override, auto_resolve_conflicts=auto_resolve)
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FixedConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": str(exc), "conflict": exc.conflict, "suggested_slot": exc.suggested_slot, "can_override": True},
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/items/{item_id}")
    def update_item(item_id: int, payload: ScheduleUpdatePayload) -> dict[str, Any]:
        try:
            data = payload.model_dump(exclude_none=True)
            allow_override = bool(data.pop("allow_routine_override", True))
            auto_resolve = bool(data.pop("auto_resolve_conflicts", True))
            updated = service.update_item(item_id, data, allow_routine_override=allow_override, auto_resolve_conflicts=auto_resolve)
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FixedConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": str(exc), "conflict": exc.conflict, "suggested_slot": exc.suggested_slot, "can_override": True},
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy mục lịch trình.")
        return updated

    @router.post("/routine-override")
    def upsert_routine_override(payload: RoutineOverridePayload) -> dict[str, Any]:
        try:
            return service.save_routine_override(**payload.model_dump())
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.delete("/routine-override")
    def remove_routine_override(
        override_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
        routine_key: str = Query(..., min_length=1, max_length=64),
    ) -> dict[str, Any]:
        try:
            return {"ok": service.delete_routine_override(override_date=override_date, routine_key=routine_key)}
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.delete("/items/{item_id}")
    def delete_item(item_id: int) -> dict[str, Any]:
        try:
            if not service.delete_item(item_id):
                raise HTTPException(status_code=404, detail="Không tìm thấy mục lịch trình.")
            return {"ok": True}
        except DateLockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return router
