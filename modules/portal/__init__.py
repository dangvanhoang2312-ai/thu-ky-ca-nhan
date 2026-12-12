"""School Portal Sync module (`modules/portal/`)."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.portal.router import create_portal_router
from modules.portal.service import PortalService


class PortalModule(BaseModule):
    name = "portal"
    version = "1.0.0"
    description = "Đồng bộ trực tiếp Portal trường qua pywebview (đăng nhập tay qua CAPTCHA, quét DOM & chống trùng 100%)."

    def __init__(
        self,
        on_open_portal_window: Callable[[str], bool] | None = None,
        is_portal_window_open: Callable[[], bool] | None = None,
        on_scan_open_portal_window: Callable[[], dict] | None = None,
    ) -> None:
        self.on_open_portal_window = on_open_portal_window
        self.is_portal_window_open = is_portal_window_open
        self.on_scan_open_portal_window = on_scan_open_portal_window
        self.service: PortalService | None = None

    def on_register(self, app_context: AppContext) -> None:
        self.service = PortalService(
            app_context,
            on_open_portal_window=self.on_open_portal_window,
            is_portal_window_open=self.is_portal_window_open,
            on_scan_open_portal_window=self.on_scan_open_portal_window,
        )
        app_context.register_service(self.name, self.service)

    def get_router(self) -> APIRouter | None:
        if self.service is None:
            return None
        return create_portal_router(self.service)
