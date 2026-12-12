"""FastAPI routes for Finance tab (wallets, VN stocks, debts, 3-bucket cashflow & parser)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from modules.finance.parser import parse_finance_transcript
from modules.finance.service import FinanceService


class AccountCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    account_group: str = Field(..., pattern=r"^(bank|cash|other_asset)$")
    asset_subtype: str = Field(default="general", pattern=r"^(general|stock_vn|bond|savings|other)$")
    balance: float = 0.0
    stock_symbol: str = Field(default="", max_length=10)
    quantity: float = 0.0
    cost_price: float = 0.0
    current_price: float = 0.0


class AccountPatchPayload(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    account_group: str | None = Field(default=None, pattern=r"^(bank|cash|other_asset)$")
    asset_subtype: str | None = Field(default=None, pattern=r"^(general|stock_vn|bond|savings|other)$")
    balance: float | None = None
    stock_symbol: str | None = Field(default=None, max_length=10)
    quantity: float | None = None
    cost_price: float | None = None
    current_price: float | None = None


class TransactionCreatePayload(BaseModel):
    tx_type: str = Field(
        ...,
        pattern=r"^(income|transfer|expense_consumption|expense_liability|expense_asset|borrow|lend|repay_borrow|collect_lend)$",
    )
    amount: float = Field(..., gt=0)
    account_id: int | None = None
    target_account_id: int | None = None
    debt_id: int | None = None
    counterparty: str = Field(default="", max_length=120)
    stock_quantity: float = 0.0
    stock_price: float = 0.0
    description: str = Field(default="", max_length=300)
    tx_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(default="manual", max_length=32)
    idempotency_key: str = Field(default="", max_length=64)
    prevent_duplicate: bool = False


class DebtSettlePayload(BaseModel):
    amount: float | None = Field(default=None, gt=0)
    account_id: int | None = None
    tx_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class FinanceParsePayload(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=4000)
    default_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class TransactionUpdatePayload(BaseModel):
    tx_type: str | None = Field(
        default=None,
        pattern=r"^(income|transfer|expense_consumption|expense_liability|expense_asset|borrow|lend|repay_borrow|collect_lend)$",
    )
    amount: float | None = Field(default=None, gt=0)
    account_id: int | None = None
    target_account_id: int | None = None
    counterparty: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    tx_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class FinancialReportGeneratePayload(BaseModel):
    period_type: str = Field(default="month", pattern=r"^(month|quarter)$")
    year: int | None = Field(default=None, ge=2000, le=2100)
    period_num: int | None = Field(default=None, ge=1, le=12)
    ref_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def create_finance_router(service: FinanceService) -> APIRouter:
    router = APIRouter(prefix="/api/finance", tags=["finance"])

    @router.get("/dashboard")
    def get_dashboard(
        scope: str = Query(default="month", pattern=r"^(day|week|month)$"),
        date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        return service.get_dashboard(scope=scope, target_date=date)

    @router.get("/accounts")
    def list_accounts() -> dict[str, Any]:
        return {"items": service.list_accounts()}

    @router.post("/accounts")
    def create_account(payload: AccountCreatePayload) -> dict[str, Any]:
        try:
            acc = service.create_account(**payload.model_dump())
            return {"ok": True, "account": acc}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/accounts/{account_id}")
    def patch_account(account_id: int, payload: AccountPatchPayload) -> dict[str, Any]:
        try:
            acc = service.update_account(account_id, payload.model_dump(exclude_none=True))
            return {"ok": True, "account": acc}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/accounts/{account_id}")
    def delete_account(account_id: int) -> dict[str, Any]:
        try:
            return service.delete_account(account_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/transactions")
    def list_transactions(
        scope: str = Query(default="month", pattern=r"^(day|week|month)$"),
        date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ) -> dict[str, Any]:
        dash = service.get_dashboard(scope=scope, target_date=date)
        return {"items": dash["transactions"], "period": dash["period"], "budgets": dash["budgets"]}

    @router.post("/transactions")
    def create_transaction(payload: TransactionCreatePayload) -> dict[str, Any]:
        try:
            return service.create_transaction(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/transactions/{tx_id}")
    def update_transaction(tx_id: int, payload: TransactionUpdatePayload) -> dict[str, Any]:
        try:
            return service.update_transaction(tx_id, payload.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/transactions/{tx_id}")
    def delete_transaction(tx_id: int) -> dict[str, Any]:
        try:
            return service.delete_transaction(tx_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/reports")
    def list_reports(
        period_type: str | None = Query(default=None, pattern=r"^(month|quarter)$"),
        limit: int = Query(default=24, ge=1, le=100),
    ) -> dict[str, Any]:
        return {"items": service.list_financial_reports(period_type=period_type, limit=limit)}

    @router.post("/reports/generate")
    def generate_report(payload: FinancialReportGeneratePayload) -> dict[str, Any]:
        rep = service.generate_financial_report(
            period_type=payload.period_type,
            year=payload.year,
            period_num=payload.period_num,
            ref_date=payload.ref_date,
        )
        return {"ok": True, "report": rep}

    @router.get("/debts")
    def list_debts() -> dict[str, Any]:
        return {"items": service.list_debts()}

    @router.post("/debts/{debt_id}/settle")
    def settle_debt(debt_id: int, payload: DebtSettlePayload) -> dict[str, Any]:
        try:
            return service.settle_debt(
                debt_id,
                amount=payload.amount,
                account_id=payload.account_id,
                tx_date=payload.tx_date,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/stocks/refresh")
    def refresh_stocks() -> dict[str, Any]:
        return service.refresh_stock_prices()

    @router.post("/parse")
    def parse_text(payload: FinanceParsePayload) -> dict[str, Any]:
        accounts = service.list_accounts()
        return parse_finance_transcript(
            payload.transcript,
            accounts=accounts,
            default_date=payload.default_date,
        )

    return router
