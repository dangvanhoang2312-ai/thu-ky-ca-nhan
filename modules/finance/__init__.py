"""Finance module registration (100% SQLite wallets, VN stocks, debts, 3-bucket cashflow & budgets)."""

from __future__ import annotations

from fastapi import APIRouter

from core.plugin_manager import AppContext, BaseModule
from modules.finance.router import create_finance_router
from modules.finance.service import FinanceService


class FinanceModule(BaseModule):
    """Registers personal finance tracking endpoints and service."""

    name = "finance"
    version = "1.0.0"
    description = "Quản lý Ví, Tài sản, Cổ phiếu VN, Sổ Nợ, Dòng tiền 3 giỏ & Ngân sách trần"

    def __init__(self) -> None:
        self.service: FinanceService | None = None
        self._router: APIRouter | None = None

    def on_register(self, app_context: AppContext) -> None:
        self.service = FinanceService(app_context)
        app_context.register_service("finance", self.service)
        self._router = create_finance_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
