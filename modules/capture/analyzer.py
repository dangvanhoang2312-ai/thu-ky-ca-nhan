"""Auto-Inference Engine for Smart Region Capture & Portal Drops + Gemini/Antigravity Adapter."""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from datetime import date, datetime
from pathlib import Path
from typing import Any

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import get_user_addressing
from modules.capture.ocr_engine import (
    extract_text_from_html,
    extract_text_from_image,
    read_text_file_safe,
)
from modules.scheduler.engine import is_elearning_event, make_fingerprint

logger = logging.getLogger(__name__)


def condense_note_text(raw_text: str, max_chars: int = 220) -> str:
    """Condense raw capture/voice text into concise key points and discard filler/noise."""
    if not raw_text:
        return ""
    lines: list[str] = []
    seen: set[str] = set()
    for ln in re.split(r"[\r\n]+", raw_text):
        cleaned = re.sub(r"\s+", " ", ln).strip(" -•*\t")
        if len(cleaned) < 2:
            continue
        low = cleaned.lower()
        if low in seen:
            continue
        seen.add(low)
        lines.append(cleaned)
    joined = " | ".join(lines)
    if len(joined) <= max_chars:
        return joined
    return joined[: max_chars - 1].rstrip(" ,;|") + "…"


class BaseCaptureAnalyzer(ABC):
    """Extensible strategy interface so local heuristics or Gemini/Antigravity can power inference."""

    @abstractmethod
    def analyze(
        self,
        raw_text: str,
        user_prompt: str,
        goals_ctx: dict[str, Any],
        existing_items: list[dict[str, Any]],
        table_rows: list[list[str]] | None = None,
        file_path: Path | None = None,
    ) -> dict[str, Any]:
        """Classify and extract actionable insights from captured text/image."""


class LocalAutoInferenceAnalyzer(BaseCaptureAnalyzer):
    """100% local offline auto-inference engine covering schedule, exercise, note, and unclear cases."""

    SCHEDULE_CUES = (
        "lịch học", "lịch thi", "thời khóa biểu", "tkb", "deadline", "hạn nộp",
        "phòng thi", "giờ thi", "ca thi", "môn học", "tiết", "nộp bài", "báo cáo",
        "ngày thi", "kiểm tra", "buổi học", "họp", "exam", "schedule",
    )
    EXERCISE_CUES = (
        "bài tập", "bài 1", "bài 2", "câu 1", "câu 2", "câu hỏi", "giải phương trình",
        "tính giá trị", "chứng minh", "viết chương trình", "tìm x", "cho hàm số",
        "trắc nghiệm", "đề bài", "cho mảng", "sql", "select ", "def ", "a.", "b.", "c.", "d.",
    )
    NOTE_CUES = (
        "tóm tắt", "thông báo", "tài liệu", "ghi chú", "quy định", "hướng dẫn",
        "lưu ý", "khái niệm", "định nghĩa", "nội dung", "chương", "bài giảng", "checklist",
    )

    DATE_PAT = re.compile(r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})")
    TIME_RANGE_PAT = re.compile(r"(\d{1,2})\s*(?:h|:)\s*(\d{2})?\s*(?:-|–|đến|tới)\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})?", re.I)
    SINGLE_TIME_PAT = re.compile(r"(?:lúc|vào|giờ|hạn)?\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})\b", re.I)

    @staticmethod
    def _normalize_date(raw_date: str) -> str:
        raw_date = raw_date.strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_date):
            return raw_date
        sep = "/" if "/" in raw_date else "-"
        parts = raw_date.split(sep)
        if len(parts) == 3:
            d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
            if y < 100:
                y += 2000
            try:
                return date(y, m, d).isoformat()
            except ValueError:
                pass
        return date.today().isoformat()

    @staticmethod
    def _fmt_hhmm(h_str: str, m_str: str | None) -> str:
        h = max(0, min(23, int(h_str)))
        m = max(0, min(59, int(m_str))) if m_str else 0
        return f"{h:02d}:{m:02d}"

    def _extract_schedule_events(
        self,
        raw_text: str,
        existing_items: list[dict[str, Any]],
        table_rows: list[list[str]] | None = None,
    ) -> list[dict[str, Any]]:
        existing_fps = {
            item.get("fingerprint") or make_fingerprint(item["title"], item["target_date"], item.get("start_time"))
            for item in existing_items
        }
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        events: list[dict[str, Any]] = []
        seen_local: set[str] = set()

        for line in lines:
            low = line.lower()
            d_match = self.DATE_PAT.search(line)
            tr_match = self.TIME_RANGE_PAT.search(line)
            st_match = self.SINGLE_TIME_PAT.search(line)

            if not (d_match or tr_match or st_match):
                continue

            target_date = self._normalize_date(d_match.group(1)) if d_match else date.today().isoformat()
            start_time: str | None = None
            end_time: str | None = None
            if tr_match:
                start_time = self._fmt_hhmm(tr_match.group(1), tr_match.group(2))
                end_time = self._fmt_hhmm(tr_match.group(3), tr_match.group(4))
            elif st_match:
                start_time = self._fmt_hhmm(st_match.group(1), st_match.group(2))
                s_h, s_m = map(int, start_time.split(":"))
                end_total = min(1440, s_h * 60 + s_m + 60)
                end_time = f"{end_total // 60:02d}:{end_total % 60:02d}"

            if any(k in low for k in ("thi", "kiểm tra", "exam")):
                item_type = "exam"
                priority = 5
            elif any(k in low for k in ("deadline", "hạn", "nộp", "báo cáo")):
                item_type = "deadline"
                priority = 5
            else:
                item_type = "fixed_class"
                priority = 4

            # Extract room/location if present (distinguish E-learning vs physical room code e.g. B101)
            elearning_hit = bool(re.search(r"\be[\s\-]?learning\b", line, re.I))
            loc_match = re.search(r"(?:phòng|room|p\.|địa điểm)[:\s]*([A-Za-z0-9.\-]+)", line, re.I)
            location = "E-learning" if elearning_hit else (loc_match.group(1) if loc_match else "")
            if not location:
                room_code_match = re.search(r"\b([A-Z]{1,2}\d{3,4})\b", line)
                if room_code_match:
                    location = room_code_match.group(1)

            is_el = is_elearning_event(title=line, location=location, item_type=item_type)
            if is_el:
                item_type = "elearning"
                location = "E-learning"
                start_time = None
                end_time = None

            # Build clean title by stripping date/time tokens and table field labels
            title_candidate = line
            for pat in (self.DATE_PAT, self.TIME_RANGE_PAT, self.SINGLE_TIME_PAT):
                title_candidate = pat.sub(" ", title_candidate)
            title_candidate = re.sub(
                r"\b(Môn học|Sự kiện|Ngày|Ngày thi|Giờ|Thời gian|Phòng|Phòng thi|Ghi chú|Hạn)\s*:\s*",
                "",
                title_candidate,
                flags=re.I,
            )
            title_candidate = re.sub(r"[|•]+", " - ", title_candidate)
            title_candidate = re.sub(r"\s+", " ", title_candidate)
            title_candidate = re.sub(r"(?:\s*-\s*){2,}", " - ", title_candidate).strip(" -|:,.;")
            if len(title_candidate) < 3:
                title_candidate = line[:80]

            fp = make_fingerprint(title_candidate, target_date, start_time)
            if fp in seen_local:
                continue
            seen_local.add(fp)

            events.append(
                {
                    "title": title_candidate[:180],
                    "target_date": target_date,
                    "start_time": start_time,
                    "end_time": end_time,
                    "item_type": item_type,
                    "priority": priority,
                    "location": location,
                    "is_elearning": is_el,
                    "fingerprint": fp,
                    "already_exists": fp in existing_fps,
                }
            )

        return events

    def _solve_or_hint_exercise(self, raw_text: str, goals_ctx: dict[str, Any]) -> dict[str, Any]:
        """Provide concise hint or direct solution for simple equations/questions offline."""
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        hints: list[str] = []

        # Try detecting simple arithmetic / linear equation ax + b = c
        eq_match = re.search(r"(-?\d+)\s*\*?\s*x\s*([+-]\s*\d+)?\s*=\s*(-?\d+)", raw_text.replace(" ", ""), re.I)
        if eq_match:
            a = int(eq_match.group(1))
            b = int(eq_match.group(2) or "0")
            c = int(eq_match.group(3))
            if a != 0:
                x_val = (c - b) / a
                x_str = str(int(x_val)) if x_val.is_integer() else f"{x_val:.4f}".rstrip("0").rstrip(".")
                hints.append(f"Lời giải nhanh: Chuyển vế ta có {a}x = {c - b} ⇒ x = {x_str}.")

        # Try safe simple arithmetic expression like "Tính 25 * 4 + 12"
        expr_match = re.search(r"(?:tính|bằng|=)\s*([0-9+\-*/().\s]{3,30})", raw_text, re.I)
        if expr_match and not hints:
            expr = expr_match.group(1).strip()
            if re.fullmatch(r"[0-9+\-*/().\s]+", expr):
                try:
                    val = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 - strictly numeric regex validated
                    hints.append(f"Kết quả tính nhanh: {expr} = {val}.")
                except Exception:
                    pass

        low = raw_text.lower()
        if not hints:
            if any(k in low for k in ("def ", "python", "code", "thuật toán", "mảng", "sql", "select ")):
                hints.extend(
                    [
                        "Xác định rõ đầu vào (Input), đầu ra (Output) và điều kiện biên (rỗng, trùng lặp, kích thước lớn).",
                        "Tách bài toán thành hàm nhỏ và kiểm thử trước với bộ test mẫu nhỏ.",
                    ]
                )
            elif any(k in low for k in ("a.", "b.", "c.", "d.")):
                hints.append("Đọc kỹ từ khóa phủ định ('không', 'ngoại trừ') và loại trừ các đáp án sai rõ ràng trước khi chọn.")
            else:
                hints.extend(
                    [
                        "Bước 1: Gạch chân dữ kiện đã cho và yêu cầu chính của đề bài.",
                        "Bước 2: Áp dụng công thức/định nghĩa cốt lõi liên quan và kiểm tra lại đơn vị/điều kiện.",
                    ]
                )

        matched_goal = None
        for g in goals_ctx.get("goals", []):
            if any(w in low for w in g["title"].lower().split() if len(w) >= 3):
                matched_goal = g["title"]
                break

        return {
            "question_preview": " ".join(lines[:3])[:300],
            "solution_hints": hints,
            "related_goal": matched_goal,
        }

    def _summarize_note(self, raw_text: str) -> dict[str, Any]:
        """Extractive summary for study materials and important announcements."""
        lines = [ln.strip(" -•*\t") for ln in raw_text.splitlines() if len(ln.strip()) >= 8]
        if not lines:
            lines = [raw_text.strip()]
        title = lines[0][:90] if lines else "Ghi chú từ ảnh chụp"

        # Score sentences/lines by length and informative markers
        scored: list[tuple[int, int, str]] = []
        for idx, ln in enumerate(lines):
            score = min(len(ln), 120) // 20
            if any(k in ln.lower() for k in ("lưu ý", "quan trọng", "chính", "gồm", "cần", "công thức", "kết luận")):
                score += 4
            if idx == 0:
                score += 2
            scored.append((score, idx, ln))

        top_points = [ln for _, _, ln in sorted(scored, key=lambda x: (-x[0], x[1]))[:4]]
        summary = " • ".join(top_points)
        return {
            "suggested_title": title,
            "key_points": top_points,
            "summary": summary[:600],
        }

    def analyze(
        self,
        raw_text: str,
        user_prompt: str,
        goals_ctx: dict[str, Any],
        existing_items: list[dict[str, Any]],
        table_rows: list[list[str]] | None = None,
        file_path: Path | None = None,
    ) -> dict[str, Any]:
        text = (raw_text or "").strip()
        prompt = (user_prompt or "").strip()
        combined = f"{prompt}\n{text}".strip()
        low = combined.lower()

        if len(text) < 10 and not prompt:
            return {
                "category": "unclear",
                "category_label": "Thông tin chưa rõ",
                "headline": "Nội dung ảnh/tệp chưa đủ rõ để tự xử lý",
                "extracted_text": text,
                "clarifying_questions": [
                    "Ảnh chụp có chữ quá ít hoặc mờ. Bạn muốn lưu ảnh này thành Ghi chú, hay nhập thêm mô tả?",
                    "Nếu đây là lịch học/deadline, vui lòng gõ tên việc và ngày giờ cụ thể.",
                ],
                "needs_confirmation": False,
            }

        events = self._extract_schedule_events(text, existing_items, table_rows=table_rows)
        sched_score = sum(1 for k in self.SCHEDULE_CUES if k in low) + (2 if events else 0) + (2 if table_rows else 0)
        ex_score = sum(1 for k in self.EXERCISE_CUES if k in low) + (1 if "?" in text else 0)
        note_score = sum(1 for k in self.NOTE_CUES if k in low) + (1 if len(text) >= 80 else 0)

        # User prompt override hints
        if prompt:
            if any(k in prompt.lower() for k in ("lịch", "deadline", "thi", "thêm vào")):
                sched_score += 5
            elif any(k in prompt.lower() for k in ("giải", "gợi ý", "bài tập", "làm sao")):
                ex_score += 5
            elif any(k in prompt.lower() for k in ("tóm tắt", "ghi chú", "lưu")):
                note_score += 5

        if sched_score >= max(ex_score, note_score) and events:
            dup_count = sum(1 for e in events if e["already_exists"])
            new_count = len(events) - dup_count
            return {
                "category": "schedule",
                "category_label": "Lịch học / Lịch thi / Deadline",
                "headline": f"Bóc tách được {len(events)} mục lịch ({new_count} mới, {dup_count} đã có trong lịch)",
                "extracted_text": text,
                "events": events,
                "needs_confirmation": True,
                "confirm_action": "save_schedule",
            }

        if ex_score > max(sched_score, note_score) and ex_score >= 1:
            ex_data = self._solve_or_hint_exercise(text, goals_ctx)
            return {
                "category": "exercise",
                "category_label": "Bài tập / Câu hỏi",
                "headline": "Đã nhận diện câu hỏi / đề bài — gợi ý hướng giải",
                "extracted_text": text,
                **ex_data,
                "needs_confirmation": False,
            }

        if note_score >= 1 or len(text) >= 40:
            note_data = self._summarize_note(text)
            return {
                "category": "note",
                "category_label": "Tài liệu / Thông tin cần nhớ",
                "headline": "Đã tóm tắt ý chính — sẵn sàng lưu vào Kho ghi chú",
                "extracted_text": text,
                **note_data,
                "needs_confirmation": True,
                "confirm_action": "save_note",
            }

        return {
            "category": "unclear",
            "category_label": "Thông tin chưa rõ",
            "headline": "Chưa rõ bạn muốn xử lý nội dung này theo hướng nào",
            "extracted_text": text,
            "clarifying_questions": [
                "Bạn muốn hệ thống lưu nội dung này vào Kho ghi chú hay trích xuất thành công việc/lịch trình?",
                "Nếu là bài tập hoặc lịch hẹn, hãy bổ sung thêm câu hỏi hoặc ngày giờ mong muốn.",
            ],
            "needs_confirmation": False,
        }


class CaptureService:
    """Coordinates OCR, HTML/Text parsing, Gemini Vision / Local Auto-Inference, DB storage, and confirmations."""

    def __init__(
        self,
        ctx: AppContext,
        analyzer: BaseCaptureAnalyzer | None = None,
        gemini_analyzer: Any = None,
    ) -> None:
        self.ctx = ctx
        self.analyzer: BaseCaptureAnalyzer = analyzer or LocalAutoInferenceAnalyzer()
        self.gemini_analyzer = gemini_analyzer

    def set_analyzer(self, analyzer: BaseCaptureAnalyzer) -> None:
        """Swap analyzer at runtime (e.g., plug in GeminiAntigravityAdapter)."""
        self.analyzer = analyzer

    def set_gemini_analyzer(self, gemini_analyzer: Any) -> None:
        """Attach or replace the Gemini Vision analyzer."""
        self.gemini_analyzer = gemini_analyzer

    def process_input(
        self,
        input_type: str,
        raw_text: str = "",
        file_path: Path | None = None,
        user_prompt: str = "",
        ephemeral_file: bool = False,
        file_paths: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Run extraction + Gemini Vision (if enabled) or local OCR auto-inference + persist capture record."""
        table_rows: list[list[str]] | None = None
        extracted = raw_text
        is_image_file = False

        all_paths: list[Path] = []
        for p in [file_path, *(file_paths or [])]:
            if p is not None and p not in all_paths:
                all_paths.append(p)
        primary_path = all_paths[0] if all_paths else None

        if primary_path is not None:
            suffix = primary_path.suffix.lower()
            if suffix in (".html", ".htm"):
                html_str = read_text_file_safe(primary_path)
                parsed = extract_text_from_html(html_str)
                extracted = parsed["raw_text"]
                table_rows = parsed["table_rows"]
            elif suffix in (".txt", ".md", ".csv"):
                extracted = read_text_file_safe(primary_path)
            else:
                is_image_file = True
        elif input_type == "html" and raw_text:
            parsed = extract_text_from_html(raw_text)
            extracted = parsed["raw_text"]
            table_rows = parsed["table_rows"]

        goals_svc = self.ctx.get_service("goals")
        scheduler_svc = self.ctx.get_service("scheduler")
        goals_ctx = goals_svc.get_current_context() if goals_svc else {"goals": []}
        existing_items = scheduler_svc.list_items() if scheduler_svc else []

        analysis: dict[str, Any] | None = None
        gemini_error: str | None = None

        if self.gemini_analyzer is not None and self.gemini_analyzer.config_store.is_active():
            try:
                prefs_mgr = self.ctx.get_service("preferences")
                user_addr = get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})["full_address"]
                analysis = self.gemini_analyzer.analyze(
                    raw_text=extracted,
                    user_prompt=user_prompt,
                    goals_ctx=goals_ctx,
                    existing_items=existing_items,
                    table_rows=table_rows,
                    file_path=primary_path,
                    file_paths=all_paths,
                    user_address=user_addr,
                )
                if not extracted and analysis.get("extracted_text"):
                    extracted = str(analysis["extracted_text"])
            except Exception as exc:
                gemini_error = str(exc)
                logger.warning("Gemini Vision failed (%s); falling back to local OCR analyzer.", exc)
                analysis = None

        if analysis is None:
            if is_image_file and all_paths and not extracted:
                ocr_chunks: list[str] = []
                for idx, img_p in enumerate(all_paths):
                    txt = extract_text_from_image(img_p).strip()
                    if txt:
                        ocr_chunks.append(f"[Ảnh {idx + 1}]: {txt}" if len(all_paths) > 1 else txt)
                extracted = "\n".join(ocr_chunks).strip()
            analysis = self.analyzer.analyze(
                raw_text=extracted,
                user_prompt=user_prompt,
                goals_ctx=goals_ctx,
                existing_items=existing_items,
                table_rows=table_rows,
                file_path=primary_path,
            )
            analysis.setdefault("engine_used", "local_ocr")
            if gemini_error:
                analysis["fallback_notice"] = f"Gemini lỗi ({gemini_error}), đã tự chuyển về bộ đọc cục bộ."

        stored_path = "" if ephemeral_file else (str(primary_path) if primary_path else "")
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO captures(
                    input_type, file_path, raw_text, user_prompt, inferred_category, analysis_json, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'pending_review', ?)
                """,
                (
                    input_type,
                    stored_path,
                    extracted,
                    user_prompt,
                    analysis["category"],
                    json.dumps(analysis, ensure_ascii=False),
                    now,
                ),
            )
            capture_id = int(cur.lastrowid)

        result = {
            "id": capture_id,
            "input_type": input_type,
            "file_path": stored_path,
            "user_prompt": user_prompt,
            "inferred_category": analysis["category"],
            "status": "pending_review",
            "created_at": now,
            "analysis": analysis,
        }
        self.ctx.emit_event("capture_processed", result)
        self.ctx.emit_event(
            "activity_recorded",
            {
                "event_type": "capture_processed",
                "title": analysis.get("headline") or f"Phân tích {input_type}",
                "details": f"Nhóm: {analysis.get('category_label', analysis.get('category'))}",
            },
        )
        return result

    def confirm_capture(
        self,
        capture_id: int,
        action: str,
        selected_indices: list[int] | None = None,
        custom_title: str | None = None,
    ) -> dict[str, Any]:
        """Execute user-confirmed storage (save schedule events without duplicates, or save note)."""
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM captures WHERE id = ?", (capture_id,)).fetchone()
            if not row:
                raise ValueError("Không tìm thấy bản ghi chụp/tải lên.")
            analysis = json.loads(row["analysis_json"] or "{}")

        if action == "dismiss":
            with self.ctx.db.session() as conn:
                conn.execute("UPDATE captures SET status = 'dismissed' WHERE id = ?", (capture_id,))
            return {"ok": True, "status": "dismissed"}

        if action == "save_schedule":
            scheduler_svc = self.ctx.get_service("scheduler")
            events = analysis.get("events", [])
            saved = []
            skipped = 0
            for idx, ev in enumerate(events):
                if selected_indices is not None and idx not in selected_indices:
                    continue
                is_el = bool(
                    ev.get("is_elearning")
                    or is_elearning_event(
                        title=ev.get("title", ""),
                        location=ev.get("location", ""),
                        item_type=ev.get("item_type", ""),
                    )
                )
                res = scheduler_svc.add_item(
                    title=ev["title"],
                    target_date=ev["target_date"],
                    start_time=None if is_el else ev.get("start_time"),
                    end_time=None if is_el else ev.get("end_time"),
                    item_type="elearning" if is_el else ev.get("item_type", "fixed_class"),
                    priority=int(ev.get("priority", 4)),
                    source="capture",
                    location="E-learning" if is_el and not (ev.get("location") or "").strip() else ev.get("location", ""),
                    notes="E-learning • Trích xuất tự động từ Smart Capture" if is_el else "Trích xuất tự động từ Smart Capture",
                    skip_if_duplicate=True,
                )
                if res.get("duplicate_skipped"):
                    skipped += 1
                else:
                    saved.append(res)

            with self.ctx.db.session() as conn:
                conn.execute("UPDATE captures SET status = 'confirmed' WHERE id = ?", (capture_id,))
            return {"ok": True, "action": "save_schedule", "saved_count": len(saved), "skipped_duplicates": skipped}

        if action == "save_note":
            title = (custom_title or analysis.get("suggested_title") or "Ghi chú mới").strip()[:100]
            condensed = condense_note_text(analysis.get("summary") or row["raw_text"], max_chars=240)
            now = utc_now_iso()
            with self.ctx.db.session() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO notes(title, content, summary, tags, source_type, capture_id, created_at)
                    VALUES (?, ?, ?, ?, 'capture', ?, ?)
                    """,
                    (title, condensed, condensed, "cot-loi", capture_id, now),
                )
                note_id = int(cur.lastrowid)
                # Drop verbose raw draft after distilling core note to save space
                conn.execute("UPDATE captures SET status = 'confirmed', raw_text = '' WHERE id = ?", (capture_id,))
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": "note_created",
                    "title": title,
                    "details": condensed[:120],
                },
            )
            return {"ok": True, "action": "save_note", "note_id": note_id}

        raise ValueError(f"Hành động không hợp lệ: {action}")

    def list_recent_captures(self, limit: int = 15) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM captures ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["analysis"] = json.loads(d.pop("analysis_json", "{}") or "{}")
            out.append(d)
        return out

    def list_notes(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return self.ctx.db.rows_to_dicts(rows)

    def create_note(self, title: str, content: str, summary: str = "", tags: str = "") -> dict[str, Any]:
        now = utc_now_iso()
        distilled = condense_note_text(summary or content, max_chars=240)
        compact_content = condense_note_text(content, max_chars=360)
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes(title, content, summary, tags, source_type, capture_id, created_at)
                VALUES (?, ?, ?, ?, 'manual', NULL, ?)
                """,
                (title.strip()[:120], compact_content, distilled, tags.strip(), now),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
        res = dict(row)
        self.ctx.emit_event(
            "activity_recorded",
            {
                "event_type": "note_created",
                "title": res["title"],
                "details": res["summary"][:120],
            },
        )
        return res

    def update_note(
        self,
        note_id: int,
        title: str | None = None,
        content: str | None = None,
        summary: str | None = None,
        tags: str | None = None,
    ) -> dict[str, Any] | None:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
            if not row:
                return None
            new_title = title.strip()[:120] if title is not None else row["title"]
            new_content = condense_note_text(content, max_chars=360) if content is not None else row["content"]
            new_summary = (
                condense_note_text(summary or new_content, max_chars=240)
                if (summary is not None or content is not None)
                else row["summary"]
            )
            new_tags = tags.strip() if tags is not None else row["tags"]
            conn.execute(
                "UPDATE notes SET title = ?, content = ?, summary = ?, tags = ? WHERE id = ?",
                (new_title, new_content, new_summary, new_tags, note_id),
            )
            updated = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(updated)

    def delete_note(self, note_id: int) -> bool:
        with self.ctx.db.session() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cur.rowcount > 0
