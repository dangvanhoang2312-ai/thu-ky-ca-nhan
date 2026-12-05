"""Goals & Onboarding module: manages current goals, fixed routines, and free-time activities."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.goals.router import create_goals_router
from modules.goals.service import GoalsService


class GoalsModule(BaseModule):
    name = "goals"
    version = "1.0.0"
    description = "Quản lý tab Mục tiêu hiện tại, onboarding bắt buộc, khung giờ sinh hoạt cố định và việc lúc rảnh."

    def __init__(self) -> None:
        self.service: GoalsService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = GoalsService(ctx.db, ctx)
        ctx.register_service("goals", self.service)
        self._router = create_goals_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
