"""FastAPI routes for Timeline, Next Action, and Schedule CRUD."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from modules.scheduler.engine import FixedConflictError, SchedulerService


class ScheduleCreatePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    target_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    duration_minutes: int = Field(default=60, ge=5, le=720)
    item_type: str = "task"
    priority: int = Field(default=3, ge=1, le=5)
    source: str = "manual"
    goal_id: int | None = None
    location: str = ""
    notes: str = ""


class ScheduleUpdatePayload(BaseModel):
    title: str | None = None
    item_type: str | None = None
    target_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=720)
    priority: int | None = Field(default=None, ge=1, le=5)
    status: str | None = None
    location: str | None = None
    notes: str | None = None
    goal_id: int | None = None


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
            return service.add_item(**payload.model_dump(), skip_if_duplicate=False)
        except FixedConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": str(exc), "conflict": exc.conflict, "suggested_slot": exc.suggested_slot},
            ) from exc

    @router.patch("/items/{item_id}")
    def update_item(item_id: int, payload: ScheduleUpdatePayload) -> dict[str, Any]:
        try:
            updated = service.update_item(item_id, payload.model_dump(exclude_none=True))
        except FixedConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": str(exc), "conflict": exc.conflict, "suggested_slot": exc.suggested_slot},
            ) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy mục lịch trình.")
        return updated

    @router.delete("/items/{item_id}")
    def delete_item(item_id: int) -> dict[str, Any]:
        if not service.delete_item(item_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy mục lịch trình.")
        return {"ok": True}

    return router
