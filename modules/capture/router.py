"""FastAPI routes for Smart Region Capture, Portal HTML/Text drop, and Notes."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from modules.capture.analyzer import CaptureService
from modules.capture.gemini_client import (
    RECOMMENDED_GEMINI_MODELS,
    GeminiConfigStore,
    GeminiVisionAnalyzer,
    discover_available_models,
)


class GeminiConfigPayload(BaseModel):
    api_key: str | None = Field(default=None, max_length=256)
    model: str | None = Field(default=None, max_length=100)
    enabled: bool | None = None


class TextCapturePayload(BaseModel):
    raw_text: str = Field(..., min_length=1, max_length=100000)
    input_type: str = "text"
    user_prompt: str = ""


class ConfirmCapturePayload(BaseModel):
    action: str = Field(..., pattern=r"^(save_schedule|save_note|dismiss)$")
    selected_indices: list[int] | None = None
    custom_title: str | None = None


class NoteCreatePayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    content: str = Field(..., min_length=1)
    summary: str = ""
    tags: str = ""


def create_capture_router(
    service: CaptureService,
    captures_dir: Path,
    trigger_fn=None,
    gemini_store: GeminiConfigStore | None = None,
    gemini_analyzer: GeminiVisionAnalyzer | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/capture", tags=["capture"])

    @router.get("/gemini-models")
    def list_gemini_models() -> dict[str, Any]:
        models = list(RECOMMENDED_GEMINI_MODELS)
        if gemini_store is not None:
            cfg = gemini_store.load()
            if cfg.get("api_key"):
                discovered = discover_available_models(cfg["api_key"])
                for m in discovered:
                    if m not in models:
                        models.append(m)
        return {"models": models}

    @router.get("/gemini-config")
    def get_gemini_config() -> dict[str, Any]:
        if gemini_store is None:
            return {"configured": False, "enabled": False, "model": "", "masked_key": "", "secret_file": ""}
        return gemini_store.get_public_status()

    @router.post("/gemini-config")
    def save_gemini_config(payload: GeminiConfigPayload) -> dict[str, Any]:
        if gemini_store is None:
            raise HTTPException(status_code=503, detail="Gemini config store chưa được khởi tạo.")
        return gemini_store.save(
            api_key=payload.api_key,
            model=payload.model,
            enabled=payload.enabled,
        )

    @router.delete("/gemini-config")
    def clear_gemini_config() -> dict[str, Any]:
        if gemini_store is None:
            raise HTTPException(status_code=503, detail="Gemini config store chưa được khởi tạo.")
        return gemini_store.clear()

    @router.post("/gemini-test")
    def test_gemini_connection() -> dict[str, Any]:
        if gemini_analyzer is None:
            raise HTTPException(status_code=503, detail="Gemini analyzer chưa sẵn sàng.")
        try:
            return gemini_analyzer.test_connection()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/upload")
    async def upload_capture(
        file: UploadFile = File(...),
        user_prompt: str = Form(default=""),
    ) -> dict[str, Any]:
        captures_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file.filename or "upload.png").suffix.lower() or ".bin"
        allowed_exts = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".html", ".htm", ".txt", ".md", ".csv"}
        if suffix not in allowed_exts:
            raise HTTPException(status_code=400, detail=f"Định dạng tệp '{suffix}' chưa được hỗ trợ.")

        safe_name = f"drop_{uuid.uuid4().hex[:12]}{suffix}"
        dest = captures_dir / safe_name
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Tệp tải lên đang rỗng.")
        dest.write_bytes(content)

        input_type = "html" if suffix in (".html", ".htm") else ("text_file" if suffix in (".txt", ".md", ".csv") else "image_drop")
        return service.process_input(input_type=input_type, file_path=dest, user_prompt=user_prompt)

    @router.post("/text")
    def submit_text(payload: TextCapturePayload) -> dict[str, Any]:
        return service.process_input(
            input_type=payload.input_type,
            raw_text=payload.raw_text,
            user_prompt=payload.user_prompt,
        )

    @router.post("/trigger-region")
    def trigger_region() -> dict[str, Any]:
        if trigger_fn is None:
            raise HTTPException(status_code=503, detail="Chức năng chụp vùng màn hình chưa sẵn sàng.")
        trigger_fn()
        return {"ok": True, "message": "Đang mở lớp phủ chọn vùng màn hình..."}

    @router.get("/recent")
    def get_recent(limit: int = 10) -> list[dict[str, Any]]:
        return service.list_recent_captures(limit=limit)

    @router.post("/{capture_id}/confirm")
    def confirm_capture(capture_id: int, payload: ConfirmCapturePayload) -> dict[str, Any]:
        try:
            return service.confirm_capture(
                capture_id=capture_id,
                action=payload.action,
                selected_indices=payload.selected_indices,
                custom_title=payload.custom_title,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/notes")
    def list_notes() -> list[dict[str, Any]]:
        return service.list_notes()

    @router.post("/notes")
    def create_note(payload: NoteCreatePayload) -> dict[str, Any]:
        return service.create_note(**payload.model_dump())

    @router.delete("/notes/{note_id}")
    def delete_note(note_id: int) -> dict[str, Any]:
        if not service.delete_note(note_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy ghi chú.")
        return {"ok": True}

    return router
