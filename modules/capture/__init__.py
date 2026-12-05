"""Portal HTML/Text drop, Clipboard Image OCR & Condensed Notes module."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.capture.analyzer import CaptureService
from modules.capture.gemini_client import GeminiConfigStore, GeminiVisionAnalyzer
from modules.capture.router import create_capture_router


class CaptureModule(BaseModule):
    name = "capture"
    version = "1.1.0"
    description = "Phân tích ảnh dán Ctrl+V tức thời trên RAM/tệp tạm, không giữ ảnh gốc & cô đặc Ghi chú."

    def __init__(
        self,
        enable_desktop_hotkey: bool = False,
        on_open_dashboard: Any = None,
    ) -> None:
        self.enable_desktop_hotkey = enable_desktop_hotkey
        self.on_open_dashboard = on_open_dashboard
        self.service: CaptureService | None = None
        self.gemini_store: GeminiConfigStore | None = None
        self.gemini_analyzer: GeminiVisionAnalyzer | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.gemini_store = GeminiConfigStore(ctx.config.gemini_secret_path)
        self.gemini_analyzer = GeminiVisionAnalyzer(self.gemini_store)
        self.service = CaptureService(ctx, gemini_analyzer=self.gemini_analyzer)
        ctx.register_service("capture", self.service)
        ctx.register_service("gemini_store", self.gemini_store)
        ctx.register_service("gemini_analyzer", self.gemini_analyzer)
        self._router = create_capture_router(
            service=self.service,
            captures_dir=ctx.config.captures_dir,
            trigger_fn=None,
            gemini_store=self.gemini_store,
            gemini_analyzer=self.gemini_analyzer,
        )

    def get_router(self) -> APIRouter | None:
        return self._router

    def stop_background(self) -> None:
        return None

    def health(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "status": "ok",
            "ephemeral_images": True,
        }
