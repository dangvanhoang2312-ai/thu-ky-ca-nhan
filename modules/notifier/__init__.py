"""Notifier module: System Tray icon and Windows Toast Notification scheduler."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.notifier.service import NotifierService, create_notifier_router
from modules.notifier.tray import SystemTrayController


class NotifierModule(BaseModule):
    name = "notifier"
    version = "1.0.0"
    description = "Chạy ngầm System Tray và gửi Windows Toast Notification nhắc việc & gợi ý giờ trống."

    def __init__(
        self,
        enable_tray: bool = True,
        send_os_toast: bool = True,
        on_open_dashboard: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self.enable_tray = enable_tray
        self.send_os_toast = send_os_toast
        self.on_open_dashboard = on_open_dashboard
        self.on_quit = on_quit
        self.service: NotifierService | None = None
        self.tray: SystemTrayController | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = NotifierService(ctx, send_os_toast=self.send_os_toast)
        ctx.register_service("notifier", self.service)
        self._router = create_notifier_router(self.service)

        desktop_cap = ctx.get_service("desktop_capture")
        capture_cb = (
            desktop_cap.trigger_region_capture
            if (desktop_cap and getattr(desktop_cap, "hotkey_active", False))
            else None
        )

        self.tray = SystemTrayController(
            app_name=ctx.config.app_name,
            dashboard_url_provider=lambda: f"http://{ctx.config.host}:{ctx.config.port}/",
            on_open_dashboard=self.on_open_dashboard,
            on_capture_region=capture_cb,
            on_show_next_action=self.service.notify_next_action_now,
            on_quit=self.on_quit,
        )

    def get_router(self) -> APIRouter | None:
        return self._router

    def start_background(self) -> None:
        if self.service is not None:
            self.service.start_loop()
        if self.enable_tray and self.tray is not None:
            self.tray.start()

    def stop_background(self) -> None:
        if self.service is not None:
            self.service.stop_loop()
        if self.tray is not None:
            self.tray.stop()

    def health(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "status": "ok",
            "tray_running": bool(self.tray and self.tray.running),
        }
