"""Unit & integration tests for single-lane 24h ruler (Ctrl+Z), causal midday nap, Startup/Tray & shutdown tracking."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.config import AppConfig
from core.server import create_app
from core.startup import get_startup_shortcut_path, is_windows_startup_enabled, set_windows_startup
from modules import build_default_modules


@pytest.fixture()
def isolated_app(tmp_path: Path):
    cfg = AppConfig(
        host="127.0.0.1",
        port=8798,
        db_path=tmp_path / "test_update.db",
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
        yield client, ctx, tmp_path


def test_single_lane_24h_ruler_actual_carves_plan_and_actual_with_undo_redo(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()

    # 1. Create a planned work task 09:00-12:00 and a planned free block 13:00-14:00
    t1 = client.post(
        "/api/scheduler/items",
        json={
            "title": "Học thuật toán nâng cao",
            "target_date": today_iso,
            "start_time": "09:00",
            "end_time": "12:00",
            "item_type": "task",
            "priority": 3,
        },
    ).json()
    t2 = client.post(
        "/api/scheduler/items",
        json={
            "title": "Nghỉ trưa nhẹ",
            "target_date": today_iso,
            "start_time": "13:00",
            "end_time": "14:00",
            "item_type": "task",
            "time_category": "free",
        },
    ).json()

    # 2. Log Actual 'work' 10:00-11:00 -> splits Planned 09:00-12:00 into 09:00-10:00 & 11:00-12:00!
    r_work = client.post(
        "/api/proactive/actual",
        json={"log_date": today_iso, "start_time": "10:00", "end_time": "11:00", "category": "work"},
    ).json()
    assert r_work["ok"] is True
    assert r_work["undo_bundle"] is not None

    # Verify ruler_blocks is strictly 1 non-overlapping lane
    r_blocks = sorted(r_work["analytics"]["ruler_blocks"], key=lambda b: (b["start_min"], b["end_min"]))
    for i in range(len(r_blocks) - 1):
        assert r_blocks[i]["end_min"] <= r_blocks[i + 1]["start_min"], f"Overlap in {r_blocks[i]} vs {r_blocks[i + 1]}"

    # 3. Log Actual 'free' 13:00-14:00 -> completely deletes overlapped Plan t2
    r_free = client.post(
        "/api/proactive/actual",
        json={"log_date": today_iso, "start_time": "13:00", "end_time": "14:00", "category": "free"},
    ).json()
    tl_after = r_free["timeline"]["timeline"]
    assert not any(b.get("item_id") == t2["id"] for b in tl_after)

    # 4. Log Actual 'work' 10:30-11:30 -> carves old Actual [10:00-11:00] and merges seamlessly into [10:00-11:30]
    r_merge = client.post(
        "/api/proactive/actual",
        json={"log_date": today_iso, "start_time": "10:30", "end_time": "11:30", "category": "work"},
    ).json()
    act_10_1130 = [ab for ab in r_merge["analytics"]["actual_blocks"] if 600 <= ab["start_min"] and ab["end_min"] <= 690]
    assert [(b["start_time"], b["end_time"], b["category"]) for b in act_10_1130] == [("10:00", "11:30", "work")]

    # 5. Ctrl+Z Undo & Ctrl+Y Redo via /api/proactive/undo-bundle restores exact Plan + Actual state
    b_work = r_work["undo_bundle"]
    b_merge = r_merge["undo_bundle"]
    undo_res = client.post(
        "/api/proactive/undo-bundle",
        json={
            "log_date": b_merge["log_date"],
            "actual_rows": b_merge["before_actual"],
            "restore_schedule_items": b_merge["before_schedule_items"],
            "delete_schedule_ids": b_merge["created_schedule_ids"],
        },
    ).json()
    assert undo_res["ok"] is True
    # Undo again to before r_work -> t1 09:00-12:00 should be restored intact!
    undo2 = client.post(
        "/api/proactive/undo-bundle",
        json={
            "log_date": b_work["log_date"],
            "actual_rows": b_work["before_actual"],
            "restore_schedule_items": b_work["before_schedule_items"],
            "delete_schedule_ids": b_work["created_schedule_ids"],
        },
    ).json()
    restored_t1 = [b for b in undo2["timeline"]["timeline"] if b.get("item_id") == t1["id"]]
    assert len(restored_t1) == 1
    assert restored_t1[0]["start_time"] == "09:00" and restored_t1[0]["end_time"] == "12:00"

    # Redo r_work
    redo1 = client.post(
        "/api/proactive/undo-bundle",
        json={
            "log_date": b_work["log_date"],
            "actual_rows": b_work["after_actual"],
            "restore_schedule_items": b_work["after_schedule_items"],
            "delete_schedule_ids": b_work["deleted_schedule_ids"],
        },
    ).json()
    assert any(ab["start_time"] == "10:00" and ab["end_time"] == "11:00" for ab in redo1["analytics"]["actual_blocks"])


def test_causal_midday_nap_recovery_from_red_warning_and_dismiss(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")
    assert proactive is not None

    today_d = date.today()
    today_iso = today_d.isoformat()

    # 1. Tomorrow morning fixed class at 06:45 (wake anchor 06:05) -> Tier 4 red warning at 01:30 (4.58h <= 5h)
    client.post(
        "/api/scheduler/items",
        json={
            "title": "Đi học sớm trên trường",
            "target_date": today_iso,
            "start_time": "06:45",
            "end_time": "09:00",
            "item_type": "fixed_class",
        },
    )
    # Block 11:30-12:00 at midday so free slot starts at 12:00 inside priority 11:30-14:00
    client.post(
        "/api/scheduler/items",
        json={
            "title": "Ăn trưa",
            "target_date": today_iso,
            "start_time": "11:30",
            "end_time": "12:00",
            "item_type": "task",
            "time_category": "free",
        },
    )

    sw = proactive.check_causal_sleep_warning(
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 1, 30),
        consume=True,
    )
    assert sw is not None and sw["tier"] == 4

    # 2. Next morning (09:00) -> poll_next_prompt suggests midday Nap Recovery (30/45/60p, default 45p at 12:00-12:45)
    p = proactive.poll_next_prompt(
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 0),
        idle_seconds=0,
    )
    assert p["should_prompt"] is True
    assert p["prompt"]["type"] == "nap_suggestion"
    assert p["prompt"]["default_duration"] == 45
    assert [o["duration_minutes"] for o in p["prompt"]["options"]] == [30, 45, 60]
    assert p["prompt"]["default_slot"]["start_time"] == "12:00"
    assert p["prompt"]["default_slot"]["end_time"] == "12:45"

    # 3. Click 'Ôkê' -> inserts sleep block into 24h ruler & updates sleep_hours
    acc = proactive.respond_nap_suggestion(
        action="accept",
        duration_minutes=45,
        start_time="12:00",
        target_date=today_iso,
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 1),
    )
    assert acc["ok"] is True and acc["accepted"] is True
    assert any(
        rb["kind"] == "actual" and rb["category"] == "sleep" and rb["start_time"] == "12:00" and rb["end_time"] == "12:45"
        for rb in acc["analytics"]["ruler_blocks"]
    )
    # Never re-asks after accepted
    assert proactive.check_nap_recovery_suggestion(now_dt=datetime(today_d.year, today_d.month, today_d.day, 10, 0)) is None

    # 4. Dismiss ('Vứt') suppresses suggestion on another day
    tmr_d = today_d + timedelta(days=1)
    tmr_iso = tmr_d.isoformat()
    st = proactive._load_state()
    st.setdefault("short_sleep_records", {})[tmr_iso] = {"hours": 4.0, "source": "red_warning"}
    proactive._save_state(st)
    assert proactive.check_nap_recovery_suggestion(now_dt=datetime(tmr_d.year, tmr_d.month, tmr_d.day, 9, 0)) is not None
    proactive.respond_nap_suggestion(action="dismiss", target_date=tmr_iso, now_dt=datetime(tmr_d.year, tmr_d.month, tmr_d.day, 9, 1))
    assert proactive.check_nap_recovery_suggestion(now_dt=datetime(tmr_d.year, tmr_d.month, tmr_d.day, 10, 0)) is None


def test_windows_startup_shortcut_and_shutdown_sleep_daytime_gaps(isolated_app, tmp_path: Path, monkeypatch) -> None:
    client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")
    assert proactive is not None

    # 1. Startup shortcut creation/removal in isolated %TEMP% Startup folder (no Admin, no real Startup touched)
    fake_startup_dir = tmp_path / "Startup"
    monkeypatch.setattr("core.startup.get_windows_startup_dir", lambda startup_dir=None: Path(startup_dir) if startup_dir else fake_startup_dir)
    assert is_windows_startup_enabled() is False

    on_res = client.post("/api/system/startup", json={"enabled": True}).json()
    assert on_res["enabled"] is True
    assert get_startup_shortcut_path(fake_startup_dir).exists()
    assert client.get("/api/system/startup").json()["enabled"] is True

    off_res = client.post("/api/system/startup", json={"enabled": False}).json()
    assert off_res["enabled"] is False
    assert not get_startup_shortcut_path(fake_startup_dir).exists()

    # 2. Night shutdown/sleep detection (23:32 yesterday -> 04:02 today = 4.5h <= 5h, snapped 5m)
    today_d = date.today()
    yest_d = today_d - timedelta(days=1)
    proactive.heartbeat(now_dt=datetime(yest_d.year, yest_d.month, yest_d.day, 23, 32), idle_seconds=0)
    hb_wake = proactive.heartbeat(now_dt=datetime(today_d.year, today_d.month, today_d.day, 4, 2), idle_seconds=0)
    sd = hb_wake["pending_shutdown_sleep"]
    assert sd is not None
    assert sd["start_time"] == "23:30"
    assert sd["end_time"] == "04:00"
    assert sd["total_sleep_hours"] == 4.5
    assert sd["triggers_nap"] is True

    # Confirm overnight shutdown sleep via HTTP endpoint -> logs sleep on both dates & records short sleep
    conf = client.post("/api/proactive/shutdown-sleep", json={"action": "confirm", "target_date": today_d.isoformat()}).json()
    assert conf["ok"] is True
    assert conf["total_sleep_hours"] == 4.5
    # Morning check (08:30) triggers midday nap suggestion because last night's shutdown sleep <= 5h!
    nap_morn = proactive.check_nap_recovery_suggestion(now_dt=datetime(today_d.year, today_d.month, today_d.day, 8, 30))
    assert nap_morn is not None and nap_morn["type"] == "nap_suggestion"

    # 3. Daytime shutdown >= 15m (14:02 -> 16:08) asks once: "Từ HH:MM–HH:MM máy tắt, anh tính vào nhóm nào?"
    st_reset = proactive._load_state()
    st_reset["last_heartbeat_at"] = None
    st_reset["pending_gap"] = None
    st_reset["pending_shutdown_sleep"] = None
    proactive._save_state(st_reset)
    proactive.heartbeat(now_dt=datetime(today_d.year, today_d.month, today_d.day, 14, 2), idle_seconds=0)
    hb_day = proactive.heartbeat(now_dt=datetime(today_d.year, today_d.month, today_d.day, 16, 8), idle_seconds=0)
    day_gap = hb_day["pending_gap"]
    assert day_gap is not None
    assert day_gap["reason"] == "shutdown_day"
    assert day_gap["start_time"] == "14:00"
    assert day_gap["end_time"] == "16:10"
    assert "Từ 14:00–16:10 máy tắt, anh tính vào nhóm nào?" in day_gap["message"]

    # Resolve once -> never asks again!
    res_day = proactive.resolve_gap_segments(
        segments=[{"start_time": "14:00", "end_time": "16:10", "category": "work"}],
        target_date=today_d.isoformat(),
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 16, 9),
    )
    assert res_day["ok"] is True
    hb_after = proactive.heartbeat(now_dt=datetime(today_d.year, today_d.month, today_d.day, 16, 10), idle_seconds=0)
    assert hb_after["pending_gap"] is None

    # 4. Frontend & Tray static checks
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    tray_py = (root_dir / "modules" / "notifier" / "tray.py").read_text(encoding="utf-8")
    main_py = (root_dir / "main.py").read_text(encoding="utf-8")
    assert 'id="pref-windows-startup"' in index_html
    assert "(1 làn • bậc 5p)" in index_html
    assert "proactive_bundle" in app_js and "submitNapSuggestion" in app_js and "submitShutdownSleep" in app_js
    assert "actualBarsHtml" not in app_js
    assert "Mở Thư ký" in tray_py and "Thoát hẳn" in tray_py
    assert "--start-minimized" in main_py
