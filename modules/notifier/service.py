"""Background notification scheduler & API for Windows Toast reminders."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from fastapi import APIRouter

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import get_user_addressing
from modules.notifier.toast import (
    build_proactive_toast_payload,
    send_windows_toast,
    send_windows_toast_detailed,
)


class NotifierService:
    """Monitors schedule timelines to send timely Windows Toast reminders without duplicates."""

    def __init__(self, ctx: AppContext, send_os_toast: bool = True) -> None:
        self.ctx = ctx
        self.send_os_toast = send_os_toast
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _addr(self) -> dict[str, str]:
        prefs_mgr = self.ctx.get_service("preferences")
        return get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})

    def _already_sent(self, dedup_key: str) -> bool:
        with self.ctx.db.session() as conn:
            row = conn.execute(
                "SELECT id FROM notification_log WHERE dedup_key = ?",
                (dedup_key,),
            ).fetchone()
            return row is not None

    def _record_sent(self, dedup_key: str, title: str) -> None:
        with self.ctx.db.session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO notification_log(dedup_key, title, sent_at) VALUES (?, ?, ?)",
                (dedup_key, title, utc_now_iso()),
            )

    def notify(self, title: str, message: str, dedup_key: str | None = None) -> bool:
        """Send a notification if not already sent for the given dedup_key."""
        if dedup_key and self._already_sent(dedup_key):
            return False

        url = f"http://{self.ctx.config.host}:{self.ctx.config.port}/"
        ok = True
        if self.send_os_toast:
            ok = send_windows_toast(
                title=title,
                message=message,
                app_id=self.ctx.config.app_id,
                on_click_url=url,
                display_name=self._addr()["app_title"],
            )
        if dedup_key:
            self._record_sent(dedup_key, f"{title}: {message}")
        return ok

    def check_and_notify_once(self, now_dt: datetime | None = None) -> list[dict[str, str]]:
        """Evaluate today's timeline and dispatch reminders for due tasks or free-time suggestions."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute

        # Always persist last_heartbeat_at every ~1m even when window is minimized to Tray
        proactive_svc = self.ctx.get_service("proactive")
        hb_sw: dict[str, Any] = {}
        if proactive_svc is not None:
            try:
                hb_sw = proactive_svc.heartbeat(now_dt=now)
            except Exception:
                hb_sw = {}

        scheduler_svc = self.ctx.get_service("scheduler")
        if scheduler_svc is None:
            return []

        data = scheduler_svc.build_daily_timeline(target_date_str=today_str, now_dt=now)
        if not data.get("onboarding_completed"):
            return []

        dispatched: list[dict[str, str]] = []

        # 1. Remind 0..10 minutes before scheduled tasks / deadlines / fixed classes
        for block in data.get("timeline", []):
            if block["item_type"] == "free_optimized" or block.get("status") == "done":
                continue
            diff = block["start_min"] - now_min
            if 0 <= diff <= 10:
                dedup_key = f"due:{today_str}:{block['id']}:{block['start_time']}"
                title = "Sắp đến giờ!" if diff > 0 else "Đến giờ thực hiện!"
                msg = f"{block['title']} ({block['start_time']} – {block['end_time']})"
                if self.notify(title, msg, dedup_key=dedup_key):
                    dispatched.append({"type": "due_task", "title": title, "message": msg})

        # 2. Notify when entering an optimized free slot with a Current-Goals suggestion
        addr = self._addr()
        for free_b in data.get("free_slots", []):
            if free_b["start_min"] <= now_min < free_b["end_min"] and free_b.get("suggestion"):
                sug = free_b["suggestion"]
                dedup_key = f"free:{today_str}:{free_b['start_time']}"
                title = f"{addr['full_address_cap']} đang có {free_b['end_min'] - now_min} phút rảnh"
                msg = f"Gợi ý theo mục tiêu ({sug['goal_title']}): {sug['title']}"
                if self.notify(title, msg, dedup_key=dedup_key):
                    dispatched.append({"type": "free_slot", "title": title, "message": msg})

        # 3. Proactive Windows Toast check-in (half frequency of in-app, only when active) & max-2 summary reminder
        if proactive_svc is not None:
            try:
                toast_res = proactive_svc.dispatch_windows_toast_checkin(now_dt=now)
                if toast_res.get("sent"):
                    dispatched.append({"type": "proactive_toast", "title": "Thư ký hỏi thăm", "message": "3-button Toast"})
            except Exception:
                pass
            try:
                rem = proactive_svc.check_summary_reminder(now_dt=now, consume=False)
                if rem:
                    st = proactive_svc._load_state()
                    last_rem_dt = st.get("last_summary_toast_key")
                    cur_slot_key = f"{today_str}:{now_min // 30}"
                    if last_rem_dt != cur_slot_key:
                        dedup_key = f"sumrem:{rem['slot']}:{rem['target_date']}:{rem['reminder_number']}"
                        if self.notify("Nhắc tổng kết ngày", rem["message"], dedup_key=dedup_key):
                            proactive_svc.check_summary_reminder(now_dt=now, consume=True)
                            st = proactive_svc._load_state()
                            st["last_summary_toast_key"] = cur_slot_key
                            proactive_svc._save_state(st)
                            dispatched.append({"type": "summary_reminder", "title": "Nhắc tổng kết ngày", "message": rem["message"]})
            except Exception:
                pass
            try:
                if not hb_sw.get("is_idle"):
                    sw = proactive_svc.check_causal_sleep_warning(now_dt=now, consume=False)
                    if sw:
                        dedup_key = f"sleepwarn:{sw['night_key']}"
                        if self.notify(sw["title"], sw["message"], dedup_key=dedup_key):
                            dispatched.append({"type": "sleep_warning", "title": sw["title"], "message": sw["message"]})
            except Exception:
                pass

        return dispatched

    def notify_next_action_now(self) -> dict[str, Any]:
        """Manually trigger a real 3-button interactive Windows Toast test with full diagnostic status."""
        scheduler_svc = self.ctx.get_service("scheduler")
        na_title = ""
        if scheduler_svc:
            data = scheduler_svc.build_daily_timeline()
            na = data.get("next_action", {})
            na_title = str(na.get("title") or "").strip()

        base_url = f"http://{self.ctx.config.host}:{self.ctx.config.port}"
        token = self.ctx.security.issue_session_token() if self.ctx.security else None
        addr = self._addr()
        title = f"{addr['app_title']} (Test thông báo)"
        msg = (
            f"Việc tiếp theo của {addr['full_address']}: {na_title}. Chọn nhanh trạng thái bên dưới nhé!"
            if na_title
            else f"Thông báo Windows Toast 3 nút cho {addr['full_address']} hoạt động ổn định! Chọn nhanh bên dưới để thử."
        )
        payload = build_proactive_toast_payload(
            base_url=base_url,
            title=title,
            message=msg,
            token=token,
        )
        if self.send_os_toast:
            res = send_windows_toast_detailed(
                title=payload["title"],
                message=payload["message"],
                app_id=self.ctx.config.app_id,
                on_click_url=f"{base_url}/",
                actions=payload["buttons"],
                icon_path=self.ctx.config.assets_dir / "icon.png",
                display_name=addr["app_title"],
            )
        else:
            res = {"ok": True, "method": "mock_disabled", "app_id": self.ctx.config.app_id, "error": ""}
        return {
            "ok": bool(res["ok"]),
            "title": payload["title"],
            "message": payload["message"],
            "method": res.get("method", ""),
            "app_id": res.get("app_id", ""),
            "error": res.get("error", ""),
            "buttons": payload["buttons"],
        }

    def list_history(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM notification_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return self.ctx.db.rows_to_dicts(rows)

    def start_loop(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="NotifierLoop")
        self._thread.start()

    def stop_loop(self) -> None:
        self._stop_event.set()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.check_and_notify_once()
            except Exception:
                pass
            self._stop_event.wait(60.0)


def create_notifier_router(service: NotifierService) -> APIRouter:
    router = APIRouter(prefix="/api/notifier", tags=["notifier"])

    @router.post("/test-toast")
    def trigger_test_toast() -> dict[str, Any]:
        return service.notify_next_action_now()

    @router.post("/check-now")
    def check_now() -> dict[str, Any]:
        sent = service.check_and_notify_once()
        return {"dispatched": sent}

    @router.get("/history")
    def history() -> list[dict[str, Any]]:
        return service.list_history()

    return router
