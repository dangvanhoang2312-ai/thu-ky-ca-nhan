"""FastAPI routes for Voice-to-Plan."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.voice.parser import VoicePlannerService


class VoiceTranscriptPayload(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=4000)
    target_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class VoiceApplyItem(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    target_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int = 60
    item_type: str = "voice_plan"
    priority: int = 3
    goal_id: int | None = None
    notes: str = ""


class VoiceApplyPayload(BaseModel):
    items: list[VoiceApplyItem] = Field(..., min_length=1)


def create_voice_router(service: VoicePlannerService) -> APIRouter:
    router = APIRouter(prefix="/api/voice", tags=["voice"])

    @router.post("/plan")
    def generate_plan(payload: VoiceTranscriptPayload) -> dict[str, Any]:
        result = service.plan_from_transcript(
            transcript=payload.transcript,
            target_date=payload.target_date,
        )
        if result.get("error"):
            raise HTTPException(status_code=400, detail=result["error"])
        return result

    @router.post("/apply")
    def apply_plan(payload: VoiceApplyPayload) -> dict[str, Any]:
        return service.apply_plan([item.model_dump() for item in payload.items])

    return router
