"""Core SQLite finance service: accounts, VN stocks, debts, 3-bucket cashflow, budgets & NAV."""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import PreferencesManager
from modules.finance.stock_api import fetch_vn_stock_price

ACCOUNT_GROUPS = ("bank", "cash", "other_asset")
ASSET_SUBTYPES = ("general", "stock_vn", "bond", "savings", "other")
TX_TYPES = (
    "income",
    "transfer",
    "expense_consumption",
    "expense_liability",
    "expense_asset",
    "borrow",
    "lend",
    "repay_borrow",
    "collect_lend",
)
EXPENSE_BUCKETS = ("expense_consumption", "expense_liability", "expense_asset")
TX_LABELS = {
    "income": "Thu nhập",
    "transfer": "Chuyển khoản nội bộ",
    "expense_consumption": "Chi tiêu dùng",
    "expense_liability": "Chi tiêu sản",
    "expense_asset": "Chi mua tài sản",
    "borrow": "Đi vay",
    "lend": "Cho vay",
    "repay_borrow": "Trả nợ vay",
    "collect_lend": "Thu nợ cho vay",
}


def format_vnd_compact(amount: float) -> str:
    """Format VND integer/float using dot thousands separator (e.g. 45.000đ)."""
    val = round(float(amount or 0.0))
    sign = "-" if val < 0 else ""
    return f"{sign}{abs(val):,}".replace(",", ".") + "đ"


def _today_iso() -> str:
    return date.today().isoformat()


def _parse_iso_date(val: str | None) -> date:
    if val:
        try:
            return date.fromisoformat(val[:10])
        except ValueError:
            pass
    return date.today()


class FinanceService:
    """Manages personal wallets, assets, debts, 3-bucket transactions, budgets, and NAV."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.prefs = PreferencesManager(ctx.db)
        self._idempotency_cache: dict[str, tuple[float, int]] = {}
        self.ensure_default_accounts()

    def ensure_default_accounts(self) -> None:
        """Seed default bank & cash wallets only if `finance_accounts` is completely empty."""
        with self.ctx.db.session() as conn:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM finance_accounts").fetchone()["c"]
            if cnt == 0:
                now = utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO finance_accounts(
                        name, account_group, asset_subtype, balance,
                        stock_symbol, quantity, cost_price, current_price, last_price_at,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, 'general', 0, '', 0, 0, 0, '', 1, ?, ?)
                    """,
                    ("Tiền tài khoản", "bank", now, now),
                )
                conn.execute(
                    """
                    INSERT INTO finance_accounts(
                        name, account_group, asset_subtype, balance,
                        stock_symbol, quantity, cost_price, current_price, last_price_at,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, 'general', 0, '', 0, 0, 0, '', 1, ?, ?)
                    """,
                    ("Tiền mặt", "cash", now, now),
                )

    @staticmethod
    def compute_account_valuation(acc: dict[str, Any]) -> dict[str, Any]:
        """Compute current market value, cost basis, and PnL (+/- %) for an account or stock."""
        row = dict(acc)
        subtype = str(row.get("asset_subtype") or "general")
        qty = float(row.get("quantity") or 0.0)
        cost_p = float(row.get("cost_price") or 0.0)
        cur_p = float(row.get("current_price") or 0.0)
        bal = float(row.get("balance") or 0.0)

        if subtype == "stock_vn" and qty > 0 and (cur_p > 0 or cost_p > 0):
            unit_p = cur_p if cur_p > 0 else cost_p
            market_value = round(qty * unit_p, 2)
            cost_basis = round(qty * cost_p, 2)
            pnl_amount = round(market_value - cost_basis, 2)
            pnl_pct = round((pnl_amount / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
        else:
            market_value = round(bal, 2)
            cost_basis = round(bal, 2)
            pnl_amount = 0.0
            pnl_pct = 0.0

        row["market_value"] = market_value
        row["cost_basis"] = cost_basis
        row["pnl_amount"] = pnl_amount
        row["pnl_pct"] = pnl_pct
        return row

    def compute_nav_summary(self, conn: Any) -> dict[str, Any]:
        """NAV = Total Money & Assets + Receivables (Cho vay) - Liabilities (Đi vay)."""
        acc_rows = conn.execute(
            "SELECT * FROM finance_accounts WHERE is_active = 1 ORDER BY id ASC"
        ).fetchall()
        accounts = [self.compute_account_valuation(dict(r)) for r in acc_rows]

        bank_total = round(sum(a["market_value"] for a in accounts if a["account_group"] == "bank"), 2)
        cash_total = round(sum(a["market_value"] for a in accounts if a["account_group"] == "cash"), 2)
        other_accs = [a for a in accounts if a["account_group"] == "other_asset"]
        stock_accs = [a for a in other_accs if a.get("asset_subtype") == "stock_vn"]
        stock_total = round(sum(a["market_value"] for a in stock_accs), 2)
        stock_cost_total = round(sum(a["cost_basis"] for a in stock_accs), 2)
        stock_pnl_total = round(sum(a["pnl_amount"] for a in stock_accs), 2)
        stock_pnl_pct = round((stock_pnl_total / stock_cost_total) * 100.0, 2) if stock_cost_total > 0 else 0.0
        bond_total = round(sum(a["market_value"] for a in other_accs if a.get("asset_subtype") == "bond"), 2)
        savings_total = round(sum(a["market_value"] for a in other_accs if a.get("asset_subtype") == "savings"), 2)
        other_misc_total = round(
            sum(a["market_value"] for a in other_accs if a.get("asset_subtype") not in ("stock_vn", "bond", "savings")),
            2,
        )
        other_total = round(sum(a["market_value"] for a in other_accs), 2)
        total_assets = round(bank_total + cash_total + other_total, 2)

        rec_row = conn.execute(
            "SELECT COALESCE(SUM(remaining), 0) AS s, COUNT(*) AS cnt FROM finance_debts WHERE debt_type = 'lend' AND status = 'open'"
        ).fetchone()
        liab_row = conn.execute(
            "SELECT COALESCE(SUM(remaining), 0) AS s, COUNT(*) AS cnt FROM finance_debts WHERE debt_type = 'borrow' AND status = 'open'"
        ).fetchone()
        total_receivables = round(float(rec_row["s"] or 0.0), 2)
        total_liabilities = round(float(liab_row["s"] or 0.0), 2)
        open_lend_count = int(rec_row["cnt"] or 0)
        open_borrow_count = int(liab_row["cnt"] or 0)
        gross_assets = round(total_assets + total_receivables, 2)
        nav = round(gross_assets - total_liabilities, 2)
        debt_to_asset_pct = round((total_liabilities / gross_assets) * 100.0, 1) if gross_assets > 0 else 0.0
        equity_ratio_pct = round((nav / gross_assets) * 100.0, 1) if gross_assets > 0 else 0.0

        return {
            "nav": nav,
            "total_assets": total_assets,
            "gross_assets": gross_assets,
            "bank_total": bank_total,
            "cash_total": cash_total,
            "other_asset_total": other_total,
            "stock_total": stock_total,
            "stock_cost_total": stock_cost_total,
            "stock_pnl_total": stock_pnl_total,
            "stock_pnl_pct": stock_pnl_pct,
            "bond_total": bond_total,
            "savings_total": savings_total,
            "other_misc_total": other_misc_total,
            "total_receivables": total_receivables,
            "total_liabilities": total_liabilities,
            "open_lend_count": open_lend_count,
            "open_borrow_count": open_borrow_count,
            "debt_to_asset_pct": debt_to_asset_pct,
            "equity_ratio_pct": equity_ratio_pct,
        }

    @staticmethod
    def build_asset_allocation(summary: dict[str, Any]) -> list[dict[str, Any]]:
        """Build percentage + value breakdown across all positive asset groups."""
        gross = float(summary.get("gross_assets") or 0.0)
        if gross <= 0:
            return []
        specs = [
            ("bank", "Tiền tài khoản", float(summary.get("bank_total") or 0.0), "#38bdf8"),
            ("cash", "Tiền mặt", float(summary.get("cash_total") or 0.0), "#34d399"),
            ("stock_vn", "Cổ phiếu", float(summary.get("stock_total") or 0.0), "#a78bfa"),
            ("bond", "Trái phiếu", float(summary.get("bond_total") or 0.0), "#fbbf24"),
            ("savings", "Tiết kiệm", float(summary.get("savings_total") or 0.0), "#2dd4bf"),
            ("other", "Tài sản khác", float(summary.get("other_misc_total") or 0.0), "#94a3b8"),
            ("receivables", "Khoản cho vay", float(summary.get("total_receivables") or 0.0), "#fb7185"),
        ]
        items: list[dict[str, Any]] = []
        for key, label, amt, color in specs:
            if amt > 0:
                items.append(
                    {
                        "key": key,
                        "label": label,
                        "amount": round(amt, 2),
                        "pct": round((amt / gross) * 100.0, 1),
                        "color": color,
                    }
                )
        items.sort(key=lambda x: -x["amount"])
        return items

    @staticmethod
    def build_balance_sheet(summary: dict[str, Any]) -> dict[str, Any]:
        """Build 2-sided Balance Sheet structure (Total Assets vs Liabilities + Net Worth)."""
        assets_rows = [
            {"key": "bank", "label": "Tiền tài khoản", "amount": float(summary.get("bank_total") or 0.0)},
            {"key": "cash", "label": "Tiền mặt", "amount": float(summary.get("cash_total") or 0.0)},
            {
                "key": "stock_vn",
                "label": "Cổ phiếu",
                "amount": float(summary.get("stock_total") or 0.0),
                "pnl_amount": float(summary.get("stock_pnl_total") or 0.0),
                "pnl_pct": float(summary.get("stock_pnl_pct") or 0.0),
            },
            {"key": "bond", "label": "Trái phiếu", "amount": float(summary.get("bond_total") or 0.0)},
            {
                "key": "savings_other",
                "label": "Tiết kiệm & Tài sản khác",
                "amount": round(float(summary.get("savings_total") or 0.0) + float(summary.get("other_misc_total") or 0.0), 2),
            },
            {
                "key": "receivables",
                "label": "Khoản cho vay (Phải thu)",
                "amount": float(summary.get("total_receivables") or 0.0),
                "count": int(summary.get("open_lend_count") or 0),
            },
        ]
        liabilities_rows = [
            {
                "key": "borrow",
                "label": "Nợ phải trả (Đi vay)",
                "amount": float(summary.get("total_liabilities") or 0.0),
                "count": int(summary.get("open_borrow_count") or 0),
            }
        ]
        return {
            "assets": assets_rows,
            "gross_assets": float(summary.get("gross_assets") or 0.0),
            "liabilities": liabilities_rows,
            "total_liabilities": float(summary.get("total_liabilities") or 0.0),
            "nav": float(summary.get("nav") or 0.0),
            "equity_ratio_pct": float(summary.get("equity_ratio_pct") or 0.0),
            "debt_to_asset_pct": float(summary.get("debt_to_asset_pct") or 0.0),
        }

    def _record_nav_snapshot(self, conn: Any, snapshot_date: str) -> dict[str, Any]:
        summary = self.compute_nav_summary(conn)
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO finance_nav_snapshots(
                snapshot_date, total_assets, total_receivables, total_liabilities, nav, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(snapshot_date) DO UPDATE SET
                total_assets = excluded.total_assets,
                total_receivables = excluded.total_receivables,
                total_liabilities = excluded.total_liabilities,
                nav = excluded.nav,
                updated_at = excluded.updated_at
            """,
            (
                snapshot_date,
                summary["total_assets"],
                summary["total_receivables"],
                summary["total_liabilities"],
                summary["nav"],
                now,
            ),
        )
        return summary

    def list_accounts(self, include_inactive: bool = False) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            sql = "SELECT * FROM finance_accounts"
            if not include_inactive:
                sql += " WHERE is_active = 1"
            sql += " ORDER BY CASE account_group WHEN 'bank' THEN 1 WHEN 'cash' THEN 2 ELSE 3 END, id ASC"
            rows = conn.execute(sql).fetchall()
        return [self.compute_account_valuation(dict(r)) for r in rows]

    def create_account(
        self,
        *,
        name: str,
        account_group: str,
        asset_subtype: str = "general",
        balance: float = 0.0,
        stock_symbol: str = "",
        quantity: float = 0.0,
        cost_price: float = 0.0,
        current_price: float = 0.0,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:80]
        if not clean_name:
            raise ValueError("Tên ví / tài sản không được để trống.")
        if account_group not in ACCOUNT_GROUPS:
            raise ValueError("Nhóm ví / tài sản không hợp lệ.")
        subtype = asset_subtype if asset_subtype in ASSET_SUBTYPES else "general"
        sym = str(stock_symbol or "").strip().upper()[:10]
        qty = max(0.0, float(quantity or 0.0))
        cost_p = max(0.0, float(cost_price or 0.0))
        cur_p = max(0.0, float(current_price or 0.0))
        bal = float(balance or 0.0)

        if subtype == "stock_vn":
            if not sym:
                sym = clean_name.upper()[:10]
            if cur_p <= 0 and cost_p > 0:
                cur_p = cost_p
            if qty > 0 and cur_p > 0:
                bal = round(qty * cur_p, 2)
            elif bal > 0 and cost_p > 0 and qty == 0:
                qty = round(bal / cost_p, 4)
                cur_p = cost_p

        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            existing = conn.execute(
                "SELECT id, is_active FROM finance_accounts WHERE LOWER(name) = LOWER(?)",
                (clean_name,),
            ).fetchone()
            if existing:
                if existing["is_active"] == 0:
                    conn.execute(
                        """
                        UPDATE finance_accounts
                        SET account_group = ?, asset_subtype = ?, balance = ?, stock_symbol = ?,
                            quantity = ?, cost_price = ?, current_price = ?, is_active = 1, updated_at = ?
                        WHERE id = ?
                        """,
                        (account_group, subtype, bal, sym, qty, cost_p, cur_p, now, existing["id"]),
                    )
                    acc_id = existing["id"]
                else:
                    raise ValueError(f"Ví / tài sản '{clean_name}' đã tồn tại.")
            else:
                cur = conn.execute(
                    """
                    INSERT INTO finance_accounts(
                        name, account_group, asset_subtype, balance,
                        stock_symbol, quantity, cost_price, current_price, last_price_at,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 1, ?, ?)
                    """,
                    (clean_name, account_group, subtype, bal, sym, qty, cost_p, cur_p, now, now),
                )
                acc_id = int(cur.lastrowid)
            self._record_nav_snapshot(conn, _today_iso())
            row = conn.execute("SELECT * FROM finance_accounts WHERE id = ?", (acc_id,)).fetchone()
        return self.compute_account_valuation(dict(row))

    def update_account(self, account_id: int, patch: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM finance_accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                raise KeyError("Không tìm thấy ví / tài sản.")
            cur = dict(row)
            name = str(patch.get("name") or cur["name"]).strip()[:80] or cur["name"]
            grp = patch.get("account_group") if patch.get("account_group") in ACCOUNT_GROUPS else cur["account_group"]
            subtype = patch.get("asset_subtype") if patch.get("asset_subtype") in ASSET_SUBTYPES else cur["asset_subtype"]
            sym = str(patch.get("stock_symbol") if "stock_symbol" in patch else cur["stock_symbol"]).strip().upper()[:10]
            qty = max(0.0, float(patch["quantity"])) if "quantity" in patch and patch["quantity"] is not None else float(cur["quantity"])
            cost_p = max(0.0, float(patch["cost_price"])) if "cost_price" in patch and patch["cost_price"] is not None else float(cur["cost_price"])
            cur_p = max(0.0, float(patch["current_price"])) if "current_price" in patch and patch["current_price"] is not None else float(cur["current_price"])
            bal = float(patch["balance"]) if "balance" in patch and patch["balance"] is not None else float(cur["balance"])

            if subtype == "stock_vn":
                if cur_p <= 0 and cost_p > 0:
                    cur_p = cost_p
                if qty > 0 and cur_p > 0:
                    bal = round(qty * cur_p, 2)

            conn.execute(
                """
                UPDATE finance_accounts
                SET name = ?, account_group = ?, asset_subtype = ?, balance = ?,
                    stock_symbol = ?, quantity = ?, cost_price = ?, current_price = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, grp, subtype, bal, sym, qty, cost_p, cur_p, now, account_id),
            )
            self._record_nav_snapshot(conn, _today_iso())
            updated = conn.execute("SELECT * FROM finance_accounts WHERE id = ?", (account_id,)).fetchone()
        return self.compute_account_valuation(dict(updated))

    def delete_account(self, account_id: int) -> dict[str, Any]:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM finance_accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                raise KeyError("Không tìm thấy ví / tài sản.")
            tx_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM finance_transactions WHERE account_id = ? OR target_account_id = ?",
                (account_id, account_id),
            ).fetchone()["c"]
            if tx_cnt > 0:
                conn.execute(
                    "UPDATE finance_accounts SET is_active = 0, updated_at = ? WHERE id = ?",
                    (utc_now_iso(), account_id),
                )
                mode = "archived"
            else:
                conn.execute("DELETE FROM finance_accounts WHERE id = ?", (account_id,))
                mode = "deleted"
            self._record_nav_snapshot(conn, _today_iso())
        return {"ok": True, "mode": mode, "id": account_id}

    @staticmethod
    def _snapshot_account(row: Any) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "balance": float(row["balance"]),
            "quantity": float(row["quantity"]),
            "cost_price": float(row["cost_price"]),
            "current_price": float(row["current_price"]),
        }

    def create_transaction(
        self,
        *,
        tx_type: str,
        amount: float,
        account_id: int | None = None,
        target_account_id: int | None = None,
        debt_id: int | None = None,
        counterparty: str = "",
        stock_quantity: float = 0.0,
        stock_price: float = 0.0,
        description: str = "",
        tx_date: str | None = None,
        source: str = "manual",
        idempotency_key: str = "",
        prevent_duplicate: bool = False,
    ) -> dict[str, Any]:
        if tx_type not in TX_TYPES:
            raise ValueError(f"Loại giao dịch không hợp lệ: {tx_type}")
        amt = round(float(amount or 0.0), 2)
        if amt <= 0:
            raise ValueError("Số tiền phải lớn hơn 0.")
        resolved_date = _parse_iso_date(tx_date).isoformat()
        clean_desc = str(description or "").strip()[:300]
        clean_party = str(counterparty or "").strip()[:120]
        clean_idem = str(idempotency_key or "").strip()[:64]
        now = utc_now_iso()
        now_mono = time.monotonic()

        # Prune stale idempotency keys (> 120s)
        for k_old, (ts_old, _) in list(self._idempotency_cache.items()):
            if now_mono - ts_old > 120.0:
                self._idempotency_cache.pop(k_old, None)

        with self.ctx.db.session() as conn:
            if clean_idem and clean_idem in self._idempotency_cache:
                _, prev_tx_id = self._idempotency_cache[clean_idem]
                existing_tx = conn.execute("SELECT * FROM finance_transactions WHERE id = ?", (prev_tx_id,)).fetchone()
                if existing_tx:
                    return {
                        "transaction": dict(existing_tx),
                        "nav_summary": self.compute_nav_summary(conn),
                        "budgets": self.get_budget_status(resolved_date[:7]),
                        "budget_alerts": [],
                        "deduplicated": True,
                    }

            if account_id is None:
                default_row = conn.execute(
                    "SELECT id FROM finance_accounts WHERE is_active = 1 ORDER BY id ASC LIMIT 1"
                ).fetchone()
                if not default_row:
                    raise ValueError("Chưa có ví / tài sản nào.")
                account_id = int(default_row["id"])

            if prevent_duplicate:
                eff_desc = clean_desc or TX_LABELS.get(tx_type, tx_type)
                recent_rows = conn.execute(
                    """
                    SELECT * FROM finance_transactions
                    WHERE tx_date = ? AND tx_type = ? AND ABS(amount - ?) < 0.01
                      AND COALESCE(account_id, 0) = COALESCE(?, 0)
                      AND COALESCE(target_account_id, 0) = COALESCE(?, 0)
                      AND LOWER(description) = LOWER(?)
                    ORDER BY id DESC LIMIT 1
                    """,
                    (resolved_date, tx_type, amt, account_id, target_account_id, eff_desc),
                ).fetchall()
                if recent_rows:
                    cand = dict(recent_rows[0])
                    try:
                        age_s = abs((datetime.fromisoformat(now) - datetime.fromisoformat(str(cand["created_at"]))).total_seconds())
                    except Exception:
                        age_s = 999.0
                    if age_s <= 5.0:
                        return {
                            "transaction": cand,
                            "nav_summary": self.compute_nav_summary(conn),
                            "budgets": self.get_budget_status(resolved_date[:7]),
                            "budget_alerts": [],
                            "deduplicated": True,
                        }

            src_row = conn.execute(
                "SELECT * FROM finance_accounts WHERE id = ? AND is_active = 1",
                (account_id,),
            ).fetchone()
            if not src_row:
                raise ValueError("Không tìm thấy ví nguồn.")

            tgt_row = None
            if tx_type in ("transfer", "expense_asset"):
                if target_account_id is None:
                    raise ValueError("Cần chọn ví hoặc tài sản đích.")
                if int(target_account_id) == int(account_id):
                    raise ValueError("Ví nguồn và ví/tài sản đích phải khác nhau.")
                tgt_row = conn.execute(
                    "SELECT * FROM finance_accounts WHERE id = ? AND is_active = 1",
                    (target_account_id,),
                ).fetchone()
                if not tgt_row:
                    raise ValueError("Không tìm thấy ví / tài sản đích.")

            undo_meta: dict[str, Any] = {
                "src": self._snapshot_account(src_row),
                "tgt": self._snapshot_account(tgt_row) if tgt_row else None,
                "created_debt_id": None,
                "prev_debt": None,
            }

            src_bal = float(src_row["balance"])
            created_debt_id: int | None = None

            if tx_type == "income":
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal + amt, 2), now, account_id),
                )
            elif tx_type in ("expense_consumption", "expense_liability"):
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal - amt, 2), now, account_id),
                )
            elif tx_type == "transfer":
                tgt_bal = float(tgt_row["balance"])
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal - amt, 2), now, account_id),
                )
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(tgt_bal + amt, 2), now, target_account_id),
                )
            elif tx_type == "expense_asset":
                # Deduct from source wallet and add equivalent value to target asset (NAV unchanged at purchase)
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal - amt, 2), now, account_id),
                )
                if tgt_row["asset_subtype"] == "stock_vn":
                    old_qty = float(tgt_row["quantity"] or 0.0)
                    old_cost = float(tgt_row["cost_price"] or 0.0)
                    old_cur = float(tgt_row["current_price"] or 0.0)
                    old_bal = float(tgt_row["balance"] or 0.0)
                    old_val = round(old_qty * (old_cur if old_cur > 0 else old_cost), 2) if old_qty > 0 else old_bal

                    in_qty = max(0.0, float(stock_quantity or 0.0))
                    in_price = max(0.0, float(stock_price or 0.0))

                    if in_qty > 0:
                        buy_price = in_price if in_price > 0 else round(amt / in_qty, 2)
                        new_qty = round(old_qty + in_qty, 4)
                        total_cost = round(old_qty * old_cost + amt, 2)
                        new_cost = round(total_cost / new_qty, 2) if new_qty > 0 else buy_price
                        new_cur = old_cur if old_cur > 0 else buy_price
                        new_bal = round(new_qty * new_cur, 2)
                    elif old_cur > 0:
                        added_qty = round(amt / old_cur, 4)
                        new_qty = round(old_qty + added_qty, 4)
                        total_cost = round(old_qty * old_cost + amt, 2)
                        new_cost = round(total_cost / new_qty, 2) if new_qty > 0 else old_cur
                        new_cur = old_cur
                        new_bal = round(new_qty * new_cur, 2)
                    else:
                        new_qty = old_qty
                        new_cost = old_cost
                        new_cur = old_cur
                        new_bal = round(old_val + amt, 2)

                    conn.execute(
                        """
                        UPDATE finance_accounts
                        SET balance = ?, quantity = ?, cost_price = ?, current_price = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (new_bal, new_qty, new_cost, new_cur, now, target_account_id),
                    )
                else:
                    tgt_bal = float(tgt_row["balance"])
                    conn.execute(
                        "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                        (round(tgt_bal + amt, 2), now, target_account_id),
                    )
            elif tx_type in ("borrow", "lend"):
                debt_type = "borrow" if tx_type == "borrow" else "lend"
                delta = amt if tx_type == "borrow" else -amt
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal + delta, 2), now, account_id),
                )
                party = clean_party or ("Chủ nợ" if debt_type == "borrow" else "Người vay")
                cur_d = conn.execute(
                    """
                    INSERT INTO finance_debts(
                        debt_type, counterparty, principal, remaining, account_id,
                        debt_date, note, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                    """,
                    (debt_type, party, amt, amt, account_id, resolved_date, clean_desc, now, now),
                )
                created_debt_id = int(cur_d.lastrowid)
                debt_id = created_debt_id
                undo_meta["created_debt_id"] = created_debt_id
            elif tx_type in ("repay_borrow", "collect_lend"):
                if debt_id is None:
                    raise ValueError("Cần chọn khoản nợ tương ứng.")
                d_row = conn.execute("SELECT * FROM finance_debts WHERE id = ?", (debt_id,)).fetchone()
                if not d_row or d_row["status"] != "open":
                    raise ValueError("Khoản nợ không tồn tại hoặc đã tất toán.")
                undo_meta["prev_debt"] = {
                    "id": int(d_row["id"]),
                    "remaining": float(d_row["remaining"]),
                    "status": str(d_row["status"]),
                }
                pay_amt = min(amt, float(d_row["remaining"]))
                amt = round(pay_amt, 2)
                new_rem = round(max(0.0, float(d_row["remaining"]) - amt), 2)
                new_status = "settled" if new_rem <= 0 else "open"
                conn.execute(
                    "UPDATE finance_debts SET remaining = ?, status = ?, updated_at = ? WHERE id = ?",
                    (new_rem, new_status, now, debt_id),
                )
                delta = -amt if tx_type == "repay_borrow" else amt
                conn.execute(
                    "UPDATE finance_accounts SET balance = ?, updated_at = ? WHERE id = ?",
                    (round(src_bal + delta, 2), now, account_id),
                )
                if not clean_party:
                    clean_party = str(d_row["counterparty"])

            cur_tx = conn.execute(
                """
                INSERT INTO finance_transactions(
                    tx_date, tx_type, amount, account_id, target_account_id,
                    debt_id, counterparty, stock_quantity, stock_price,
                    description, source, undo_meta_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolved_date,
                    tx_type,
                    amt,
                    account_id,
                    target_account_id,
                    debt_id,
                    clean_party,
                    float(stock_quantity or 0.0),
                    float(stock_price or 0.0),
                    clean_desc or TX_LABELS.get(tx_type, tx_type),
                    source,
                    json.dumps(undo_meta, ensure_ascii=False),
                    now,
                ),
            )
            tx_id = int(cur_tx.lastrowid)
            if clean_idem:
                self._idempotency_cache[clean_idem] = (now_mono, tx_id)
            nav_summary = self._record_nav_snapshot(conn, resolved_date)
            tx_row = conn.execute("SELECT * FROM finance_transactions WHERE id = ?", (tx_id,)).fetchone()

        budgets = self.get_budget_status(resolved_date[:7])
        alerts = [b for b in budgets.values() if b["alert_level"] != "none"]
        return {
            "transaction": dict(tx_row),
            "nav_summary": nav_summary,
            "budgets": budgets,
            "budget_alerts": alerts,
        }

    def delete_transaction(self, tx_id: int) -> dict[str, Any]:
        """Delete a transaction and accurately restore wallet/stock/debt balances for Undo."""
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            tx = conn.execute("SELECT * FROM finance_transactions WHERE id = ?", (tx_id,)).fetchone()
            if not tx:
                raise KeyError("Không tìm thấy giao dịch.")
            tx_dict = dict(tx)
            try:
                meta = json.loads(tx_dict.get("undo_meta_json") or "{}")
            except Exception:
                meta = {}

            # Restore using saved pre-tx snapshots when available
            src_snap = meta.get("src")
            if isinstance(src_snap, dict) and src_snap.get("id"):
                conn.execute(
                    """
                    UPDATE finance_accounts
                    SET balance = ?, quantity = ?, cost_price = ?, current_price = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        float(src_snap["balance"]),
                        float(src_snap["quantity"]),
                        float(src_snap["cost_price"]),
                        float(src_snap["current_price"]),
                        now,
                        int(src_snap["id"]),
                    ),
                )
            tgt_snap = meta.get("tgt")
            if isinstance(tgt_snap, dict) and tgt_snap.get("id"):
                conn.execute(
                    """
                    UPDATE finance_accounts
                    SET balance = ?, quantity = ?, cost_price = ?, current_price = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        float(tgt_snap["balance"]),
                        float(tgt_snap["quantity"]),
                        float(tgt_snap["cost_price"]),
                        float(tgt_snap["current_price"]),
                        now,
                        int(tgt_snap["id"]),
                    ),
                )

            created_debt_id = meta.get("created_debt_id")
            if created_debt_id:
                conn.execute("DELETE FROM finance_transactions WHERE debt_id = ? AND id != ?", (created_debt_id, tx_id))
                conn.execute("DELETE FROM finance_debts WHERE id = ?", (created_debt_id,))

            prev_debt = meta.get("prev_debt")
            if isinstance(prev_debt, dict) and prev_debt.get("id"):
                conn.execute(
                    "UPDATE finance_debts SET remaining = ?, status = ?, updated_at = ? WHERE id = ?",
                    (float(prev_debt["remaining"]), str(prev_debt["status"]), now, int(prev_debt["id"])),
                )

            conn.execute("DELETE FROM finance_transactions WHERE id = ?", (tx_id,))
            nav_summary = self._record_nav_snapshot(conn, str(tx_dict["tx_date"]))
        return {"ok": True, "deleted": tx_dict, "nav_summary": nav_summary}

    def list_debts(self) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                """
                SELECT d.*, a.name AS account_name
                FROM finance_debts d
                LEFT JOIN finance_accounts a ON a.id = d.account_id
                ORDER BY CASE d.status WHEN 'open' THEN 0 ELSE 1 END, d.debt_date DESC, d.id DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def settle_debt(
        self,
        debt_id: int,
        *,
        amount: float | None = None,
        account_id: int | None = None,
        tx_date: str | None = None,
    ) -> dict[str, Any]:
        with self.ctx.db.session() as conn:
            d = conn.execute("SELECT * FROM finance_debts WHERE id = ?", (debt_id,)).fetchone()
            if not d:
                raise KeyError("Không tìm thấy khoản nợ.")
            if d["status"] != "open":
                raise ValueError("Khoản nợ này đã được tất toán.")
            pay_amt = float(amount) if amount and amount > 0 else float(d["remaining"])
            acc_id = account_id or d["account_id"]
            tx_type = "repay_borrow" if d["debt_type"] == "borrow" else "collect_lend"
            party = d["counterparty"]
            label = "Trả nợ" if d["debt_type"] == "borrow" else "Thu nợ"
        return self.create_transaction(
            tx_type=tx_type,
            amount=pay_amt,
            account_id=acc_id,
            debt_id=debt_id,
            counterparty=party,
            description=f"{label}: {party}",
            tx_date=tx_date,
            source="debt_settle",
        )

    def refresh_stock_prices(
        self,
        price_fetcher: Callable[[str], float | None] | None = None,
    ) -> dict[str, Any]:
        """Refresh VN stock prices via lightweight public API; keep latest prices if offline."""
        fetcher = price_fetcher or fetch_vn_stock_price
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            stock_rows = conn.execute(
                "SELECT * FROM finance_accounts WHERE is_active = 1 AND asset_subtype = 'stock_vn'"
            ).fetchall()

        updated: list[dict[str, Any]] = []
        failed_symbols: list[str] = []
        for row in stock_rows:
            sym = str(row["stock_symbol"] or row["name"]).strip().upper()
            new_price = None
            try:
                new_price = fetcher(sym)
            except Exception:
                new_price = None

            if new_price is not None and float(new_price) > 0:
                price_val = round(float(new_price), 2)
                qty = float(row["quantity"] or 0.0)
                new_bal = round(qty * price_val, 2) if qty > 0 else float(row["balance"] or 0.0)
                with self.ctx.db.session() as conn:
                    conn.execute(
                        """
                        UPDATE finance_accounts
                        SET current_price = ?, balance = ?, last_price_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (price_val, new_bal, now, now, row["id"]),
                    )
                    acc = conn.execute("SELECT * FROM finance_accounts WHERE id = ?", (row["id"],)).fetchone()
                updated.append(self.compute_account_valuation(dict(acc)))
            else:
                failed_symbols.append(sym)

        with self.ctx.db.session() as conn:
            nav_summary = self._record_nav_snapshot(conn, _today_iso())

        offline = bool(failed_symbols) and len(updated) == 0
        if failed_symbols and updated:
            msg = f"Đã cập nhật {len(updated)} mã; giữ giá gần nhất cho: {', '.join(failed_symbols)}."
        elif offline:
            msg = "Không kết nối được bảng giá trực tuyến — đang giữ nguyên giá gần nhất."
        elif not stock_rows:
            msg = "Chưa có mã cổ phiếu Việt Nam nào trong Danh mục tài sản."
        else:
            msg = f"Đã làm mới giá {len(updated)} mã cổ phiếu."

        return {
            "ok": not offline,
            "offline": offline,
            "updated_count": len(updated),
            "updated": updated,
            "failed_symbols": failed_symbols,
            "message": msg,
            "nav_summary": nav_summary,
        }

    def get_budget_status(self, month_prefix: str | None = None) -> dict[str, Any]:
        """Compute monthly ceiling spending progress and 80% / 100% alert status."""
        month_key = (month_prefix or _today_iso())[:7]
        prefs = self.prefs.get_all()
        mb = (prefs.get("finance") or {}).get("monthly_budget") or {}
        labels = {
            "expense_consumption": "Chi tiêu dùng",
            "expense_liability": "Chi tiêu sản",
        }
        out: dict[str, Any] = {}
        with self.ctx.db.session() as conn:
            for bucket in ("expense_consumption", "expense_liability"):
                row = conn.execute(
                    """
                    SELECT COALESCE(SUM(amount), 0) AS s
                    FROM finance_transactions
                    WHERE tx_type = ? AND tx_date LIKE ?
                    """,
                    (bucket, f"{month_key}%"),
                ).fetchone()
                spent = round(float(row["s"] or 0.0), 2)
                limit = round(float(mb.get(bucket, 0.0) or 0.0), 2)
                pct = round((spent / limit) * 100.0, 1) if limit > 0 else 0.0
                if limit > 0 and pct >= 100.0:
                    level = "exceeded_100"
                    msg = f"Vượt trần {labels[bucket]} tháng {month_key}: {format_vnd_compact(spent)} / {format_vnd_compact(limit)} ({pct}%)."
                elif limit > 0 and pct >= 80.0:
                    level = "warn_80"
                    msg = f"Sắp chạm trần {labels[bucket]} tháng {month_key}: {format_vnd_compact(spent)} / {format_vnd_compact(limit)} ({pct}%)."
                else:
                    level = "none"
                    msg = ""
                out[bucket] = {
                    "bucket": bucket,
                    "label": labels[bucket],
                    "month": month_key,
                    "spent": spent,
                    "limit": limit,
                    "pct": pct,
                    "alert_level": level,
                    "message": msg,
                }
        return out

    @staticmethod
    def _scope_bounds(scope: str, ref_date: str | None = None) -> tuple[str, str]:
        d = _parse_iso_date(ref_date)
        if scope == "day":
            iso = d.isoformat()
            return iso, iso
        if scope == "week":
            start = d - timedelta(days=d.weekday())
            end = start + timedelta(days=6)
            return start.isoformat(), end.isoformat()
        start = d.replace(day=1)
        if d.month == 12:
            next_m = d.replace(year=d.year + 1, month=1, day=1)
        else:
            next_m = d.replace(month=d.month + 1, day=1)
        end = next_m - timedelta(days=1)
        return start.isoformat(), end.isoformat()

    def get_dashboard(self, scope: str = "month", target_date: str | None = None) -> dict[str, Any]:
        resolved_scope = scope if scope in ("day", "week", "month") else "month"
        ref_iso = _parse_iso_date(target_date).isoformat()
        start_iso, end_iso = self._scope_bounds(resolved_scope, ref_iso)

        with self.ctx.db.session() as conn:
            summary = self.compute_nav_summary(conn)
            accounts = self.list_accounts()
            tx_rows = conn.execute(
                """
                SELECT t.*, a.name AS account_name, ta.name AS target_account_name
                FROM finance_transactions t
                LEFT JOIN finance_accounts a ON a.id = t.account_id
                LEFT JOIN finance_accounts ta ON ta.id = t.target_account_id
                WHERE t.tx_date BETWEEN ? AND ?
                ORDER BY t.tx_date DESC, t.id DESC
                """,
                (start_iso, end_iso),
            ).fetchall()
            transactions = [dict(r) for r in tx_rows]

            agg_rows = conn.execute(
                """
                SELECT tx_type, COALESCE(SUM(amount), 0) AS total
                FROM finance_transactions
                WHERE tx_date BETWEEN ? AND ?
                GROUP BY tx_type
                """,
                (start_iso, end_iso),
            ).fetchall()
            totals = {r["tx_type"]: round(float(r["total"] or 0.0), 2) for r in agg_rows}

            snap_rows = conn.execute(
                """
                SELECT snapshot_date, total_assets, total_receivables, total_liabilities, nav
                FROM finance_nav_snapshots
                ORDER BY snapshot_date ASC
                LIMIT 60
                """
            ).fetchall()
            nav_history = [dict(r) for r in snap_rows]

        consumption = totals.get("expense_consumption", 0.0)
        liability = totals.get("expense_liability", 0.0)
        asset_buy = totals.get("expense_asset", 0.0)
        expense_total = round(consumption + liability + asset_buy, 2)
        income_total = totals.get("income", 0.0)
        transfer_total = totals.get("transfer", 0.0)
        # True wealth burn excludes asset purchases & internal transfers
        real_spend = round(consumption + liability, 2)

        def _pct(part: float) -> float:
            return round((part / expense_total) * 100.0, 1) if expense_total > 0 else 0.0

        debts = self.list_debts()
        budgets = self.get_budget_status(ref_iso[:7])
        prefs = self.prefs.get_all()
        hide_amounts = bool((prefs.get("finance") or {}).get("hide_amounts", False))

        nav_delta = 0.0
        if len(nav_history) >= 2:
            nav_delta = round(float(nav_history[-1]["nav"]) - float(nav_history[0]["nav"]), 2)

        return {
            "scope": resolved_scope,
            "start_date": start_iso,
            "end_date": end_iso,
            "hide_amounts": hide_amounts,
            "summary": summary,
            "balance_sheet": self.build_balance_sheet(summary),
            "asset_allocation": self.build_asset_allocation(summary),
            "period": {
                "income_total": income_total,
                "transfer_total": transfer_total,
                "expense_total": expense_total,
                "real_spend_total": real_spend,
                "net_cashflow": round(income_total - real_spend, 2),
                "nav_delta": nav_delta,
                "buckets": {
                    "expense_consumption": {"amount": consumption, "pct": _pct(consumption), "label": "Chi tiêu dùng"},
                    "expense_liability": {"amount": liability, "pct": _pct(liability), "label": "Chi tiêu sản"},
                    "expense_asset": {"amount": asset_buy, "pct": _pct(asset_buy), "label": "Chi mua tài sản"},
                },
            },
            "budgets": budgets,
            "accounts": accounts,
            "debts": debts,
            "transactions": transactions,
            "nav_history": nav_history,
        }

    def get_daily_summary_snippet(self, target_date: str) -> dict[str, Any]:
        """Return a concise 1-line spending summary for the given date for Daily Summary."""
        iso = _parse_iso_date(target_date).isoformat()
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                """
                SELECT tx_type, COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt
                FROM finance_transactions
                WHERE tx_date = ?
                GROUP BY tx_type
                """,
                (iso,),
            ).fetchall()
        totals = {r["tx_type"]: round(float(r["total"] or 0.0), 2) for r in rows}
        count = sum(int(r["cnt"]) for r in rows)
        cons = totals.get("expense_consumption", 0.0)
        liab = totals.get("expense_liability", 0.0)
        asset = totals.get("expense_asset", 0.0)
        inc = totals.get("income", 0.0)
        spent = round(cons + liab + asset, 2)

        if count == 0:
            line = "Tài chính hôm nay: Chưa phát sinh giao dịch."
        else:
            line = (
                f"Tài chính hôm nay: Chi {format_vnd_compact(spent)} "
                f"(Tiêu dùng {format_vnd_compact(cons)} • Tiêu sản {format_vnd_compact(liab)} • "
                f"Mua tài sản {format_vnd_compact(asset)}) | Thu {format_vnd_compact(inc)}"
            )
        return {
            "date": iso,
            "line": line,
            "count": count,
            "income": inc,
            "expense_total": spent,
            "expense_consumption": cons,
            "expense_liability": liab,
            "expense_asset": asset,
        }
