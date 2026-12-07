"""Proactive Assistant Module (Dynamic Flow, Idle Recovery, Plan vs Actual, Task Prompts & Self-Q&A)."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.proactive.router import create_proactive_router
from modules.proactive.service import ProactiveService


class ProactiveModule(BaseModule):
    name = "proactive"
    version = "1.0.0"
    description = "Trợ lý chủ động theo nhịp Flow, tách Plan/Actual, nhắc tổng kết & hỏi đáp cá nhân."

    def __init__(self, send_os_toast: bool = True) -> None:
        self.send_os_toast = send_os_toast
        self.service: ProactiveService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = ProactiveService(ctx, send_os_toast=self.send_os_toast)
        ctx.register_service("proactive", self.service)
        self._router = create_proactive_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
