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
    assert "Từ 14:00–16:10 máy tắt, anh Hoàng tính vào nhóm nào?" in day_gap["message"]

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


def test_flow_20m_lock_unified_next_prompt_at(isolated_app) -> None:
    _client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")
    scheduler = ctx.get_service("scheduler")

    now_0 = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    today_iso = now_0.strftime("%Y-%m-%d")

    # Add an expired task to make sure even due tasks do NOT interrupt active 20p work Flow
    scheduler.add_item(
        title="Task đã qua giờ",
        target_date=today_iso,
        start_time="08:00",
        end_time="08:30",
        duration_minutes=30,
        item_type="task",
    )

    resp = proactive.respond_status_checkin(category="work", channel="in_app", now_dt=now_0)
    assert resp["ok"] is True
    expected_next = (now_0 + timedelta(minutes=20)).isoformat(timespec="seconds")
    assert resp["next_prompt_at"] == expected_next
    assert resp["next_inapp_prompt_at"] == expected_next
    assert resp["next_toast_prompt_at"] == expected_next

    # Before 20m (e.g. +15m): both in-app poll AND Windows Toast must strictly suppress prompts
    t_15 = now_0 + timedelta(minutes=15)
    p15 = proactive.poll_next_prompt(now_dt=t_15, idle_seconds=0)
    assert p15["should_prompt"] is False
    assert p15["prompt"] is None
    assert p15["next_prompt_at"] == expected_next

    toast_15 = proactive.dispatch_windows_toast_checkin(now_dt=t_15, idle_seconds=0)
    assert toast_15["sent"] is False
    assert toast_15["reason"] == "cooldown_active"

    # At/after +21m: prompt & toast resume normally
    t_21 = now_0 + timedelta(minutes=21)
    p21 = proactive.poll_next_prompt(now_dt=t_21, idle_seconds=0)
    assert p21["should_prompt"] is True
    assert p21["prompt"] is not None

    toast_21 = proactive.dispatch_windows_toast_checkin(now_dt=t_21, idle_seconds=0)
    assert toast_21["sent"] is True


def test_windows_toast_xml_escaping_and_no_browser_urls(monkeypatch, isolated_app) -> None:
    import windows_toasts
    from modules.notifier import toast as toast_mod

    client, ctx, _tmp = isolated_app
    shown_toasts: list[tuple[str, object]] = []

    class _FakeToaster:
        def __init__(self, app_text: str, notifierAUMID: str | None = None) -> None:
            self.app_text = app_text
            self.notifierAUMID = notifierAUMID
            self.on_activated = None

        def _activator_clsid(self):
            return None

        def show_toast(self, toast_obj) -> None:
            shown_toasts.append((str(self.notifierAUMID or ""), toast_obj))

    monkeypatch.setattr(toast_mod, "_TOASTER_CACHE", {})
    monkeypatch.setattr(toast_mod, "ensure_windows_aumid_registered", lambda *a, **kw: True)
    monkeypatch.setattr(windows_toasts, "InteractableWindowsToaster", _FakeToaster)

    payload = toast_mod.build_proactive_toast_payload(
        base_url="http://127.0.0.1:8765",
        title="Test & Kiểm tra <Toast>",
        message="Nội dung tiếng Việt 100%",
        token="tok123",
        ping_id=9,
    )
    assert len(payload["buttons"]) == 3
    for btn in payload["buttons"]:
        assert "callback_url" not in btn
        assert "http://" not in btn["arguments"] and "https://" not in btn["arguments"]
        assert "action=status" in btn["arguments"]

    xml_str = toast_mod._build_toast_xml(
        title=payload["title"],
        message=payload["message"],
        on_click_url="http://127.0.0.1:8765/",
        actions=payload["buttons"],
    )
    assert "Test &amp; Kiểm tra &lt;Toast&gt;" in xml_str
    assert "Học tập &amp; Làm việc" in xml_str
    assert "http://" not in xml_str and "https://" not in xml_str
    assert 'activationType="protocol"' not in xml_str
    assert "launch=" not in xml_str

    notifier = ctx.get_service("notifier")
    res = toast_mod.send_windows_toast_detailed(
        title=payload["title"],
        message=payload["message"],
        app_id="hoang.local.assistant.v2",
        on_click_url="http://127.0.0.1:8765/",
        actions=payload["buttons"],
        on_activated=notifier.handle_toast_activation,
    )
    assert res["ok"] is True
    assert res["method"] == "winrt_inprocess"
    assert len(shown_toasts) == 1
    toast_obj = shown_toasts[0][1]
    assert toast_obj.launch_action is None
    assert len(toast_obj.actions) == 3
    for act in toast_obj.actions:
        assert "http://" not in act.arguments and "https://" not in act.arguments

    # Verify sanitize_toast_arguments blocks protocol URLs
    assert toast_mod.sanitize_toast_arguments("http://127.0.0.1:8765/api/proactive/toast-action") == ""
    assert toast_mod.sanitize_toast_arguments("https://example.com") == ""

    # Verify /api/notifier/test-toast returns diagnostic fields with zero URLs
    api_res = client.post("/api/notifier/test-toast")
    assert api_res.status_code == 200
    body = api_res.json()
    assert body["ok"] is True
    assert len(body["buttons"]) == 3
    for btn in body["buttons"]:
        assert "http://" not in str(btn)


def test_windows_toast_inprocess_callbacks_update_sqlite_without_browser(monkeypatch, isolated_app) -> None:
    import time
    from types import SimpleNamespace
    import windows_toasts
    from modules.notifier import toast as toast_mod

    client, ctx, _tmp = isolated_app
    notifier = ctx.get_service("notifier")
    proactive = ctx.get_service("proactive")
    assert notifier is not None and proactive is not None

    emitted_events: list[dict] = []
    ctx.subscribe_event("toast_action_handled", lambda p: emitted_events.append(p))

    shown_toasts: list[object] = []

    class _FakeToaster:
        def __init__(self, app_text: str, notifierAUMID: str | None = None) -> None:
            self.on_activated = None

        def _activator_clsid(self):
            return None

        def show_toast(self, toast_obj) -> None:
            shown_toasts.append(toast_obj)

    monkeypatch.setattr(toast_mod, "_TOASTER_CACHE", {})
    monkeypatch.setattr(toast_mod, "ensure_windows_aumid_registered", lambda *a, **kw: True)
    monkeypatch.setattr(windows_toasts, "InteractableWindowsToaster", _FakeToaster)

    # 1. Dispatch 3-button Toast via Windows Toast layer and simulate WinRT on_activated click for "work"
    proactive.send_os_toast = True
    toast_out = client.post("/api/proactive/dispatch-toast?force=true").json()
    assert toast_out["sent"] is True
    assert toast_out["os_toast_dispatched"] is True
    assert len(shown_toasts) == 1

    work_btn = next(a for a in shown_toasts[0].actions if a.content == "Học tập & Làm việc")
    shown_toasts[0].on_activated(SimpleNamespace(arguments=work_btn.arguments))

    # Wait briefly for the daemon callback thread to finish SQLite update
    for _ in range(30):
        if len(emitted_events) >= 1:
            break
        time.sleep(0.02)
    assert len(emitted_events) == 1
    assert emitted_events[0]["action"] == "status"
    assert emitted_events[0]["category"] == "work"

    cad = client.get("/api/proactive/cadence").json()
    assert cad["last_category"] == "work"
    assert cad["in_app_interval_minutes"] == 20.0

    # Verify frontend poll & ui-sync endpoint expose the toast_event_seq without browser navigation
    sync_res = client.get("/api/notifier/ui-sync").json()
    assert sync_res["toast_event_seq"] >= 1
    assert sync_res["last_toast_event"]["category"] == "work"

    poll_res = client.get("/api/proactive/poll").json()
    assert poll_res["toast_event_seq"] == sync_res["toast_event_seq"]

    # 2. Simulate in-process callbacks for sleep & free status buttons + SQLite actual_time_logs
    today_d = date.today()
    t_0900 = datetime(today_d.year, today_d.month, today_d.day, 9, 0)
    t_0915 = datetime(today_d.year, today_d.month, today_d.day, 9, 15)
    r_s1 = notifier.handle_toast_activation("action=status&category=sleep&channel=toast", now_dt=t_0900)
    assert r_s1["handled"] is True
    r_s2 = notifier.handle_toast_activation("action=status&category=free&channel=toast", now_dt=t_0915)
    assert r_s2["handled"] is True and r_s2["result"]["confirmed_interval"]["category"] == "free"

    # 3. Simulate Ôkê / Vứt buttons for nap suggestion, shutdown_sleep, task_push_tomorrow
    nap_payload = toast_mod.build_confirm_toast_payload(
        action="nap",
        title="Đề xuất Ngủ bù trưa",
        message="Chèn Ngủ bù 45p nhé?",
        extra_params={"duration_minutes": 45, "start_time": "12:30", "target_date": today_d.isoformat()},
    )
    assert [b["label"] for b in nap_payload["buttons"]] == ["Ôkê", "Vứt"]
    r_nap = notifier.handle_toast_activation(nap_payload["buttons"][0]["arguments"], now_dt=t_0915)
    assert r_nap["handled"] is True and r_nap["result"]["accepted"] is True

    # Verify nap was persisted in actual_time_logs
    with ctx.db.session() as conn:
        nap_rows = conn.execute(
            "SELECT * FROM actual_time_logs WHERE log_date = ? AND source = 'nap_recovery'",
            (today_d.isoformat(),),
        ).fetchall()
        assert len(nap_rows) >= 1

    # Shutdown sleep dismiss & task push tomorrow accept
    sd_payload = toast_mod.build_confirm_toast_payload(
        action="shutdown_sleep",
        title="Xác nhận giờ ngủ",
        message="Đêm qua ngủ lúc 00:00?",
        ok_decision="confirm",
        dismiss_decision="dismiss",
    )
    r_sd = notifier.handle_toast_activation(sd_payload["buttons"][1]["arguments"], now_dt=t_0915)
    assert r_sd["handled"] is True and r_sd["result"]["dismissed"] is True

    task_res = client.post(
        "/api/scheduler/items",
        json={"title": "Việc test Toast đẩy ngày mai", "target_date": today_d.isoformat(), "duration_minutes": 30},
    ).json()
    task_id = task_res["id"]
    push_payload = toast_mod.build_confirm_toast_payload(
        action="task_push_tomorrow",
        title="Đẩy việc sang ngày mai",
        message="Đẩy vào hôm sau nhé?",
        extra_params={"task_id": task_id},
    )
    r_push = notifier.handle_toast_activation(push_payload["buttons"][0]["arguments"], now_dt=t_0915)
    assert r_push["handled"] is True
    tomorrow_iso = (today_d + timedelta(days=1)).isoformat()
    assert r_push["result"]["new_date"] == tomorrow_iso

    # 4. Simulate sleep_warning & summary_reminder toast buttons
    sw_payload = toast_mod.build_confirm_toast_payload(
        action="sleep_warning",
        title="Cảnh báo giấc ngủ",
        message="Ngủ ngay nhé!",
        ok_label="Ghi nhận bắt đầu Ngủ",
        dismiss_label="Đã hiểu",
        ok_decision="start_sleep",
        dismiss_decision="ack",
        extra_params={"night_key": f"{tomorrow_iso}:tier_4"},
    )
    r_sw = notifier.handle_toast_activation(sw_payload["buttons"][0]["arguments"], now_dt=t_0915)
    assert r_sw["handled"] is True
    assert f"{tomorrow_iso}:tier_4" in list(proactive._load_state().get("sleep_warnings_sent") or [])

    sum_payload = toast_mod.build_confirm_toast_payload(
        action="summary_reminder",
        title="Nhắc tổng kết ngày",
        message="Vào tổng kết ngày đi",
        ok_label="Ôkê",
        dismiss_label="Để lát nữa",
        extra_params={"slot": "evening", "target_date": today_d.isoformat()},
    )
    r_sum = notifier.handle_toast_activation(sum_payload["buttons"][0]["arguments"], now_dt=t_0915)
    assert r_sum["handled"] is True and r_sum["ui_event"]["open_summary"] is True


def test_overnight_sleep_d_minus_1_to_d_and_nap_threshold(isolated_app) -> None:
    _client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")
    journal = ctx.get_service("journal")

    today_d = date.today()
    yest_d = today_d - timedelta(days=1)
    yest_str = yest_d.isoformat()
    today_str = today_d.isoformat()

    # Case 1: D-1 23:00-24:00 (1h) + D 00:00-06:30 (6.5h) + D 23:30-24:00 (0.5h) => D overnight = 7.5h
    proactive.create_actual_log(yest_str, "23:00", "24:00", "sleep", note="Ngủ đêm hôm qua")
    proactive.create_actual_log(today_str, "00:00", "06:30", "sleep", note="Ngủ sáng nay")
    proactive.create_actual_log(today_str, "23:30", "24:00", "sleep", note="Ngủ khuya nay")

    an = journal.compute_daily_time_analytics(target_date=today_str)
    assert an["overnight_sleep_hours"] == 7.5
    assert an["overnight_sleep_breakdown"]["prev_night_tail_minutes"] == 60
    assert an["overnight_sleep_breakdown"]["day_sleep_minutes"] == 390
    assert an["overnight_sleep_breakdown"]["excluded_late_tail_minutes"] == 30

    hist = journal.list_analytics_history(limit=7)
    today_hist = next(r for r in hist if r["date"] == today_str)
    assert today_hist["sleep_hours"] == 7.5

    # Case 2: D-1 22:00-24:00 (2h) + D 00:00-04:00 (4h) = 6.0h (> 5h) => NO nap suggestion!
    with ctx.db.session() as conn:
        conn.execute("DELETE FROM actual_time_logs")
    proactive.create_actual_log(yest_str, "22:00", "24:00", "sleep")
    proactive.create_actual_log(today_str, "00:00", "04:00", "sleep")
    nap_6h = proactive.check_nap_recovery_suggestion(
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 0)
    )
    assert nap_6h is None

    # Case 3: D-1 23:00-24:00 (1h) + D 00:00-03:30 (3.5h) = 4.5h (<= 5h) => triggers nap suggestion!
    with ctx.db.session() as conn:
        conn.execute("DELETE FROM actual_time_logs")
    proactive.create_actual_log(yest_str, "23:00", "24:00", "sleep")
    proactive.create_actual_log(today_str, "00:00", "03:30", "sleep")
    nap_45h = proactive.check_nap_recovery_suggestion(
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 0)
    )
    assert nap_45h is not None
    assert nap_45h["last_night_sleep_hours"] == 4.5


def test_auto_merge_adjacent_ruler_blocks_and_empty_title_defaults(isolated_app) -> None:
    client, _ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()

    # Empty titles auto-assign clean 3-group names
    r_work = client.post(
        "/api/scheduler/items",
        json={"title": "   ", "target_date": today_iso, "start_time": "09:00", "end_time": "09:30", "time_category": "work"},
    )
    assert r_work.status_code == 200
    assert r_work.json()["title"] == "Học tập & Làm việc"

    r_sleep = client.post(
        "/api/scheduler/items",
        json={"title": "", "target_date": today_iso, "start_time": "12:00", "end_time": "12:30", "time_category": "sleep"},
    )
    assert r_sleep.status_code == 200
    assert r_sleep.json()["title"] == "Cố định / Ngủ"

    r_free = client.post(
        "/api/scheduler/items",
        json={"title": "", "target_date": today_iso, "start_time": "17:00", "end_time": "17:30", "time_category": "free"},
    )
    assert r_free.status_code == 200
    assert r_free.json()["title"] == "Sinh hoạt & Rảnh"

    # Two adjacent small "work" blocks 09:30-09:45 and 09:45-10:00 merge into the 09:00-10:00 block
    client.post(
        "/api/scheduler/items",
        json={"title": "Đọc tài liệu", "target_date": today_iso, "start_time": "09:30", "end_time": "09:45", "time_category": "work"},
    )
    client.post(
        "/api/scheduler/items",
        json={"title": "Viết ghi chú", "target_date": today_iso, "start_time": "09:45", "end_time": "10:00", "time_category": "work"},
    )

    an = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    work_morning = [b for b in an["ruler_blocks"] if b["category"] == "work" and b["start_min"] == 540]
    assert len(work_morning) == 1
    assert work_morning[0]["end_min"] == 600
    assert work_morning[0]["start_time"] == "09:00"
    assert work_morning[0]["end_time"] == "10:00"
    assert work_morning[0]["merged_count"] >= 3


def test_five_day_edit_lock_backend_and_readonly_history(isolated_app) -> None:
    client, _ctx, _tmp = isolated_app
    today_d = date.today()
    day_5 = (today_d - timedelta(days=5)).isoformat()
    day_6 = (today_d - timedelta(days=6)).isoformat()

    # Day -5 is STILL editable (within 5 days)
    ok_res = client.post(
        "/api/scheduler/items",
        json={"title": "Việc ngày -5", "target_date": day_5, "start_time": "10:00", "end_time": "11:00"},
    )
    assert ok_res.status_code == 200
    tl_5 = client.get(f"/api/scheduler/timeline?target_date={day_5}").json()
    assert tl_5["is_locked"] is False

    # Day -6 is LOCKED (> 5 days) -> HTTP 403 across scheduler, routine override, actual & journal
    locked_sched = client.post(
        "/api/scheduler/items",
        json={"title": "Việc ngày -6", "target_date": day_6, "start_time": "10:00", "end_time": "11:00"},
    )
    assert locked_sched.status_code == 403

    locked_ov = client.post(
        "/api/scheduler/routine-override",
        json={"override_date": day_6, "routine_key": "sleep-default", "title": "Ngủ", "start_time": "00:00", "end_time": "07:00"},
    )
    assert locked_ov.status_code == 403

    locked_act = client.post(
        "/api/proactive/actual",
        json={"log_date": day_6, "start_time": "09:00", "end_time": "10:00", "category": "work"},
    )
    assert locked_act.status_code == 403

    locked_slp = client.post(
        "/api/journal/sleep-hours",
        json={"sleep_hours": 7.0, "target_date": day_6},
    )
    assert locked_slp.status_code == 403

    tl_6 = client.get(f"/api/scheduler/timeline?target_date={day_6}").json()
    assert tl_6["is_locked"] is True


def test_elearning_vs_physical_room_capture_ruler_and_commute(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    capture_svc = ctx.get_service("capture")
    proactive = ctx.get_service("proactive")
    tomorrow_iso = (date.today() + timedelta(days=1)).isoformat()

    raw_schedule = (
        f"Lịch học {tomorrow_iso} 07:00 - 09:00 Giải tích 2 Phòng B101\n"
        f"Lịch học {tomorrow_iso} 06:30 - 08:00 Tiếng Anh chuyên ngành Phòng E-learning"
    )
    cap = capture_svc.process_input(
        input_type="text",
        raw_text=raw_schedule,
        user_prompt="Trích xuất lịch học",
    )
    analysis = cap["analysis"]
    assert analysis["category"] == "schedule"
    events = analysis["events"]
    assert len(events) == 2

    ev_b101 = next(e for e in events if "Giải tích" in e["title"])
    ev_el = next(e for e in events if "Tiếng Anh" in e["title"])
    assert ev_b101["is_elearning"] is False
    assert ev_b101["location"] == "B101"
    assert ev_b101["start_time"] == "07:00"
    assert ev_el["is_elearning"] is True
    assert ev_el["location"] == "E-learning"
    assert ev_el["start_time"] is None

    # Save schedule -> B101 appears on 24h ruler & adds 25p commute; E-learning ONLY in untimed/roadmap & 0 commute
    conf = capture_svc.confirm_capture(cap["id"], action="save_schedule")
    assert conf["saved_count"] == 2

    tl = client.get(f"/api/scheduler/timeline?target_date={tomorrow_iso}").json()
    assert any("Giải tích" in b["title"] for b in tl["timeline"])
    assert not any("Tiếng Anh" in b["title"] for b in tl["timeline"])
    el_untimed = next(u for u in tl["untimed_tasks"] if "Tiếng Anh" in u["title"])
    assert el_untimed["is_elearning"] is True

    an = client.get(f"/api/journal/time-analytics?target_date={tomorrow_iso}").json()
    assert any("Giải tích" in b["title"] for b in an["ruler_blocks"])
    assert not any("Tiếng Anh" in b["title"] for b in an["ruler_blocks"])

    # Wake anchor picks 07:00 B101 (-15p prep -25p commute = 06:20), completely ignoring 06:30 E-learning!
    now_eve = datetime.combine(date.today(), datetime.min.time()) + timedelta(hours=22)
    wa = proactive.compute_tomorrow_wake_anchor(now_dt=now_eve)
    assert "Giải tích" in (wa.get("earliest_event_title") or "")
    assert wa["needs_commute"] is True
    assert wa["wake_anchor_time"] == "06:20"


def test_manual_text_context_parser_and_lexicon(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    voice_svc = ctx.get_service("voice")
    voice_svc.learn_lexicon_entry("đồ an", "đồ án", category="work")

    text = "Hôm nay sáng 8 rưỡi ôn Giải tích rồi chiều 2h đến 4h code đồ an, tối 19h tập gym"
    intent = client.post("/api/voice/classify-intent", json={"transcript": text, "has_image": False}).json()
    assert intent["intent"] == "schedule" and intent["confident"] is True

    plan = client.post("/api/voice/plan", json={"transcript": text}).json()
    assert plan["target_date"] == date.today().isoformat()
    assert plan["detected_date_label"] == "Hôm nay"
    items = plan["proposed_items"]
    assert len(items) == 3

    by_title = {it["title"]: it for it in items}
    math_it = next(v for k, v in by_title.items() if "Giải tích" in k)
    proj_it = next(v for k, v in by_title.items() if "đồ án" in k.lower())
    gym_it = next(v for k, v in by_title.items() if "gym" in k.lower())

    assert math_it["start_time"] == "08:30"
    assert math_it["time_category"] == "work"
    assert proj_it["start_time"] == "14:00"
    assert proj_it["end_time"] == "16:00"
    assert proj_it["time_category"] == "work"
    assert gym_it["start_time"] == "19:00"
    assert gym_it["time_category"] == "free"


def test_nuanced_29_word_mood_single_and_cross_group_combo(isolated_app) -> None:
    client, ctx, _tmp = isolated_app

    # 1. Verify exact 5 mood groups (29 unique Vietnamese words) & 4 intensities
    cat = client.get("/api/proactive/mood-catalog").json()
    groups = cat["groups"]
    assert len(groups) == 5
    all_words = [w for g in groups for w in g["words"]]
    assert len(all_words) == 29
    assert len(set(all_words)) == 29
    assert cat["intensities"] == ["thoáng qua", "âm ỉ", "trào dâng", "dữ dội"]

    # 2. Single word + intensity
    r1 = client.post(
        "/api/proactive/mood",
        json={"words": ["Bất an"], "intensity": "âm ỉ"},
    ).json()
    assert r1["ok"] is True
    assert r1["phrase"] == "Bất an"
    assert r1["intensity"] == "âm ỉ"
    assert r1["entry"]["mood_words"] == "Bất an"
    assert r1["entry"]["intensity"] == "âm ỉ"
    assert "Bất an (âm ỉ)" in r1["entry"]["compact_note"]

    # 3. Cross-group 2-word combo ("Vừa [A] vừa [B]") + intensity
    r2 = client.post(
        "/api/proactive/mood",
        json={"words": ["Chơi vơi", "Hụt hẫng"], "intensity": "trào dâng"},
    ).json()
    assert r2["ok"] is True
    assert r2["phrase"] == "Vừa Chơi vơi vừa Hụt hẫng"
    assert r2["groups"] == ["roi_boi", "buon"]
    assert r2["intensity"] == "trào dâng"
    assert r2["entry"]["mood_words"] == "Chơi vơi|Hụt hẫng"
    assert "Vừa Chơi vơi vừa Hụt hẫng (trào dâng)" in r2["entry"]["compact_note"]

    # 4. Self-reflection Q&A summarizes the nuanced emotion shifts concisely
    qa = client.post(
        "/api/qa/ask",
        json={"question": "Cảm xúc hôm nay của mình biến động thế nào?"},
    ).json()
    assert qa["search_engine"] == "local_self_analytics"
    assert "Vừa Chơi vơi vừa Hụt hẫng" in qa["answer"]
    assert "trào dâng" in qa["answer"]


def test_dynamic_user_profile_addressing_male_and_female(isolated_app) -> None:
    from core.preferences import get_user_addressing
    from modules.notifier.service import NotifierService

    client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")

    # 1. Default profile: Hoàng / male -> anh Hoàng
    prefs0 = client.get("/api/preferences").json()
    assert prefs0["profile"] == {"user_name": "Hoàng", "gender": "male"}
    assert get_user_addressing(prefs0)["full_address"] == "anh Hoàng"

    # 2. Switch to female profile ("Lan", "female") -> chị Lan / Chị Lan / Thư ký của Lan
    upd = client.patch(
        "/api/preferences",
        json={"profile": {"user_name": "Lan", "gender": "female"}},
    ).json()
    assert upd["profile"] == {"user_name": "Lan", "gender": "female"}
    assert upd["urgency_tiers"]["tier_4"]["label"] == "Em nhắc chị"
    assert get_user_addressing(upd)["full_address"] == "chị Lan"
    assert get_user_addressing(upd)["app_title"] == "Thư ký của Lan"

    today_d = date.today()
    today_iso = today_d.isoformat()

    # 3. Proactive status check, task check, summary reminder, sleep warning & toast use "chị Lan"
    poll = proactive.poll_next_prompt(
        force_status=True,
        idle_seconds=0,
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 10, 0),
    )
    assert "chị Lan" in poll["prompt"]["message"]

    t_lazy = client.post(
        "/api/scheduler/items",
        json={"title": "Đọc tài liệu", "target_date": today_iso, "start_time": "08:00", "end_time": "09:00"},
    ).json()
    res_lazy = client.post("/api/proactive/task-check", json={"task_id": t_lazy["id"], "decision": "not_done"}).json()
    assert "chị Lan" in res_lazy["message"]
    assert res_lazy["follow_up_question"] == "Đẩy vào hôm sau nhé chị Lan?"

    res_done = client.post("/api/proactive/task-check", json={"task_id": t_lazy["id"], "decision": "done"}).json()
    assert res_done["ok"] is True

    eve = proactive.check_summary_reminder(now_dt=datetime(today_d.year, today_d.month, today_d.day, 21, 30), consume=False)
    assert eve is not None and eve["message"] == "Chị Lan ơi vào tổng kết ngày đi"

    sw = proactive.check_causal_sleep_warning(now_dt=datetime(today_d.year, today_d.month, today_d.day, 23, 55), consume=False)
    assert sw is not None and ("chị Lan" in sw["message"] or "chị Lan" in sw.get("headline", ""))

    toast_res = proactive.dispatch_windows_toast_checkin(force=True, now_dt=datetime(today_d.year, today_d.month, today_d.day, 11, 0))
    assert toast_res["payload"]["title"] == "Thư ký của Lan hỏi thăm"
    assert "chị Lan" in toast_res["payload"]["message"]

    notifier = NotifierService(ctx, send_os_toast=False)
    test_toast = notifier.notify_next_action_now()
    assert test_toast["title"] == "Thư ký của Lan (Test thông báo)"
    assert "chị Lan" in test_toast["message"]


def test_minimalist_daily_notes_and_preserved_tab3_data(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()
    yday_iso = (date.today() - timedelta(days=1)).isoformat()

    # Seed existing Lịch sử lưu lịch (captures) & 5W1H Review kiến thức
    cap = client.post("/api/capture/text", json={"raw_text": "Họp nhóm đồ án lúc 15:00 ngày mai"}).json()
    assert cap.get("id") is not None
    kr = client.post(
        "/api/journal/knowledge-review",
        json={"content": "Hôm nay học về HTTP cache và ETag giúp giảm băng thông.", "target_date": today_iso, "use_gemini": False},
    ).json()
    assert kr["ok"] is True

    # Create minimalist daily notes (auto-dated today + explicit yesterday)
    n1 = client.post("/api/journal/daily-notes", json={"content": "Ghi chú nhanh: kiểm tra đề cương"}).json()
    assert n1["ok"] is True
    assert n1["note"]["note_date"] == today_iso
    assert "kiểm tra đề cương" in n1["note"]["content"]

    n2 = client.post(
        "/api/journal/daily-notes",
        json={"content": "Ghi chú hôm qua cần nhớ", "note_date": yday_iso},
    ).json()
    assert n2["ok"] is True and n2["note"]["note_date"] == yday_iso

    # Edit note content while preserving note_date
    patched = client.patch(
        f"/api/journal/daily-notes/{n1['note']['id']}",
        json={"content": "Ghi chú nhanh: đã cập nhật đề cương"},
    ).json()
    assert patched["note"]["note_date"] == today_iso
    assert patched["note"]["content"] == "Ghi chú nhanh: đã cập nhật đề cương"

    # List grouped by date + filter by date
    all_notes = client.get("/api/journal/daily-notes").json()
    assert len(all_notes["items"]) == 2
    assert [g["note_date"] for g in all_notes["grouped"]] == [today_iso, yday_iso]

    only_yday = client.get(f"/api/journal/daily-notes?note_date={yday_iso}").json()
    assert len(only_yday["items"]) == 1 and only_yday["items"][0]["id"] == n2["note"]["id"]

    # Confirm Lịch sử lưu lịch & 5W1H Review kiến thức remain 100% preserved
    captures_after = client.get("/api/capture/recent").json()
    assert any(c["id"] == cap["id"] for c in captures_after)
    kr_after = client.get(f"/api/journal/knowledge-review?target_date={today_iso}").json()
    assert "ETag" in kr_after["condensed_text"]

    # Verify UI HTML contains Tab 3 'Ghi chú', 'Lịch sử lưu lịch', profile fields & keyboard confirm markers
    html = client.get("/").text
    assert 'data-main-tab="ai">Ghi chú</button>' in html
    assert "<h3>Lịch sử lưu lịch</h3>" in html
    assert 'id="quick-notes-panel"' in html
    assert 'id="pref-profile-name"' in html
    assert 'id="pref-profile-gender"' in html
    assert 'data-kbd-confirm="true"' in html


def test_global_search_accent_insensitive_across_all_4_tabs(isolated_app) -> None:
    client, _ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()

    # Tab 1: Schedule item
    s_res = client.post(
        "/api/scheduler/items",
        json={"title": "Ôn Giải tích chương 2", "target_date": today_iso, "start_time": "19:00", "end_time": "20:00"},
    )
    assert s_res.status_code == 200

    # Tab 3: Daily note, 5W1H knowledge review & Q&A
    dn_res = client.post(
        "/api/journal/daily-notes",
        json={"content": "Ghi chú ôn thi giải tích nâng cao", "note_date": today_iso},
    )
    assert dn_res.status_code == 200

    kr_res = client.post(
        "/api/journal/knowledge-review",
        json={"content": "Tích phân giải tích 5W1H; Áp dụng tính diện tích; Xem lại từng phần.", "target_date": today_iso, "use_gemini": False},
    )
    assert kr_res.status_code == 200

    qa_res = client.post(
        "/api/qa/restore",
        json={
            "category_name": "Toán học",
            "essence_summary": "Giải tích cơ bản",
            "domain_key": "math",
            "items": [{"subtopic": "Tích phân", "question": "Định nghĩa tích phân giải tích?", "answer": "Giới hạn tổng Riemann.", "sources": []}],
        },
    )
    assert qa_res.status_code == 200

    # Tab 4: Finance transaction & debt
    tx_res = client.post(
        "/api/finance/transactions",
        json={"tx_type": "expense_consumption", "amount": 45000, "description": "Ăn trưa cơm tấm", "tx_date": today_iso},
    )
    assert tx_res.status_code == 200

    debt_res = client.post(
        "/api/finance/transactions",
        json={"tx_type": "lend", "amount": 500000, "counterparty": "Minh", "description": "Cho Minh mượn", "tx_date": today_iso},
    )
    assert debt_res.status_code == 200

    # Accent-insensitive query: "giai tich" hits schedule, daily_note, knowledge, qa
    q1 = client.get("/api/search?q=giai%20tich").json()
    hit_types = {r["type"] for r in q1["results"]}
    assert {"schedule", "daily_note", "knowledge", "qa"}.issubset(hit_types)
    assert q1["counts"].get("schedule", 0) >= 1
    assert q1["counts"].get("daily_note", 0) >= 1
    assert q1["counts"].get("knowledge", 0) >= 1
    assert q1["counts"].get("qa", 0) >= 1

    # Accent-insensitive query: "an trua" hits finance_tx
    q2 = client.get("/api/search?q=an%20trua").json()
    assert any(r["type"] == "finance_tx" and r["amount"] == 45000 for r in q2["results"])

    # Query "minh" hits both finance_tx and finance_debt
    q3 = client.get("/api/search?q=minh").json()
    assert any(r["type"] == "finance_debt" and r["title"] == "Minh" for r in q3["results"])
    assert any(r["type"] == "finance_tx" for r in q3["results"])


def test_auto_backup_rotation_max_5_and_full_relational_restore_roundtrip(isolated_app, tmp_path: Path) -> None:
    client, _ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()

    # 1. Seed rich relational data across all tables
    g = client.post("/api/goals/items", json={"title": "Mục tiêu tuần: Đạt điểm A", "priority": 4, "scope": "week"}).json()
    sched = client.post(
        "/api/scheduler/items",
        json={"title": "Học thuật toán đồ thị", "target_date": today_iso, "start_time": "09:00", "end_time": "10:30", "goal_id": g["id"]},
    ).json()
    assert sched["goal_id"] == g["id"]

    client.post("/api/journal/daily-notes", json={"content": "Ghi chú quan trọng backup", "note_date": today_iso})
    client.post(
        "/api/journal/knowledge-review",
        json={"content": "Dijkstra tìm đường đi ngắn nhất; Áp dụng bản đồ; Xem lại heap.", "target_date": today_iso, "use_gemini": False},
    )

    acc_fpt_res = client.post(
        "/api/finance/accounts",
        json={"name": "FPT", "account_group": "other_asset", "asset_subtype": "stock_vn", "stock_symbol": "FPT", "quantity": 100, "cost_price": 120000},
    ).json()
    acc_fpt = acc_fpt_res["account"]
    assert acc_fpt["stock_symbol"] == "FPT"

    dash_accs = client.get("/api/finance/dashboard").json()["accounts"]
    bank_id = next(a["id"] for a in dash_accs if a["account_group"] == "bank")
    client.post("/api/finance/transactions", json={"tx_type": "income", "amount": 10000000, "account_id": bank_id, "description": "Lương", "tx_date": today_iso})
    client.post("/api/finance/transactions", json={"tx_type": "expense_consumption", "amount": 50000, "account_id": bank_id, "description": "Cà phê", "tx_date": today_iso})
    client.post("/api/finance/transactions", json={"tx_type": "lend", "amount": 500000, "account_id": bank_id, "counterparty": "Lan", "description": "Cho Lan vay", "tx_date": today_iso})

    orig_dash = client.get("/api/finance/dashboard").json()
    orig_nav = orig_dash["summary"]["nav"]

    # 2. Trigger 7 auto-backups -> rotating store must keep strictly <= 5 files without secrets
    for _ in range(7):
        res_b = client.post("/api/backup/auto-now")
        assert res_b.status_code == 200
        assert res_b.json()["created"] is True

    backup_files = sorted((tmp_path / "backups").glob("auto_backup_*.json"))
    assert len(backup_files) == 5
    auto_list = client.get("/api/backup/auto-list").json()
    assert auto_list["max_keep"] == 5
    assert len(auto_list["backups"]) == 5
    latest_text = backup_files[-1].read_text(encoding="utf-8")
    assert "app_settings" not in latest_text

    # Path traversal / invalid filename guard
    assert client.post("/api/backup/auto-restore/..%2Ftest_update.db").status_code in (400, 404)
    assert client.post("/api/backup/auto-restore/invalid.json").status_code == 400

    # 3. Export & restore into a brand-new isolated SQLite DB in %TEMP%
    exported = client.get("/api/backup/export").json()
    assert "app_settings" not in exported["tables"]

    fresh_dir = tmp_path / "fresh_restore"
    fresh_cfg = AppConfig(
        host="127.0.0.1",
        port=8797,
        db_path=fresh_dir / "assistant.db",
        captures_dir=fresh_dir / "captures",
        gemini_secret_path=fresh_dir / "gemini_secret.json",
    )
    fresh_app, _reg, _fresh_ctx = create_app(
        fresh_cfg,
        build_default_modules(enable_desktop_hotkey=False, enable_tray=False, send_os_toast=False),
        start_backgrounds=False,
    )
    with TestClient(fresh_app) as fresh_client:
        r1 = fresh_client.post("/api/backup/restore", json=exported)
        assert r1.status_code == 200
        assert r1.json()["ok"] is True

        restored_tl = fresh_client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
        restored_item = next(b for b in restored_tl["timeline"] if b["title"] == "Học thuật toán đồ thị")
        restored_goals = fresh_client.get("/api/goals/context").json()["goals"]
        assert any(g_row["id"] == restored_item["goal_id"] and g_row["title"] == "Mục tiêu tuần: Đạt điểm A" for g_row in restored_goals)

        restored_notes = fresh_client.get("/api/journal/daily-notes").json()["items"]
        assert any(n["content"] == "Ghi chú quan trọng backup" for n in restored_notes)

        restored_kr = fresh_client.get(f"/api/journal/knowledge-review?target_date={today_iso}").json()
        assert "Dijkstra" in restored_kr["condensed_text"]

        restored_dash = fresh_client.get("/api/finance/dashboard").json()
        assert restored_dash["summary"]["nav"] == orig_nav
        assert any(a["stock_symbol"] == "FPT" and a["quantity"] == 100 for a in restored_dash["accounts"])
        assert len(restored_dash["debts"]) == 1 and restored_dash["debts"][0]["counterparty"] == "Lan"
        assert len(restored_dash["transactions"]) == 3

        # 4. Second restore (idempotent check: zero duplicates created)
        r2 = fresh_client.post("/api/backup/restore", json=exported)
        assert r2.status_code == 200
        assert len(fresh_client.get("/api/journal/daily-notes").json()["items"]) == 1
        assert len(fresh_client.get("/api/finance/dashboard").json()["transactions"]) == 3


def test_ux_polish_smart_cmd_palette_loading_and_clean_assets(isolated_app) -> None:
    _client, _ctx, _tmp = isolated_app
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    for html_id in (
        'id="btn-prev-day"',
        'id="btn-next-day"',
        'id="quick-note-search"',
        'id="kr-search-input"',
        'id="btn-auto-backup-now"',
        'id="auto-backup-list"',
    ):
        assert html_id in index_html

    assert ".btn.is-loading" in styles_css
    assert ".ruler-ticks-layer" in styles_css

    for js_sym in ("withButtonBusy", "buildSmartPaletteActions", "jumpToDate", "finance-quick-modal"):
        assert js_sym in app_js

    for dead_sym in ("window.prompt(", "setupNotesHandlers", "setupQAHandlers", "switchRightPane"):
        assert dead_sym not in app_js

    for raw_emoji in ("🎯", "📸", "⚙️", "📎", "🔍", "📒", "🎤", "✨", "⚡", "🔒", "🔔"):
        assert raw_emoji not in index_html
        assert raw_emoji not in app_js


def test_portal_parser_and_100_percent_deduplication(isolated_app) -> None:
    client, _ctx, _tmp = isolated_app
    today_d = date.today()
    d_str = today_d.strftime("%d/%m/%Y")
    d_iso = today_d.isoformat()

    portal_html = f"""
    <html>
      <head><title>Thời khóa biểu &amp; Lịch thi sinh viên</title></head>
      <body>
        <table>
          <tr><th>Môn học</th><th>Ngày</th><th>Tiết / Giờ</th><th>Phòng</th><th>Giảng viên</th></tr>
          <tr><td>Giải tích 2</td><td>{d_str}</td><td>07:00 - 09:15</td><td>B101</td><td>TS. Hùng</td></tr>
          <tr><td>Kỹ năng mềm</td><td>{d_str}</td><td>09:30 - 11:30</td><td>E-learning</td><td>ThS. Lan</td></tr>
          <tr><td>Lịch thi Cấu trúc dữ liệu</td><td>{d_str}</td><td>13:30 - 15:00</td><td>A204</td><td>Phòng thi cuối kỳ</td></tr>
        </table>
        <div class="thong-bao">Thông báo nghỉ học môn Vật lý đại cương ngày {d_str} để bảo trì phòng thí nghiệm</div>
        <table>
          <tr><th>Nội dung</th><th>Học phí phải đóng</th></tr>
          <tr><td>Học phí HK1 2026-2027</td><td>6.500.000 đ</td></tr>
        </table>
      </body>
    </html>
    """

    # 1. First scan extracts physical room class, E-learning class, exam (Deadline), announcement & tuition
    scan1 = client.post(
        "/api/portal/scan-dom",
        json={"page_url": "https://portal.edu.ut.edu.vn/lich-hoc", "page_title": "Portal UTH", "html": portal_html},
    ).json()
    assert scan1["ok"] is True
    assert scan1["duplicate_count"] == 0
    assert len(scan1["schedule_items"]) == 3
    assert len(scan1["announcements"]) >= 1
    assert len(scan1["tuition_items"]) == 1
    assert scan1["tuition_items"][0]["amount"] == 6_500_000

    b101 = next(x for x in scan1["schedule_items"] if "Giải tích" in x["title"])
    el_cls = next(x for x in scan1["schedule_items"] if "Kỹ năng" in x["title"])
    exam = next(x for x in scan1["schedule_items"] if "Cấu trúc dữ liệu" in x["title"])
    assert b101["is_elearning"] is False and b101["location"] == "B101" and b101["start_time"] == "07:00"
    assert el_cls["is_elearning"] is True and el_cls["location"] == "E-learning" and el_cls["start_time"] is None
    assert exam["is_exam"] is True and exam["item_type"] == "exam"

    # 2. Apply approved items
    app_res = client.post("/api/portal/apply").json()
    assert app_res["ok"] is True
    assert app_res["saved_schedule_count"] == 3
    assert app_res["saved_notes_count"] >= 1
    assert app_res["saved_tuition_count"] == 1

    # Verify routing: B101 on 24h timeline, E-learning ONLY in untimed/roadmap, exam in Deadline group
    tl = client.get(f"/api/scheduler/timeline?target_date={d_iso}").json()
    assert any("Giải tích" in b["title"] for b in tl["timeline"])
    assert not any("Kỹ năng" in b["title"] for b in tl["timeline"])
    assert any("Kỹ năng" in u["title"] and u["is_elearning"] is True for u in tl["untimed_tasks"])
    exam_blk = next(b for b in tl["timeline"] if "Cấu trúc dữ liệu" in b["title"])
    assert exam_blk["color_group"] == "deadline"

    # 3. Second scan of identical DOM -> 100% deduplicated (zero new items)
    scan2 = client.post(
        "/api/portal/scan-dom",
        json={"page_url": "https://portal.edu.ut.edu.vn/lich-hoc", "page_title": "Portal UTH", "html": portal_html},
    ).json()
    assert scan2["new_count"] == 0
    assert scan2["duplicate_count"] >= 5


def test_overnight_sleep_all_edge_cases_synced(isolated_app) -> None:
    client, ctx, _tmp = isolated_app
    proactive = ctx.get_service("proactive")
    journal = ctx.get_service("journal")

    today_d = date.today()
    yest_d = today_d - timedelta(days=1)
    yest_str = yest_d.isoformat()
    today_str = today_d.isoformat()

    # Case A: 22:30 (D-1) -> 06:00 (D) saved via sleep-hours endpoint => 7.5h synced everywhere, NO nap suggestion
    res_a = client.post(
        "/api/journal/sleep-hours",
        json={"sleep_hours": 7.5, "target_date": today_str, "sleep_start": "22:30", "sleep_end": "06:00"},
    ).json()
    assert res_a["ok"] is True
    an_today = res_a["analytics"]
    assert an_today["overnight_sleep_hours"] == 7.5
    assert an_today["overnight_sleep_breakdown"]["prev_night_tail_minutes"] == 90
    assert an_today["overnight_sleep_breakdown"]["morning_sleep_minutes"] == 360

    an_yest = client.get(f"/api/journal/time-analytics?target_date={yest_str}").json()
    assert any(b["start_time"] == "22:30" and b["end_time"] == "24:00" and b["category"] == "sleep" for b in an_yest["ruler_blocks"])

    sum_a = client.post("/api/journal/summary", json={"target_date": today_str}).json()
    assert "Ngủ xuyên đêm 7.5h" in sum_a["summary_text"]

    perf_a = client.get(f"/api/journal/performance?scope=day&target_date={today_str}").json()
    assert perf_a["sleep_hours"] == 7.5
    assert proactive.check_nap_recovery_suggestion(now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 0)) is None

    # Case B: Symmetric early sleep 19:30-24:00 on D must NOT double-count between D and D+1
    with ctx.db.session() as conn:
        conn.execute("DELETE FROM daily_morning_logs")
        conn.execute("DELETE FROM daily_routine_overrides")
        conn.execute("DELETE FROM actual_time_logs")
    proactive.create_actual_log(today_str, "19:30", "24:00", "sleep")
    ov_d = journal.compute_overnight_sleep_minutes(today_str, actual_only=True)
    assert ov_d["excluded_late_tail_minutes"] == 270
    assert ov_d["day_sleep_minutes"] == 0
    tmr_str = (today_d + timedelta(days=1)).isoformat()
    ov_tmr = journal.compute_overnight_sleep_minutes(tmr_str, actual_only=True)
    assert ov_tmr["prev_night_tail_minutes"] == 270

    # Case C: Late sleep after midnight 01:30-05:30 (4.0h <= 5h) -> 24h chart shows 4.0h (no phantom 00:00-08:00), triggers nap
    with ctx.db.session() as conn:
        conn.execute("DELETE FROM actual_time_logs")
    proactive.create_actual_log(today_str, "01:30", "05:30", "sleep")
    an_late = journal.compute_daily_time_analytics(target_date=today_str)
    assert an_late["sleep_hours"] == 4.0
    assert an_late["overnight_sleep_hours"] == 4.0
    nap_late = proactive.check_nap_recovery_suggestion(now_dt=datetime(today_d.year, today_d.month, today_d.day, 9, 0))
    assert nap_late is not None and nap_late["last_night_sleep_hours"] == 4.0

    # Case D: Dragging/editing sleep block on 24h ruler updates overnight total immediately
    with ctx.db.session() as conn:
        conn.execute("DELETE FROM actual_time_logs")
    client.post(
        "/api/scheduler/routine-override",
        json={"override_date": yest_str, "routine_key": "sleep-overnight-pm", "title": "Giờ ngủ đêm", "start_time": "23:00", "end_time": "24:00", "category": "sleep"},
    )
    client.post(
        "/api/scheduler/routine-override",
        json={"override_date": today_str, "routine_key": "sleep-default", "title": "Giờ ngủ", "start_time": "00:00", "end_time": "06:30", "category": "sleep"},
    )
    an_edit = client.get(f"/api/journal/time-analytics?target_date={today_str}").json()
    assert an_edit["overnight_sleep_hours"] == 7.5


def test_sqlite_auto_vacuum_and_safe_vacuum_preserves_all_data(isolated_app) -> None:
    client, _ctx, _tmp = isolated_app
    today_iso = date.today().isoformat()

    # Seed user data across tables
    s_res = client.post("/api/scheduler/items", json={"title": "Giữ nguyên sau VACUUM", "target_date": today_iso, "start_time": "09:00", "end_time": "10:00"})
    assert s_res.status_code == 200
    n_res = client.post("/api/journal/daily-notes", json={"content": "Ghi chú an toàn tuyệt đối", "note_date": today_iso})
    assert n_res.status_code == 200
    f_res = client.post("/api/finance/transactions", json={"tx_type": "income", "amount": 250000, "description": "Thu nhập an toàn", "tx_date": today_iso})
    assert f_res.status_code == 200

    st = client.get("/api/system/storage").json()
    assert st["auto_vacuum_mode"] == "INCREMENTAL"
    assert st["total_bytes"] > 0

    vac = client.post("/api/system/vacuum").json()
    assert vac["ok"] is True
    assert vac["integrity_ok"] is True
    assert vac["auto_vacuum_mode"] == "INCREMENTAL"
    assert vac["db_bytes_before"] > 0
    assert vac["db_bytes_after"] > 0

    # Verify 100% user data preserved
    tl = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert any(b["title"] == "Giữ nguyên sau VACUUM" for b in tl["timeline"])
    notes = client.get("/api/journal/daily-notes").json()["items"]
    assert any(n["content"] == "Ghi chú an toàn tuyệt đối" for n in notes)
    dash = client.get(f"/api/finance/dashboard?scope=month&date={today_iso}").json()
    assert dash["summary"]["nav"] == 250000


def test_v219_ui_financial_statement_office_shortcuts_and_no_quick_cmd(isolated_app) -> None:
    _client, _ctx, _tmp = isolated_app
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="btn-open-cmd-palette"' not in index_html
    assert "Ctrl+K" not in index_html
    for marker in (
        'id="btn-portal-sync"',
        'id="fin-balance-sheet"',
        'id="fin-allocation-chart"',
        'id="fin-inline-quick-entry"',
        'id="office-tooltip"',
        "btn-summary-highlight",
        'id="btn-vacuum-db"',
        'id="pref-portal-url"',
    ):
        assert marker in index_html

    for css_cls in (".btn-summary-highlight", ".office-tooltip", ".fin-statement-grid", ".fin-qe-pill"):
        assert css_cls in styles_css

    for js_sym in (
        "renderFinanceBalanceSheet",
        "renderFinanceAssetAllocation",
        "setupOfficeTooltips",
        "setupPortalSyncHandlers",
        "triggerContextNewAction",
        "triggerContextSaveAction",
        "triggerContextRefreshAction",
    ):
        assert js_sym in app_js

    for raw_emoji in ("🎯", "📸", "⚙️", "📎", "🔍", "📒", "🎤", "✨", "⚡", "🔒", "🔔"):
        assert raw_emoji not in index_html
        assert raw_emoji not in app_js
