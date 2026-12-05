"""Smart Region Capture module: Ctrl+Shift+S, Portal HTML/Text drop, OCR & Auto-Inference."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.capture.analyzer import CaptureService
from modules.capture.desktop_capture import DesktopCaptureManager
from modules.capture.gemini_client import GeminiConfigStore, GeminiVisionAnalyzer
from modules.capture.router import create_capture_router


class CaptureModule(BaseModule):
    name = "capture"
    version = "1.0.0"
    description = "Phím tắt Ctrl+Shift+S chụp vùng màn hình, kéo-thả ảnh/HTML portal và tự suy luận ngữ cảnh."

    def __init__(
        self,
        enable_desktop_hotkey: bool = True,
        on_open_dashboard: Any = None,
    ) -> None:
        self.enable_desktop_hotkey = enable_desktop_hotkey
        self.on_open_dashboard = on_open_dashboard
        self.service: CaptureService | None = None
        self.gemini_store: GeminiConfigStore | None = None
        self.gemini_analyzer: GeminiVisionAnalyzer | None = None
        self.desktop: DesktopCaptureManager | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.gemini_store = GeminiConfigStore(ctx.config.gemini_secret_path)
        self.gemini_analyzer = GeminiVisionAnalyzer(self.gemini_store)
        self.service = CaptureService(ctx, gemini_analyzer=self.gemini_analyzer)
        ctx.register_service("capture", self.service)
        ctx.register_service("gemini_store", self.gemini_store)
        ctx.register_service("gemini_analyzer", self.gemini_analyzer)

        def _url_provider() -> str:
            return f"http://{ctx.config.host}:{ctx.config.port}/"

        self.desktop = DesktopCaptureManager(
            capture_service=self.service,
            captures_dir=ctx.config.captures_dir,
            dashboard_url_provider=_url_provider,
            on_open_dashboard=self.on_open_dashboard,
        )
        ctx.register_service("desktop_capture", self.desktop)
        self._router = create_capture_router(
            service=self.service,
            captures_dir=ctx.config.captures_dir,
            trigger_fn=self.desktop.trigger_region_capture,
            gemini_store=self.gemini_store,
            gemini_analyzer=self.gemini_analyzer,
        )

    def get_router(self) -> APIRouter | None:
        return self._router

    def start_background(self) -> None:
        if self.enable_desktop_hotkey and self.desktop is not None:
            self.desktop.start()

    def stop_background(self) -> None:
        if self.desktop is not None:
            self.desktop.stop()

    def health(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "status": "ok",
            "hotkey_active": bool(self.desktop and self.desktop.hotkey_active),
        }
