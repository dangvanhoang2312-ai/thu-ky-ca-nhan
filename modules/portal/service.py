"""School Portal sync service with 2-Tier scanner (DOM+iframes -> RAM Gemini Vision), 100% SQLite dedup, and Ôkê/Vứt approval."""

from __future__ import annotations

import base64
import re
from datetime import date
from typing import Any, Callable

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import PreferencesManager
from core.search import fold_vn
from modules.capture.gemini_client import (
    GeminiConfigStore,
    _extract_json_block,
    post_generate_content_with_fallback,
)
from modules.portal.parser import parse_portal_dom
from modules.scheduler.engine import is_elearning_event, make_fingerprint, strip_stale_time_range


def _normalize_subject_key(title: str) -> str:
    s = strip_stale_time_range(str(title or ""))
    s = re.sub(r"\(\s*(?:phòng|p\.?|room|e[\s\-]?learning)[^)]*\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", fold_vn(s)).strip(" -|:,.;")
    return s


def _build_portal_vision_prompt(today_iso: str, page_url: str = "", page_title: str = "") -> str:
    return f"""Bạn là công cụ đọc màn hình Portal đại học Việt Nam chính xác tuyệt đối. Hôm nay là {today_iso}.
Trang hiện tại: {page_title or '(không rõ)'} ({page_url or 'Portal trường'}).

Hãy đọc kỹ ảnh chụp màn hình Portal trên RAM và bóc tách đầy đủ:
1. Kiểm tra nếu ảnh đang ở màn hình Đăng nhập / nhập mật khẩu / CAPTCHA mà chưa có dữ liệu học tập: đặt `"is_login_screen": true`.
2. `schedule_items`: Mọi môn trong Thời khóa biểu / Lịch học / Lịch thi nhìn thấy trên ảnh.
   - PHÂN BIỆT RÕ PHÒNG HỌC:
     * Nếu có mã phòng số/tòa nhà thực tế (vd `B101`, `A204`, `C302`, `Phòng 405`): đặt `"is_elearning": false`, giữ đúng `"start_time": "HH:MM"`, `"end_time": "HH:MM"`, `"location": "<mã phòng>"`. (Nếu chỉ ghi Tiết: Tiết 1=06:45, T2=07:35, T3=08:25..09:15, T4=09:25, T5=10:15, T6=11:05..11:55, T7=12:30, T8=13:20, T9=14:10..15:00, T10=15:10, T11=16:00, T12=16:50..17:40, T13=18:00..20:30).
     * Nếu ghi `E-learning`, `LMS`, `Online`, `Trực tuyến` (tự học không cố định phòng): đặt `"is_elearning": true`, `"location": "E-learning"`, `"start_time": null`, `"end_time": null`.
     * Nếu là **Lịch thi** (thi cuối kỳ/giữa kỳ, phòng thi, ca thi): đặt `"is_exam": true`, giữ rõ ngày giờ thi và phòng thi.
3. `announcements`: Các thông báo học vụ mới (nếu có trên màn hình).
4. `tuition_items`: Các khoản Học phí / Công nợ phải đóng (số tiền VNĐ dạng số nguyên > 0, nếu có).

Trả về DUY NHẤT một JSON hợp lệ theo mẫu:
{{
  "is_login_screen": false,
  "page_summary": "Mô tả 1 câu nội dung trang",
  "schedule_items": [
    {{
      "title": "Tên học phần",
      "target_date": "YYYY-MM-DD",
      "start_time": "HH:MM hoặc null",
      "end_time": "HH:MM hoặc null",
      "location": "B204 hoặc E-learning",
      "is_elearning": false,
      "is_exam": false,
      "notes": "GV / Nhóm / Ca thi (nếu có)"
    }}
  ],
  "announcements": [
    {{
      "title": "Tiêu đề thông báo",
      "content": "Nội dung thông báo",
      "date": "YYYY-MM-DD"
    }}
  ],
  "tuition_items": [
    {{
      "description": "Học phí học kỳ...",
      "amount": 5500000
    }}
  ]
}}"""


class PortalService:
    """Handles manual-login Portal window launch, 2-Tier scan (DOM + RAM Vision), 100% dedup, and Ôkê/Vứt approval."""

    DEFAULT_URL = "https://portal.ut.edu.vn"
    PRESET_URLS: tuple[str, ...] = (
        "https://portal.ut.edu.vn",
        "https://sv.ut.edu.vn",
    )

    def __init__(
        self,
        ctx: AppContext,
        on_open_portal_window: Callable[[str], bool] | None = None,
        is_portal_window_open: Callable[[], bool] | None = None,
        on_scan_open_portal_window: Callable[[], dict[str, Any]] | None = None,
        gemini_transport: Any = None,
    ) -> None:
        self.ctx = ctx
        self.prefs = PreferencesManager(ctx.db)
        self.on_open_portal_window = on_open_portal_window
        self.is_portal_window_open = is_portal_window_open
        self.on_scan_open_portal_window = on_scan_open_portal_window
        self.gemini_transport = gemini_transport
        self._pending_scan: dict[str, Any] | None = None
        self._scan_seq: int = 0

    @classmethod
    def normalize_portal_url(cls, raw_url: str | None) -> str:
        s = str(raw_url or "").strip()
        if not s:
            return cls.DEFAULT_URL
        if not re.match(r"^https?://", s, re.IGNORECASE):
            s = "https://" + s.lstrip("/")
        if s.rstrip("/").lower() == "https://portal.edu.ut.edu.vn":
            return cls.DEFAULT_URL
        if not re.match(r"^https?://[^\s]+$", s, re.IGNORECASE):
            return cls.DEFAULT_URL
        return s[:300]

    def get_portal_url(self) -> str:
        prefs = self.prefs.get_all()
        url = str((prefs.get("portal") or {}).get("url") or self.DEFAULT_URL).strip()
        return self.normalize_portal_url(url)

    def save_portal_url(self, portal_url: str) -> str:
        """Persist the user's preferred Portal URL in Settings (`user_preferences`)."""
        clean_url = self.normalize_portal_url(portal_url)
        self.prefs.update({"portal": {"url": clean_url}})
        return clean_url

    def get_config(self) -> dict[str, Any]:
        return {
            "portal_url": self.get_portal_url(),
            "preset_urls": list(self.PRESET_URLS),
        }

    def is_window_open(self) -> bool:
        if self.is_portal_window_open is None:
            return False
        try:
            return bool(self.is_portal_window_open())
        except Exception:
            return False

    def scan_open_window(self) -> dict[str, Any]:
        """Run 2-Tier scan directly on the currently open native Portal window from the main window button."""
        if not self.is_window_open():
            return {
                "ok": False,
                "window_open": False,
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "message": "Cửa sổ Portal chưa mở. Hãy bấm «Đồng bộ Portal» để mở và đăng nhập trước.",
            }
        if self.on_scan_open_portal_window is None:
            return {
                "ok": False,
                "window_open": True,
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "message": "Chế độ trình duyệt không hỗ trợ quét cửa sổ Portal phụ trực tiếp.",
            }
        res = self.on_scan_open_portal_window()
        if isinstance(res, dict):
            res.setdefault("window_open", self.is_window_open())
            return res
        return {
            "ok": False,
            "window_open": self.is_window_open(),
            "new_count": 0,
            "message": "Không đọc được kết quả quét Portal.",
        }

    def open_portal_window(self, override_url: str | None = None, persist_url: bool = True) -> dict[str, Any]:
        if override_url and override_url.strip():
            url = self.save_portal_url(override_url) if persist_url else self.normalize_portal_url(override_url)
        else:
            url = self.get_portal_url()
        opened_native = False
        if self.on_open_portal_window is not None:
            try:
                opened_native = bool(self.on_open_portal_window(url))
            except Exception:
                opened_native = False
        return {
            "ok": True,
            "portal_url": url,
            "preset_urls": list(self.PRESET_URLS),
            "opened_native": opened_native,
            "window_open": self.is_window_open() or opened_native,
            "fallback_mode": not opened_native,
        }

    def _deduplicate_scan(self, parsed: dict[str, Any]) -> dict[str, Any]:
        with self.ctx.db.session() as conn:
            sched_rows = conn.execute(
                "SELECT id, title, target_date, start_time, end_time, fingerprint FROM schedule_items WHERE status != 'cancelled'"
            ).fetchall()
            daily_notes = conn.execute("SELECT note_date, content FROM daily_notes").fetchall()
            notes_rows = conn.execute("SELECT title, content FROM notes").fetchall()
            tx_rows = conn.execute("SELECT tx_date, amount, description FROM finance_transactions").fetchall()

        existing_fps: set[str] = set()
        existing_semantic: set[tuple[str, str, str]] = set()
        for r in sched_rows:
            if r["fingerprint"]:
                existing_fps.add(str(r["fingerprint"]))
            existing_fps.add(make_fingerprint(r["title"], r["target_date"], r["start_time"]))
            existing_semantic.add(
                (_normalize_subject_key(r["title"]), str(r["target_date"]), str(r["start_time"] or ""))
            )

        existing_notice_keys: set[str] = set()
        for dn in daily_notes:
            raw_f = fold_vn(dn["content"])
            existing_notice_keys.add(raw_f[:120])
            existing_notice_keys.add(re.sub(r"^\[portal\]\s*", "", raw_f)[:120])
        for n in notes_rows:
            existing_notice_keys.add(fold_vn(n["title"])[:120])
            existing_notice_keys.add(fold_vn(n["content"])[:120])

        existing_tuition_keys: set[tuple[int, str]] = set()
        for tx in tx_rows:
            existing_tuition_keys.add((round(float(tx["amount"] or 0.0)), fold_vn(tx["description"])[:80]))

        new_sched: list[dict[str, Any]] = []
        dup_sched = 0
        seen_batch_semantic: set[tuple[str, str, str]] = set()
        for it in parsed.get("schedule_items") or []:
            sem_key = (
                _normalize_subject_key(it["title"]),
                str(it["target_date"]),
                str(it.get("start_time") or ""),
            )
            fp = str(it.get("fingerprint") or make_fingerprint(it["title"], it["target_date"], it.get("start_time")))
            if fp in existing_fps or sem_key in existing_semantic or sem_key in seen_batch_semantic:
                dup_sched += 1
                continue
            seen_batch_semantic.add(sem_key)
            new_sched.append(it)

        new_notices: list[dict[str, Any]] = []
        dup_notices = 0
        for n in parsed.get("announcements") or []:
            nk = fold_vn(n.get("content") or n.get("title"))[:120]
            if not nk or nk in existing_notice_keys:
                dup_notices += 1
                continue
            existing_notice_keys.add(nk)
            new_notices.append(n)

        new_tuition: list[dict[str, Any]] = []
        dup_tuition = 0
        for t in parsed.get("tuition_items") or []:
            tk = (round(float(t.get("amount") or 0.0)), fold_vn(t.get("description"))[:80])
            if tk[0] <= 0 or tk in existing_tuition_keys:
                dup_tuition += 1
                continue
            existing_tuition_keys.add(tk)
            new_tuition.append(t)

        total_dups = dup_sched + dup_notices + dup_tuition
        total_new = len(new_sched) + len(new_notices) + len(new_tuition)
        return {
            "page_url": parsed.get("page_url", ""),
            "page_title": parsed.get("page_title", ""),
            "schedule_items": new_sched,
            "announcements": new_notices,
            "tuition_items": new_tuition,
            "duplicate_count": total_dups,
            "duplicate_breakdown": {
                "schedule": dup_sched,
                "announcements": dup_notices,
                "tuition": dup_tuition,
            },
            "new_count": total_new,
            "total_detected": total_new + total_dups,
        }

    def _finalize_scan_result(
        self,
        deduped: dict[str, Any],
        *,
        tier_used: str,
        fallback_triggered: bool = False,
        is_login_screen: bool = False,
        extra_note: str = "",
    ) -> dict[str, Any]:
        self._scan_seq += 1
        deduped["scan_seq"] = self._scan_seq
        deduped["scanned_at"] = utc_now_iso()
        deduped["tier_used"] = tier_used
        deduped["fallback_triggered"] = fallback_triggered
        deduped["is_login_screen"] = is_login_screen

        tier_badge = "Tầng 2 (Gemini Vision RAM)" if tier_used == "vision_ram" else "Tầng 1 (DOM + iframe)"

        if deduped["new_count"] > 0:
            self._pending_scan = deduped
            self.ctx.emit_event("portal_scan_ready", deduped)
        else:
            self._pending_scan = None

        if deduped["new_count"] == 0 and deduped["duplicate_count"] > 0:
            msg = (
                f"Đã quét Portal [{tier_badge}]: toàn bộ {deduped['duplicate_count']} mục đều đã có sẵn trong Thư ký "
                "(chống trùng 100%)."
            )
            ok = True
        elif deduped["new_count"] == 0:
            if is_login_screen:
                msg = (
                    "Trang Portal đang ở màn hình Đăng nhập / CAPTCHA. "
                    "Hãy đăng nhập tay rồi mở trang Thời khóa biểu, Lịch thi hoặc Học phí để quét."
                )
            elif extra_note:
                msg = extra_note
            else:
                msg = (
                    f"Chưa tìm thấy Lịch học, Lịch thi, Thông báo hoặc Học phí trên màn hình hiện tại [{tier_badge}]. "
                    "Hãy mở đúng mục Thời khóa biểu / Lịch thi / Công nợ rồi bấm Quét lại."
                )
            ok = not bool(is_login_screen)
        else:
            msg = (
                f"Đã quét Portal [{tier_badge}]: {len(deduped['schedule_items'])} lịch, "
                f"{len(deduped['announcements'])} thông báo, {len(deduped['tuition_items'])} học phí mới"
                + (f" (đã lọc {deduped['duplicate_count']} trùng)." if deduped["duplicate_count"] else ".")
            )
            ok = True

        deduped["ok"] = ok
        deduped["message"] = msg
        return deduped

    def scan_dom(
        self,
        *,
        page_url: str,
        page_title: str = "",
        html: str = "",
        text: str = "",
        tables: list[list[list[str]]] | None = None,
        iframes: list[dict[str, Any]] | None = None,
        cross_origin_iframes: int = 0,
        reference_date: date | None = None,
    ) -> dict[str, Any]:
        """Tier 1: Parse Portal main document + all same-origin iframes, deduplicate against SQLite."""
        parsed = parse_portal_dom(
            page_url=page_url,
            page_title=page_title,
            html=html,
            text=text,
            tables=tables,
            iframes=iframes,
            reference_date=reference_date,
        )
        deduped = self._deduplicate_scan(parsed)
        deduped["same_origin_iframes"] = len(iframes or [])
        deduped["cross_origin_iframes"] = int(cross_origin_iframes or 0)
        extra_note = ""
        if deduped["total_detected"] == 0 and cross_origin_iframes > 0:
            extra_note = (
                f"Tầng 1 (DOM) phát hiện {cross_origin_iframes} iframe khác nguồn chặn đọc chữ trực tiếp."
            )
        return self._finalize_scan_result(
            deduped,
            tier_used="dom",
            fallback_triggered=False,
            is_login_screen=bool(parsed.get("is_login_screen")),
            extra_note=extra_note,
        )

    def _normalize_vision_items(self, raw_json: dict[str, Any], ref: date, page_url: str, page_title: str) -> dict[str, Any]:
        sched_out: list[dict[str, Any]] = []
        seen_fps: set[str] = set()
        for ev in raw_json.get("schedule_items") or []:
            if not isinstance(ev, dict):
                continue
            title = re.sub(r"\s+", " ", str(ev.get("title") or "")).strip(" -|•:,.;")
            if len(title) < 2:
                continue
            t_date = str(ev.get("target_date") or ref.isoformat()).strip()[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", t_date):
                t_date = ref.isoformat()
            start_t = str(ev.get("start_time") or "").strip() or None
            if start_t and not re.match(r"^\d{2}:\d{2}$", start_t):
                start_t = None
            end_t = str(ev.get("end_time") or "").strip() or None
            if end_t and not re.match(r"^(?:\d{2}:\d{2}|24:00)$", end_t):
                end_t = None
            loc = str(ev.get("location") or "").strip()
            is_exam = bool(ev.get("is_exam")) or ev.get("item_type") == "exam"
            is_el = bool(ev.get("is_elearning")) or is_elearning_event(title=title, location=loc)
            if is_exam:
                item_type = "exam"
                priority = 5
            elif is_el:
                item_type = "elearning"
                priority = 4
                loc = "E-learning"
                start_t = None
                end_t = None
            else:
                item_type = "fixed_class"
                priority = 4

            fp = make_fingerprint(title, t_date, start_t)
            if fp in seen_fps:
                continue
            seen_fps.add(fp)

            dur = 60
            if start_t and end_t:
                sh, sm = map(int, start_t.split(":"))
                eh, em = (24, 0) if end_t == "24:00" else map(int, end_t.split(":"))
                dur = max(15, (eh * 60 + em) - (sh * 60 + sm))

            notes = str(ev.get("notes") or "").strip()
            if loc and not is_el and not is_exam and f"phòng {loc.lower()}" not in notes.lower():
                notes = f"Phòng {loc}" + (f" • {notes}" if notes else "")
            elif loc and is_exam and f"phòng thi {loc.lower()}" not in notes.lower():
                notes = f"Phòng thi {loc}" + (f" • {notes}" if notes else "")

            sched_out.append(
                {
                    "title": title[:180],
                    "target_date": t_date,
                    "start_time": start_t,
                    "end_time": end_t,
                    "duration_minutes": dur,
                    "item_type": item_type,
                    "priority": priority,
                    "location": loc[:40],
                    "is_elearning": is_el and not is_exam,
                    "is_exam": is_exam,
                    "notes": notes[:240],
                    "fingerprint": fp,
                }
            )

        notices_out: list[dict[str, Any]] = []
        for n in raw_json.get("announcements") or []:
            if not isinstance(n, dict):
                continue
            content = re.sub(r"\s+", " ", str(n.get("content") or n.get("title") or "")).strip()
            if len(content) < 6:
                continue
            n_date = str(n.get("date") or ref.isoformat()).strip()[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", n_date):
                n_date = ref.isoformat()
            notices_out.append({"title": content[:120], "content": content[:360], "date": n_date})

        tuition_out: list[dict[str, Any]] = []
        for t in raw_json.get("tuition_items") or []:
            if not isinstance(t, dict):
                continue
            raw_amt = t.get("amount", 0)
            try:
                amt = float(re.sub(r"[^\d.]", "", str(raw_amt))) if isinstance(raw_amt, str) else float(raw_amt or 0)
            except ValueError:
                amt = 0.0
            if amt < 50_000:
                continue
            desc = re.sub(r"\s+", " ", str(t.get("description") or "Đóng học phí Portal")).strip()
            if "học phí" not in desc.lower() and "hoc phi" not in fold_vn(desc):
                desc = f"Học phí: {desc}"
            tuition_out.append(
                {
                    "description": desc[:200],
                    "amount": amt,
                    "tx_type": "expense_consumption",
                    "tx_date": ref.isoformat(),
                }
            )

        return {
            "page_url": page_url,
            "page_title": page_title,
            "schedule_items": sched_out,
            "announcements": notices_out[:15],
            "tuition_items": tuition_out[:10],
            "is_login_screen": bool(raw_json.get("is_login_screen")),
        }

    def scan_vision_ram(
        self,
        *,
        image_bytes: bytes,
        mime_type: str = "image/png",
        page_url: str = "",
        page_title: str = "",
        reference_date: date | None = None,
        fallback_reason: str = "",
        transport: Any = None,
    ) -> dict[str, Any]:
        """Tier 2: Read Portal screenshot strictly in RAM (zero disk writes) via Gemini Vision and deduplicate."""
        if not image_bytes:
            return {
                "ok": False,
                "tier_used": "vision_ram",
                "fallback_triggered": True,
                "error_code": "empty_ram_image",
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "schedule_items": [],
                "announcements": [],
                "tuition_items": [],
                "message": "Không chụp được khung hình cửa sổ Portal trên RAM. Hãy đảm bảo cửa sổ Portal đang hiển thị trên màn hình.",
            }

        cfg_store = GeminiConfigStore(self.ctx.config.gemini_secret_path)
        if not cfg_store.is_active():
            reason_prefix = f"{fallback_reason} " if fallback_reason else "Tầng 1 (DOM) không trích được chữ từ trang Portal (iframe khác nguồn hoặc SPA). "
            return {
                "ok": False,
                "tier_used": "vision_ram",
                "fallback_triggered": True,
                "error_code": "gemini_not_configured",
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "schedule_items": [],
                "announcements": [],
                "tuition_items": [],
                "message": (
                    f"{reason_prefix}Đã chuyển sang Tầng 2 (Gemini Vision RAM) nhưng chưa bật Gemini API Key trong Cài đặt. "
                    "Hãy nhập Gemini API Key để đọc tự động mọi trang Portal."
                ),
            }

        ref = reference_date or date.today()
        b64_ram = base64.b64encode(image_bytes).decode("ascii")
        try:
            body = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"inlineData": {"mimeType": mime_type or "image/png", "data": b64_ram}},
                            {"text": _build_portal_vision_prompt(ref.isoformat(), page_url=page_url, page_title=page_title)},
                        ],
                    }
                ],
                "generationConfig": {"temperature": 0.15, "responseMimeType": "application/json"},
            }
            data, used_model = post_generate_content_with_fallback(
                cfg_store,
                body=body,
                transport=transport or self.gemini_transport,
                timeout_seconds=30.0,
            )
        except Exception as exc:
            return {
                "ok": False,
                "tier_used": "vision_ram",
                "fallback_triggered": True,
                "error_code": "gemini_vision_error",
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "schedule_items": [],
                "announcements": [],
                "tuition_items": [],
                "message": f"Lỗi Tầng 2 (Gemini Vision RAM): {exc}",
            }
        finally:
            # Release RAM base64 buffer immediately
            b64_ram = ""

        candidates = data.get("candidates") or []
        if not candidates:
            return {
                "ok": False,
                "tier_used": "vision_ram",
                "fallback_triggered": True,
                "error_code": "gemini_empty_response",
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "schedule_items": [],
                "announcements": [],
                "tuition_items": [],
                "message": "Gemini Vision không trả về kết quả cho khung hình Portal hiện tại.",
            }

        try:
            text_parts = [
                p.get("text", "")
                for p in candidates[0].get("content", {}).get("parts", [])
                if p.get("text")
            ]
            parsed_json = _extract_json_block("\n".join(text_parts))
        except Exception as exc:
            return {
                "ok": False,
                "tier_used": "vision_ram",
                "fallback_triggered": True,
                "error_code": "gemini_invalid_json",
                "new_count": 0,
                "duplicate_count": 0,
                "total_detected": 0,
                "schedule_items": [],
                "announcements": [],
                "tuition_items": [],
                "message": f"Không phân tích được dữ liệu từ Gemini Vision: {exc}",
            }

        normalized = self._normalize_vision_items(parsed_json, ref=ref, page_url=page_url, page_title=page_title)
        deduped = self._deduplicate_scan(normalized)
        deduped["model_used"] = used_model
        res = self._finalize_scan_result(
            deduped,
            tier_used="vision_ram",
            fallback_triggered=True,
            is_login_screen=bool(normalized.get("is_login_screen")),
        )
        return res

    def scan_portal(
        self,
        *,
        page_url: str,
        page_title: str = "",
        html: str = "",
        text: str = "",
        tables: list[list[list[str]]] | None = None,
        iframes: list[dict[str, Any]] | None = None,
        cross_origin_iframes: int = 0,
        image_bytes: bytes | None = None,
        capture_ram_fn: Callable[[], bytes | None] | None = None,
        mime_type: str = "image/png",
        reference_date: date | None = None,
    ) -> dict[str, Any]:
        """2-Tier Portal Scanner:
        - Tier 1 (DOM): Main document + all same-origin iframes.
        - Tier 2 (Fallback Vision on RAM): If Tier 1 extracts 0 items (cross-origin iframe / SPA / Canvas),
          automatically captures or reads RAM screenshot bytes and invokes Gemini Vision with 0 disk writes.
        """
        dom_res = self.scan_dom(
            page_url=page_url,
            page_title=page_title,
            html=html,
            text=text,
            tables=tables,
            iframes=iframes,
            cross_origin_iframes=cross_origin_iframes,
            reference_date=reference_date,
        )
        if dom_res["total_detected"] > 0:
            return dom_res

        # If clearly stuck on Login / CAPTCHA screen and there are no cross-origin iframes hiding content, report immediately
        if dom_res.get("is_login_screen") and int(cross_origin_iframes or 0) == 0:
            return dom_res

        ram_img = image_bytes
        if ram_img is None and capture_ram_fn is not None:
            try:
                ram_img = capture_ram_fn()
            except Exception as exc:
                return {
                    **dom_res,
                    "ok": False,
                    "fallback_triggered": True,
                    "error_code": "ram_capture_failed",
                    "message": f"Tầng 1 (DOM) không tìm thấy bảng và không chụp được khung hình RAM cho Tầng 2: {exc}",
                }

        if ram_img:
            fb_reason = (
                f"Trang chứa {cross_origin_iframes} iframe khác nguồn không cho đọc DOM."
                if cross_origin_iframes > 0
                else "Trang SPA/khung nhìn không có bảng DOM truyền thống."
            )
            return self.scan_vision_ram(
                image_bytes=ram_img,
                mime_type=mime_type,
                page_url=page_url,
                page_title=page_title,
                reference_date=reference_date,
                fallback_reason=fb_reason,
            )

        return dom_res

    def get_pending_scan(self) -> dict[str, Any]:
        return {
            "scan_seq": self._scan_seq,
            "pending": self._pending_scan,
            "window_open": self.is_window_open(),
        }

    def dismiss_pending(self) -> dict[str, Any]:
        self._pending_scan = None
        return {"ok": True}

    def apply_scan(
        self,
        *,
        schedule_items: list[dict[str, Any]] | None = None,
        announcements: list[dict[str, Any]] | None = None,
        tuition_items: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Persist approved Portal items into SQLite (re-checking 100% deduplication)."""
        scheduler_svc = self.ctx.get_service("scheduler")
        finance_svc = self.ctx.get_service("finance")

        sched_in = schedule_items if schedule_items is not None else ((self._pending_scan or {}).get("schedule_items") or [])
        notice_in = announcements if announcements is not None else ((self._pending_scan or {}).get("announcements") or [])
        tuition_in = tuition_items if tuition_items is not None else ((self._pending_scan or {}).get("tuition_items") or [])

        # Re-run dedup right before commit to stay 100% idempotent
        fresh = self._deduplicate_scan(
            {
                "schedule_items": sched_in,
                "announcements": notice_in,
                "tuition_items": tuition_in,
            }
        )

        saved_schedule: list[dict[str, Any]] = []
        saved_notes: list[dict[str, Any]] = []
        saved_tuition: list[dict[str, Any]] = []

        if scheduler_svc is not None:
            for it in fresh["schedule_items"]:
                is_el = bool(it.get("is_elearning")) or is_elearning_event(
                    title=it.get("title", ""),
                    location=it.get("location", ""),
                    item_type=it.get("item_type", ""),
                )
                is_exam = bool(it.get("is_exam")) or it.get("item_type") == "exam"
                item_type = "exam" if is_exam else ("elearning" if is_el else "fixed_class")
                created = scheduler_svc.add_item(
                    title=str(it["title"]),
                    target_date=str(it["target_date"]),
                    start_time=None if (is_el and not is_exam) else it.get("start_time"),
                    end_time=None if (is_el and not is_exam) else it.get("end_time"),
                    duration_minutes=int(it.get("duration_minutes") or 60),
                    item_type=item_type,
                    priority=5 if is_exam else 4,
                    source="portal_sync",
                    location="E-learning" if (is_el and not is_exam) else str(it.get("location") or ""),
                    notes=str(it.get("notes") or ""),
                    skip_if_duplicate=True,
                    allow_routine_override=True,
                    auto_resolve_conflicts=True,
                )
                saved_schedule.append(created)

        if fresh["announcements"]:
            now = utc_now_iso()
            with self.ctx.db.session() as conn:
                for n in fresh["announcements"]:
                    n_date = str(n.get("date") or date.today().isoformat())[:10]
                    content = str(n.get("content") or n.get("title") or "").strip()
                    if not content:
                        continue
                    prefixed = content if content.lower().startswith("[portal]") else f"[Portal] {content}"
                    cur = conn.execute(
                        "INSERT INTO daily_notes(note_date, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (n_date, prefixed, now, now),
                    )
                    saved_notes.append({"id": int(cur.lastrowid), "note_date": n_date, "content": prefixed})

        if finance_svc is not None:
            for t in fresh["tuition_items"]:
                amt = float(t.get("amount") or 0.0)
                if amt <= 0:
                    continue
                res = finance_svc.create_transaction(
                    tx_type=str(t.get("tx_type") or "expense_consumption"),
                    amount=amt,
                    description=str(t.get("description") or "Đóng học phí Portal"),
                    tx_date=str(t.get("tx_date") or date.today().isoformat())[:10],
                    source="portal_tuition",
                    prevent_duplicate=True,
                )
                if res.get("transaction"):
                    saved_tuition.append(res["transaction"])

        self._pending_scan = None
        return {
            "ok": True,
            "saved_schedule_count": len(saved_schedule),
            "saved_notes_count": len(saved_notes),
            "saved_tuition_count": len(saved_tuition),
            "skipped_duplicates": fresh["duplicate_count"],
            "saved_schedule_ids": [int(x["id"]) for x in saved_schedule if x.get("id")],
            "saved_note_ids": [int(x["id"]) for x in saved_notes if x.get("id")],
            "saved_tuition_ids": [int(x["id"]) for x in saved_tuition if x.get("id")],
        }
