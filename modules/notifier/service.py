"""Background notification scheduler & API for in-process Windows Toast reminders."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any

from fastapi import APIRouter

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import get_user_addressing
from modules.notifier.toast import (
    build_confirm_toast_payload,
    build_expense_toast_payload,
    build_proactive_toast_payload,
    parse_toast_arguments,
    send_windows_toast,
    send_windows_toast_detailed,
    set_default_toast_activation_handler,
)

logger = logging.getLogger(__name__)


class NotifierService:
    """Monitors schedule timelines to send in-process Windows Toast reminders without duplicates."""

    def __init__(self, ctx: AppContext, send_os_toast: bool = True) -> None:
        self.ctx = ctx
        self.send_os_toast = send_os_toast
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._ui_lock = threading.Lock()
        self._ui_event_seq = 0
        self._last_ui_event: dict[str, Any] | None = None
        set_default_toast_activation_handler(self.handle_toast_activation)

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

    def get_ui_sync_state(self) -> dict[str, Any]:
        """Return latest in-process Windows Toast interaction sequence for silent UI sync."""
        with self._ui_lock:
            return {
                "toast_event_seq": self._ui_event_seq,
                "last_toast_event": dict(self._last_ui_event) if self._last_ui_event else None,
            }

    def _record_ui_event(
        self,
        action: str,
        category: str = "",
        decision: str = "",
        status_message: str = "",
        open_summary: bool = False,
        target_date: str = "",
    ) -> dict[str, Any]:
        with self._ui_lock:
            self._ui_event_seq += 1
            ev = {
                "seq": self._ui_event_seq,
                "action": action,
                "category": category,
                "decision": decision,
                "status_message": status_message,
                "open_summary": open_summary,
                "target_date": target_date,
                "handled_at": utc_now_iso(),
            }
            self._last_ui_event = ev
        self.ctx.emit_event("toast_action_handled", dict(ev))
        return ev

    def handle_toast_activation(
        self,
        arguments: str,
        now_dt: datetime | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Handle Windows Toast button & text-input callback strictly in RAM, update SQLite, and notify open UI."""
        params = parse_toast_arguments(arguments)
        action = (params.get("action") or "").strip().lower()
        if not action or action == "ack":
            return {"handled": True, "action": "ack"}

        proactive_svc = self.ctx.get_service("proactive")
        if proactive_svc is None:
            return {"handled": False, "action": action, "error": "proactive service unavailable"}

        now = now_dt or datetime.now()
        try:
            if action == "status":
                category = (params.get("category") or "").strip().lower()
                if category not in ("sleep", "work", "free"):
                    return {"handled": False, "action": action, "error": f"invalid category: {category}"}
                ping_raw = params.get("ping_id")
                ping_id = int(ping_raw) if (ping_raw and ping_raw.isdigit()) else None
                res = proactive_svc.respond_status_checkin(
                    category=category,
                    channel="toast",
                    ping_id=ping_id,
                    now_dt=now,
                )
                ev = self._record_ui_event(
                    action="status",
                    category=category,
                    status_message=str(res.get("status_message") or ""),
                )
                return {"handled": True, "action": "status", "result": res, "ui_event": ev}

            if action == "nap":
                decision = (params.get("decision") or "dismiss").strip().lower()
                dur_raw = params.get("duration_minutes")
                dur = int(dur_raw) if (dur_raw and dur_raw.isdigit()) else 45
                res = proactive_svc.respond_nap_suggestion(
                    action=decision,
                    duration_minutes=dur,
                    start_time=params.get("start_time") or None,
                    target_date=params.get("target_date") or None,
                    now_dt=now,
                )
                msg = "Đã chèn Ngủ bù trưa vào lịch." if res.get("accepted") else "Đã bỏ qua đề xuất Ngủ bù trưa."
                ev = self._record_ui_event(
                    action="nap",
                    category="sleep" if res.get("accepted") else "",
                    decision=decision,
                    status_message=msg,
                )
                return {"handled": True, "action": "nap", "result": res, "ui_event": ev}

            if action == "shutdown_sleep":
                decision = (params.get("decision") or "dismiss").strip().lower()
                res = proactive_svc.respond_shutdown_sleep(
                    action="confirm" if decision in ("confirm", "accept") else "dismiss",
                    start_time=params.get("start_time") or None,
                    end_time=params.get("end_time") or None,
                    target_date=params.get("target_date") or None,
                    now_dt=now,
                )
                msg = "Đã ghi nhận giờ ngủ đêm qua." if not res.get("dismissed") else "Đã bỏ qua xác nhận giờ ngủ."
                ev = self._record_ui_event(
                    action="shutdown_sleep",
                    category="sleep" if not res.get("dismissed") else "",
                    decision=decision,
                    status_message=msg,
                )
                return {"handled": True, "action": "shutdown_sleep", "result": res, "ui_event": ev}

            if action == "task_push_tomorrow":
                decision = (params.get("decision") or "dismiss").strip().lower()
                task_raw = params.get("task_id")
                if decision == "accept" and task_raw and task_raw.isdigit():
                    res = proactive_svc.push_task_to_tomorrow(int(task_raw))
                    ev = self._record_ui_event(
                        action="task_push_tomorrow",
                        decision="accept",
                        status_message=str(res.get("message") or "Đã đẩy việc sang ngày mai."),
                    )
                    return {"handled": True, "action": "task_push_tomorrow", "result": res, "ui_event": ev}
                ev = self._record_ui_event(
                    action="task_push_tomorrow",
                    decision="dismiss",
                    status_message="Đã giữ lại công việc trong hôm nay.",
                )
                return {"handled": True, "action": "task_push_tomorrow", "result": {"ok": True, "dismissed": True}, "ui_event": ev}

            if action == "sleep_warning":
                decision = (params.get("decision") or "ack").strip().lower()
                night_key = (params.get("night_key") or "").strip()
                if night_key:
                    st = proactive_svc._load_state()
                    sent_list = list(st.get("sleep_warnings_sent") or [])
                    if night_key not in sent_list:
                        sent_list.append(night_key)
                        st["sleep_warnings_sent"] = sent_list[-40:]
                        proactive_svc._save_state(st)
                if decision in ("start_sleep", "accept"):
                    res = proactive_svc.respond_status_checkin(
                        category="sleep",
                        channel="toast",
                        now_dt=now,
                    )
                    ev = self._record_ui_event(
                        action="sleep_warning",
                        category="sleep",
                        decision=decision,
                        status_message=str(res.get("status_message") or "Đã ghi nhận bắt đầu Ngủ."),
                    )
                    return {"handled": True, "action": "sleep_warning", "result": res, "ui_event": ev}
                ev = self._record_ui_event(
                    action="sleep_warning",
                    decision="ack",
                    status_message="Đã xác nhận cảnh báo giấc ngủ.",
                )
                return {"handled": True, "action": "sleep_warning", "result": {"ok": True}, "ui_event": ev}

            if action == "summary_reminder":
                decision = (params.get("decision") or "dismiss").strip().lower()
                slot = (params.get("slot") or ("evening" if now.hour >= 21 else "morning")).strip()
                target_date = (params.get("target_date") or "").strip()
                st = proactive_svc._load_state()
                st["last_summary_rem_min"] = now.hour * 60 + now.minute
                if target_date:
                    rem_counts = dict(st.get("summary_reminds") or {})
                    key = f"{slot}:{target_date}"
                    rem_counts[key] = max(int(rem_counts.get(key) or 0), 1)
                    st["summary_reminds"] = rem_counts
                proactive_svc._save_state(st)
                want_open = decision == "accept"
                ev = self._record_ui_event(
                    action="summary_reminder",
                    decision=decision,
                    status_message="Mở khung Tổng kết ngày." if want_open else "Đã hoãn nhắc tổng kết.",
                    open_summary=want_open,
                    target_date=target_date,
                )
                return {"handled": True, "action": "summary_reminder", "result": {"ok": True, "open_summary": want_open}, "ui_event": ev}

            if action == "expense_checkin":
                decision = (params.get("decision") or "submit").strip().lower()
                target_date = (params.get("target_date") or now.strftime("%Y-%m-%d")).strip()[:10]
                in_map = inputs if isinstance(inputs, dict) else {}
                typed_text = str(
                    in_map.get("expense_text")
                    or params.get("expense_text")
                    or params.get("text")
                    or ""
                ).strip()
                res = proactive_svc.respond_expense_checkin(
                    decision=(
                        "no_spend"
                        if decision == "no_spend"
                        else ("already_entered" if decision == "already_entered" else "submit")
                    ),
                    text=typed_text,
                    target_date=target_date,
                    channel="toast",
                    now_dt=now,
                )
                ev = self._record_ui_event(
                    action="expense_checkin",
                    category="finance",
                    decision=str(res.get("decision") or decision),
                    status_message=str(res.get("status_message") or "Đã cập nhật chi tiêu cuối ngày."),
                    target_date=target_date,
                )
                return {"handled": True, "action": "expense_checkin", "result": res, "ui_event": ev}

            return {"handled": False, "action": action, "error": f"unsupported action: {action}"}
        except Exception as exc:
            logger.warning("Failed handling Windows Toast action %s: %s", action, exc)
            return {"handled": False, "action": action, "error": str(exc)}

    def notify(
        self,
        title: str,
        message: str,
        dedup_key: str | None = None,
        actions: list[dict[str, str]] | None = None,
        inputs: list[dict[str, str]] | None = None,
    ) -> bool:
        """Send an in-process Windows Toast notification without launching a browser."""
        if dedup_key and self._already_sent(dedup_key):
            return False

        ok = True
        if self.send_os_toast:
            ok = send_windows_toast(
                title=title,
                message=message,
                app_id=self.ctx.config.app_id,
                actions=actions,
                inputs=inputs,
                display_name=self._addr()["app_title"],
                on_activated=self.handle_toast_activation,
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

        # 3. Proactive Windows Toast check-in & max-2 summary reminder & sleep warning (all in-process buttons)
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
                        rem_payload = build_confirm_toast_payload(
                            action="summary_reminder",
                            title="Nhắc tổng kết ngày",
                            message=rem["message"],
                            ok_label="Ôkê",
                            dismiss_label="Để lát nữa",
                            ok_decision="accept",
                            dismiss_decision="dismiss",
                            extra_params={"slot": rem.get("slot"), "target_date": rem.get("target_date")},
                        )
                        if self.notify("Nhắc tổng kết ngày", rem["message"], dedup_key=dedup_key, actions=rem_payload["buttons"]):
                            proactive_svc.check_summary_reminder(now_dt=now, consume=True)
                            st = proactive_svc._load_state()
                            st["last_summary_toast_key"] = cur_slot_key
                            proactive_svc._save_state(st)
                            dispatched.append({"type": "summary_reminder", "title": "Nhắc tổng kết ngày", "message": rem["message"]})
            except Exception:
                pass
            try:
                exp_rem = proactive_svc.check_evening_expense_reminder(now_dt=now, consume=False, channel="toast")
                if exp_rem:
                    dedup_key = f"expchk:{exp_rem['target_date']}:{exp_rem['slot']}"
                    exp_payload = build_expense_toast_payload(
                        title=exp_rem["title"],
                        message=exp_rem["message"],
                        target_date=exp_rem["target_date"],
                        slot=exp_rem["slot"],
                        placeholder=exp_rem.get("placeholder") or "VD: ăn trưa 45k tiền mặt, gửi xe 5k",
                        already_entered_label=exp_rem.get("already_entered_label") or f"{addr['pronoun_cap']} nhập rồi em ạ",
                    )
                    if self.notify(
                        exp_payload["title"],
                        exp_payload["message"],
                        dedup_key=dedup_key,
                        actions=exp_payload["buttons"],
                        inputs=exp_payload["inputs"],
                    ):
                        proactive_svc.check_evening_expense_reminder(now_dt=now, consume=True, channel="toast")
                        dispatched.append(
                            {
                                "type": "expense_checkin",
                                "slot": exp_rem["slot"],
                                "title": exp_payload["title"],
                                "message": exp_payload["message"],
                            }
                        )
            except Exception:
                pass
            try:
                if not hb_sw.get("is_idle"):
                    sw = proactive_svc.check_causal_sleep_warning(now_dt=now, consume=False)
                    if sw:
                        dedup_key = f"sleepwarn:{sw['night_key']}"
                        sw_payload = build_confirm_toast_payload(
                            action="sleep_warning",
                            title=sw["title"],
                            message=sw["message"],
                            ok_label="Ghi nhận bắt đầu Ngủ",
                            dismiss_label="Đã hiểu",
                            ok_decision="start_sleep",
                            dismiss_decision="ack",
                            extra_params={"night_key": sw["night_key"]},
                        )
                        if self.notify(sw["title"], sw["message"], dedup_key=dedup_key, actions=sw_payload["buttons"]):
                            dispatched.append({"type": "sleep_warning", "title": sw["title"], "message": sw["message"]})
            except Exception:
                pass

        return dispatched

    def notify_next_action_now(self) -> dict[str, Any]:
        """Manually trigger a real 3-button in-process Windows Toast test with full diagnostic status."""
        scheduler_svc = self.ctx.get_service("scheduler")
        na_title = ""
        if scheduler_svc:
            data = scheduler_svc.build_daily_timeline()
            na = data.get("next_action", {})
            na_title = str(na.get("title") or "").strip()

        addr = self._addr()
        title = f"{addr['app_title']} (Test thông báo)"
        msg = (
            f"Việc tiếp theo của {addr['full_address']}: {na_title}. Chọn nhanh trạng thái bên dưới nhé!"
            if na_title
            else f"Thông báo Windows Toast 3 nút cho {addr['full_address']} hoạt động ổn định! Chọn nhanh bên dưới để thử."
        )
        payload = build_proactive_toast_payload(
            title=title,
            message=msg,
        )
        if self.send_os_toast:
            res = send_windows_toast_detailed(
                title=payload["title"],
                message=payload["message"],
                app_id=self.ctx.config.app_id,
                actions=payload["buttons"],
                icon_path=self.ctx.config.assets_dir / "icon.png",
                display_name=addr["app_title"],
                on_activated=self.handle_toast_activation,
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
            try:
                prefs_mgr = self.ctx.get_service("preferences")
                if prefs_mgr is not None:
                    prefs_mgr.create_auto_backup(max_keep=5, min_interval_seconds=6 * 3600)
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

    @router.get("/ui-sync")
    def ui_sync() -> dict[str, Any]:
        return service.get_ui_sync_state()

    return router
