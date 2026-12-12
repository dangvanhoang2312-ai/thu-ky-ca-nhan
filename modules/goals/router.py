"""FastAPI routes for Current Goals & Onboarding."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from modules.goals.service import GoalsService


class GoalPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    priority: int = Field(default=3, ge=1, le=5)
    keywords: str = ""
    scope: str = Field(default="day", pattern=r"^(day|week|month|year)$")
    est_minutes: int = Field(default=60, ge=5, le=1440)


class GoalUpdatePayload(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    priority: int | None = Field(default=None, ge=1, le=5)
    scope: str | None = Field(default=None, pattern=r"^(day|week|month|year)$")
    est_minutes: int | None = Field(default=None, ge=5, le=1440)


class RoutinePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    days_of_week: str = "daily"
    category: str = "routine"


class FreeActivityPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    est_minutes: int = Field(default=30, ge=5, le=480)
    priority: int = Field(default=3, ge=1, le=5)
    goal_id: int | None = None
    goal_title: str | None = None


class OnboardingBundlePayload(BaseModel):
    goals: list[GoalPayload] = Field(default_factory=list)
    fixed_routines: list[RoutinePayload] = Field(default_factory=list)
    free_time_activities: list[FreeActivityPayload] = Field(default_factory=list)
    replace_existing: bool = True


class VoiceGoalsPayload(BaseModel):
    transcript: str = Field(..., min_length=2, max_length=2000)
    apply_immediately: bool = False


def create_goals_router(service: GoalsService) -> APIRouter:
    router = APIRouter(prefix="/api/goals", tags=["goals"])

    @router.get("/context")
    def get_context(scope: str | None = Query(default=None, pattern=r"^(day|week|month|year)$")) -> dict[str, Any]:
        return service.get_current_context(scope=scope)

    @router.post("/onboarding")
    def save_onboarding(payload: OnboardingBundlePayload) -> dict[str, Any]:
        if not payload.goals:
            raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất 1 mục tiêu hiện tại.")
        return service.save_onboarding_bundle(
            goals=[g.model_dump() for g in payload.goals],
            routines=[r.model_dump() for r in payload.fixed_routines],
            free_activities=[a.model_dump() for a in payload.free_time_activities],
            replace_existing=payload.replace_existing,
        )

    @router.post("/voice-update")
    def voice_update_goals(payload: VoiceGoalsPayload) -> dict[str, Any]:
        try:
            return service.parse_spoken_goals(
                transcript=payload.transcript,
                apply_immediately=payload.apply_immediately,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/items")
    def add_goal(payload: GoalPayload) -> dict[str, Any]:
        return service.add_goal(
            title=payload.title,
            description=payload.description,
            priority=payload.priority,
            keywords=payload.keywords,
            scope=payload.scope,
            est_minutes=payload.est_minutes,
        )

    @router.patch("/items/{goal_id}")
    def update_goal(goal_id: int, payload: GoalUpdatePayload) -> dict[str, Any]:
        updated = service.update_goal(goal_id, payload.model_dump(exclude_none=True))
        if not updated:
            raise HTTPException(status_code=404, detail="Không tìm thấy mục tiêu.")
        return updated

    @router.delete("/items/{goal_id}")
    def delete_goal(goal_id: int) -> dict[str, Any]:
        if not service.delete_goal(goal_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy mục tiêu.")
        return {"ok": True}

    @router.post("/routines")
    def add_routine(payload: RoutinePayload) -> dict[str, Any]:
        return service.add_routine(**payload.model_dump())

    @router.delete("/routines/{routine_id}")
    def delete_routine(routine_id: int) -> dict[str, Any]:
        if not service.delete_routine(routine_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy khung giờ cố định.")
        return {"ok": True}

    @router.post("/free-activities")
    def add_free_activity(payload: FreeActivityPayload) -> dict[str, Any]:
        return service.add_free_activity(
            title=payload.title,
            est_minutes=payload.est_minutes,
            priority=payload.priority,
            goal_id=payload.goal_id,
        )

    @router.delete("/free-activities/{activity_id}")
    def delete_free_activity(activity_id: int) -> dict[str, Any]:
        if not service.delete_free_activity(activity_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy việc làm lúc rảnh.")
        return {"ok": True}

    return router
