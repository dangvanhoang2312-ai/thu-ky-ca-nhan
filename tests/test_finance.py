"""Targeted tests for Tab 4 Finance on isolated %TEMP% SQLite DB."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from core.config import AppConfig
from core.server import create_app
from modules import build_default_modules


@pytest.fixture()
def fin_client(tmp_path: Path):
    db_path = tmp_path / "finance_test.db"
    cfg = AppConfig(
        host="127.0.0.1",
        port=8798,
        db_path=db_path,
        captures_dir=tmp_path / "captures",
        gemini_secret_path=tmp_path / "gemini_secret.json",
    )
    modules = build_default_modules(
        enable_desktop_hotkey=False,
        enable_tray=False,
        send_os_toast=False,
    )
    app, _registry, ctx = create_app(cfg, modules, start_backgrounds=False)
    with TestClient(app) as client:
        yield client, ctx


def test_nav_formula_and_three_buckets_and_undo(fin_client):
    client, _ = fin_client
    today = date.today().isoformat()

    # 1. Default wallets exist (bank + cash)
    accs = client.get("/api/finance/accounts").json()["items"]
    bank = next(a for a in accs if a["account_group"] == "bank")
    cash = next(a for a in accs if a["account_group"] == "cash")

    # Add a VN stock asset (HPG)
    hpg_res = client.post(
        "/api/finance/accounts",
        json={
            "name": "Cổ phiếu HPG",
            "account_group": "other_asset",
            "asset_subtype": "stock_vn",
            "stock_symbol": "HPG",
            "quantity": 100,
            "cost_price": 25000,
            "current_price": 25000,
        },
    )
    assert hpg_res.status_code == 200
    hpg = hpg_res.json()["account"]
    assert hpg["market_value"] == 2_500_000

    # 2. Income +10,000,000 into bank -> NAV = 12,500,000
    r_inc = client.post(
        "/api/finance/transactions",
        json={"tx_type": "income", "amount": 10_000_000, "account_id": bank["id"], "tx_date": today, "description": "Lương"},
    )
    assert r_inc.status_code == 200
    assert r_inc.json()["nav_summary"]["nav"] == 12_500_000

    # 3. Internal transfer 1,000,000 bank -> cash: NAV unchanged, NOT counted as expense
    r_tr = client.post(
        "/api/finance/transactions",
        json={
            "tx_type": "transfer",
            "amount": 1_000_000,
            "account_id": bank["id"],
            "target_account_id": cash["id"],
            "tx_date": today,
            "description": "Rút tiền mặt",
        },
    )
    assert r_tr.status_code == 200
    assert r_tr.json()["nav_summary"]["nav"] == 12_500_000

    # 4. Chi mua tài sản 2,000,000 bank -> HPG: NAV unchanged (12,500,000) & recorded in bucket expense_asset
    r_buy = client.post(
        "/api/finance/transactions",
        json={
            "tx_type": "expense_asset",
            "amount": 2_000_000,
            "account_id": bank["id"],
            "target_account_id": hpg["id"],
            "tx_date": today,
            "description": "Mua thêm HPG",
        },
    )
    assert r_buy.status_code == 200
    assert r_buy.json()["nav_summary"]["nav"] == 12_500_000

    # 5. Đi vay 3,000,000 into bank -> NAV unchanged (Assets +3M, Liabilities +3M)
    r_bor = client.post(
        "/api/finance/transactions",
        json={
            "tx_type": "borrow",
            "amount": 3_000_000,
            "account_id": bank["id"],
            "counterparty": "Anh Nam",
            "tx_date": today,
            "description": "Vay tạm",
        },
    )
    assert r_bor.status_code == 200
    assert r_bor.json()["nav_summary"]["nav"] == 12_500_000
    assert r_bor.json()["nav_summary"]["total_liabilities"] == 3_000_000

    # 6. Cho vay 1,000,000 from cash -> NAV unchanged (Cash -1M, Receivables +1M)
    r_lend = client.post(
        "/api/finance/transactions",
        json={
            "tx_type": "lend",
            "amount": 1_000_000,
            "account_id": cash["id"],
            "counterparty": "Minh",
            "tx_date": today,
            "description": "Cho Minh vay",
        },
    )
    assert r_lend.status_code == 200
    assert r_lend.json()["nav_summary"]["nav"] == 12_500_000
    assert r_lend.json()["nav_summary"]["total_receivables"] == 1_000_000

    # 7. Chi tiêu dùng 45k & Chi tiêu sản 500k
    r_cons = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 45_000, "account_id": cash["id"], "tx_date": today, "description": "Ăn trưa"},
    )
    assert r_cons.status_code == 200
    r_liab = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_liability", "amount": 500_000, "account_id": bank["id"], "tx_date": today, "description": "Mua đồ game"},
    )
    assert r_liab.status_code == 200

    dash = client.get(f"/api/finance/dashboard?scope=day&date={today}").json()
    assert dash["period"]["transfer_total"] == 1_000_000
    assert dash["period"]["expense_total"] == 2_545_000
    assert dash["period"]["buckets"]["expense_consumption"]["amount"] == 45_000
    assert dash["period"]["buckets"]["expense_liability"]["amount"] == 500_000
    assert dash["period"]["buckets"]["expense_asset"]["amount"] == 2_000_000
    assert dash["summary"]["nav"] == 12_500_000 - 545_000

    # 8. Ctrl+Z Undo deletes transaction and restores exact balance & NAV
    tx_liab_id = r_liab.json()["transaction"]["id"]
    r_del = client.delete(f"/api/finance/transactions/{tx_liab_id}")
    assert r_del.status_code == 200
    assert r_del.json()["nav_summary"]["nav"] == 12_500_000 - 45_000

    # Undo borrow deletes debt & reverts bank balance
    tx_bor_id = r_bor.json()["transaction"]["id"]
    r_del_bor = client.delete(f"/api/finance/transactions/{tx_bor_id}")
    assert r_del_bor.status_code == 200
    assert r_del_bor.json()["nav_summary"]["total_liabilities"] == 0
    assert r_del_bor.json()["nav_summary"]["nav"] == 12_500_000 - 45_000


def test_monthly_budget_alerts_80_and_100_and_daily_summary(fin_client):
    client, _ = fin_client
    today = date.today().isoformat()
    accs = client.get("/api/finance/accounts").json()["items"]
    cash = next(a for a in accs if a["account_group"] == "cash")

    # Configure monthly ceiling: 1,000,000 for Chi tiêu dùng
    p_res = client.patch(
        "/api/preferences",
        json={"finance": {"monthly_budget": {"expense_consumption": 1_000_000, "expense_liability": 500_000}}},
    )
    assert p_res.status_code == 200

    # Spend 800,000 -> 80% warning
    r80 = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 800_000, "account_id": cash["id"], "tx_date": today, "description": "Siêu thị"},
    )
    assert r80.status_code == 200
    alerts_80 = r80.json()["budget_alerts"]
    assert len(alerts_80) == 1
    assert alerts_80[0]["alert_level"] == "warn_80"
    assert alerts_80[0]["pct"] == 80.0

    # Spend 250,000 more -> 105% exceeded
    r105 = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 250_000, "account_id": cash["id"], "tx_date": today, "description": "Ăn tối"},
    )
    assert r105.status_code == 200
    alerts_105 = r105.json()["budget_alerts"]
    assert alerts_105[0]["alert_level"] == "exceeded_100"
    assert alerts_105[0]["pct"] == 105.0

    # Daily summary automatically appends 1 finance line
    sum_res = client.post("/api/journal/summary", json={"target_date": today})
    assert sum_res.status_code == 200
    summary = sum_res.json()
    assert "Tài chính hôm nay:" in summary["summary_text"]
    assert summary["details"]["finance_today"]["expense_consumption"] == 1_050_000


def test_stock_refresh_mock_and_offline_fallback(fin_client):
    client, ctx = fin_client
    res = client.post(
        "/api/finance/accounts",
        json={
            "name": "FPT Corp",
            "account_group": "other_asset",
            "asset_subtype": "stock_vn",
            "stock_symbol": "FPT",
            "quantity": 10,
            "cost_price": 100_000,
            "current_price": 100_000,
        },
    )
    assert res.status_code == 200

    # Mock public API returning 120,000 VND -> +20% profit
    fin_svc = ctx.get_service("finance")
    ref_res = fin_svc.refresh_stock_prices(price_fetcher=lambda s: 120_000.0 if s == "FPT" else None)
    assert ref_res["ok"] is True
    assert ref_res["updated_count"] == 1
    fpt = ref_res["updated"][0]
    assert fpt["market_value"] == 1_200_000
    assert fpt["pnl_amount"] == 200_000
    assert fpt["pnl_pct"] == 20.0

    # Offline fallback -> gentle message & preserves latest price (120,000)
    off_res = fin_svc.refresh_stock_prices(price_fetcher=lambda _s: None)
    assert off_res["offline"] is True
    assert "giữ nguyên giá gần nhất" in off_res["message"]
    accs = client.get("/api/finance/accounts").json()["items"]
    fpt_after = next(a for a in accs if a["stock_symbol"] == "FPT")
    assert fpt_after["current_price"] == 120_000


def test_finance_voice_chat_parser_mixed_and_pure(fin_client):
    client, _ = fin_client
    client.post(
        "/api/finance/accounts",
        json={
            "name": "HPG",
            "account_group": "other_asset",
            "asset_subtype": "stock_vn",
            "stock_symbol": "HPG",
            "quantity": 100,
            "cost_price": 25_000,
        },
    )

    # Mixed utterance: schedule + consumption + stock purchase
    mixed = "15h họp nhóm, trưa ăn cơm 45k tiền mặt, nạp 2tr ngân hàng vào HPG"
    intent_res = client.post("/api/voice/classify-intent", json={"transcript": mixed, "has_image": False}).json()
    assert intent_res["confident"] is True
    assert intent_res["has_finance"] is True

    plan = client.post("/api/voice/plan", json={"transcript": mixed}).json()
    assert plan["pending_approval"] is True
    assert len(plan["proposed_items"]) == 1
    assert "họp nhóm" in plan["proposed_items"][0]["title"].lower()

    fin_items = plan["proposed_finance_items"]
    assert len(fin_items) == 2
    assert fin_items[0]["amount"] == 45_000
    assert fin_items[0]["tx_type"] == "expense_consumption"
    assert fin_items[1]["amount"] == 2_000_000
    assert fin_items[1]["tx_type"] == "expense_asset"
    assert fin_items[1]["stock_symbol"] == "HPG"


def test_balance_sheet_nav_and_asset_allocation_percentages(fin_client):
    client, _ = fin_client
    today = date.today().isoformat()
    accs = client.get("/api/finance/accounts").json()["items"]
    bank = next(a for a in accs if a["account_group"] == "bank")
    cash = next(a for a in accs if a["account_group"] == "cash")

    # Seed income: 5,000,000 bank + 1,000,000 cash
    assert client.post("/api/finance/transactions", json={"tx_type": "income", "amount": 5_000_000, "account_id": bank["id"], "tx_date": today}).status_code == 200
    assert client.post("/api/finance/transactions", json={"tx_type": "income", "amount": 1_000_000, "account_id": cash["id"], "tx_date": today}).status_code == 200

    # Add Stock (2,000,000 market value, 1,500,000 cost -> +500,000 PnL), Bond (1,000,000), Savings (500,000)
    assert client.post(
        "/api/finance/accounts",
        json={"name": "FPT", "account_group": "other_asset", "asset_subtype": "stock_vn", "stock_symbol": "FPT", "quantity": 100, "cost_price": 15_000, "current_price": 20_000},
    ).status_code == 200
    assert client.post(
        "/api/finance/accounts",
        json={"name": "Trái phiếu CP", "account_group": "other_asset", "asset_subtype": "bond", "balance": 1_000_000},
    ).status_code == 200
    assert client.post(
        "/api/finance/accounts",
        json={"name": "Sổ tiết kiệm", "account_group": "other_asset", "asset_subtype": "savings", "balance": 500_000},
    ).status_code == 200

    # Lend 500,000 from bank (bank becomes 4,500,000; receivables = 500,000)
    assert client.post(
        "/api/finance/transactions",
        json={"tx_type": "lend", "amount": 500_000, "account_id": bank["id"], "counterparty": "An", "tx_date": today},
    ).status_code == 200

    # Borrow 2,000,000 into bank (bank becomes 6,500,000; liabilities = 2,000,000)
    assert client.post(
        "/api/finance/transactions",
        json={"tx_type": "borrow", "amount": 2_000_000, "account_id": bank["id"], "counterparty": "Bình", "tx_date": today},
    ).status_code == 200

    dash = client.get(f"/api/finance/dashboard?scope=month&date={today}").json()
    s = dash["summary"]
    # Gross assets = 6.5M (bank) + 1.0M (cash) + 2.0M (stock) + 1.0M (bond) + 0.5M (savings) + 0.5M (receivables) = 11.5M
    assert s["gross_assets"] == 11_500_000
    assert s["total_liabilities"] == 2_000_000
    assert s["nav"] == 9_500_000
    assert s["stock_pnl_total"] == 500_000
    assert dash["balance_sheet"]["gross_assets"] == 11_500_000
    assert dash["balance_sheet"]["total_liabilities"] == 2_000_000
    assert dash["balance_sheet"]["nav"] == 9_500_000

    alloc = dash["asset_allocation"]
    alloc_map = {a["key"]: a for a in alloc}
    assert set(alloc_map.keys()) == {"bank", "cash", "stock_vn", "bond", "savings", "receivables"}
    assert sum(a["amount"] for a in alloc) == 11_500_000
    assert alloc_map["bank"]["pct"] == round(6_500_000 / 11_500_000 * 100.0, 1)
    assert alloc_map["stock_vn"]["pct"] == round(2_000_000 / 11_500_000 * 100.0, 1)


def test_finance_double_submit_deduplication(fin_client):
    client, _ = fin_client
    today = date.today().isoformat()
    accs = client.get("/api/finance/accounts").json()["items"]
    bank = next(a for a in accs if a["account_group"] == "bank")

    # 1. Idempotency key deduplication (double-click same form)
    payload = {
        "tx_type": "income",
        "amount": 1_000_000,
        "account_id": bank["id"],
        "tx_date": today,
        "description": "Thưởng dự án",
        "idempotency_key": "idem_test_123",
    }
    r1 = client.post("/api/finance/transactions", json=payload).json()
    r2 = client.post("/api/finance/transactions", json=payload).json()
    assert r1["transaction"]["id"] == r2["transaction"]["id"]
    assert r2.get("deduplicated") is True
    assert r2["nav_summary"]["nav"] == 1_000_000

    # 2. Rapid duplicate guard (prevent_duplicate=True within 5s)
    p2 = {
        "tx_type": "expense_consumption",
        "amount": 50_000,
        "account_id": bank["id"],
        "tx_date": today,
        "description": "Cà phê sáng",
        "prevent_duplicate": True,
    }
    d1 = client.post("/api/finance/transactions", json=p2).json()
    d2 = client.post("/api/finance/transactions", json=p2).json()
    assert d1["transaction"]["id"] == d2["transaction"]["id"]
    assert d2.get("deduplicated") is True
    assert d2["nav_summary"]["nav"] == 950_000
