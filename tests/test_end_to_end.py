"""End-to-end automated tests for security, onboarding, scheduler, voice, capture, and notifier."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from core.config import AppConfig
from core.server import create_app
from modules import build_default_modules
from tests.mock_data import (
    create_mock_capture_image,
    get_mock_onboarding_bundle,
    get_mock_portal_html,
)


@pytest.fixture()
def client_and_ctx(tmp_path: Path):
    db_path = tmp_path / "test_assistant.db"
    cfg = AppConfig(
        host="127.0.0.1",
        port=8799,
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
        yield client, ctx, tmp_path


def test_security_forbids_non_loopback_host(tmp_path: Path):
    with pytest.raises(ValueError, match="127.0.0.1"):
        AppConfig(host="0.0.0.0", port=8765, db_path=tmp_path / "bad.db")


def test_local_pin_auth_flow(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx

    # Initially unlocked
    assert client.get("/api/auth/status").json()["locked"] is False

    # Setup PIN
    res = client.post("/api/auth/setup", json={"current_pin": "", "new_pin": "2580"})
    assert res.status_code == 200

    # Lock clears cookie -> protected API returns 401
    client.post("/api/auth/lock")
    assert client.get("/api/goals/context").status_code == 401

    # Wrong PIN rejected
    assert client.post("/api/auth/login", json={"pin": "0000"}).status_code == 401

    # Correct PIN unlocks
    assert client.post("/api/auth/login", json={"pin": "2580"}).status_code == 200
    assert client.get("/api/goals/context").status_code == 200

    # Disable PIN
    assert client.post("/api/auth/disable", json={"pin": "2580"}).status_code == 200
    assert client.get("/api/auth/status").json()["pin_enabled"] is False


def test_onboarding_and_current_goals_strict_grounding(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx

    # Before onboarding: timeline Next Action must prompt onboarding
    today_str = date.today().isoformat()
    tl_before = client.get(f"/api/scheduler/timeline?target_date={today_str}").json()
    assert tl_before["onboarding_completed"] is False
    assert tl_before["next_action"]["kind"] == "onboarding_required"

    # Save initial Current Goals
    bundle = get_mock_onboarding_bundle()
    res = client.post("/api/goals/onboarding", json=bundle)
    assert res.status_code == 200
    assert res.json()["onboarding_completed"] is True

    # Timeline free slots now recommend ONLY from current goals / free_time_activities
    tl_after = client.get(f"/api/scheduler/timeline?target_date={today_str}").json()
    suggestions = [f["suggestion"]["title"] for f in tl_after["free_slots"] if f.get("suggestion")]
    assert any("Giải tích" in s or "Python" in s for s in suggestions)

    # Replace Current Goals completely -> old goals must NEVER appear again
    new_bundle = {
        "goals": [{"title": "Luyện thi IELTS 7.5", "priority": 5, "keywords": "ielts, listening"}],
        "fixed_routines": [{"title": "Ngủ đêm", "start_time": "23:00", "end_time": "06:30", "days_of_week": "daily"}],
        "free_time_activities": [{"title": "Nghe 1 bài IELTS Listening", "goal_title": "Luyện thi IELTS 7.5", "est_minutes": 25, "priority": 5}],
        "replace_existing": True,
    }
    client.post("/api/goals/onboarding", json=new_bundle)
    tl_replaced = client.get(f"/api/scheduler/timeline?target_date={today_str}").json()
    new_suggestions = [f["suggestion"]["title"] for f in tl_replaced["free_slots"] if f.get("suggestion")]
    assert new_suggestions
    assert all("IELTS" in s for s in new_suggestions)
    assert all("Giải tích" not in s and "Python" not in s for s in new_suggestions)


def test_voice_to_plan_conflict_and_goal_matching(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    today_str = date.today().isoformat()
    # Add an existing class at 14:00-15:30 to test conflict detection
    client.post(
        "/api/scheduler/items",
        json={
            "title": "Học trên lớp Toán rời rạc",
            "target_date": today_str,
            "start_time": "14:00",
            "end_time": "15:30",
            "item_type": "fixed_class",
            "priority": 5,
        },
    )

    # Single utterance = strictly ONE task, with conflict detection & goal matching
    voice_res1 = client.post(
        "/api/voice/plan",
        json={
            "transcript": "Hôm nay lúc 14h30 họp nhóm đồ án Python",
            "target_date": today_str,
        },
    )
    assert voice_res1.status_code == 200
    data = voice_res1.json()
    assert len(data["proposed_items"]) == 1

    # Conflict detected for 14:30 meeting overlapping 14:00-15:30 class
    assert len(data["conflicts"]) >= 1
    assert any("14:30" in c["message"] or "họp nhóm" in c["message"].lower() for c in data["conflicts"])

    # Goal matching worked for Python / Giải tích
    assert data["proposed_items"][0].get("goal_title") and "Python" in data["proposed_items"][0]["goal_title"]

    # Second single utterance with Giải tích before deadline -> 1 task aligned with Giải tích goal
    voice_res2 = client.post(
        "/api/voice/plan",
        json={
            "transcript": "Xong đề cương Giải tích trước 5 giờ chiều",
            "target_date": today_str,
        },
    )
    assert voice_res2.status_code == 200
    data2 = voice_res2.json()
    assert len(data2["proposed_items"]) == 1
    assert data2["proposed_items"][0].get("goal_title") and "Giải tích" in data2["proposed_items"][0]["goal_title"]

    # Apply proposed items
    apply_res = client.post("/api/voice/apply", json={"items": data["proposed_items"] + data2["proposed_items"]})
    assert apply_res.status_code == 200
    assert apply_res.json()["saved_count"] == 2


def test_portal_html_drop_and_duplicate_guard(client_and_ctx):
    client, _ctx, tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    today_str = date.today().isoformat()
    html_file = tmp / "portal.html"
    html_file.write_text(get_mock_portal_html(today_str), encoding="utf-8")

    # Upload HTML WITHOUT user_prompt -> auto-inference must classify as 'schedule'
    with html_file.open("rb") as f:
        res = client.post("/api/capture/upload", files={"file": ("portal.html", f, "text/html")}, data={"user_prompt": ""})
    assert res.status_code == 200
    cap = res.json()
    assert cap["inferred_category"] == "schedule"
    assert len(cap["analysis"]["events"]) == 2

    # Confirm save into schedule
    conf1 = client.post(f"/api/capture/{cap['id']}/confirm", json={"action": "save_schedule"})
    assert conf1.status_code == 200
    assert conf1.json()["saved_count"] == 2

    # Re-upload same portal HTML -> duplicate check flags already_exists and saves 0 duplicates
    with html_file.open("rb") as f:
        res2 = client.post("/api/capture/upload", files={"file": ("portal.html", f, "text/html")}, data={"user_prompt": ""})
    cap2 = res2.json()
    assert all(ev["already_exists"] is True for ev in cap2["analysis"]["events"])
    conf2 = client.post(f"/api/capture/{cap2['id']}/confirm", json={"action": "save_schedule"})
    assert conf2.json()["saved_count"] == 0
    assert conf2.json()["skipped_duplicates"] == 2


def test_capture_auto_inference_branches_and_ocr_image(client_and_ctx):
    client, _ctx, tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    # 1. Exercise branch (no prompt)
    ex_res = client.post(
        "/api/capture/text",
        json={"raw_text": "Bai tap Toan: Giai phuong trinh 2x + 6 = 14 ?", "input_type": "text", "user_prompt": ""},
    ).json()
    assert ex_res["inferred_category"] == "exercise"
    assert any("x = 4" in h for h in ex_res["analysis"]["solution_hints"])

    # 2. Note/document branch (no prompt) -> confirm save into notes
    note_res = client.post(
        "/api/capture/text",
        json={
            "raw_text": "Tai lieu on tap Giai tich: Quy tac dao ham ham hop va tich phan tung phan la noi dung quan trong can ghi nho cho ky thi cuoi ky.",
            "input_type": "text",
            "user_prompt": "",
        },
    ).json()
    assert note_res["inferred_category"] == "note"
    save_n = client.post(f"/api/capture/{note_res['id']}/confirm", json={"action": "save_note"}).json()
    assert save_n["ok"] is True
    assert len(client.get("/api/capture/notes").json()) == 1

    # 3. Unclear branch (no prompt)
    unclear_res = client.post(
        "/api/capture/text",
        json={"raw_text": "ABC 12", "input_type": "text", "user_prompt": ""},
    ).json()
    assert unclear_res["inferred_category"] == "unclear"
    assert len(unclear_res["analysis"]["clarifying_questions"]) >= 1

    # 4. Synthetic PNG image OCR upload
    img_path = create_mock_capture_image(
        tmp / "mock_exam.png",
        [
            "EXAM SCHEDULE NOTICE",
            "Calculus Final Exam - 2026-12-20 08:30 - 10:30 Room A101",
        ],
    )
    with img_path.open("rb") as f:
        img_res = client.post("/api/capture/upload", files={"file": ("mock_exam.png", f, "image/png")}, data={"user_prompt": ""})
    assert img_res.status_code == 200
    assert img_res.json()["inferred_category"] in ("schedule", "note", "unclear")


def test_notifier_dedup_and_timeline_actions(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    today_d = date.today()
    fixed_now = datetime(today_d.year, today_d.month, today_d.day, 9, 55)
    today_str = fixed_now.strftime("%Y-%m-%d")

    client.post(
        "/api/scheduler/items",
        json={
            "title": "Nộp bài lab",
            "target_date": today_str,
            "start_time": "10:00",
            "end_time": "10:30",
            "item_type": "deadline",
            "priority": 5,
        },
    )

    notifier_svc = ctx.get_service("notifier")
    sent_first = notifier_svc.check_and_notify_once(now_dt=fixed_now)
    assert len(sent_first) >= 1
    # Running again in same minute must NOT duplicate
    sent_second = notifier_svc.check_and_notify_once(now_dt=fixed_now)
    assert len(sent_second) == 0

    # Mark task done via PATCH
    items = client.get(f"/api/scheduler/items?target_date={today_str}").json()
    assert len(items) == 1
    patch_res = client.patch(f"/api/scheduler/items/{items[0]['id']}", json={"status": "done", "priority": 4})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "done"
    assert patch_res.json()["priority"] == 4


def test_gemini_config_secret_storage_vision_and_fallback(client_and_ctx):
    client, ctx, tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    # 1. Verify .gitignore protects data/gemini_secret.json
    gitignore_text = (Path(__file__).resolve().parent.parent / ".gitignore").read_text(encoding="utf-8")
    assert "data/gemini_secret.json" in gitignore_text

    # 2. Save Gemini API Key -> saved locally & NEVER exposed unmasked by GET
    save_res = client.post(
        "/api/capture/gemini-config",
        json={"api_key": "AIzaSyTestSecretKey9876", "model": "gemini-3.5-flash-lite", "enabled": True},
    )
    assert save_res.status_code == 200
    status = client.get("/api/capture/gemini-config").json()
    assert status["configured"] is True
    assert status["enabled"] is True
    assert "AIzaSyTestSecretKey9876" not in json.dumps(status)
    assert status["masked_key"].endswith("9876")
    assert (tmp / "gemini_secret.json").exists()

    # 3. Mock Gemini Vision REST transport (offline) and verify image upload uses inlineData + header
    captured_requests = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        assert request.headers.get("x-goog-api-key") == "AIzaSyTestSecretKey9876"
        payload = json.loads(request.content.decode("utf-8"))
        parts = payload["contents"][0]["parts"]
        assert any("inlineData" in p for p in parts)

        gemini_json = {
            "category": "schedule",
            "headline": "Gemini bóc tách 1 lịch thi từ ảnh chụp",
            "extracted_text": "Thi Giải tích 2 ngày 2026-12-20 lúc 08:30-10:30 tại A101",
            "events": [
                {
                    "title": "Thi Giải tích 2",
                    "target_date": "2026-12-20",
                    "start_time": "08:30",
                    "end_time": "10:30",
                    "item_type": "exam",
                    "priority": 5,
                    "location": "A101",
                }
            ],
        }
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": json.dumps(gemini_json, ensure_ascii=False)}]}}
                ]
            },
        )

    gemini_analyzer = ctx.get_service("gemini_analyzer")
    gemini_analyzer.transport = httpx.MockTransport(_mock_handler)

    img_path = create_mock_capture_image(tmp / "gemini_test.png", ["Calculus Final Exam 2026-12-20 08:30"])
    with img_path.open("rb") as f:
        res = client.post("/api/capture/upload", files={"file": ("gemini_test.png", f, "image/png")}, data={"user_prompt": ""})
    assert res.status_code == 200
    body = res.json()
    assert len(captured_requests) == 1
    assert body["inferred_category"] == "schedule"
    assert body["analysis"]["engine_used"] == "gemini:gemini-3.5-flash-lite"
    assert body["analysis"]["events"][0]["title"] == "Thi Giải tích 2"

    # 4. Verify graceful fallback to local OCR when Gemini returns HTTP 503
    gemini_analyzer.transport = httpx.MockTransport(lambda _req: httpx.Response(503, text="Unavailable"))
    with img_path.open("rb") as f:
        fb_res = client.post("/api/capture/upload", files={"file": ("gemini_test.png", f, "image/png")}, data={"user_prompt": ""})
    assert fb_res.status_code == 200
    fb_body = fb_res.json()
    assert fb_body["analysis"]["engine_used"] == "local_ocr"
    assert "fallback_notice" in fb_body["analysis"]

    # 5. Clear key
    del_res = client.delete("/api/capture/gemini-config").json()
    assert del_res["configured"] is False
    assert not (tmp / "gemini_secret.json").exists()


def test_single_screen_ui_and_pywebview_ready(client_and_ctx):
    import webview  # Verify pywebview desktop runtime dependency is installed

    assert hasattr(webview, "create_window")
    client, _ctx, _tmp = client_and_ctx

    index_res = client.get("/")
    assert index_res.status_code == 200
    html = index_res.text

    # Simplified single-screen 3-region layout elements ("Thư ký của Hoàng")
    assert "<title>Thư ký của Hoàng</title>" in html
    assert "Thư ký của Hoàng" in html
    assert 'class="local-chip"' not in html
    assert "btn-open-goals" in html
    assert "btn-open-settings" in html
    assert "unified-input-frame" in html
    assert "quick-command-input" in html
    assert "btn-mic-toggle" in html
    assert "btn-paste-save-image" in html
    assert "btn-run-qa" in html
    assert "next-action-card" in html
    assert "timeline-list" in html
    assert "capture-results-list" in html
    assert "gemini-api-key" in html

    # Removed redundant Region Capture, Portal, and local file-upload controls
    assert "btn-quick-capture" not in html
    assert "btn-upload-trigger" not in html
    assert "capture-file-input" not in html
    assert "qa-image-input" not in html

    # Simplified Voice & Input inside Goals modal
    assert "goals-voice-input" in html
    assert "btn-goals-voice-all" in html
    assert "goals-and-routines-list" in html
    assert "new-free-title" in html
    assert "new-free-mins" in html
    assert "btn-goal-mic" not in html
    assert "btn-routine-mic" not in html
    assert "btn-free-mic" not in html
    assert "new-goal-kw" not in html
    assert "new-routine-days" not in html

    # Old 5-tab navigation removed
    assert 'class="tabs"' not in html

    # Static assets served locally
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert "qa-categories-list" not in html
    assert 'id="pane-qa"' not in html
    assert 'id="pane-notes"' not in html
    assert "/assets/icon.svg" in html

    # Verify local date fix, spoken routine parser & 1-step voice auto-schedule
    app_js = client.get("/static/app.js").text
    assert "getLocalDateStr" in app_js
    assert "parseSpokenRoutine" in app_js
    assert "processPastedImageToNotes" in app_js
    assert "runVoicePlanAutoToday" in app_js
    assert "toISOString().slice(0, 10)" not in app_js

    # Verify futuristic icon assets exist and are served
    assert client.get("/assets/icon.svg").status_code == 200
    assert client.get("/assets/icon.png").status_code == 200


def test_quick_qa_web_search_and_semantic_domain_classification(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    qa_svc = ctx.get_service("qa")

    # Mock online Google HTML search responses (offline deterministic test)
    def _mock_web(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("q", "")
        if "MySQL" in q:
            snippet = "B-Tree index trong MySQL giúp tăng tốc độ lọc WHERE và sắp xếp ORDER BY đáng kể."
        elif "PostgreSQL" in q:
            snippet = "Dùng EXPLAIN ANALYZE trong PostgreSQL để phát hiện Sequential Scan và tối ưu truy vấn."
        else:
            snippet = "Lãi suất kép tính theo công thức A = P * (1 + r/n)^(n*t) cho tiền gửi tích lũy."
        html = f"""
        <html><body>
          <div class="g">
            <a href="https://example.com/article"><h3>Kết quả Google: {q}</h3></a>
            <div class="VwiC3b">{snippet}</div>
          </div>
        </body></html>
        """
        return httpx.Response(200, text=html)

    qa_svc.search_client.transport = httpx.MockTransport(_mock_web)

    # 1. First question (MySQL) -> creates new Database category
    r1 = client.post("/api/qa/ask", json={"question": "Làm thế nào để tối ưu tốc độ truy vấn bằng index trong MySQL?"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["created_new_category"] is True
    assert d1["search_engine"] == "google_search"
    assert len(d1["sources"]) == 1
    cat_db_id = d1["category"]["id"]

    # 2. Second question (PostgreSQL, zero shared product keyword!) -> matches SAME Database category by essence
    r2 = client.post("/api/qa/ask", json={"question": "Tại sao câu lệnh SELECT trên PostgreSQL bị chậm và cách dùng EXPLAIN?"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["created_new_category"] is False
    assert d2["category"]["id"] == cat_db_id

    # 3. Third question (Compound interest - completely different essence) -> auto-creates NEW Finance category
    r3 = client.post("/api/qa/ask", json={"question": "Lãi suất kép khi gửi tiết kiệm ngân hàng tính như thế nào?"})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["created_new_category"] is True
    assert d3["category"]["id"] != cat_db_id

    # Verify grouped categories endpoint
    cats = client.get("/api/qa/categories").json()
    assert len(cats) == 2
    db_cat = next(c for c in cats if c["id"] == cat_db_id)
    assert db_cat["item_count"] == 2

    # Delete one item and verify remaining count updates cleanly
    del_res = client.delete(f"/api/qa/items/{d1['id']}")
    assert del_res.status_code == 200
    cats_after = client.get("/api/qa/categories").json()
    db_cat_after = next(c for c in cats_after if c["id"] == cat_db_id)
    assert db_cat_after["item_count"] == 1


def test_desktop_capture_non_blocking_controls(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    assert client.get("/api/health").status_code == 200
    # Legacy desktop_capture module was removed cleanly; trigger-region returns 503 safely
    res = client.post("/api/capture/trigger-region")
    assert res.status_code == 503


def test_daily_progress_logging_and_end_of_day_summary(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    client.post("/api/goals/onboarding", json=get_mock_onboarding_bundle())

    today_str = date.today().isoformat()
    t1 = client.post(
        "/api/scheduler/items",
        json={"title": "Hoàn thiện API Python", "target_date": today_str, "start_time": "09:00", "end_time": "10:30", "priority": 5},
    ).json()
    client.post(
        "/api/scheduler/items",
        json={"title": "Đọc tài liệu chương 4", "target_date": today_str, "start_time": "15:00", "end_time": "16:00", "priority": 3},
    )
    client.patch(f"/api/scheduler/items/{t1['id']}", json={"status": "done"})
    client.post("/api/capture/notes", json={"title": "Ghi chú kiến trúc", "content": "Tách module journal riêng."})

    # Verify activity logs recorded automatically
    logs = client.get(f"/api/journal/activity?target_date={today_str}").json()
    ev_types = {l["event_type"] for l in logs}
    assert {"task_added", "task_completed", "note_created"}.issubset(ev_types)

    # Generate End-of-Day Summary
    sum_res = client.post("/api/journal/summary", json={"target_date": today_str})
    assert sum_res.status_code == 200
    summary = sum_res.json()
    assert summary["completed_count"] == 1
    assert summary["pending_count"] == 1
    assert summary["total_completed_minutes"] == 90
    assert "Hoàn thiện API Python" in summary["summary_text"]
    assert "Đọc tài liệu chương 4" in summary["summary_text"]

    # Historical summaries endpoint persists it
    hist = client.get("/api/journal/summaries").json()
    assert len(hist) == 1
    assert hist[0]["summary_date"] == today_str
    assert client.get(f"/api/journal/summaries/{today_str}").status_code == 200


def test_quick_qa_with_image_and_error_diagnostics(client_and_ctx):
    client, ctx, tmp = client_and_ctx
    qa_svc = ctx.get_service("qa")

    # 1. Enable Gemini and mock multimodal Q&A + image attachment
    client.post(
        "/api/capture/gemini-config",
        json={"api_key": "AIzaSyMockQAKey1234", "model": "gemini-3.5-flash-lite", "enabled": True},
    )

    def _mock_gemini_qa_ok(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        parts = payload["contents"][0]["parts"]
        # First call is search+answer (may include inlineData); second call is classifier
        if any("inlineData" in p for p in parts):
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {"parts": [{"text": "Ảnh chứa phương trình 2x + 6 = 14, suy ra x = 4."}]},
                            "groundingMetadata": {
                                "groundingChunks": [{"web": {"uri": "https://example.com/math", "title": "Toán cơ bản"}}]
                            },
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "action": "create",
                                            "category_name": "Toán học & Giải phương trình",
                                            "essence_summary": "Giải phương trình đại số",
                                            "domain_key": "mathematics",
                                            "subtopic": "Phương trình bậc nhất",
                                            "reason": "Câu hỏi kèm ảnh về giải phương trình toán học.",
                                        },
                                        ensure_ascii=False,
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    qa_svc.search_client.transport = httpx.MockTransport(_mock_gemini_qa_ok)
    qa_svc.classifier.transport = httpx.MockTransport(_mock_gemini_qa_ok)

    img_path = create_mock_capture_image(tmp / "qa_math.png", ["Solve: 2x + 6 = 14"])
    with img_path.open("rb") as f:
        res = client.post(
            "/api/qa/ask-with-image",
            files={"file": ("qa_math.png", f, "image/png")},
            data={"question": "Giải giúp tôi bài toán trong ảnh này?"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["has_image"] is True
    assert "x = 4" in body["answer"]
    # Original image must be deleted immediately and never persisted on disk
    assert body["image_url"] is None
    assert list((tmp / "captures").rglob("*.png")) == []

    # 2. Simulate Gemini 401 invalid API key -> must return structured diagnostics & recovery actions
    qa_svc.search_client.transport = httpx.MockTransport(lambda _r: httpx.Response(401, text="API key not valid"))
    err_401 = client.post("/api/qa/ask", json={"question": "Docker là gì?"}).json()
    assert err_401["ok"] is False
    assert err_401["diagnostics"]["error_code"] == "invalid_api_key"
    assert len(err_401["diagnostics"]["steps"]) >= 2
    assert any(a["action"] == "retry_without_gemini" for a in err_401["diagnostics"]["auto_actions"])

    # 3. Simulate Gemini 429 quota exceeded -> must offer fallback model switch
    qa_svc.search_client.transport = httpx.MockTransport(lambda _r: httpx.Response(429, text="RESOURCE_EXHAUSTED"))
    err_429 = client.post("/api/qa/ask", json={"question": "Docker là gì?"}).json()
    assert err_429["ok"] is False
    assert err_429["diagnostics"]["error_code"] == "quota_or_rate_limit"
    assert any(a["action"] == "switch_fallback_model" for a in err_429["diagnostics"]["auto_actions"])

    # 4. Simulate network ConnectError on direct_web -> must return network_error diagnostics
    def _raise_connect(_req):
        raise httpx.ConnectError("No internet")

    qa_svc.search_client.transport = httpx.MockTransport(_raise_connect)
    err_net = client.post("/api/qa/ask", json={"question": "Docker là gì?", "force_mode": "direct_web"}).json()
    assert err_net["ok"] is False
    assert err_net["diagnostics"]["error_code"] == "network_error"
    assert any(a["action"] == "save_draft_note" for a in err_net["diagnostics"]["auto_actions"])


def test_clean_lucide_svg_icons_and_no_raw_emojis(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    html = client.get("/").text
    js = client.get("/static/app.js").text

    assert "btn-daily-summary" in html
    assert "btn-paste-save-image" in html
    assert "qa-image-preview" in html
    assert "summary-modal" in html
    assert '<svg class="ico"' in html
    assert "renderQADiagnosticsInFeed" in js
    assert "handleQARecovery" in js

    for raw_emoji in ("🎯", "📸", "⚙️", "📎", "🔍", "📒", "🎤", "✨", "⚡", "🔒", "🔔"):
        assert raw_emoji not in html
        assert raw_emoji not in js


def test_pasted_image_analyze_and_save_to_notes_flow(client_and_ctx):
    client, _ctx, tmp = client_and_ctx
    img_path = create_mock_capture_image(
        tmp / "pasted_note.png",
        [
            "STUDY SUMMARY NOTES",
            "Important formula: derivative of sin(x) is cos(x) and integral of cos(x) is sin(x).",
        ],
    )
    with img_path.open("rb") as f:
        cap = client.post(
            "/api/capture/upload",
            files={"file": ("pasted.png", f, "image/png")},
            data={"user_prompt": "Tóm tắt và lưu ghi chú"},
        ).json()
    assert cap["inferred_category"] == "note"
    save_res = client.post(f"/api/capture/{cap['id']}/confirm", json={"action": "save_note"}).json()
    assert save_res["ok"] is True
    notes = client.get("/api/capture/notes").json()
    assert len(notes) == 1


def test_gemini_404_model_auto_fallback_and_window_icon(client_and_ctx):
    client, ctx, tmp = client_and_ctx
    store = ctx.get_service("gemini_store")
    gemini_analyzer = ctx.get_service("gemini_analyzer")

    # 1. Legacy deprecated model in local config auto-migrates to gemini-3.5-flash-lite
    (tmp / "gemini_secret.json").write_text(
        json.dumps({"api_key": "AIzaSyLegacyKey1111", "model": "gemini-2.5-flash", "enabled": True}),
        encoding="utf-8",
    )
    loaded = store.load()
    assert loaded["model"] == "gemini-3.5-flash-lite"

    # 2. If configured custom model returns HTTP 404, test_connection auto-discovers & switches to working model
    store.save(api_key="AIzaSyLegacyKey1111", model="gemini-deprecated-test", enabled=True)
    calls = []

    def _mock_404_then_discover(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.method == "GET" and request.url.path.endswith("/v1beta/models"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                    ]
                },
            )
        if "gemini-deprecated-test" in str(request.url):
            return httpx.Response(
                404,
                json={"error": {"code": 404, "message": "models/gemini-deprecated-test is no longer available to new users."}},
            )
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})

    gemini_analyzer.transport = httpx.MockTransport(_mock_404_then_discover)
    test_res = client.post("/api/capture/gemini-test")
    assert test_res.status_code == 200
    assert test_res.json()["ok"] is True
    assert test_res.json()["model"] == "gemini-3.5-flash-lite"
    assert store.load()["model"] == "gemini-3.5-flash-lite"

    # 3. Verify main.py + core/win_icon.py configure Windows AppUserModelID("hoang.local.assistant.v2"), disables region hotkey, and passes icon
    root_dir = Path(__file__).resolve().parent.parent
    main_src = (root_dir / "main.py").read_text(encoding="utf-8")
    win_icon_src = (root_dir / "core" / "win_icon.py").read_text(encoding="utf-8")
    assert "set_process_app_user_model_id(APP_USER_MODEL_ID)" in main_src
    assert 'APP_USER_MODEL_ID = "hoang.local.assistant.v2"' in win_icon_src
    assert "SetCurrentProcessExplicitAppUserModelID" in win_icon_src
    assert "enable_desktop_hotkey=False" in main_src
    assert "webview.start(func=_on_started, icon=icon_arg)" in main_src
    assert "CoreWebView2PermissionKind.Microphone" in main_src
    assert (root_dir / "assets" / "icon.ico").exists()
    assert not (root_dir / "TroLyLichTrinh.lnk").exists()
    assert not (root_dir / "modules" / "capture" / "desktop_capture.py").exists()
    assert (root_dir / "ThuKyCuaHoang.lnk").exists()


def test_voice_goals_update_endpoint(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    res = client.post(
        "/api/goals/voice-update",
        json={
            "transcript": "Mục tiêu ưu tiên là ôn thi Giải tích, tập thể dục từ 17h30 đến 18h30, rảnh thì làm 5 bài toán",
            "apply_immediately": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["applied"] is True
    assert len(body["goals"]) >= 1
    assert len(body["fixed_routines"]) == 1
    assert body["fixed_routines"][0]["start_time"] == "17:30"
    assert body["fixed_routines"][0]["end_time"] == "18:30"
    assert len(body["free_time_activities"]) == 1

    ctx_res = client.get("/api/goals/context").json()
    assert ctx_res["onboarding_completed"] is True
    assert any("Giải tích" in g["title"] for g in ctx_res["goals"])


def test_pin_boot_nonce_restart_and_token_header_enforcement(tmp_path: Path):
    db_path = tmp_path / "restart_pin.db"
    cfg = AppConfig(
        host="127.0.0.1",
        port=8798,
        db_path=db_path,
        captures_dir=tmp_path / "captures",
        gemini_secret_path=tmp_path / "gemini_secret.json",
    )

    # First launch: set PIN and obtain X-Session-Token
    modules1 = build_default_modules(enable_desktop_hotkey=False, enable_tray=False, send_os_toast=False)
    app1, _reg1, _ctx1 = create_app(cfg, modules1, start_backgrounds=False)
    with TestClient(app1) as c1:
        setup_res = c1.post("/api/auth/setup", json={"current_pin": "", "new_pin": "2580"})
        assert setup_res.status_code == 200
        old_token = setup_res.json().get("token")
        assert old_token
        # Header auth works without cookies
        c1.cookies.clear()
        assert c1.get("/api/goals/context", headers={"X-Session-Token": old_token}).status_code == 200

    # Second launch (restart): new boot_nonce invalidates previous token and forces lock screen
    modules2 = build_default_modules(enable_desktop_hotkey=False, enable_tray=False, send_os_toast=False)
    app2, _reg2, _ctx2 = create_app(cfg, modules2, start_backgrounds=False)
    with TestClient(app2) as c2:
        status = c2.get("/api/auth/status").json()
        assert status["pin_enabled"] is True
        assert status["locked"] is True

        # Both unauthenticated and stale-token calls are blocked with 401
        assert c2.get("/api/goals/context").status_code == 401
        assert c2.get("/api/goals/context", headers={"X-Session-Token": old_token}).status_code == 401

        # UI shell starts hidden until PIN unlock (Lock action stays inside Settings modal cleanly)
        html_res = c2.get("/")
        assert html_res.status_code == 200
        assert 'id="app-shell" class="app-shell hidden"' in html_res.text
        assert 'id="btn-header-lock"' not in html_res.text
        assert 'id="btn-lock-now"' in html_res.text

        # Valid PIN unlocks and returns fresh session token
        login_res = c2.post("/api/auth/login", json={"pin": "2580"})
        assert login_res.status_code == 200
        new_token = login_res.json().get("token")
        assert new_token and new_token != old_token
        c2.cookies.clear()
        assert c2.get("/api/goals/context", headers={"X-Session-Token": new_token}).status_code == 200


def test_voice_evening_today_system_time_and_ram_only_audio(client_and_ctx):
    client, ctx, tmp = client_and_ctx
    gemini_store = ctx.get_service("gemini_store")
    voice_service = ctx.get_service("voice")
    gemini_store.save(api_key="AIzaSyVoiceRamTest", model="gemini-3.5-flash-lite", enabled=True)

    # Mock Gemini audio transcription without touching disk
    def _mock_transcribe(request: httpx.Request) -> httpx.Response:
        if "generateContent" in str(request.url):
            payload = json.loads(request.content.decode("utf-8"))
            parts = payload["contents"][0]["parts"]
            assert any("inlineData" in p and p["inlineData"]["mimeType"] == "audio/wav" for p in parts)
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "tối hôm nay đọc sách 45 phút"}]}}]},
            )
        return httpx.Response(404)

    voice_service.transport = httpx.MockTransport(_mock_transcribe)

    # 1. Verify Parser maps "tối hôm nay" to evening window on system date
    now_afternoon = datetime(2026, 12, 5, 14, 10)
    plan_res = voice_service.plan_from_transcript(
        "tối hôm nay đọc sách 45 phút",
        target_date="2026-12-05",
        now_dt=now_afternoon,
    )
    assert len(plan_res["proposed_items"]) == 1
    slot = plan_res["proposed_items"][0]
    assert slot["target_date"] == "2026-12-05"
    assert slot["start_time"] >= "18:30"
    assert slot["end_time"] <= "23:00"

    # 2. Verify /api/voice/transcribe-ram processes raw WAV bytes strictly in RAM, returns pending_approval (never inserts unasked), and leaves ZERO audio files on disk
    fake_wav = b"RIFF" + b"\x00" * 4 + b"WAVEfmt " + b"\x00" * 28 + b"data" + b"\x01\x02" * 512
    ram_res = client.post(
        f"/api/voice/transcribe-ram?mode=plan&target_date={date.today().isoformat()}",
        content=fake_wav,
        headers={"Content-Type": "audio/wav"},
    )
    assert ram_res.status_code == 200
    body = ram_res.json()
    assert body["transcript"] == "tối hôm nay đọc sách 45 phút"
    assert body["pending_approval"] is True
    assert body["applied"]["saved_count"] == 0
    assert len(body["plan"]["proposed_items"]) == 1

    # Confirm ZERO audio files written anywhere in tmp workspace
    audio_exts = {".wav", ".mp3", ".webm", ".ogg", ".m4a", ".aac"}
    found_audio = [p for p in tmp.rglob("*") if p.is_file() and p.suffix.lower() in audio_exts]
    assert found_audio == []


def test_hesitation_stitching_time_clarification_priority_labels_and_delete_undo(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    voice_service = ctx.get_service("voice")

    today_d = date.today()
    today_iso = today_d.isoformat()
    now_1410 = datetime(today_d.year, today_d.month, today_d.day, 14, 10)

    # 1. Hesitation & pause fragments stitched into one coherent task
    hesitant = "tối hôm nay... ừm... , đọc sách... ờ... 45 phút"
    plan_hesitant = voice_service.plan_from_transcript(
        hesitant,
        target_date=today_iso,
        now_dt=now_1410,
    )
    assert len(plan_hesitant["proposed_items"]) == 1
    assert "Đọc sách" in plan_hesitant["proposed_items"][0]["title"]
    assert plan_hesitant["proposed_items"][0]["start_time"] >= "18:30"
    assert plan_hesitant["proposed_items"][0]["duration_minutes"] == 45
    # Start time was only a period hint, so clarification asks for exact clock start time
    assert plan_hesitant["needs_clarification"] is True
    assert len(plan_hesitant["clarification_questions"]) == 1
    assert plan_hesitant["clarification_questions"][0]["missing_start"] is True
    assert plan_hesitant["clarification_questions"][0]["missing_duration"] is False

    # 2. Missing both start time & duration -> clarification question generated
    plan_missing_both = voice_service.plan_from_transcript(
        "Ôn từ vựng tiếng Anh",
        target_date=today_iso,
        now_dt=now_1410,
    )
    assert plan_missing_both["needs_clarification"] is True
    q_both = plan_missing_both["clarification_questions"][0]
    assert q_both["missing_start"] is True
    assert q_both["missing_duration"] is True
    assert "bắt đầu lúc mấy giờ" in q_both["question"]

    # Explicit start + duration -> NO clarification needed
    plan_exact = voice_service.plan_from_transcript(
        "Họp nhóm từ 19h đến 20h",
        target_date=today_iso,
        now_dt=now_1410,
    )
    assert plan_exact["needs_clarification"] is False
    assert plan_exact["clarification_questions"] == []

    # 3. Auto-classified urgency labels (4 time tiers + Hàng ngày/Deadline; zero P1..P5 or Ưu tiên mức)
    client.post(
        "/api/scheduler/items",
        json={
            "title": "Làm bài tập SQL",
            "target_date": today_iso,
            "start_time": "16:00",
            "end_time": "17:00",
            "priority": 4,
        },
    )
    summary = client.post("/api/journal/summary", json={"target_date": today_iso}).json()
    assert "Em nhắc anh" in summary["summary_text"] or "Cứ từ từ" in summary["summary_text"]
    assert "[P" not in summary["summary_text"]

    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    for lvl in ("Cứ từ từ", "Chuẩn bị dần đi", "Sắp tới rồi, sắp tới rồi", "Em nhắc anh", "Hàng ngày", "Deadline"):
        assert lvl in index_html
    assert ">P5<" not in index_html and ">P4<" not in index_html and ">P1<" not in index_html
    assert "Bạn có thực sự muốn hủy cái này không?" in index_html
    assert "requestConfirmDelete" in app_js
    assert "undoLastDeletion" in app_js
    assert "stitchSpokenTranscript" in app_js
    assert "b.start_time" in app_js and "b.end_time" in app_js

    # 4. Q&A snapshot restore endpoint works for Ctrl+Z undo
    snapshot = {
        "category_name": "Lập trình Backend",
        "essence_summary": "API và Web Framework",
        "domain_key": "software",
        "items": [
            {
                "subtopic": "FastAPI",
                "question": "FastAPI là gì?",
                "answer": "Framework Python hiệu năng cao.",
                "sources": [],
                "classification_reason": "Cùng chủ đề kỹ thuật",
                "search_engine": "local",
            }
        ],
    }
    res_restore1 = client.post("/api/qa/restore", json=snapshot)
    assert res_restore1.status_code == 200
    cats_before = client.get("/api/qa/categories").json()
    assert len(cats_before) == 1
    cat_id = cats_before[0]["id"]
    assert client.delete(f"/api/qa/categories/{cat_id}").status_code == 200
    assert client.get("/api/qa/categories").json() == []
    assert client.post("/api/qa/restore", json=snapshot).status_code == 200
    cats_after = client.get("/api/qa/categories").json()
    assert len(cats_after) == 1
    assert cats_after[0]["items"][0]["question"] == "FastAPI là gì?"


def test_intent_classification_and_simplified_goals_modal(client_and_ctx):
    client, ctx, _tmp = client_and_ctx

    # 1. Schedule intent
    s_res = client.post("/api/voice/classify-intent", json={"transcript": "tối hôm nay đọc sách 45 phút"}).json()
    assert s_res["intent"] == "schedule"
    assert s_res["confident"] is True

    # 2. Search intent (weather / lookup / question)
    q1 = client.post("/api/voice/classify-intent", json={"transcript": "Python FastAPI là gì?"}).json()
    assert q1["intent"] == "search"
    assert q1["confident"] is True

    q2 = client.post("/api/voice/classify-intent", json={"transcript": "hôm nay thời tiết Hà Nội thế nào"}).json()
    assert q2["intent"] == "search"
    assert q2["confident"] is True

    # 3. Uncertain phrase -> shows quick choice options [Tìm kiếm trên mạng] & [Lưu vào lịch trình]
    u_res = client.post("/api/voice/classify-intent", json={"transcript": "Docker Compose"}).json()
    assert u_res["intent"] == "uncertain"
    assert u_res["confident"] is False
    assert u_res["options"] == ["search", "schedule"]

    # 4. With pasted clipboard image
    img_note = client.post(
        "/api/voice/classify-intent",
        json={"transcript": "lưu ảnh lịch thi vào ghi chú", "has_image": True},
    ).json()
    assert img_note["intent"] == "image_note"
    assert img_note["confident"] is True

    img_uncertain = client.post(
        "/api/voice/classify-intent",
        json={"transcript": "Docker", "has_image": True},
    ).json()
    assert img_uncertain["intent"] == "uncertain"
    assert img_uncertain["options"] == ["search", "image_note"]

    # 5. RAM transcribe in auto mode routes non-schedule query WITHOUT inserting to schedule
    gemini_store = ctx.get_service("gemini_store")
    voice_svc = ctx.get_service("voice")
    gemini_store.save(api_key="AIzaSyAutoIntentRam", model="gemini-3.5-flash-lite", enabled=True)

    def _mock_search_speech(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "AsyncIO là gì?"}]}}]})

    voice_svc.transport = httpx.MockTransport(_mock_search_speech)
    fake_wav = b"RIFF" + b"\x00" * 4 + b"WAVEfmt " + b"\x00" * 28 + b"data" + b"\x01\x02" * 512
    ram_auto = client.post(
        f"/api/voice/transcribe-ram?mode=auto&target_date={date.today().isoformat()}",
        content=fake_wav,
        headers={"Content-Type": "audio/wav"},
    )
    assert ram_auto.status_code == 200
    assert ram_auto.json()["intent"] == "search"
    assert client.get("/api/scheduler/items").json() == []

    # 6. Verify frontend contains quick disambiguation buttons and simplified Goals layout
    root_dir = Path(__file__).resolve().parent.parent
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    assert "Tìm kiếm trên mạng" in app_js
    assert "Lưu vào lịch trình" in app_js
    assert "resolveUncertainIntent" in app_js


def test_single_task_rule_3col_analytics_morning_checkin_and_60_40_summary(client_and_ctx):
    client, ctx, tmp = client_and_ctx
    voice_svc = ctx.get_service("voice")
    journal_svc = ctx.get_service("journal")

    today_d = date.today()
    today_iso = today_d.isoformat()

    # 1. One utterance = strictly 1 task (exact user example -> 21:00 - 22:30)
    ex = voice_svc.plan_from_transcript(
        "Tối nay làm bài kiểm tra khai thác đội tàu từ 9h đến 10h30 tối",
        target_date=today_iso,
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 15, 0),
    )
    assert len(ex["proposed_items"]) == 1
    assert ex["proposed_items"][0]["start_time"] == "21:00"
    assert ex["proposed_items"][0]["end_time"] == "22:30"

    # Multi-clause spoken sentence MUST NOT be split into multiple tasks
    no_split = voice_svc.plan_from_transcript(
        "Chiều nay làm báo cáo rồi đọc tài liệu và kiểm tra mail lúc 16h đến 17h",
        target_date=today_iso,
        now_dt=datetime(today_d.year, today_d.month, today_d.day, 14, 0),
    )
    assert len(no_split["proposed_items"]) == 1

    # 2. Condensed notes filter out filler/newlines
    note_res = client.post(
        "/api/capture/notes",
        json={"title": "Ý chính", "content": "  \n  Dòng 1: API local \n  Dòng 1: API local \n  - Dòng 2: SQLite nhanh  \n"},
    ).json()
    assert note_res["summary"] == "Dòng 1: API local | Dòng 2: SQLite nhanh"

    # 3. Ephemeral upload & condensed notes never keep pasted image files on disk
    pasted_img = create_mock_capture_image(tmp / "src_clip.png", ["Ghi nhớ: Họp sprint lúc 9h"])
    with pasted_img.open("rb") as f:
        up_res = client.post("/api/capture/upload", files={"file": ("clipboard.png", f, "image/png")}, data={"user_prompt": "lưu ghi chú"})
    assert up_res.status_code == 200
    assert list((tmp / "captures").rglob("*.png")) == []

    # 4. 8-8-8 analytics (default 8h sleep - 8h work - 8h free, sleep input, +30/+60/+90p, completed task)
    s_res = client.post("/api/journal/sleep-hours", json={"sleep_hours": 7.5, "target_date": today_iso}).json()
    assert s_res["sleep_hours"] == 7.5
    assert s_res["analytics"]["sleep_minutes"] == 450
    assert s_res["analytics"]["work_minutes"] == 0
    assert s_res["analytics"]["free_minutes"] == 1440 - 450

    w_res = client.post("/api/journal/checkin", json={"status": "work", "duration_minutes": 60, "target_date": today_iso}).json()
    assert w_res["analytics"]["quick_work_minutes"] == 60
    assert w_res["analytics"]["work_minutes"] == 60

    t_s, t_e = ("09:00", "11:00") if 13 <= datetime.now().hour <= 17 else ("14:00", "16:00")
    task_res = client.post(
        "/api/scheduler/items",
        json={"title": "Học môn Khai thác đội tàu", "target_date": today_iso, "start_time": t_s, "end_time": t_e, "item_type": "task", "priority": 4},
    ).json()
    # Tick completed -> automatically adds 120m to work_minutes (60 + 120 = 180m)
    client.patch(f"/api/scheduler/items/{task_res['id']}", json={"status": "done"})
    a888 = journal_svc.compute_daily_time_analytics(target_date=today_iso)
    assert a888["model"] == "8-8-8"
    assert a888["sleep_minutes"] == 450
    assert a888["completed_task_minutes"] == 120
    assert a888["work_minutes"] == 180
    assert a888["free_minutes"] == 1440 - 450 - 180

    # 5. Today / Week / Month views + Goals scope + Right-click quick edit APIs
    client.post("/api/goals/items", json={"title": "Mục tiêu tuần: Xong đồ án", "priority": 4, "scope": "week"})
    client.post("/api/goals/items", json={"title": "Mục tiêu tháng: Đạt IELTS", "priority": 3, "scope": "month"})
    wk = client.get(f"/api/scheduler/period?scope=week&target_date={today_iso}").json()
    assert len(wk["goals"]) == 1 and "tuần" in wk["goals"][0]["title"]
    assert len(wk["items"]) >= 1
    mo = client.get(f"/api/scheduler/period?scope=month&target_date={today_iso}").json()
    assert len(mo["goals"]) == 1 and "tháng" in mo["goals"][0]["title"]

    # Right-click edit note endpoint
    patched_note = client.patch(f"/api/capture/notes/{note_res['id']}", json={"title": "Ý chính đã sửa"}).json()
    assert patched_note["title"] == "Ý chính đã sửa"

    # 6. End-of-day 8-8-8 percentage summary
    summary = client.post("/api/journal/summary", json={"target_date": today_iso}).json()
    assert "8-8-8" in summary["summary_text"]
    assert "type_percentages" in summary["details"]
    assert "time_analytics" in summary["details"]

    # 7. Auto-deletion code has been physically removed (dead file core/cleanup.py deleted) and DB/secrets stay 100% intact
    root_dir_chk = Path(__file__).resolve().parent.parent
    assert not (root_dir_chk / "core" / "cleanup.py").exists()
    assert ctx.config.db_path.exists()

    # 8. Verify analytics layout, 3-group 24h controls, 3 scope tabs, right-click menu (and no morning/corner nag popups)
    html = client.get("/").text
    assert 'id="analytics-col"' in html
    assert 'id="time-donut-svg"' in html
    assert 'id="day-ruler-track"' in html
    assert 'id="alloc-sleep-hours"' in html
    assert 'id="alloc-work-hours"' in html
    assert 'id="alloc-free-hours"' in html
    assert 'id="schedule-scope-tabs"' in html
    assert 'id="ctx-menu"' in html
    assert 'id="morning-modal"' not in html
    assert 'id="corner-checkin-card"' not in html


def test_clockwise_pie_no_year_calendar_grids_colors_birthday_and_chart_summary(client_and_ctx):
    client, ctx, tmp = client_and_ctx

    # 1. App birthday exposed in /api/health & Settings HTML
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["app_birthday"] == "05/12/2026"

    # 2. Fixed routine + daily task + comparative stats across yesterday & today
    r_res = client.post(
        "/api/goals/routines",
        json={"title": "Ngủ & thể dục cố định", "start_time": "23:00", "end_time": "06:30", "days_of_week": "daily", "category": "routine"},
    )
    assert r_res.status_code == 200
    today_iso = date.today().isoformat()
    yesterday_iso = (date.today() - timedelta(days=1)).isoformat()
    y_res = client.post(
        "/api/scheduler/items",
        json={
            "title": "Ôn tập ngày hôm qua",
            "target_date": yesterday_iso,
            "start_time": "10:00",
            "end_time": "11:00",
            "priority": 2,
            "item_type": "task",
        },
    )
    assert y_res.status_code == 200
    y_item = y_res.json()
    client.patch(f"/api/scheduler/items/{y_item['id']}", json={"status": "done"})

    t_res = client.post(
        "/api/scheduler/items",
        json={
            "title": "Nộp bài kiểm tra",
            "target_date": today_iso,
            "start_time": "20:00",
            "end_time": "21:30",
            "priority": 4,
            "item_type": "deadline",
        },
    )
    assert t_res.status_code == 200
    t_item = t_res.json()
    client.patch(f"/api/scheduler/items/{t_item['id']}", json={"status": "done"})

    wk = client.get(f"/api/scheduler/period?scope=week&target_date={today_iso}").json()
    assert "fixed_routines" in wk
    assert len(wk["fixed_routines"]) == 1

    summary = client.post("/api/journal/summary", json={"target_date": today_iso}).json()
    comp = summary["details"]["comparative_stats"]
    assert comp["yesterday"]["date"] == yesterday_iso
    assert comp["yesterday"]["work_minutes"] == 60
    assert comp["yesterday"]["work_vs_8h"] == 12.5
    assert "last_week_avg" in comp
    assert "month_progress" in comp
    assert "top_recurring" in comp

    # 3. Verify frontend assets for clockwise 12h pie, yearless DD/MM formatting, grids, colors, side fillers & chart summary
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="app-birthday-val"' in index_html
    assert "05/12/2026" in index_html
    assert 'id="left-fixed-widget"' in index_html
    assert 'id="right-summary-strip"' not in index_html
    assert 'id="fixed-routines-grid"' not in index_html

    assert "--fixed: #a78bfa" in styles_css
    assert "--deadline: #ef4444" in styles_css
    assert ".prio-1" in styles_css and ".prio-4" in styles_css
    assert ".timeline-grid" in styles_css
    assert ".cal-week-grid" in styles_css
    assert ".cal-month-grid" in styles_css
    assert ".perf-bar-row" in styles_css

    assert "formatDayMonth" in app_js
    assert "Sinh hoạt & Rảnh" in app_js
    assert app_js.index("Cố định / Ngủ") < app_js.index("Học tập & Làm việc") < app_js.index("Sinh hoạt & Rảnh")
    assert "summary-chart-card" in app_js


def test_universal_ctrl_z_interactive_ruler_chronological_order_year_scope_and_clean_ui(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    today_d = date.today()
    today_iso = today_d.isoformat()
    year_str = str(today_d.year)
    future_exam_iso = (today_d + timedelta(days=5)).isoformat() if today_d.month < 12 or today_d.day <= 25 else today_iso

    # 1. Universal Ctrl+Z backend primitives: DELETE /api/journal/checkin/{id} & sleep_start/sleep_end
    chk = client.post(
        "/api/journal/checkin",
        json={"status": "work", "duration_minutes": 60, "target_date": today_iso},
    ).json()
    assert chk["analytics"]["quick_work_minutes"] == 60
    cid = chk["checkin"]["id"]

    undone_chk = client.delete(f"/api/journal/checkin/{cid}?target_date={today_iso}").json()
    assert undone_chk["deleted"] is True
    assert undone_chk["analytics"]["quick_work_minutes"] == 0

    slp = client.post(
        "/api/journal/sleep-hours",
        json={"sleep_hours": 6.5, "target_date": today_iso, "sleep_start": "00:30", "sleep_end": "07:00"},
    ).json()
    assert slp["sleep_hours"] == 6.5
    assert any(seg["start_min"] == 30 and seg["end_min"] == 420 and seg["category"] == "hygiene" for seg in slp["analytics"]["ruler_segments"])

    # 2. Year scope ('Năm này') API & Goals scope='year'
    yg = client.post("/api/goals/items", json={"title": f"Mục tiêu năm {year_str}: Tốt nghiệp", "priority": 4, "scope": "year"})
    assert yg.status_code == 200
    client.post(
        "/api/scheduler/items",
        json={"title": "Bảo vệ đồ án", "target_date": future_exam_iso, "start_time": "08:30", "end_time": "10:30", "priority": 4, "item_type": "exam"},
    )
    yr_view = client.get(f"/api/scheduler/period?scope=year&target_date={today_iso}").json()
    assert yr_view["start_date"] == f"{year_str}-01-01"
    assert yr_view["end_date"] == f"{year_str}-12-31"
    assert any("Tốt nghiệp" in g["title"] for g in yr_view["goals"])
    assert any(it["title"] == "Bảo vệ đồ án" for it in yr_view["items"])

    # 3. Chronological ordering from 00:00 downwards
    client.post(
        "/api/scheduler/items",
        json={"title": "Việc tối", "target_date": today_iso, "start_time": "21:00", "end_time": "22:00", "priority": 2, "item_type": "task"},
    )
    client.post(
        "/api/scheduler/items",
        json={"title": "Việc sáng", "target_date": today_iso, "start_time": "07:30", "end_time": "08:30", "priority": 3, "item_type": "task"},
    )
    tl = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()["timeline"]
    starts = [b["start_min"] for b in tl]
    assert starts == sorted(starts)

    # 4. Frontend checks: clean ruler title (no '(30p)'), interactive ruler editor, Năm này tab, hidden scrollbars, clean right column, full Ctrl+Z
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert "Trục 00:00 – 24:00 (30p)" not in index_html
    assert "Trục 00:00 – 24:00" in index_html
    assert 'id="ruler-editor-box"' in index_html
    assert 'data-scope="year">Năm này<' in index_html
    assert 'id="pane-qa"' not in index_html
    assert 'id="pane-notes"' not in index_html

    assert "scrollbar-width: none" in styles_css
    assert "::-webkit-scrollbar" in styles_css
    assert ".cal-year-grid" in styles_css
    assert ".timeline-grid {\n  display: flex;\n  flex-direction: column;" in styles_css

    assert "setupInteractiveRuler" in app_js
    assert "stripYearInFeedback" in app_js
    assert "undoLastAction" in app_js
    assert 'rec.kind === "checkin"' in app_js
    assert 'rec.kind === "sleep_hours"' in app_js
    assert 'rec.kind === "schedule_patch"' in app_js
    assert 'rec.kind === "schedule_created"' in app_js


def test_single_column_three_main_tabs_and_project_agent_rules_workflow(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    html = client.get("/").text
    assert 'id="main-view-tabs"' in html
    assert 'data-main-tab="schedule"' in html
    assert 'data-main-tab="analytics"' in html
    assert 'data-main-tab="ai"' in html
    assert 'data-tab-panel="schedule"' in html
    assert 'data-tab-panel="analytics"' in html
    assert 'data-tab-panel="ai"' in html

    root_dir = Path(__file__).resolve().parent.parent
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    assert ".main-nav-tabs" in styles_css
    assert ".main-tab-pane.active" in styles_css
    assert "switchMainTab" in app_js

    rules_file = root_dir / ".agent" / "rules" / "project-rules.md"
    wf_file = root_dir / ".agent" / "workflows" / "update.md"
    arch_file = root_dir / "ARCHITECTURE.md"
    assert rules_file.exists() and "127.0.0.1" in rules_file.read_text(encoding="utf-8")
    assert wf_file.exists() and "ARCHITECTURE.md" in wf_file.read_text(encoding="utf-8")
    assert "Phản hồi AI" in arch_file.read_text(encoding="utf-8")


def test_silent_shortcuts_hieu_suat_zigzag_calendar_nav_and_split_knowledge_review(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    journal_svc = ctx.get_service("journal")

    # 1. Knowledge review endpoint: Gemini condenser (mocked HTTP) + SQLite persistence + local fallback
    from modules.capture.gemini_client import GeminiConfigStore
    store = GeminiConfigStore(ctx.config.gemini_secret_path)
    store.save(api_key="AIzaDummyKey", model="gemini-3.5-flash-lite", enabled=True)

    def _mock_kr(req: httpx.Request) -> httpx.Response:
        if ":generateContent" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "points": [
                                                    "SQLite WAL giúp đọc/ghi đồng thời ổn định.",
                                                    "FastAPI 127.0.0.1 bảo vệ dữ liệu cục bộ.",
                                                ]
                                            },
                                            ensure_ascii=False,
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404, json={})

    today_iso = date.today().isoformat()
    yday_iso = (date.today() - timedelta(days=1)).isoformat()

    kr = journal_svc.generate_knowledge_review(
        content="Hôm nay học về SQLite WAL và FastAPI chỉ bind loopback 127.0.0.1.",
        target_date=today_iso,
        use_gemini=True,
        transport=httpx.MockTransport(_mock_kr),
    )
    assert kr["ok"] is True
    assert kr["source_engine"].startswith("gemini:")
    assert len(kr["core_points"]) == 3

    fetched_kr = client.get(f"/api/journal/knowledge-review?target_date={today_iso}").json()
    assert fetched_kr["core_points"] == kr["core_points"]

    # Local fallback test via API with Gemini disabled
    client.post("/api/capture/gemini-config", json={"enabled": False})
    kr_local = client.post(
        "/api/journal/knowledge-review",
        json={"content": "Học quy trình CI/CD; Ôn cấu trúc dữ liệu hàng đợi.", "target_date": yday_iso, "use_gemini": False},
    )
    assert kr_local.status_code == 200
    assert kr_local.json()["source_engine"] == "local-condensed"

    # 2. Upgraded summary includes knowledge_review & /api/journal/progress returns progress table
    t_res = client.post(
        "/api/scheduler/items",
        json={"title": "Hoàn thiện module Knowledge", "target_date": today_iso, "start_time": "14:00", "end_time": "15:30", "priority": 3},
    ).json()
    client.patch(f"/api/scheduler/items/{t_res['id']}", json={"status": "done"})
    client.post("/api/journal/summary", json={"target_date": today_iso})
    summary = client.get(f"/api/journal/summaries/{today_iso}").json()
    assert len(summary["details"]["knowledge_review"]["core_points"]) == 3
    assert "Kiến thức cốt lõi" in summary["summary_text"]
    assert "ai_commentary" in summary["details"]
    assert summary["total_completed_minutes"] == 90

    prog = client.get(f"/api/journal/progress?target_date={today_iso}").json()
    assert len(prog["rows"]) >= 1
    assert prog["rows"][0]["knowledge_count"] == 3
    assert prog["week_summary"]["total_minutes"] >= 90

    # 3. Verify silent shortcuts script + VBS launcher + UI updates
    root_dir = Path(__file__).resolve().parent.parent
    assert (root_dir / "launch_silent.vbs").exists()
    assert (root_dir / "create_shortcuts.py").exists()
    assert (root_dir / "ThuKyCuaHoang.lnk").exists()
    assert (root_dir / "Thư ký của Hoàng.lnk").exists()

    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert ">Hiệu suất</button>" in index_html
    assert "Hiệu suất &amp; Thời gian" not in index_html
    assert "Sinh nhật: 05/12" not in index_html
    assert 'id="zigzag-roadmap-container"' in index_html
    assert 'id="knowledge-review-panel"' in index_html
    assert "Review kiến thức trong ngày" in index_html

    assert ".zigzag-row" in styles_css
    assert ".zigzag-turn.left" in styles_css
    assert ".ai-split-grid" in styles_css
    assert ".progress-table" in styles_css

    assert "renderZigzagRoadmap" in app_js
    assert "jumpToMonth" in app_js
    assert "jumpToDay" in app_js
    assert "progressTableHtml" in app_js


def test_square_dnd_zigzag_5050_weekly_goals_fixed_conflict_guard_purple_and_5w1h_commentary(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    journal_svc = ctx.get_service("journal")
    today_iso = date.today().isoformat()

    # 1. Sleep is UNLOCKED (flexible recurring daily block that auto-carves cleanly without HTTP 409),
    # while explicit allow_routine_override=False still guards non-sleep fixed routines if requested!
    sleep_flex = client.post(
        "/api/scheduler/items",
        json={
            "title": "Làm bài lúc nửa đêm",
            "target_date": today_iso,
            "start_time": "02:00",
            "end_time": "03:00",
            "item_type": "task",
            "allow_routine_override": False,
        },
    )
    assert sleep_flex.status_code == 200
    assert len(sleep_flex.json().get("shifted_routines") or []) >= 1

    # Voice apply auto-carves overlapping routine slice cleanly without blocking
    r_sleep = client.post(
        "/api/goals/routines",
        json={"title": "Ngủ cố định", "start_time": "00:00", "end_time": "08:00", "days_of_week": "daily"},
    )
    assert r_sleep.status_code == 200
    voice_ok = client.post(
        "/api/voice/apply",
        json={"items": [{"title": "Đọc sách khuya", "target_date": today_iso, "start_time": "01:00", "end_time": "02:00", "duration_minutes": 60}]},
    ).json()
    assert voice_ok["saved_count"] == 1
    assert len(voice_ok["blocked_conflicts"]) == 0
    sleep_blocks = [
        b for b in client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()["timeline"]
        if b["title"] == "Ngủ cố định"
    ]
    assert any(b["start_time"] == "00:00" and b["end_time"] == "01:00" for b in sleep_blocks)
    assert any(b["start_time"] == "02:00" and b["end_time"] == "08:00" for b in sleep_blocks)

    # 2. Purple toggle ("fixed_class") + zero synthetic "Dành 45 phút cho mục tiêu" filler in daily timeline
    wg = client.post(
        "/api/goals/items",
        json={"title": "Ôn tập Chương 3 Hàng hải", "priority": 4, "scope": "week", "est_minutes": 90},
    )
    assert wg.status_code == 200
    assert wg.json()["est_minutes"] == 90

    tl = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert all("Dành " not in b["title"] for b in tl["timeline"])
    assert all("Dành " not in (f.get("suggestion") or {}).get("title", "") for f in tl["free_slots"])

    task = client.post(
        "/api/scheduler/items",
        json={"title": "Lịch học quan trọng", "target_date": today_iso, "start_time": "09:00", "end_time": "10:30", "item_type": "task"},
    ).json()
    purple = client.patch(f"/api/scheduler/items/{task['id']}", json={"item_type": "fixed_class"}).json()
    assert purple["item_type"] == "fixed_class"

    # 3. 3-part 5W1H knowledge review & AI commentary in summary
    kr = client.post(
        "/api/journal/knowledge-review",
        json={
            "content": "Mô hình 8-8-8 giúp tối ưu 8h ngủ, 8h học/làm, 8h rảnh; Áp dụng vào quản lý đồ án; Cần xem lại công thức tính ma sát.",
            "target_date": today_iso,
            "use_gemini": False,
        },
    ).json()
    assert kr["sections"]["core_5w1h"]
    assert kr["sections"]["application"]
    assert kr["sections"]["review_points"]
    assert len(kr["core_points"]) == 3

    sm = journal_svc.generate_daily_summary(target_date=today_iso)
    assert sm["details"]["ai_commentary"]
    assert "Nhận xét cuối ngày" in sm["summary_text"]

    # 4. Frontend HTML/CSS/JS checks for 50/50 split, square DnD, purple button, and KR mic button
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'class="schedule-top-split"' in index_html
    assert 'id="weekly-goals-card"' in index_html
    assert 'id="weekly-goal-form"' not in index_html
    assert 'id="btn-kr-mic"' in index_html
    assert "max-width: 64px;" in styles_css and "min-width: 44px;" in styles_css
    assert ".purple-mark-btn" not in index_html
    assert "onZigzagDrop" in app_js
    assert "MỤC TIÊU TRONG TUẦN" in index_html
    assert "Nhận xét cuối ngày" in app_js


def test_clean_topbar_hero_weekly_goals_auto_urgency_tiers_and_compact_zigzag(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    from datetime import date as _date, timedelta as _td
    from modules.scheduler.engine import classify_task_urgency

    # 1. Auto-urgency rules by days remaining + fixed/deadline isolation
    ref = _date(2026, 12, 5)
    assert classify_task_urgency((ref + _td(days=20)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Cứ từ từ"
    assert classify_task_urgency((ref + _td(days=15)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Chuẩn bị dần đi"
    assert classify_task_urgency((ref + _td(days=8)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Chuẩn bị dần đi"
    assert classify_task_urgency((ref + _td(days=7)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Sắp tới rồi, sắp tới rồi"
    assert classify_task_urgency((ref + _td(days=4)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Sắp tới rồi, sắp tới rồi"
    assert classify_task_urgency((ref + _td(days=3)).isoformat(), "task", reference_date=ref)["urgency_label"] == "Em nhắc anh"
    assert classify_task_urgency(ref.isoformat(), "task", reference_date=ref)["urgency_label"] == "Em nhắc anh"

    # Dedicated Deadline & Hàng ngày never overridden by days remaining
    assert classify_task_urgency((ref + _td(days=25)).isoformat(), "deadline", reference_date=ref)["urgency_label"] == "Deadline"
    assert classify_task_urgency((ref + _td(days=25)).isoformat(), "fixed_class", reference_date=ref)["urgency_label"] == "Hàng ngày"
    assert classify_task_urgency((ref + _td(days=25)).isoformat(), "fixed_routine", reference_date=ref)["urgency_label"] == "Hàng ngày"

    # 2. Clean HTML/CSS/JS assertions (no header lock btn, no card pin btn, no bracket color labels, synced hero weekly goals, intact 24h ruler actions)
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="btn-header-lock"' not in index_html
    assert "Cố định (Tím)" not in index_html
    assert "Deadline (Đỏ)" not in index_html
    assert "• Màu tím" not in app_js
    assert "Cố định • Tím" not in app_js
    assert "btn-ruler-save-work" in index_html
    assert "btn-ruler-save-plan" in index_html
    assert "btn-ruler-save-sleep" in index_html
    assert "rgba(14, 165, 233, 0.14)" in styles_css
    assert "classifyUrgency" in app_js


def test_knowledge_review_crud_3day_lock_multi_image_and_ui_refinements(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    from datetime import date as _date, timedelta as _td
    from io import BytesIO
    from PIL import Image

    # 1. Knowledge review without (5W1H) label + Edit / Delete / Restore within 3 days
    today_iso = _date.today().isoformat()
    created = client.post(
        "/api/journal/knowledge-review",
        json={
            "content": "Học quy trình xếp hàng đợi; Áp dụng vào bài tập khai thác đội tàu; Cần xem lại công thức phân bổ.",
            "target_date": today_iso,
            "use_gemini": False,
        },
    ).json()
    assert created["ok"] is True
    assert created["locked"] is False
    assert created["core_points"][0].startswith("Ý cốt lõi:")
    assert "(5W1H)" not in created["condensed_text"]
    kr_id = created["id"]

    # Edit within 3 days
    patched = client.patch(
        f"/api/journal/knowledge-review/{kr_id}",
        json={
            "core": "Quy trình tối ưu hàng đợi M/M/1",
            "application": "Bài tập vận tải biển",
            "review_points": "Công thức hệ số sử dụng rho",
        },
    )
    assert patched.status_code == 200
    assert "Quy trình tối ưu hàng đợi M/M/1" in patched.json()["sections"]["core"]

    # Delete & Restore (Ctrl+Z undo backend)
    deleted_resp = client.delete(f"/api/journal/knowledge-review/{kr_id}")
    assert deleted_resp.status_code == 200
    snapshot = deleted_resp.json()["deleted"]
    assert client.get(f"/api/journal/knowledge-review?target_date={today_iso}").json()["core_points"] == []

    restored = client.post("/api/journal/knowledge-review/restore", json=snapshot)
    assert restored.status_code == 200
    assert len(restored.json()["core_points"]) == 3

    # 2. Permanent auto-lock after > 3 days without edits
    old_date = (_date.today() - _td(days=5)).isoformat()
    old_created = client.post(
        "/api/journal/knowledge-review",
        json={
            "content": "Kiến thức 5 ngày trước; Áp dụng thử; Cần kiểm tra.",
            "target_date": old_date,
            "use_gemini": False,
        },
    ).json()
    old_id = old_created["id"]
    with ctx.db.session() as conn:
        conn.execute(
            "UPDATE daily_knowledge_reviews SET updated_at = ? WHERE id = ?",
            (f"{old_date}T08:00:00Z", old_id),
        )

    all_reviews = client.get("/api/journal/knowledge-reviews").json()
    old_item = next(r for r in all_reviews if r["id"] == old_id)
    assert old_item["locked"] is True
    assert old_item["is_locked"] == 1

    # Locked review blocks PATCH, DELETE, and overwrite POST with HTTP 403
    assert client.patch(
        f"/api/journal/knowledge-review/{old_id}",
        json={"core": "Sửa lậu", "application": "", "review_points": ""},
    ).status_code == 403
    assert client.delete(f"/api/journal/knowledge-review/{old_id}").status_code == 403
    assert client.post(
        "/api/journal/knowledge-review",
        json={"content": "Ghi đè lậu", "target_date": old_date, "use_gemini": False},
    ).status_code == 403

    # 3. Multi-image capture upload & multi-image Q&A endpoints (ephemeral RAM/temp cleanup)
    buf1 = BytesIO()
    Image.new("RGB", (40, 20), color=(255, 255, 255)).save(buf1, format="PNG")
    buf2 = BytesIO()
    Image.new("RGB", (40, 20), color=(240, 240, 240)).save(buf2, format="PNG")

    cap_multi = client.post(
        "/api/capture/upload",
        data={"user_prompt": "Tóm tắt 2 ảnh lịch học"},
        files=[
            ("files", ("img1.png", buf1.getvalue(), "image/png")),
            ("files", ("img2.png", buf2.getvalue(), "image/png")),
        ],
    )
    assert cap_multi.status_code == 200
    assert cap_multi.json()["image_count"] == 2
    assert cap_multi.json()["file_path"] == ""

    qa_multi = client.post(
        "/api/qa/ask-with-image",
        data={"question": "Giải thích 2 hình này", "force_mode": "direct_web"},
        files=[
            ("files", ("q1.png", buf1.getvalue(), "image/png")),
            ("files", ("q2.png", buf2.getvalue(), "image/png")),
        ],
    )
    assert qa_multi.status_code == 200
    assert qa_multi.json()["image_count"] == 2

    # 4. Frontend layout, styling, multi-image paste, spellcheck mic, and clean controls assertions
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert "user-select: text;" in styles_css
    assert "grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);" in styles_css
    assert "filter: brightness(0) invert(1)" in styles_css
    assert "is-empty-time" in index_html and "is-empty-time" in styles_css
    assert 'id="qt-type"' not in index_html
    assert 'id="custom-cal-popover"' in index_html
    assert 'id="wg-hero-title"' in index_html
    assert "chat-inline-thumbs" in index_html and "chat-inline-thumbs" in styles_css
    assert "pendingQAImages" in app_js
    assert "(5W1H)" not in index_html
    assert '1. Ý cốt lõi (5W1H)' not in app_js
    assert '`Đã nhận: "${' not in app_js
    assert "openKnowledgeEdit" in app_js and "deleteKnowledgeReviewItem" in app_js
    assert "onZigzagDrop" in app_js
    assert "btn-ruler-save-work" in index_html and "btn-ruler-save-sleep" in index_html


def test_phase1_win_icon_3metric_steppers_history_column_and_two_way_sync(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    from datetime import date as _date, timedelta as _td

    today_iso = _date.today().isoformat()
    yday_iso = (_date.today() - _td(days=1)).isoformat()

    # 1. Seed a completed task yesterday so history has distinct metrics
    t_yday = client.post(
        "/api/scheduler/items",
        json={
            "title": "Ôn tập ngày hôm qua",
            "target_date": yday_iso,
            "start_time": "14:00",
            "end_time": "16:00",
            "item_type": "task",
            "priority": 3,
        },
    ).json()
    client.patch(f"/api/scheduler/items/{t_yday['id']}", json={"status": "done"})

    # 2. Test 3-metric 24h auto-balancing stepper endpoint (/api/journal/time-allocation)
    alloc_sleep = client.post(
        "/api/journal/time-allocation",
        json={
            "changed_field": "sleep",
            "sleep_hours": 7.0,
            "work_hours": 8.0,
            "free_hours": 9.0,
            "target_date": today_iso,
        },
    )
    assert alloc_sleep.status_code == 200
    a1 = alloc_sleep.json()["analytics"]
    assert a1["sleep_hours"] == 7.0
    assert a1["work_hours"] == 8.0
    assert a1["free_hours"] == 9.0
    assert round(a1["sleep_hours"] + a1["work_hours"] + a1["free_hours"], 1) == 24.0
    assert sum(seg["end_min"] - seg["start_min"] for seg in a1["ruler_segments"]) == 1440

    # Changing work adjusts free so total remains 24h
    alloc_work = client.post(
        "/api/journal/time-allocation",
        json={
            "changed_field": "work",
            "sleep_hours": 7.0,
            "work_hours": 10.5,
            "free_hours": 9.0,
            "target_date": today_iso,
        },
    )
    assert alloc_work.status_code == 200
    a2 = alloc_work.json()["analytics"]
    assert a2["sleep_hours"] == 7.0
    assert a2["work_hours"] == 10.5
    assert a2["free_hours"] == 6.5

    # Changing free adjusts work cleanly
    alloc_free = client.post(
        "/api/journal/time-allocation",
        json={
            "changed_field": "free",
            "sleep_hours": 7.0,
            "work_hours": 10.5,
            "free_hours": 8.0,
            "target_date": today_iso,
        },
    )
    assert alloc_free.status_code == 200
    a3 = alloc_free.json()["analytics"]
    assert a3["sleep_hours"] == 7.0
    assert a3["free_hours"] == 8.0
    assert a3["work_hours"] == 9.0

    # 3. Verify /api/journal/analytics-history includes today & yesterday with accurate stats
    hist = client.get("/api/journal/analytics-history?limit=10")
    assert hist.status_code == 200
    rows = hist.json()
    yday_row = next(r for r in rows if r["date"] == yday_iso)
    today_row = next(r for r in rows if r["date"] == today_iso)
    assert yday_row["work_hours"] == 2.0
    assert yday_row["completed_count"] == 1
    assert today_row["sleep_hours"] == 7.0
    assert today_row["work_hours"] == 9.0

    # 4. Verify Windows native icon hardening + Phase 1 UI layout & 2-way sync
    root_dir = Path(__file__).resolve().parent.parent
    win_icon_py = (root_dir / "core" / "win_icon.py").read_text(encoding="utf-8")
    main_py = (root_dir / "main.py").read_text(encoding="utf-8")
    shortcuts_py = (root_dir / "create_shortcuts.py").read_text(encoding="utf-8")
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert "SHGetPropertyStoreForWindow" in win_icon_py
    assert "SetClassLongPtrW" in win_icon_py
    assert "apply_window_icon_and_app_id" in main_py
    assert "native.Icon = System.Drawing.Icon" in main_py
    assert "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3" in shortcuts_py

    assert 'id="sleep-hours-input"' not in index_html
    assert "addQuickWorkMinutes" not in index_html
    assert 'id="alloc-sleep-hours"' in index_html
    assert 'id="alloc-work-hours"' in index_html
    assert 'id="alloc-free-hours"' in index_html
    assert 'id="analytics-history-panel"' in index_html
    assert 'class="analytics-right-split"' in index_html
    assert ".analytics-right-split" in styles_css
    assert "selectAnalyticsHistoryDate" in app_js
    assert "stepTimeAllocation" in app_js


def test_phase2_non_breaking_command_palette_focus_timer_finish_estimate_and_glyphs(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    # 1. All frozen Phase 1 elements remain completely intact
    for frozen_id in (
        'id="next-action-card"',
        'id="weekly-goals-card"',
        'id="alloc-sleep-hours"',
        'id="alloc-work-hours"',
        'id="alloc-free-hours"',
        'id="day-ruler-track"',
        'id="zigzag-roadmap-panel"',
        'id="analytics-history-panel"',
        'id="knowledge-review-panel"',
    ):
        assert frozen_id in index_html

    # 2. Additive Phase 2 UX features present
    assert 'id="cmd-palette-modal"' in index_html
    assert 'id="btn-open-cmd-palette"' not in index_html
    assert 'id="focus-timer-pill"' in index_html
    assert 'id="focus-hairline-progress"' in index_html
    assert 'id="timeline-finish-est"' in index_html
    assert 'id="btn-toggle-done-bottom"' in index_html
    assert ".cmd-palette-card" in styles_css
    assert ".focus-hairline" in styles_css
    assert ".tl-signal-bars" in styles_css
    assert "startFocusTimer" in app_js
    assert "openCommandPalette" in app_js
    assert "renderStatusRingSvg" in app_js
    assert "renderSignalBarsSvg" in app_js


def test_gui_startup_path_executes_without_config_or_icon_errors(tmp_path: Path, monkeypatch):
    """Regression test: ensure main.py desktop window startup executes cleanly without AttributeError."""
    import types
    import main as app_main

    monkeypatch.setenv("LPA_DB_PATH", str(tmp_path / "gui_boot.db"))
    monkeypatch.setattr(app_main.sys, "argv", ["main.py", "--port", "18890"])

    started = {"window_title": None, "icon": None, "hooked_shown": False}

    class _FakeEvents:
        def __init__(self):
            self.closing = []
            self.shown = []

        def __iadd__(self, fn):
            return self

    class _FakeEventSlot:
        def __init__(self, on_add):
            self.on_add = on_add

        def __iadd__(self, fn):
            self.on_add(fn)
            return self

    class _FakeWindow:
        def __init__(self, title, url, **_kw):
            started["window_title"] = title
            self.native = None
            self.events = types.SimpleNamespace(
                closing=_FakeEventSlot(lambda _fn: None),
                shown=_FakeEventSlot(lambda _fn: started.__setitem__("hooked_shown", True)),
                loaded=_FakeEventSlot(lambda _fn: None),
            )

        def show(self):
            pass

        def restore(self):
            pass

        def hide(self):
            pass

        def destroy(self):
            pass

    fake_webview = types.SimpleNamespace(
        create_window=lambda title, url, **kw: _FakeWindow(title, url, **kw),
        start=lambda func=None, icon=None, **_kw: (started.__setitem__("icon", icon), func() if func else None),
    )
    monkeypatch.setitem(app_main.sys.modules, "webview", fake_webview)

    # Also skip tray/toast background startup in unit test by stubbing build_default_modules cleanly
    orig_build = app_main.build_default_modules
    monkeypatch.setattr(
        app_main,
        "build_default_modules",
        lambda **kw: orig_build(
            enable_desktop_hotkey=False,
            enable_tray=False,
            send_os_toast=False,
            on_open_dashboard=kw.get("on_open_dashboard"),
            on_quit=kw.get("on_quit"),
        ),
    )

    app_main.main()
    assert started["window_title"] == "Thư ký của Hoàng"
    assert started["icon"] and started["icon"].endswith("icon.ico")
    assert started["hooked_shown"] is True


def test_flexible_routine_override_inline_time_edit_no_auto_delete_and_2way_ruler(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    from datetime import date as _date, timedelta as _td

    today_iso = _date.today().isoformat()
    tomorrow_iso = (_date.today() + _td(days=1)).isoformat()

    # 1. Seed a recurring fixed routine "Ăn trưa" (12:00 - 13:00 daily)
    client.post(
        "/api/goals/onboarding",
        json={
            "goals": [{"title": "Ôn tập hệ thống", "priority": 3, "scope": "week"}],
            "fixed_routines": [
                {"title": "Ăn trưa", "start_time": "12:00", "end_time": "13:00", "days_of_week": "daily", "category": "meal"}
            ],
            "free_time_activities": [],
            "replace_existing": True,
        },
    )

    # 2. Explicit allow_routine_override=False still returns 409 with can_override=True when requested
    conflict_resp = client.post(
        "/api/scheduler/items",
        json={
            "title": "Họp nhóm đột xuất",
            "target_date": today_iso,
            "start_time": "12:00",
            "end_time": "12:45",
            "item_type": "task",
            "priority": 3,
            "allow_routine_override": False,
        },
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["detail"]["can_override"] is True

    # 3. Default insert (allow_routine_override=True) succeeds silently AND auto-carves ONLY overlapped 12:00-12:45 slice on today_iso!
    ok_resp = client.post(
        "/api/scheduler/items",
        json={
            "title": "Họp nhóm đột xuất",
            "target_date": today_iso,
            "start_time": "12:00",
            "end_time": "12:45",
            "item_type": "task",
            "priority": 3,
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert len(body["shifted_routines"]) == 1
    assert body["shifted_routines"][0]["new_start"] == "12:45"
    assert body["shifted_routines"][0]["new_end"] == "13:00"

    # Today's timeline + analytics reflect the carved remainder 12:45-13:00; tomorrow remains untouched (12:00-13:00)!
    tl_today = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()["timeline"]
    lunch_today = next(b for b in tl_today if b["title"] == "Ăn trưa")
    assert lunch_today["start_time"] == "12:45" and lunch_today["end_time"] == "13:00"

    tl_tomorrow = client.get(f"/api/scheduler/timeline?target_date={tomorrow_iso}").json()["timeline"]
    lunch_tmr = next(b for b in tl_tomorrow if b["title"] == "Ăn trưa")
    assert lunch_tmr["start_time"] == "12:00" and lunch_tmr["end_time"] == "13:00"

    # 3b. Auto-carve also splits default sleep 00:00-08:00 into 00:00-06:00 and 07:00-08:00 when adding 06:00-07:00
    early_resp = client.post(
        "/api/scheduler/items",
        json={
            "title": "Chạy bộ sáng",
            "target_date": today_iso,
            "start_time": "06:00",
            "end_time": "07:00",
            "item_type": "task",
            "priority": 3,
        },
    )
    assert early_resp.status_code == 200
    sleep_parts = [
        b for b in client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()["timeline"]
        if b.get("routine_key", "").startswith("sleep-default")
    ]
    assert any(p["start_time"] == "00:00" and p["end_time"] == "06:00" for p in sleep_parts)
    assert any(p["start_time"] == "07:00" and p["end_time"] == "08:00" for p in sleep_parts)

    # 4. Analytics 24h ruler_blocks exposes task, carved routine, and carved sleep fragments + Ctrl+Z override revert
    analytics_today = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    # 7.0h carved sleep (00:00-06:00 + 07:00-08:00) + 0.25h carved "Ăn trưa" (12:45-13:00) = 7.25h Cố định/Ngủ
    assert analytics_today["sleep_hours"] == 7.25
    assert analytics_today["work_hours"] == 0.75
    assert analytics_today["free_hours"] == 16.0
    assert round(analytics_today["sleep_hours"] + analytics_today["work_hours"] + analytics_today["free_hours"], 2) == 24.0
    assert any(rb["kind"] == "task" and rb["title"] == "Họp nhóm đột xuất" for rb in analytics_today["ruler_blocks"])
    assert any(rb["kind"] == "routine" and rb["start_time"] == "12:45" and rb["end_time"] == "13:00" for rb in analytics_today["ruler_blocks"])
    assert any(rb.get("routine_key") == "sleep-default::tail" and rb["start_time"] == "07:00" for rb in analytics_today["ruler_blocks"])

    rk = lunch_today["routine_key"]
    del_ov = client.delete(f"/api/scheduler/routine-override?override_date={today_iso}&routine_key={rk}")
    assert del_ov.status_code == 200 and del_ov.json()["ok"] is True

    # 5. Rules & Frontend checks: zero auto-delete rule, 2/3-1/3 top split, 7-track Zigzag grid, ruler edge resize handles
    root_dir = Path(__file__).resolve().parent.parent
    rules_md = (root_dir / ".agent" / "rules" / "project-rules.md").read_text(encoding="utf-8")
    server_py = (root_dir / "core" / "server.py").read_text(encoding="utf-8")
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert "LUẬT CỨNG KHÔNG TỰ ĐỘNG XÓA DỮ LIỆU" in rules_md
    assert "run_periodic_cleanup" not in server_py
    assert 'id="cmd-palette-modal" class="overlay hidden"' in index_html
    assert 'id="wg-count"' not in index_html
    assert "minmax(0, 2fr) minmax(0, 1fr)" in styles_css
    assert "grid-template-columns: repeat(3, 64px 20px) 64px" in styles_css
    assert ".ruler-resize-handle" in styles_css
    assert ".tl-time-btn" in styles_css and ".ruler-block-hit" in styles_css
    assert "openInlineTimeEdit" in app_js and "saveInlineTimeEdit" in app_js
    assert "resize-top" in app_js and "resize-bottom" in app_js and "ruler-resize-handle" in app_js
    assert "arrowSvg" in app_js and "applyRoutineTimeOverride" in app_js


def test_v212_full_customization_smart_conflict_15m_ruler_and_ram_voice_markdown(client_and_ctx):
    client, ctx, tmp_dir = client_and_ctx
    from datetime import date as _date, timedelta as _td
    from modules.voice.parser import compact_markdown, normalize_vietnamese_voice_text

    today_iso = _date.today().isoformat()
    yesterday_iso = (_date.today() - _td(days=1)).isoformat()

    # 1. Full Customization Preferences + Live Effect + Non-Destructive Reset + Safe Backup/Restore
    prefs_default = client.get("/api/preferences").json()
    assert prefs_default["ruler"]["step_minutes"] == 5
    assert prefs_default["conflict_policy"] == "carve"

    updated_prefs = client.patch(
        "/api/preferences",
        json={
            "urgency_tiers": {"tier_4": {"label": "Cực gấp", "color": "#ff4444", "min_days": 0}},
            "groups": {"deadline": {"label": "Hạn chót", "color": "#dc2626"}},
            "model_888": {"sleep_hours": 7.0, "work_hours": 9.0, "sleep_start": "23:00", "sleep_end": "06:00"},
            "ruler": {"step_minutes": 30},
            "conflict_policy": "shift",
            "display": {"font_scale": "large", "density": "compact", "show_zigzag": False},
        },
    ).json()
    assert updated_prefs["urgency_tiers"]["tier_4"]["label"] == "Cực gấp"
    assert updated_prefs["groups"]["deadline"]["label"] == "Hạn chót"
    assert updated_prefs["model_888"]["sleep_hours"] == 7.0
    assert updated_prefs["model_888"]["work_hours"] == 9.0
    assert updated_prefs["model_888"]["free_hours"] == 8.0
    assert updated_prefs["ruler"]["step_minutes"] == 30
    assert updated_prefs["conflict_policy"] == "shift"

    # Analytics honors custom 8-8-8 sleep_hours & ruler_step_minutes immediately
    an_custom = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    assert an_custom["sleep_hours"] == 7.0
    assert an_custom["ruler_step_minutes"] == 30
    assert an_custom["target_work_hours"] == 9.0

    # Create a real task, then reset preferences -> task MUST survive 100% untouched!
    t_past = client.post(
        "/api/scheduler/items",
        json={"title": "Việc cũ tồn đọng hôm qua", "target_date": yesterday_iso, "start_time": "10:00", "end_time": "10:30"},
    ).json()
    reset_prefs = client.post("/api/preferences/reset").json()
    assert reset_prefs["ruler"]["step_minutes"] == 5
    assert reset_prefs["conflict_policy"] == "carve"
    assert reset_prefs["urgency_tiers"]["tier_4"]["label"] == "Em nhắc anh"

    # Past task still preserved 100% AND exposed in overdue_pending on today's timeline
    tl_now = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert any(o["id"] == t_past["id"] for o in tl_now["overdue_pending"])

    # Backup export excludes secrets & safe-merge restore preserves existing items
    backup = client.get("/api/backup/export").json()
    assert backup["schema_version"] == 2
    assert "app_settings" not in backup["tables"]
    assert any(r["title"] == "Việc cũ tồn đọng hôm qua" for r in backup["tables"]["schedule_items"])
    restore_res = client.post("/api/backup/restore", json=backup).json()
    assert restore_res["ok"] is True and restore_res["mode"] == "safe_merge"

    # 2. Smart Conflict Auto-Resolver: task-vs-task split in middle ('carve') + shift to 15m free slot ('shift')
    base_task = client.post(
        "/api/scheduler/items",
        json={"title": "Deep Work Backend", "target_date": today_iso, "start_time": "09:00", "end_time": "11:00"},
    ).json()
    assert base_task["start_time"] == "09:00" and base_task["end_time"] == "11:00"

    # Insert 15-minute / 45-minute interrupting task right in the middle: 09:30 - 10:15
    interrupt = client.post(
        "/api/scheduler/items",
        json={"title": "Standup đột xuất", "target_date": today_iso, "start_time": "09:30", "end_time": "10:15"},
    ).json()
    rc = interrupt["resolved_changes"]
    assert len(rc["updated_items"]) == 1
    assert rc["updated_items"][0]["new_start"] == "09:00" and rc["updated_items"][0]["new_end"] == "09:30"
    assert len(rc["created_items"]) == 1
    assert rc["created_items"][0]["start_time"] == "10:15" and rc["created_items"][0]["end_time"] == "11:00"
    assert "(tiếp)" in rc["created_items"][0]["title"]

    tl_after_split = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert tl_after_split["stats"]["conflict_count"] == 0

    # Test 'shift' policy: overlapping task pushes existing task cleanly to nearest 15-min free slot
    client.patch("/api/preferences", json={"conflict_policy": "shift"})
    short_15 = client.post(
        "/api/scheduler/items",
        json={"title": "Check mail 15p", "target_date": today_iso, "start_time": "14:00", "end_time": "14:15"},
    ).json()
    assert short_15["duration_minutes"] == 15
    urgent_14 = client.post(
        "/api/scheduler/items",
        json={"title": "Họp khách hàng", "target_date": today_iso, "start_time": "14:00", "end_time": "14:45"},
    ).json()
    assert urgent_14["resolved_changes"]["updated_items"][0]["new_start"] == "14:45"
    assert urgent_14["resolved_changes"]["updated_items"][0]["new_end"] == "15:00"

    # Reset back to default 'carve' & verify 5-min default step and 15-min block in 24h ruler analytics
    client.post("/api/preferences/reset")
    an_15 = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    assert an_15["ruler_step_minutes"] == 5
    assert any("Check mail 15p" in rb["title"] and rb["start_time"] == "14:00" and rb["end_time"] == "15:00" for rb in an_15["ruler_blocks"])

    # 3. RAM-only Voice Normalization & Compact Markdown SQLite Storage
    norm = normalize_vietnamese_voice_text("ừm... thư ký của Ho cần cần nộp đét lai cho gêm ni")
    assert norm == "Thư ký của Hoàng cần nộp deadline cho Gemini"
    md = compact_markdown("  • Ý một   \n\n\n  * ừm Ý hai  ")
    assert md == "- Ý một\n- Ý hai"

    kr = client.post(
        "/api/journal/knowledge-review",
        json={
            "content": "ừm hôm nay học về thư ký của Ho và đét lai tối ưu SQLite WAL; áp dụng vào dự án cá nhân; cần xem lại cơ chế khóa 3 ngày.",
            "target_date": today_iso,
            "use_gemini": False,
        },
    ).json()
    assert "- **Cốt lõi:**" in kr["condensed_text"]
    assert "- **Ứng dụng:**" in kr["condensed_text"]
    assert "- **Xem lại:**" in kr["condensed_text"]
    assert "Thư ký của Hoàng" in kr["condensed_text"]
    assert kr["raw_input"] == ""  # Never bloats SQLite with raw verbose transcript

    # Verify zero audio files written anywhere inside temp workspace
    audio_files = list(tmp_dir.rglob("*.wav")) + list(tmp_dir.rglob("*.mp3")) + list(tmp_dir.rglob("*.webm"))
    assert audio_files == []

    # 4. Frontend asset verification for 15-min ruler, customization UI, Pointer Events, & mobile responsiveness
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="settings-tabs"' in index_html and 'id="btn-reset-prefs"' in index_html
    assert 'id="btn-export-backup"' in index_html and 'id="btn-import-backup"' in index_html
    assert 'id="ruler-step-badge"' in index_html and 'id="overdue-drawer"' in index_html
    assert "height: 576px;" in styles_css and ".ruler-block-label" in styles_css and "touch-action: none;" in styles_css
    assert "revertResolvedChanges" in app_js and "loadPreferences" in app_js and "pointerdown" in app_js


def test_v213_marquee_shortcuts_unlocked_sleep_multitask_voice_approval_and_goal_history(client_and_ctx):
    client, ctx, tmp_dir = client_and_ctx
    from datetime import date as _date

    today_iso = _date.today().isoformat()

    # 1. Unlocked Sleep appears automatically in daily timeline & can be edited/carved freely without hard-lock
    tl0 = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    sleep_blk = next((b for b in tl0["timeline"] if b.get("routine_key") == "sleep-default"), None)
    assert sleep_blk is not None
    assert sleep_blk["is_unlocked_sleep"] is True
    assert sleep_blk["start_time"] == "00:00" and sleep_blk["end_time"] == "08:00"

    # Edit sleep directly for today via routine-override -> succeeds cleanly
    ov = client.post(
        "/api/scheduler/routine-override",
        json={
            "override_date": today_iso,
            "routine_key": "sleep-default",
            "title": "Giờ ngủ",
            "start_time": "00:30",
            "end_time": "07:00",
            "category": "sleep",
        },
    )
    assert ov.status_code == 200
    tl1 = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    sleep_after = next(b for b in tl1["timeline"] if b.get("routine_key") == "sleep-default")
    assert sleep_after["start_time"] == "00:30" and sleep_after["end_time"] == "07:00"

    # 2. Weekly Goal + Multi-Task Voice Extraction + Self-Learning Lexicon + Explicit Approval Prompt (Ôkê / Vứt)
    wg = client.post(
        "/api/goals/items",
        json={"title": "Hoàn thành đồ án Hàng hải", "priority": 4, "scope": "week"},
    ).json()
    assert wg["id"] > 0

    # Teach personal lexicon via diff & direct phrase
    lex_res = client.post(
        "/api/voice/lexicon",
        json={"original_text": "học môn hàng hãi", "corrected_text": "học môn Hàng hải"},
    ).json()
    assert lex_res["ok"] is True and lex_res["count"] >= 1
    lex_list = client.get("/api/voice/lexicon").json()
    assert "Hàng hải" in lex_list["markdown"]

    # Speak a single continuous multi-task stream -> AI splits into 3 separate tasks waiting for approval!
    multi_plan = client.post(
        "/api/voice/plan",
        json={
            "transcript": "Sáng 9h đến 10h30 học môn hàng hãi, chiều 14h đến 15h họp nhóm đồ án, tối 20h đến 21h tập thể dục",
            "target_date": today_iso,
        },
    ).json()
    assert multi_plan["pending_approval"] is True
    assert (
        multi_plan["confirmation_prompt"]
        == "Phát hiện nhiệm vụ hàng ngày của ký chủ. Bạn có chấp nhận đưa hoạt động này vào lịch trình hay không?"
    )
    assert len(multi_plan["proposed_items"]) == 3
    assert any("Hàng hải" in it["title"] for it in multi_plan["proposed_items"])
    # Auto-matched to Weekly Goal
    assert any(it.get("goal_id") == wg["id"] for it in multi_plan["proposed_items"])

    # Approve ONLY 2 of the 3 tasks ("Ôkê"), discard the 3rd ("Vứt") -> mark 1st done -> check Goal Progress & Past History!
    approved = client.post("/api/voice/apply", json={"items": multi_plan["proposed_items"][:2]}).json()
    assert approved["saved_count"] == 2
    first_id = approved["saved_items"][0]["id"]
    client.patch(f"/api/scheduler/items/{first_id}", json={"status": "done", "goal_id": wg["id"]})

    # 3. Quantitative Weekly Goal progress + Rich History & Daily Summary showing concrete completed tasks + linked goals
    goals_ctx = client.get("/api/goals/context").json()
    wg_after = next(g for g in goals_ctx["goals_by_scope"]["week"] if g["id"] == wg["id"])
    assert wg_after["done_tasks"] >= 1
    assert wg_after["done_minutes"] >= 60

    hist = client.get("/api/journal/analytics-history?limit=7").json()
    today_hist = next(h for h in hist if h["date"] == today_iso)
    assert today_hist["completed_count"] >= 1
    assert today_hist["completed_minutes"] >= 60
    assert any(t["goal_title"] == "Hoàn thành đồ án Hàng hải" for t in today_hist["completed_tasks"])

    summary = client.post("/api/journal/summary", json={"target_date": today_iso}).json()
    assert "Đóng góp vào Mục tiêu:" in summary["summary_text"]
    assert "Hoàn thành đồ án Hàng hải" in summary["summary_text"]
    assert len(summary["details"]["goal_contributions"]) >= 1

    # 4. Zero audio files on disk & dead files removed & UI marquee/shortcuts/approval assets present
    assert list(tmp_dir.rglob("*.wav")) == []
    root_dir = Path(__file__).resolve().parent.parent
    assert not (root_dir / "core" / "cleanup.py").exists()
    assert not (root_dir / "start_assistant.bat").exists()
    assert not (root_dir / "assets" / "generate_icon.py").exists()

    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="ruler-selection-toolbar"' in index_html
    assert 'id="voice-approval-banner"' in index_html
    assert 'id="qt-goal-id"' in index_html
    assert 'id="voice-lexicon-list"' in index_html
    assert ".ruler-marquee-box" in styles_css and ".voice-approval-banner" in styles_css
    assert "redoLastAction" in app_js and "rulerCopySelection" in app_js and "rulerPasteAtSelection" in app_js
    assert "Phát hiện nhiệm vụ hàng ngày của ký chủ. Bạn có chấp nhận đưa hoạt động này vào lịch trình hay không?" in app_js
    assert ">Ôkê</button>" in app_js and ">Vứt</button>" in app_js


def test_v214_inline_text_edit_3group_auto_classify_and_realtime_24h_aggregation(client_and_ctx):
    client, _ctx, _tmp = client_and_ctx
    from datetime import date as _date

    today_iso = _date.today().isoformat()

    # 1. Strip stale hardcoded time suffixes on recurring/sleep routines & sync cleanly on rename/move
    ov_res = client.post(
        "/api/scheduler/routine-override",
        json={
            "override_date": today_iso,
            "routine_key": "sleep-default",
            "title": "Giờ ngủ cố định (00:00 – 08:00)",
            "start_time": "01:30",
            "end_time": "08:00",
            "category": "",
        },
    )
    assert ov_res.status_code == 200
    ov_body = ov_res.json()
    assert ov_body["title"] == "Giờ ngủ cố định"
    assert "(00:00" not in ov_body["title"]
    assert ov_body["category"] == "sleep"

    an0 = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    # Sleep moved from 00:00-08:00 (8h) to 01:30-08:00 (6.5h) -> real-time Donut updates immediately!
    assert an0["sleep_hours"] == 6.5
    assert an0["work_hours"] == 0.0
    assert an0["free_hours"] == 17.5
    assert round(an0["sleep_hours"] + an0["work_hours"] + an0["free_hours"], 2) == 24.0
    sleep_blk = next(b for b in an0["ruler_blocks"] if b.get("routine_key") == "sleep-default")
    assert sleep_blk["title"] == "Giờ ngủ cố định"
    assert sleep_blk["category"] == "sleep"

    # 2. Automatic 3-group classification on create (sleep / work / free) + real-time 15-min (0.25h) 24h aggregation
    t_work = client.post(
        "/api/scheduler/items",
        json={
            "title": "Code tính năng API",
            "target_date": today_iso,
            "start_time": "09:00",
            "end_time": "10:15",  # 75m = 1.25h
            "item_type": "task",
            "priority": 3,
        },
    ).json()
    assert t_work["time_category"] == "work"

    t_nap = client.post(
        "/api/scheduler/items",
        json={
            "title": "Ngủ trưa phục hồi",
            "target_date": today_iso,
            "start_time": "12:30",
            "end_time": "13:00",  # 30m = 0.5h -> group sleep
            "item_type": "task",
            "priority": 2,
        },
    ).json()
    assert t_nap["time_category"] == "sleep"

    t_gym = client.post(
        "/api/scheduler/items",
        json={
            "title": "Chạy bộ công viên",
            "target_date": today_iso,
            "start_time": "17:00",
            "end_time": "18:00",  # 60m = 1.0h -> group free
            "item_type": "task",
            "priority": 2,
        },
    ).json()
    assert t_gym["time_category"] == "free"

    an1 = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    # Sleep = 6.5h + 0.5h = 7.0h | Work = 1.25h | Free = 24.0 - 7.0 - 1.25 = 15.75h
    assert an1["sleep_hours"] == 7.0
    assert an1["work_hours"] == 1.25
    assert an1["free_hours"] == 15.75
    assert round(an1["sleep_hours"] + an1["work_hours"] + an1["free_hours"], 2) == 24.0
    blk_by_id = {b["item_id"]: b for b in an1["ruler_blocks"] if b.get("item_id")}
    assert blk_by_id[t_work["id"]]["category"] == "work"
    assert blk_by_id[t_nap["id"]]["category"] == "sleep"
    assert blk_by_id[t_gym["id"]]["category"] == "free"

    # 3. Inline text edit auto-reclassifies group when title changes (work -> free) + manual override works
    renamed = client.patch(
        f"/api/scheduler/items/{t_work['id']}",
        json={"title": "Xem phim thư giãn", "time_category": ""},
    ).json()
    assert renamed["title"] == "Xem phim thư giãn"
    assert renamed["time_category"] == "free"

    an2 = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    assert an2["work_hours"] == 0.0
    assert an2["sleep_hours"] == 7.0
    assert an2["free_hours"] == 17.0

    # Manual 3-group override (force "Xem phim thư giãn" into "work" e.g. phân tích phim học thuật)
    forced = client.patch(
        f"/api/scheduler/items/{t_work['id']}",
        json={"title": "Xem phim phân tích kịch bản", "time_category": "work"},
    ).json()
    assert forced["time_category"] == "work"

    # Resize by 15 minutes (09:00 -> 10:30 = 1.5h) -> real-time Donut & History update immediately!
    client.patch(
        f"/api/scheduler/items/{t_work['id']}",
        json={"start_time": "09:00", "end_time": "10:30", "duration_minutes": 90},
    )
    an3 = client.get(f"/api/journal/time-analytics?target_date={today_iso}").json()
    assert an3["work_hours"] == 1.5
    assert an3["sleep_hours"] == 7.0
    assert an3["free_hours"] == 15.5
    assert round(an3["sleep_hours"] + an3["work_hours"] + an3["free_hours"], 2) == 24.0

    hist = client.get("/api/journal/analytics-history?limit=7").json()
    today_hist = next(h for h in hist if h["date"] == today_iso)
    assert today_hist["work_hours"] == 1.5
    assert today_hist["sleep_hours"] == 7.0
    assert today_hist["free_hours"] == 15.5

    # 4. Frontend checks: inline text edit controls in all 3 places + 3-group selector + colored ruler blocks + zero raw emojis
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="btn-rsel-edit"' in index_html
    assert 'id="ruler-edit-category"' in index_html
    assert 'step="0.25"' in index_html
    assert ".ruler-block-hit.cat-sleep" in styles_css
    assert ".ruler-block-hit.cat-work" in styles_css
    assert ".ruler-block-hit.cat-free" in styles_css
    assert ".zigzag-node-edit" in styles_css and ".tl-inline-text-edit" in styles_css
    assert "openInlineTextEdit" in app_js and "saveInlineBlockTextEdit" in app_js
    assert "openZigzagInlineEdit" in app_js and "formatHoursClean" in app_js


def test_v215_proactive_flow_plan_actual_period_perf_reminders_and_self_qa(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    from datetime import date as _date, datetime as _dt, timedelta as _td

    today_d = _date.today()
    today_iso = today_d.isoformat()
    tomorrow_iso = (today_d + _td(days=1)).isoformat()
    yesterday_iso = (today_d - _td(days=1)).isoformat()

    # 1. Voice/Text target-date auto-detection: 'hôm nay' -> Today; 'ngày mai' OR omitted -> Tomorrow; untimed stays untimed
    p_today = client.post(
        "/api/voice/plan",
        json={"transcript": "Hôm nay 9h đến 10h học thuật toán, ngoài ra dọn bàn học"},
    ).json()
    assert p_today["target_date"] == today_iso
    assert p_today["detected_date_label"] == "Hôm nay"
    assert len(p_today["proposed_items"]) == 2
    assert any(it["start_time"] == "09:00" and it["end_time"] == "10:00" for it in p_today["proposed_items"])
    assert any(it["start_time"] is None and "dọn bàn học" in it["title"].lower() for it in p_today["proposed_items"])

    p_default_tmr = client.post(
        "/api/voice/plan",
        json={"transcript": "9h đến 10h30 code backend, mua sách tiếng Anh"},
    ).json()
    assert p_default_tmr["target_date"] == tomorrow_iso
    assert p_default_tmr["detected_date_label"] == "Ngày mai"
    assert any(it["start_time"] is None for it in p_default_tmr["proposed_items"])

    # Approve untimed item -> stored in untimed_tasks for Zigzag & Lịch trình
    app_res = client.post("/api/voice/apply", json={"items": p_today["proposed_items"]}).json()
    assert app_res["saved_count"] == 2
    tl_check = client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()
    assert any("dọn bàn học" in u["title"].lower() for u in tl_check["untimed_tasks"])
    # Default flexible 15-min summary block exists on timeline & ruler
    assert any(b.get("routine_key") == "daily-summary-15m" for b in tl_check["timeline"])

    # 2. Dynamic Flow Cadence (Work = 0.5x freq / 2x interval; Free = 1.2x freq; Windows Toast = 2x interval) & Settings
    client.patch("/api/preferences", json={"proactive": {"base_interval_minutes": 10, "idle_threshold_minutes": 5}})
    proactive = ctx.get_service("proactive")
    assert proactive is not None

    cad0 = client.get("/api/proactive/cadence").json()
    assert cad0["in_app_interval_minutes"] == 10.0
    assert cad0["toast_interval_minutes"] == 20.0

    # Two consecutive 'work' answers (09:00 & 09:15) -> logs 09:00-09:15 to Actual & halves frequency (20m in-app, 40m toast)!
    r1 = proactive.respond_status_checkin("work", now_dt=_dt(today_d.year, today_d.month, today_d.day, 9, 0))
    assert r1["cadence"]["in_app_interval_minutes"] == 20.0
    assert r1["cadence"]["toast_interval_minutes"] == 40.0
    r2 = proactive.respond_status_checkin("work", now_dt=_dt(today_d.year, today_d.month, today_d.day, 9, 15))
    assert r2["confirmed_interval"] is not None
    assert r2["confirmed_interval"]["start_time"] == "09:00"
    assert r2["confirmed_interval"]["end_time"] == "09:15"
    assert r2["confirmed_interval"]["category"] == "work"

    # Windows Toast 3-button dispatch + silent loopback callback
    toast_out = client.post("/api/proactive/dispatch-toast?force=true").json()
    assert toast_out["sent"] is True
    btns = toast_out["payload"]["buttons"]
    assert len(btns) == 3
    assert [b["label"] for b in btns] == ["Cố định / Ngủ", "Học tập & Làm việc", "Sinh hoạt & Rảnh"]
    cb_res = client.get("/api/proactive/toast-action?category=free&channel=toast&silent=1")
    assert cb_res.status_code == 200
    assert "window.close()" in cb_res.text
    cad_free = client.get("/api/proactive/cadence").json()
    assert round(cad_free["in_app_interval_minutes"], 2) == round(10.0 / 1.2, 2)
    assert round(cad_free["toast_interval_minutes"], 2) == round((10.0 / 1.2) * 2.0, 2)

    # 3. Idle pause (no phantom hours) & Return question + Batch multi-15m chunk resolution
    hb_idle = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 10, 10), idle_seconds=600)
    assert hb_idle["is_idle"] is True and hb_idle["paused"] is True
    hb_back = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 10, 45), idle_seconds=2)
    assert hb_back["is_idle"] is False
    gap = hb_back["pending_gap"]
    assert gap is not None
    assert "Nãy giờ anh Hoàng làm gì mà không trả lời em?" in gap["message"]
    assert len(gap["suggested_chunks"]) >= 2

    # Batch-split gap into 2 chunks at once (10:00-10:15 work, 10:15-10:45 free)
    res_gap = client.post(
        "/api/proactive/resolve-gap",
        json={
            "target_date": today_iso,
            "segments": [
                {"start_time": "10:00", "end_time": "10:15", "category": "work"},
                {"start_time": "10:15", "end_time": "10:45", "category": "free"},
            ],
        },
    ).json()
    assert res_gap["ok"] is True and res_gap["logged_count"] == 2

    # 4. Plan vs. Actual conflict: playing ('free') during scheduled work task (14:00-15:00) -> logs conflict & auto-pushes task later!
    planned_task = client.post(
        "/api/scheduler/items",
        json={
            "title": "Viết báo cáo thực tập",
            "target_date": today_iso,
            "start_time": "14:00",
            "end_time": "15:00",
            "item_type": "task",
            "priority": 3,
        },
    ).json()
    conflict_res = proactive.handle_plan_vs_actual_conflict(
        target_date=today_iso,
        actual_start_min=14 * 60,
        actual_end_min=14 * 60 + 30,
        actual_category="free",
        now_dt=_dt(today_d.year, today_d.month, today_d.day, 14, 30),
    )
    assert conflict_res["conflict_detected"] is True
    assert len(conflict_res["pushed_tasks"]) == 1
    assert conflict_res["pushed_tasks"][0]["id"] == planned_task["id"]
    assert conflict_res["pushed_tasks"][0]["new_start"] >= "14:30"

    # 5. Proactive Task Check 3 options: 'done' (Flow celebration), 'partial', 'not_done' (+1 laziness & push tomorrow)
    t_done = client.post(
        "/api/scheduler/items",
        json={"title": "Hoàn thiện slide thuyết trình", "target_date": today_iso, "start_time": "11:00", "end_time": "12:00"},
    ).json()
    res_done = client.post("/api/proactive/task-check", json={"task_id": t_done["id"], "decision": "done"}).json()
    assert res_done["ok"] is True and res_done["celebration"]
    assert client.get(f"/api/scheduler/timeline?target_date={today_iso}").json()["stats"]["done_tasks"] >= 1

    t_part = client.post(
        "/api/scheduler/items",
        json={"title": "Đọc chương 5 hệ điều hành", "target_date": today_iso, "start_time": "15:30", "end_time": "16:30"},
    ).json()
    res_part = client.post(
        "/api/proactive/task-check",
        json={"task_id": t_part["id"], "decision": "partial", "completed_minutes": 30},
    ).json()
    assert res_part["ok"] is True and res_part["completed_minutes"] == 30 and res_part["remaining_minutes"] == 30

    t_lazy = client.post(
        "/api/scheduler/items",
        json={"title": "Làm bài tập mạng máy tính", "target_date": today_iso, "start_time": "17:00", "end_time": "18:00"},
    ).json()
    res_lazy = client.post("/api/proactive/task-check", json={"task_id": t_lazy["id"], "decision": "not_done"}).json()
    assert res_lazy["laziness_added"] == 1
    assert res_lazy["ask_push_tomorrow"] is True
    assert res_lazy["follow_up_question"] == "Đẩy vào hôm sau nhé anh Hoàng?"
    push_tmr = client.post(f"/api/proactive/task-push-tomorrow/{t_lazy['id']}").json()
    assert push_tmr["ok"] is True and push_tmr["new_date"] == tomorrow_iso

    # 6. Actual-based Performance across Day / Week / Month (strictly Actual work, NOT phantom planned hours)
    perf_day = client.get(f"/api/journal/performance?scope=day&target_date={today_iso}").json()
    perf_week = client.get(f"/api/journal/performance?scope=week&target_date={today_iso}").json()
    perf_month = client.get(f"/api/journal/performance?scope=month&target_date={today_iso}").json()
    assert perf_day["scope"] == "day" and perf_day["actual_work_minutes"] >= 120
    assert perf_day["laziness_count"] >= 2  # plan_conflict + not_done
    assert perf_day["efficiency_pct"] == round(perf_day["actual_work_minutes"] * 100.0 / perf_day["target_work_minutes"], 1)
    assert perf_week["scope"] == "week" and perf_week["laziness_count"] >= 2
    assert perf_month["scope"] == "month" and perf_month["actual_work_minutes"] >= perf_day["actual_work_minutes"]

    # 7. Summary Reminder max 2x after 21:00 & max 2x next morning if yesterday missed -> turns OFF once summarized!
    eve_time = _dt(today_d.year, today_d.month, today_d.day, 21, 15)
    e1 = proactive.check_summary_reminder(now_dt=eve_time, consume=True)
    e2 = proactive.check_summary_reminder(now_dt=eve_time, consume=True)
    e3 = proactive.check_summary_reminder(now_dt=eve_time, consume=True)
    assert e1 is not None and e1["message"] == "Anh Hoàng ơi vào tổng kết ngày đi" and e1["reminder_number"] == 1
    assert e2 is not None and e2["reminder_number"] == 2
    assert e3 is None  # Strictly max 2 times!

    morn_time = _dt(today_d.year, today_d.month, today_d.day, 8, 30)
    m1 = proactive.check_summary_reminder(now_dt=morn_time, consume=True)
    m2 = proactive.check_summary_reminder(now_dt=morn_time, consume=True)
    m3 = proactive.check_summary_reminder(now_dt=morn_time, consume=True)
    assert m1 is not None and m1["message"] == "Anh Hoàng ơi hôm qua chưa tổng kết kìa"
    assert m2 is not None and m2["reminder_number"] == 2
    assert m3 is None  # Strictly max 2 times!

    # Once summarized, reminders stay OFF immediately (even if counter reset)
    client.post("/api/journal/summary", json={"target_date": today_iso})
    client.post("/api/journal/summary", json={"target_date": yesterday_iso})
    assert proactive.check_summary_reminder(now_dt=eve_time, consume=False) is None
    assert proactive.check_summary_reminder(now_dt=morn_time, consume=False) is None

    # 8. Compact Mood logging & Personal Self-Reflection Q&A via main /api/qa/ask (local SQLite, zero web call)
    mood_res = client.post("/api/proactive/mood", json={"mood_label": "focused", "note": "Vào guồng code rất mượt"}).json()
    assert mood_res["ok"] is True and "**" in mood_res["entry"]["compact_note"]

    qa_work = client.post("/api/qa/ask", json={"question": "Hôm nay mình đã làm được gì thế?"}).json()
    assert qa_work["search_engine"] == "local_self_analytics"
    assert "Hoàn thiện slide thuyết trình" in qa_work["answer"]

    qa_mood = client.post("/api/qa/ask", json={"question": "Cảm xúc hôm nay của mình biến động như thế nào?"}).json()
    assert qa_mood["search_engine"] == "local_self_analytics"
    assert "Tập trung" in qa_mood["answer"]

    qa_lazy = client.post("/api/qa/ask", json={"question": "Tuần này mình lười bao nhiêu lần?"}).json()
    assert qa_lazy["search_engine"] == "local_self_analytics"
    assert "Lười / lệch kế hoạch" in qa_lazy["answer"]

    # 9. Frontend asset checks (proactive corner card, Day/Week/Month tabs, Actual bar, zero raw emojis)
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    assert 'id="proactive-corner-card"' in index_html
    assert 'id="perf-scope-tabs"' in index_html
    assert 'id="pref-proactive-interval"' in index_html
    assert ".proactive-corner-card" in styles_css and ".ruler-actual-bar" in styles_css
    assert "setupProactiveAssistant" in app_js and "loadPeriodPerformance" in app_js
    assert "submitProactiveTaskCheck" in app_js and "submitProactiveGapChunks" in app_js


def test_v2151_fix_repeating_gap_flow_cooldown_and_immediate_actual_ruler_sync(client_and_ctx):
    client, ctx, _tmp = client_and_ctx
    from datetime import date as _date, datetime as _dt

    today_d = _date.today()
    today_iso = today_d.isoformat()
    proactive = ctx.get_service("proactive")
    assert proactive is not None

    client.patch(
        "/api/preferences",
        json={"proactive": {"base_interval_minutes": 10, "idle_threshold_minutes": 5}},
    )

    # 1. Bug 1 Regression: Idle gap resolved -> polling at +1m, +2m, +5m (including simulated high client_idle_seconds while OS active) MUST NOT repeat "Nãy giờ anh làm gì..."
    proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 10, 0), idle_seconds=600)
    ret = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 10, 30), idle_seconds=1)
    assert ret["pending_gap"] is not None
    assert "Nãy giờ anh Hoàng làm gì mà không trả lời em?" in ret["pending_gap"]["message"]

    resolved = proactive.resolve_gap_segments(
        segments=[
            {"start_time": "10:00", "end_time": "10:15", "category": "work"},
            {"start_time": "10:15", "end_time": "10:30", "category": "free"},
        ],
        target_date=today_iso,
        now_dt=_dt(today_d.year, today_d.month, today_d.day, 10, 30),
    )
    assert resolved["ok"] is True and resolved["logged_count"] == 2

    # Poll at +1m, +2m, +5m -> NEVER repeats the resolved gap!
    for mins_after in (1, 2, 5):
        t_poll = _dt(today_d.year, today_d.month, today_d.day, 10, 30 + mins_after)
        p = proactive.poll_next_prompt(now_dt=t_poll, idle_seconds=1)
        assert p["should_prompt"] is False
        assert p["prompt"] is None
        # Also simulate background Windows Notifier idle_seconds=None vs browser idle check: still NEVER re-opens resolved gap
        hb_bg = proactive.heartbeat(now_dt=t_poll, idle_seconds=0)
        assert hb_bg["pending_gap"] is None

    # 2. Bug 2 Regression: Clicking "Học tập & Làm việc" with base=10 sets unified next_prompt_at = +20m for both in-app & Toast and blocks prompts until then!
    t_work = _dt(today_d.year, today_d.month, today_d.day, 12, 30)
    res_w = proactive.respond_status_checkin("work", now_dt=t_work)
    assert res_w["next_prompt_at"] == f"{today_iso}T12:50:00"
    assert res_w["next_inapp_prompt_at"] == f"{today_iso}T12:50:00"
    assert res_w["next_toast_prompt_at"] == f"{today_iso}T12:50:00"
    assert "Hỏi lại lúc 12:50" in res_w["status_message"]

    for m_off in (1, 10, 19):
        p_before = proactive.poll_next_prompt(
            now_dt=_dt(today_d.year, today_d.month, today_d.day, 12, 30 + m_off),
            idle_seconds=0,
        )
        assert p_before["should_prompt"] is False
        assert p_before["prompt"] is None

    # Toast cooldown also blocks dispatch before unified next_prompt_at (+20m)
    toast_early = proactive.dispatch_windows_toast_checkin(
        now_dt=_dt(today_d.year, today_d.month, today_d.day, 12, 45),
        idle_seconds=0,
    )
    assert toast_early["sent"] is False and toast_early["reason"] == "cooldown_active"

    # Exactly at 12:50 (+20m), prompt becomes due again!
    p_due = proactive.poll_next_prompt(
        now_dt=_dt(today_d.year, today_d.month, today_d.day, 12, 50),
        idle_seconds=0,
    )
    assert p_due["should_prompt"] is True and p_due["prompt"] is not None

    # Sleep also spaces 2x (20m), Free spaces 1/1.2 (8.33m -> 8m20s)
    res_s = proactive.respond_status_checkin("sleep", now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 0))
    assert res_s["next_inapp_prompt_at"] == f"{today_iso}T13:20:00"
    res_f = proactive.respond_status_checkin("free", now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 25))
    assert res_f["next_inapp_prompt_at"] == f"{today_iso}T13:33:20"

    # 3. Bug 3 Regression: Answering immediately writes a 15-min Actual block on 24h ruler & 24h Donut, and consecutive same-category clicks merge cleanly!
    # Notice res_w at 12:30 logged [12:30, 12:45] work (0.25h) plus earlier 10:00-10:15 work (0.25h) = 0.5h total work!
    an_w = res_w["analytics"]
    assert an_w is not None
    assert any(rb["kind"] == "actual" and rb["start_time"] == "12:30" and rb["end_time"] == "12:45" for rb in an_w["ruler_blocks"])
    assert an_w["work_hours"] >= 0.5
    assert an_w["actual_real_work_hours"] >= 0.5

    # Consecutive 'work' at 14:00 then 14:20 merges seamlessly at 5m precision into [14:00, 14:20]!
    r_a = proactive.respond_status_checkin("work", now_dt=_dt(today_d.year, today_d.month, today_d.day, 14, 0))
    assert r_a["confirmed_interval"]["start_time"] == "14:00"
    assert r_a["confirmed_interval"]["end_time"] == "14:15"
    r_b = proactive.respond_status_checkin("work", now_dt=_dt(today_d.year, today_d.month, today_d.day, 14, 20))
    assert r_b["confirmed_interval"]["start_time"] == "14:00"
    assert r_b["confirmed_interval"]["end_time"] == "14:20"
    # Verify merged into single row in ruler_blocks (not duplicated as 2 blocks)
    matched_14 = [rb for rb in r_b["analytics"]["ruler_blocks"] if rb["kind"] == "actual" and rb["start_min"] >= 840 and rb["end_min"] <= 870]
    assert len(matched_14) == 1 and matched_14[0]["end_time"] == "14:20"

    # Frontend regression check: single timer + client_idle_seconds + applyProactiveDayRefresh
    root_dir = Path(__file__).resolve().parent.parent
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")
    assert "client_idle_seconds=" in app_js
    assert "rescheduleProactivePoll" in app_js
    assert "applyProactiveDayRefresh" in app_js
    assert "is-actual-blk" in app_js


def test_v216_maximized_zoom_4col_5m_ruler_actual_carve_and_causal_sleep_anchor(client_and_ctx) -> None:
    """Verify v2.16.0: maximized startup, zoom 75..150 prefs, 20-30-30-20 CSS grid, 5m rounding/snap
    with 30m grid lines, Actual overlap carve & same-cat merge, no re-asking covered slots,
    and Causal Tomorrow Wake Anchor + 4-tier evening/night sleep warnings."""
    from datetime import date as _date, datetime as _dt, timedelta as _td

    client, ctx, _tmp_dir = client_and_ctx
    proactive = ctx.get_service("proactive")
    proactive.send_os_toast = False

    today_d = _date.today()
    today_iso = today_d.isoformat()
    tomorrow_iso = (today_d + _td(days=1)).isoformat()

    # 1. Preferences schema & bounds: step_minutes=5 default, zoom_pct 75..150, sleep_causal 15/25
    prefs = client.get("/api/preferences").json()
    assert prefs["ruler"]["step_minutes"] == 5
    assert prefs["display"]["zoom_pct"] == 100
    assert prefs["sleep_causal"]["prep_minutes"] == 15
    assert prefs["sleep_causal"]["commute_minutes"] == 25

    patched_zoom = client.patch("/api/preferences", json={"display": {"zoom_pct": 188}}).json()
    assert patched_zoom["display"]["zoom_pct"] == 150
    patched_zoom_low = client.patch("/api/preferences", json={"display": {"zoom_pct": 40}}).json()
    assert patched_zoom_low["display"]["zoom_pct"] == 75
    client.patch("/api/preferences", json={"display": {"zoom_pct": 100}})

    # 2. 5-min rounding on idle gaps (12:08 - 13:06 -> 12:05 - 13:05) & zero re-asking covered slots
    hb_idle = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 6), idle_seconds=3480)
    assert hb_idle["is_idle"] is True
    assert hb_idle["idle_started_time"] == "12:08"

    hb_ret = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 6), idle_seconds=0)
    pg = hb_ret["pending_gap"]
    assert pg is not None
    assert pg["start_time"] == "12:05"
    assert pg["end_time"] == "13:05"
    assert all(ch["start_min"] % 5 == 0 and ch["end_min"] % 5 == 0 for ch in pg["suggested_chunks"])

    # Resolve [12:05, 13:05] -> then verify an idle gap inside [12:15, 12:45] NEVER triggers again!
    res_gap = proactive.resolve_gap_segments(
        segments=[{"start_time": "12:05", "end_time": "13:05", "category": "work"}],
        target_date=today_iso,
        now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 6),
    )
    assert res_gap["ok"] is True

    # Simulate partial overlap: Actual logged 12:05-13:05, new idle 12:30-13:30 -> asks ONLY 13:05-13:30!
    proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 30), idle_seconds=3600)
    hb_partial = proactive.heartbeat(now_dt=_dt(today_d.year, today_d.month, today_d.day, 13, 30), idle_seconds=0)
    assert hb_partial["pending_gap"] is not None
    assert hb_partial["pending_gap"]["start_time"] == "13:05"
    assert hb_partial["pending_gap"]["end_time"] == "13:30"

    # Poll during already-logged 12:20 slot (no force) -> NEVER asks status_check for 12:20!
    proactive._upsert_or_merge_actual_log(today_iso, 725, 785, "work", source="checkin")
    yesterday_iso = (today_d - _td(days=1)).isoformat()
    sum_res = client.post("/api/journal/summary", json={"target_date": yesterday_iso})
    assert sum_res.status_code == 200
    st_clr = proactive._load_state()
    st_clr["pending_gap"] = None
    st_clr["next_inapp_prompt_at"] = None
    proactive._save_state(st_clr)
    p_covered = proactive.poll_next_prompt(now_dt=_dt(today_d.year, today_d.month, today_d.day, 12, 20), idle_seconds=0)
    assert p_covered["should_prompt"] is False
    assert p_covered["prompt"] is None

    # 3. Actual overlap carving & seamless adjacent same-category merging
    client.post("/api/proactive/actual", json={"log_date": today_iso, "start_time": "08:00", "end_time": "10:00", "category": "work"})
    # Carve middle [08:30, 09:15] with 'free' -> cleanly splits into 3 non-overlapping blocks!
    carved = client.post("/api/proactive/actual", json={"log_date": today_iso, "start_time": "08:30", "end_time": "09:15", "category": "free"}).json()
    blocks_8_10 = [ab for ab in carved["analytics"]["actual_blocks"] if 480 <= ab["start_min"] and ab["end_min"] <= 600]
    assert [(b["start_time"], b["end_time"], b["category"]) for b in blocks_8_10] == [
        ("08:00", "08:30", "work"),
        ("08:30", "09:15", "free"),
        ("09:15", "10:00", "work"),
    ]
    mid_id = blocks_8_10[1]["id"]
    # Edit middle back to 'work' via PATCH -> merges all 3 back into one 08:00-10:00 block & returns all 3 in affected_previous for full Ctrl+Z undo!
    merged_res = client.patch(f"/api/proactive/actual/{mid_id}", json={"category": "work"}).json()
    assert merged_res["ok"] is True
    assert len(merged_res["affected_previous"]) == 3
    blocks_merged = [ab for ab in merged_res["analytics"]["actual_blocks"] if 480 <= ab["start_min"] and ab["end_min"] <= 600]
    assert [(b["start_time"], b["end_time"], b["category"]) for b in blocks_merged] == [("08:00", "10:00", "work")]

    # Delete Actual block via DELETE endpoint
    del_id = blocks_merged[0]["id"]
    del_res = client.delete(f"/api/proactive/actual/{del_id}").json()
    assert del_res["deleted"] is True

    # 4. Causal Thinking: Tomorrow Wake Anchor & 4-Tier Sleep Warnings
    client.post(
        "/api/scheduler/items",
        json={
            "title": "Đi học Toán trên trường",
            "target_date": tomorrow_iso,
            "start_time": "06:45",
            "end_time": "09:15",
            "item_type": "fixed_class",
        },
    )
    anchor_res = client.get("/api/proactive/wake-anchor").json()
    # 06:45 - 15m prep - 25m commute = 06:05; 8h sleep -> bedtime 22:05
    assert anchor_res["earliest_start_time"] == "06:45"
    assert anchor_res["needs_commute"] is True
    assert anchor_res["wake_anchor_time"] == "06:05"
    assert anchor_res["recommended_bedtime_8h"] == "22:05"

    # Custom prep=20, commute=30 -> 06:45 - 50m = 05:55
    client.patch("/api/preferences", json={"sleep_causal": {"prep_minutes": 20, "commute_minutes": 30}})
    anchor_custom = proactive.compute_tomorrow_wake_anchor(now_dt=_dt(today_d.year, today_d.month, today_d.day, 20, 0))
    assert anchor_custom["wake_anchor_time"] == "05:55"
    client.patch("/api/preferences", json={"sleep_causal": {"prep_minutes": 15, "commute_minutes": 25}})

    # Test all 4 tiers & strict once-per-tier-per-night guarantee
    t1 = proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 21, 55), consume=True)
    assert t1 is not None and t1["tier"] == 1 and "đủ 8 tiếng" in t1["message"] and "06:05" in t1["message"]
    assert proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 22, 0), consume=True) is None

    t2 = proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 22, 40), consume=True)
    assert t2 is not None and t2["tier"] == 2 and "khoảng 7 tiếng" in t2["message"]
    assert proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 22, 50), consume=True) is None

    t3 = proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 23, 45), consume=True)
    assert t3 is not None and t3["tier"] == 3 and "không ổn rồi nha anh" in t3["message"] and "06:05" in t3["message"]
    assert proactive.check_causal_sleep_warning(now_dt=_dt(today_d.year, today_d.month, today_d.day, 23, 55), consume=True) is None

    # Past midnight (next morning at 00:50 -> ~5.25h remaining to 06:05!) -> Tier 4 red alert
    t4 = proactive.check_causal_sleep_warning(
        now_dt=_dt((today_d + _td(days=1)).year, (today_d + _td(days=1)).month, (today_d + _td(days=1)).day, 0, 50),
        consume=True,
    )
    assert t4 is not None and t4["tier"] == 4 and "báo động đỏ" in t4["message"]
    assert proactive.check_causal_sleep_warning(
        now_dt=_dt((today_d + _td(days=1)).year, (today_d + _td(days=1)).month, (today_d + _td(days=1)).day, 1, 5),
        consume=True,
    ) is None

    # 5. Static frontend & main.py checks (maximized, zoom, 4-col 20-30-30-20, 30m grid lines, zero raw emojis)
    root_dir = Path(__file__).resolve().parent.parent
    main_py = (root_dir / "main.py").read_text(encoding="utf-8")
    styles_css = (root_dir / "web" / "styles.css").read_text(encoding="utf-8")
    index_html = (root_dir / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root_dir / "web" / "app.js").read_text(encoding="utf-8")

    assert "maximized=True" in main_py
    assert "window.maximize()" in main_py
    assert "fullscreen=True" not in main_py
    assert "minmax(0, 2fr) minmax(0, 3fr) minmax(0, 5fr)" in styles_css
    assert "minmax(0, 3fr) minmax(0, 2fr)" in styles_css
    assert "m += 30" in app_js
    assert "applyUiZoom" in app_js
    assert "zoom-toast-badge" in index_html and "wake-anchor-pill" in index_html
    emoji_re = __import__("re").compile(r"[\U0001F300-\U0001FAFF\u2600-\u26FF]")
    assert not emoji_re.search(index_html)
    assert not emoji_re.search(app_js)




