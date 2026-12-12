"""Unit & integration tests for v2 update: Finance edit/reports, dynamic title/pronoun, Portal open scan, expense skip + button, 4-way Plans sync & iOS mobile PWA."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.config import AppConfig
from core.preferences import PRESET_PRONOUNS
from core.server import create_app
from modules import build_default_modules


@pytest.fixture()
def v2_app(tmp_path: Path):
    portal_state = {"open": False, "scans": 0}

    def _open_portal(_url: str) -> bool:
        portal_state["open"] = True
        return True

    def _is_open() -> bool:
        return portal_state["open"]

    def _scan_open(ctx_holder: dict) -> dict:
        portal_state["scans"] += 1
        portal_svc = ctx_holder["ctx"].get_service("portal")
        today_iso = date.today().isoformat()
        return portal_svc.scan_dom(
            page_url="https://portal.ut.edu.vn/tkb",
            page_title="Thời khóa biểu",
            tables=[[
                ["Thứ 2", "Môn", "Phòng", "Giờ"],
                ["Thứ 2", "Mạng máy tính", "B205", f"{today_iso} 07:30-09:30"],
            ]],
        )

    holder: dict = {}
    cfg = AppConfig(
        host="127.0.0.1",
        port=8797,
        db_path=tmp_path / "test_v2_update.db",
        captures_dir=tmp_path / "captures",
        gemini_secret_path=tmp_path / "gemini_secret.json",
    )
    modules = build_default_modules(
        enable_desktop_hotkey=False,
        enable_tray=False,
        send_os_toast=False,
        on_open_portal_window=_open_portal,
        is_portal_window_open=_is_open,
        on_scan_open_portal_window=lambda: _scan_open(holder),
    )
    app, _registry, ctx = create_app(cfg, modules, start_backgrounds=False)
    holder["ctx"] = ctx
    with TestClient(app) as client:
        yield client, ctx, tmp_path, portal_state


def test_finance_edit_past_transaction_preserves_intervening_tx_and_recalculates_nav(v2_app) -> None:
    client, _ctx, _tmp, _ps = v2_app
    accs = client.get("/api/finance/accounts").json()["items"]
    bank = next(a for a in accs if a["account_group"] == "bank")
    cash = next(a for a in accs if a["account_group"] == "cash")

    # 1. Seed 10.000.000đ income into Bank
    r_inc = client.post(
        "/api/finance/transactions",
        json={"tx_type": "income", "amount": 10_000_000, "account_id": bank["id"], "description": "Lương tháng"},
    ).json()
    assert round(r_inc["nav_summary"]["nav"]) == 10_000_000

    # 2. Record expense 100k from Bank, then another expense 200k from Bank
    r_tx1 = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 100_000, "account_id": bank["id"], "description": "Ăn sáng"},
    ).json()
    tx1_id = r_tx1["transaction"]["id"]
    client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 200_000, "account_id": bank["id"], "description": "Cafe"},
    )
    # Current Bank = 9.700.000đ, Cash = 0, NAV = 9.700.000đ

    # 3. Edit tx1: change amount 100k -> 350k, move wallet Bank -> Cash, change bucket -> expense_liability, change description
    edit_res = client.patch(
        f"/api/finance/transactions/{tx1_id}",
        json={
            "amount": 350_000,
            "account_id": cash["id"],
            "tx_type": "expense_liability",
            "description": "Mua phụ kiện",
        },
    )
    assert edit_res.status_code == 200
    body = edit_res.json()
    assert body["transaction"]["tx_type"] == "expense_liability"
    assert body["transaction"]["description"] == "Mua phụ kiện"
    assert body["transaction"]["account_id"] == cash["id"]

    # Bank must restore +100k (keep -200k untouched -> 9.800.000đ), Cash must be -350.000đ, NAV = 9.450.000đ
    accs_after = {a["id"]: a for a in client.get("/api/finance/accounts").json()["items"]}
    assert round(accs_after[bank["id"]]["balance"]) == 9_800_000
    assert round(accs_after[cash["id"]]["balance"]) == -350_000
    assert round(body["nav_summary"]["nav"]) == 9_450_000

    # 4. Undo via patching back `previous` snapshot restores exact 9.700.000đ NAV
    prev = body["previous"]
    undo_res = client.patch(
        f"/api/finance/transactions/{tx1_id}",
        json={
            "amount": prev["amount"],
            "account_id": prev["account_id"],
            "tx_type": prev["tx_type"],
            "description": prev["description"],
        },
    ).json()
    assert round(undo_res["nav_summary"]["nav"]) == 9_700_000


def test_finance_monthly_and_quarterly_reports_saved_in_sqlite(v2_app) -> None:
    client, _ctx, _tmp, _ps = v2_app
    accs = client.get("/api/finance/accounts").json()["items"]
    bank = next(a for a in accs if a["account_group"] == "bank")
    asset_acc = client.post(
        "/api/finance/accounts",
        json={"name": "Quỹ tích sản", "account_group": "other_asset", "asset_subtype": "savings", "balance": 0},
    ).json()["account"]

    # Record income 20tr, consumption 5tr, liability 2tr, asset buy 6tr in 2026-10
    client.post("/api/finance/transactions", json={"tx_type": "income", "amount": 20_000_000, "account_id": bank["id"], "tx_date": "2026-10-05", "description": "Lương T10"})
    client.post("/api/finance/transactions", json={"tx_type": "expense_consumption", "amount": 5_000_000, "account_id": bank["id"], "tx_date": "2026-10-10", "description": "Sinh hoạt"})
    client.post("/api/finance/transactions", json={"tx_type": "expense_liability", "amount": 2_000_000, "account_id": bank["id"], "tx_date": "2026-10-12", "description": "Mua đồ giải trí"})
    client.post("/api/finance/transactions", json={"tx_type": "expense_asset", "amount": 6_000_000, "account_id": bank["id"], "target_account_id": asset_acc["id"], "tx_date": "2026-10-15", "description": "Nạp quỹ"})

    m_rep = client.post("/api/finance/reports/generate", json={"period_type": "month", "year": 2026, "period_num": 10}).json()["report"]
    assert m_rep["period_key"] == "2026-10"
    assert round(m_rep["total_income"]) == 20_000_000
    assert round(m_rep["expense_consumption"]) == 5_000_000
    assert round(m_rep["expense_liability"]) == 2_000_000
    assert round(m_rep["expense_asset"]) == 6_000_000
    assert round(m_rep["real_spend"]) == 7_000_000
    assert m_rep["accumulation_rate_pct"] == 65.0
    assert len(m_rep["ai_commentary"]) > 20

    q_rep = client.post("/api/finance/reports/generate", json={"period_type": "quarter", "year": 2026, "period_num": 4}).json()["report"]
    assert q_rep["period_key"] == "2026-Q4"
    assert round(q_rep["total_income"]) == 20_000_000

    hist = client.get("/api/finance/reports").json()["items"]
    keys = {r["period_key"] for r in hist}
    assert {"2026-10", "2026-Q4"}.issubset(keys)


def test_dynamic_window_title_and_custom_pronouns(v2_app) -> None:
    client, ctx, _tmp, _ps = v2_app
    events: list[dict] = []
    ctx.subscribe_event("preferences_updated", lambda p: events.append(p))

    assert set(PRESET_PRONOUNS) == {"anh", "chị", "cô", "dì", "chú", "bác", "bạn"}

    for custom_p in ("ông chủ", "sếp", "ký chủ"):
        res = client.patch(
            "/api/preferences",
            json={"profile": {"user_name": "Minh", "pronoun": custom_p}},
        )
        assert res.status_code == 200
        prefs = res.json()
        assert prefs["profile"]["user_name"] == "Minh"
        assert prefs["profile"]["pronoun"] == custom_p

        proactive = ctx.get_service("proactive")
        addr = proactive._addr()
        assert addr["app_title"] == "Thư ký của Minh"
        assert addr["pronoun"] == custom_p
        assert addr["full_address"] == f"{custom_p} Minh"

    assert len(events) == 3


def test_portal_main_window_scan_and_no_dom_injection(v2_app) -> None:
    client, _ctx, _tmp, portal_state = v2_app
    main_py = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    assert "_inject_portal_toolbar" not in main_py
    assert "lpa-portal-bar" not in main_py

    # Initially closed -> scan-open refuses cleanly
    st0 = client.get("/api/portal/status").json()
    assert st0["window_open"] is False
    r0 = client.post("/api/portal/scan-open").json()
    assert r0["ok"] is False

    # Open Portal -> status reflects open and scan-open runs 2-tier scan without DOM injection
    open_r = client.post("/api/portal/open", json={}).json()
    assert open_r["opened_native"] is True
    assert open_r["window_open"] is True

    st1 = client.get("/api/portal/status").json()
    assert st1["window_open"] is True

    scan_r = client.post("/api/portal/scan-open").json()
    assert scan_r["ok"] is True
    assert scan_r["new_count"] >= 1
    assert portal_state["scans"] == 1

    # Approve and confirm 100% dedup on second scan
    app_r = client.post("/api/portal/apply").json()
    assert app_r["saved_schedule_count"] >= 1
    scan_r2 = client.post("/api/portal/scan-open").json()
    assert scan_r2["new_count"] == 0


def test_status_labels_and_evening_expense_auto_skip_and_already_entered(v2_app) -> None:
    client, ctx, _tmp, _ps = v2_app
    proactive = ctx.get_service("proactive")
    notifier = ctx.get_service("notifier")

    # 1. Verify 3 status button labels (sleep=Đang ngủ, work=Không rảnh, free=Rảnh) & Flow cadence intact
    t_out = client.post("/api/proactive/dispatch-toast?force=true").json()
    assert [b["label"] for b in t_out["payload"]["buttons"]] == ["Đang ngủ", "Không rảnh", "Rảnh"]

    r_work = client.post("/api/proactive/respond", json={"category": "work", "channel": "in_app"}).json()
    assert r_work["cadence"]["in_app_interval_minutes"] == 20.0
    r_free = client.post("/api/proactive/respond", json={"category": "free", "channel": "in_app"}).json()
    assert round(r_free["cadence"]["in_app_interval_minutes"], 2) == round(10.0 / 1.2, 2)

    # 2. Evening expense reminder 21:00 -> includes "[Xưng hô] nhập rồi em ạ"
    d1 = date.today() + timedelta(days=2)
    dt_21 = datetime(d1.year, d1.month, d1.day, 21, 5)
    rem = proactive.check_evening_expense_reminder(now_dt=dt_21, consume=False, channel="in_app")
    assert rem is not None
    assert rem["already_entered_label"] == "Anh nhập rồi em ạ"

    # Clicking "Anh nhập rồi em ạ" stops further prompts on both channels for that day
    cb = notifier.handle_toast_activation(
        f"action=expense_checkin&decision=already_entered&channel=toast&target_date={d1.isoformat()}&slot=21:00",
        now_dt=dt_21,
    )
    assert cb["handled"] is True
    assert cb["result"]["decision"] == "already_entered"
    assert proactive.check_evening_expense_reminder(now_dt=datetime(d1.year, d1.month, d1.day, 22, 0), consume=True, channel="toast") is None
    assert proactive.check_evening_expense_reminder(now_dt=datetime(d1.year, d1.month, d1.day, 22, 0), consume=True, channel="in_app") is None

    # 3. Next day: if today ALREADY has an expense transaction in Finance -> auto-skip without nagging!
    d2 = d1 + timedelta(days=1)
    client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 35_000, "tx_date": d2.isoformat(), "description": "Cơm trưa"},
    )
    assert proactive.check_evening_expense_reminder(now_dt=datetime(d2.year, d2.month, d2.day, 21, 10), consume=True, channel="toast") is None
    assert proactive.check_evening_expense_reminder(now_dt=datetime(d2.year, d2.month, d2.day, 22, 10), consume=True, channel="in_app") is None


def test_four_way_plans_sync_and_year_goals_and_ios_mobile_pwa(v2_app) -> None:
    client, _ctx, _tmp, _ps = v2_app
    today_iso = date.today().isoformat()

    # 1. Year goal support & missing prompt checks
    tree0 = client.get("/api/plans/tree").json()
    assert {m["scope"] for m in tree0["missing_prompts"]} == {"week", "month", "year"}

    yr = client.post("/api/plans/nodes", json={"title": "Tốt nghiệp đúng hạn", "scope": "year"}).json()["node"]
    assert yr["scope"] == "year"
    ctx_year = client.get("/api/goals/context?scope=year").json()
    assert any(g["id"] == yr["id"] for g in ctx_year["goals"])

    # 2. Daily note with planning intent -> returns 1-tap plan_suggestion -> from-note -> Schedule -> Performance -> Plan % sync
    note_res = client.post(
        "/api/journal/daily-notes",
        json={
            "note_date": today_iso,
            "content": "Kế hoạch tuần này: Hoàn thành báo cáo đồ án\n- Viết chương 2 lúc 14h đến 15h30",
        },
    ).json()
    assert note_res["plan_suggestion"] is not None
    assert note_res["plan_suggestion"]["detected"] is True

    conv = client.post(
        "/api/plans/from-note",
        json={
            "note_id": note_res["note"]["id"],
            "title": note_res["plan_suggestion"]["title"],
            "scope": note_res["plan_suggestion"]["scope"],
            "steps": note_res["plan_suggestion"]["steps"],
            "push_timed_steps": True,
        },
    ).json()
    assert conv["ok"] is True
    step = conv["steps"][0]
    sched_id = step["schedule_item_id"]
    assert sched_id is not None

    # Verify it landed in Schedule & Timeline
    tl = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert any(b.get("item_id") == sched_id for b in tl["timeline"])

    # Complete item in Schedule -> reverse-syncs Plan step status & increments progress_pct to 100%!
    client.patch(f"/api/scheduler/items/{sched_id}", json={"status": "done"})
    tree1 = client.get("/api/plans/tree").json()
    created_node = next(n for n in tree1["nodes"] if n["id"] == conv["node"]["id"])
    assert created_node["progress_pct"] == 100

    # 3. Verify Andromeda icons & iOS Safari PWA meta/safe-area
    proj_root = Path(__file__).resolve().parent.parent
    from PIL import Image
    with Image.open(proj_root / "assets" / "apple-touch-icon.png") as im:
        assert im.size == (180, 180)
    with Image.open(proj_root / "mobile" / "icons" / "apple-touch-icon.png") as im2:
        assert im2.size == (180, 180)
    assert (proj_root / "assets" / "icon.ico").exists()

    mob_html = (proj_root / "mobile" / "index.html").read_text(encoding="utf-8")
    mob_css = (proj_root / "mobile" / "styles.css").read_text(encoding="utf-8")
    assert "viewport-fit=cover" in mob_html
    assert "apple-mobile-web-app-capable" in mob_html
    assert "apple-mobile-web-app-status-bar-style" in mob_html
    assert "env(safe-area-inset-top" in mob_css
    assert "env(safe-area-inset-bottom" in mob_css
