"""FastAPI routes for Voice-to-Plan & RAM-only audio transcription."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from modules.voice.parser import VoicePlannerService, classify_user_intent


class IntentClassifyPayload(BaseModel):
    transcript: str = Field(default="", max_length=4000)
    has_image: bool = False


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

    @router.post("/classify-intent")
    def classify_intent(payload: IntentClassifyPayload) -> dict[str, Any]:
        return classify_user_intent(payload.transcript, has_image=payload.has_image)

    @router.post("/transcribe-ram")
    async def transcribe_ram_only(
        request: Request,
        mode: str = Query(default="plan", pattern=r"^(auto|plan|text)$"),
        has_image: bool = Query(default=False),
        target_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        """Read raw audio bytes strictly in RAM, transcribe to text, and never persist audio to disk."""
        raw_bytes = await request.body()
        mime_type = request.headers.get("content-type", "audio/wav").split(";")[0].strip() or "audio/wav"
        try:
            transcript = service.transcribe_audio_in_ram(raw_bytes, mime_type=mime_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            raw_bytes = b""

        if mode == "text":
            return {"transcript": transcript}

        if mode == "auto":
            intent_info = classify_user_intent(transcript, has_image=has_image)
            if not (intent_info["intent"] == "schedule" and intent_info["confident"]):
                return {**intent_info, "transcript": transcript}

        plan = service.plan_from_transcript(transcript=transcript, target_date=target_date)
        if plan.get("error"):
            raise HTTPException(status_code=400, detail=plan["error"])
        applied = service.apply_plan(plan["proposed_items"]) if plan.get("proposed_items") else {"saved_count": 0, "saved_items": []}
        return {
            "intent": "schedule",
            "confident": True,
            "transcript": transcript,
            "plan": plan,
            "applied": applied,
        }

    return router
