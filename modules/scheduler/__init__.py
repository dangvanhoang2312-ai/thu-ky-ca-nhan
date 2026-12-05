"""Scheduler module: timeline construction, conflict detection, Next Action, and free-slot optimization."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.scheduler.engine import SchedulerService
from modules.scheduler.router import create_scheduler_router


class SchedulerModule(BaseModule):
    name = "scheduler"
    version = "1.0.0"
    description = "Bộ lập lịch thông minh, dựng Timeline trong ngày, phát hiện xung đột và tính Next Action."

    def __init__(self) -> None:
        self.service: SchedulerService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = SchedulerService(ctx.db, ctx)
        ctx.register_service("scheduler", self.service)
        self._router = create_scheduler_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
