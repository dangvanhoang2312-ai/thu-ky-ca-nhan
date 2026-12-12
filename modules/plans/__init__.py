"""Hierarchical Plans Module (Year -> Month -> Week -> Action Steps) & 4-way sync."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.plans.router import create_plans_router
from modules.plans.service import PlanService


class PlansModule(BaseModule):
    name = "plans"
    version = "1.0.0"
    description = "Quản lý Kế hoạch phân cấp Năm -> Tháng -> Tuần -> Bước hành động & liên thông 4 chiều."

    def __init__(self) -> None:
        self.service: PlanService | None = None

    def on_register(self, app_context: AppContext) -> None:
        self.service = PlanService(app_context)
        app_context.register_service(self.name, self.service)

    def get_router(self) -> APIRouter | None:
        if self.service is None:
            return None
        return create_plans_router(self.service)
