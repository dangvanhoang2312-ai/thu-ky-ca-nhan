"""FastAPI routes for hierarchical Plans (Year -> Month -> Week -> Action Steps) & 4-way sync."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.plans.service import PlanService


class PlanNodeCreatePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    scope: str = Field(default="week", pattern=r"^(day|week|month|year)$")
    parent_id: int | None = None
    description: str = Field(default="", max_length=500)
    priority: int = Field(default=3, ge=1, le=5)
    period_label: str = Field(default="", max_length=40)
    source_note_id: int | None = None


class PlanNodeUpdatePayload(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    scope: str | None = Field(default=None, pattern=r"^(day|week|month|year)$")
    parent_id: int | None = None
    description: str | None = Field(default=None, max_length=500)
    priority: int | None = Field(default=None, ge=1, le=5)
    period_label: str | None = Field(default=None, max_length=40)


class PlanStepCreatePayload(BaseModel):
    goal_id: int
    title: str = Field(..., min_length=1, max_length=200)
    target_date: str = Field(default="", max_length=10)
    start_time: str | None = Field(default=None, max_length=5)
    end_time: str | None = Field(default=None, max_length=5)
    duration_minutes: int = Field(default=60, ge=5, le=720)
    push_to_schedule: bool = False
    source_note_id: int | None = None


class PlanStepUpdatePayload(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    target_date: str | None = Field(default=None, max_length=10)
    start_time: str | None = Field(default=None, max_length=5)
    end_time: str | None = Field(default=None, max_length=5)
    duration_minutes: int | None = Field(default=None, ge=5, le=720)
    status: str | None = Field(default=None, pattern=r"^(pending|done)$")


class PlanStepPushPayload(BaseModel):
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str | None = Field(default=None, max_length=5)
    end_time: str | None = Field(default=None, max_length=5)


class PlanFromNotePayload(BaseModel):
    note_id: int | None = None
    content: str = Field(default="", max_length=3000)
    title: str | None = Field(default=None, max_length=200)
    scope: str | None = Field(default=None, pattern=r"^(day|week|month|year)$")
    parent_id: int | None = None
    steps: list[dict[str, Any]] | None = None
    push_timed_steps: bool = True


def create_plans_router(service: PlanService) -> APIRouter:
    router = APIRouter(prefix="/api/plans", tags=["plans"])

    @router.get("/tree")
    def get_tree() -> dict[str, Any]:
        return service.get_plan_tree()

    @router.post("/nodes")
    def create_node(payload: PlanNodeCreatePayload) -> dict[str, Any]:
        try:
            node = service.create_node(**payload.model_dump())
            return {"ok": True, "node": node}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/nodes/{node_id}")
    def update_node(node_id: int, payload: PlanNodeUpdatePayload) -> dict[str, Any]:
        updated = service.update_node(node_id, payload.model_dump(exclude_none=True))
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy kế hoạch.")
        return {"ok": True, "node": updated}

    @router.delete("/nodes/{node_id}")
    def delete_node(node_id: int) -> dict[str, Any]:
        if not service.delete_node(node_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy kế hoạch.")
        return {"ok": True}

    @router.post("/steps")
    def add_step(payload: PlanStepCreatePayload) -> dict[str, Any]:
        try:
            step = service.add_step(**payload.model_dump())
            return {"ok": True, "step": step}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/steps/{step_id}")
    def update_step(step_id: int, payload: PlanStepUpdatePayload) -> dict[str, Any]:
        updated = service.update_step(step_id, payload.model_dump(exclude_none=True))
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy bước hành động.")
        return {"ok": True, "step": updated}

    @router.post("/steps/{step_id}/push-schedule")
    def push_step(step_id: int, payload: PlanStepPushPayload | None = None) -> dict[str, Any]:
        try:
            p = payload.model_dump(exclude_none=True) if payload else {}
            step = service.push_step_to_schedule(step_id, **p)
            return {"ok": True, "step": step}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/steps/{step_id}")
    def delete_step(step_id: int) -> dict[str, Any]:
        if not service.delete_step(step_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy bước hành động.")
        return {"ok": True}

    @router.post("/from-note")
    def from_note(payload: PlanFromNotePayload) -> dict[str, Any]:
        try:
            return service.create_plan_from_note(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
