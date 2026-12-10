"""Vietnamese Voice-to-Plan NLP parser, goal matcher, and conflict-aware slot allocator."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

from core.plugin_manager import AppContext
from modules.capture.gemini_client import (
    GeminiConfigStore,
    _extract_json_block,
    post_generate_content_with_fallback,
)
from modules.scheduler.engine import minutes_to_time, time_to_minutes

STOPWORDS = {
    "hôm", "nay", "ngày", "mai", "tôi", "mình", "cần", "phải", "muốn", "làm",
    "xong", "hoàn", "thành", "trước", "lúc", "từ", "đến", "vào", "khoảng",
    "phút", "tiếng", "giờ", "rưỡi", "sáng", "trưa", "chiều", "tối", "đêm",
    "và", "rồi", "sau", "đó", "để", "cho", "với", "của", "trong", "kế", "hoạch",
}


_FILLER_PAT = re.compile(
    r"(?:(?<![A-Za-zÀ-ỹ0-9_])(?:ừm+|ờm+|ừ|ờ|à|ơ|uh+|um+|thì là mà)(?![A-Za-zÀ-ỹ0-9_])(?:\s*[,.;…]+)?)",
    re.IGNORECASE,
)

_VOICE_CONTEXT_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bthư\s+k[ýí]\s+của\s+(?:ho|hoà|hoang|hoàng)\b", re.IGNORECASE), "Thư ký của Hoàng"),
    (re.compile(r"\bthư\s+kí\b", re.IGNORECASE), "thư ký"),
    (re.compile(r"\b(?:đét\s*lai|đét-lai|dead\s+line)\b", re.IGNORECASE), "deadline"),
    (re.compile(r"\b(?:gêm\s*ni|gê\s*mi\s*ni|gem\s*ni)\b", re.IGNORECASE), "Gemini"),
    (re.compile(r"\b(?:gô\s*gồ|gu\s*gồ)\b", re.IGNORECASE), "Google"),
    (re.compile(r"\b(?:mi\s*cờ\s*rô|mích\s*rô)\b", re.IGNORECASE), "micro"),
    (re.compile(r"\b(?:pô\s*mô\s*đô\s*rô)\b", re.IGNORECASE), "Pomodoro"),
    (re.compile(r"\b(?:zích\s*zắc|dích\s*dắc)\b", re.IGNORECASE), "ziczac"),
)

_STUTTER_PAT = re.compile(
    r"\b(cần|phải|làm|học|xem|nộp|họp|viết|đọc|chạy|ôn|gửi|sửa|tạo|mua)\s+\1\b",
    re.IGNORECASE,
)


def normalize_vietnamese_voice_text(text: str) -> str:
    """Fix common Vietnamese ASR proper-noun/regional glitches, stutters, and redundant fillers."""
    cleaned = re.sub(r"[…]+|\.{2,}", " ", text or "")
    cleaned = _FILLER_PAT.sub(" ", cleaned)
    for pat, repl in _VOICE_CONTEXT_FIXES:
        cleaned = pat.sub(repl, cleaned)
    cleaned = _STUTTER_PAT.sub(r"\1", cleaned)
    cleaned = re.sub(r"\s*,\s*(?=,)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-")
    return cleaned


def compact_markdown(text: str, max_len: int = 1600) -> str:
    """Compact prose/notes into crisp, memory-efficient Markdown without redundant blanks or fillers."""
    if not text:
        return ""
    lines: list[str] = []
    for raw_line in str(text).replace("\r\n", "\n").split("\n"):
        ln = raw_line.strip()
        if not ln:
            continue
        ln = re.sub(r"^(?:[•●▪]+|\*(?!\*))\s*", "- ", ln)
        ln = _FILLER_PAT.sub(" ", ln)
        ln = re.sub(r"[ \t]{2,}", " ", ln).strip()
        if ln:
            lines.append(ln)
    out = "\n".join(lines).strip()
    if len(out) > max_len:
        out = out[: max_len - 1].rstrip() + "…"
    return out


def stitch_hesitation_transcript(text: str) -> str:
    """Clean pause ellipses/fillers, normalize Vietnamese proper nouns, and stitch hesitant speech segments."""
    return normalize_vietnamese_voice_text(text)


def classify_user_intent(transcript: str, has_image: bool = False) -> dict[str, Any]:
    """Classify user voice/text input into schedule, search, note/image_note, or uncertain."""
    cleaned = stitch_hesitation_transcript(transcript)
    low = cleaned.lower()

    if has_image:
        qa_cues = "?" in cleaned or bool(
            re.search(r"\b(là gì|tại sao|vì sao|lỗi|sửa|giải|giải thích|tìm|tra|dịch|nội dung gì|hỏi)\b", low)
        )
        note_cues = bool(re.search(r"\b(lưu|ghi chú|chèn ảnh|nhớ|lịch|thời khóa biểu|deadline|nốt)\b", low))
        if qa_cues and not note_cues:
            return {"intent": "search", "confident": True, "transcript": cleaned, "options": ["search", "image_note"]}
        if note_cues and not qa_cues:
            return {"intent": "image_note", "confident": True, "transcript": cleaned, "options": ["search", "image_note"]}
        return {
            "intent": "uncertain",
            "confident": False,
            "transcript": cleaned,
            "question": "Ảnh vừa dán này bạn muốn tìm kiếm trên mạng hay phân tích & lưu ghi chú?",
            "options": ["search", "image_note"],
        }

    if not cleaned:
        return {
            "intent": "uncertain",
            "confident": False,
            "transcript": "",
            "question": "Bạn muốn tìm kiếm trên mạng hay lưu vào lịch trình?",
            "options": ["search", "schedule"],
        }

    if re.match(r"^(?:ghi chú|lưu ghi chú|note|nhớ giúp|lưu lại)\b", low) and not re.search(
        r"\b(\d{1,2}\s*(?:h|:|giờ)|từ\s+\d|lúc\s+\d|trước\s+\d|hôm nay|ngày mai)\b", low
    ):
        return {"intent": "note", "confident": True, "transcript": cleaned, "options": ["search", "schedule"]}

    has_q_mark = "?" in cleaned or "？" in cleaned
    has_search_words = bool(
        re.search(
            r"\b(là gì|nghĩa là gì|tại sao|vì sao|như thế nào|thế nào|ra sao|cách làm|cách sửa|hướng dẫn|"
            r"tìm kiếm|tra cứu|tra google|search|google|bao nhiêu|ở đâu|khi nào|ai là|giá|thời tiết|"
            r"tin tức|so sánh|review|giải thích|định nghĩa|công thức|code lỗi|error|exception)\b",
            low,
        )
    )
    has_time_expr = bool(
        re.search(
            r"\b(từ\s+\d|lúc\s+\d|vào\s+\d|trước\s+\d|hạn\s+\d|deadline|\d{1,2}\s*(?:h|:|giờ|rưỡi)|\d+(?:[.,]\d+)?\s*(?:phút|tiếng))\b",
            low,
        )
    )
    has_day_plan_word = bool(
        re.search(
            r"\b(hôm nay|ngày mai|ngày kia|sáng nay|trưa nay|chiều nay|tối nay|đêm nay|sáng mai|trưa mai|chiều mai|tối mai|tối hôm nay|sáng hôm nay|chiều hôm nay)\b",
            low,
        )
    )
    has_schedule_verb = bool(
        re.search(
            r"\b(xếp lịch|lên lịch|đặt lịch|nhắc tôi|nhắc mình|họp|nộp|đi học|đi làm|ôn thi|ôn tập|ôn bài|tập thể dục|đọc sách|chạy bộ|ngủ|ăn trưa|ăn tối|làm bài|khám|gặp|học|code|viết|soạn|chuẩn bị|gửi|tập gym)\b",
            low,
        )
    )

    if has_q_mark or (has_search_words and not has_time_expr):
        return {"intent": "search", "confident": True, "transcript": cleaned, "options": ["search", "schedule"]}

    from modules.finance.parser import has_finance_signal, parse_finance_transcript
    if has_finance_signal(cleaned):
        split_res = parse_finance_transcript(cleaned, accounts=[])
        rem = (split_res.get("remaining_schedule_text") or "").strip()
        if rem and (has_time_expr or has_day_plan_word or has_schedule_verb):
            return {
                "intent": "schedule",
                "confident": True,
                "has_finance": True,
                "transcript": cleaned,
                "options": ["finance", "schedule"],
            }
        return {
            "intent": "finance",
            "confident": True,
            "has_finance": True,
            "transcript": cleaned,
            "options": ["finance", "schedule"],
        }

    if has_time_expr or (has_day_plan_word and not has_search_words) or (has_schedule_verb and not has_search_words):
        return {"intent": "schedule", "confident": True, "transcript": cleaned, "options": ["search", "schedule"]}

    return {
        "intent": "uncertain",
        "confident": False,
        "transcript": cleaned,
        "question": f"Với '{cleaned}', bạn muốn tìm kiếm trên mạng hay lưu vào lịch trình?",
        "options": ["search", "schedule"],
    }


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).replace("đ", "d").replace("Đ", "D")


def _normalize_hour(hour: int, minute: int, period_hint: str) -> str:
    h = hour
    p = period_hint.lower().strip()
    if p in ("chiều", "chieu", "tối", "toi", "đêm", "dem") and h < 12:
        h += 12
    elif p in ("trưa", "trua") and 1 <= h <= 10:
        h += 12
    elif p == "" and 1 <= h <= 7:
        # In Vietnamese daily planning ("xong B trước 5 giờ"), 1-7 without "sáng" typically means afternoon/evening.
        h += 12
    h = max(0, min(23, h))
    m = max(0, min(59, minute))
    return f"{h:02d}:{m:02d}"


def _extract_time_constraints(clause: str) -> dict[str, Any]:
    """Extract start/end/deadline/duration/period hints from a Vietnamese clause."""
    lower = clause.lower()
    cleaned = clause

    # 1. Explicit range: "từ 14h30 đến 16h", "9:00 - 11:30", "chiều 2h đến 4h", "từ 2 giờ đến 4 giờ chiều"
    range_pat = re.compile(
        r"(?:(sáng|trưa|chiều|tối|đêm)\s+)?(?:từ\s+)?(\d{1,2})\s*(?:(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?|\s+(rưỡi))\s*(sáng|trưa|chiều|tối|đêm)?\s*"
        r"(?:đến|tới|-|–)\s*(\d{1,2})\s*(?:(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?|\s+(rưỡi))\s*(sáng|trưa|chiều|tối|đêm)?",
        re.IGNORECASE,
    )
    m_range = range_pat.search(lower)
    if m_range:
        lead_p = m_range.group(1) or ""
        h1 = int(m_range.group(2))
        m1_raw = m_range.group(3) or m_range.group(4)
        min1 = 30 if m1_raw == "rưỡi" else (int(m1_raw) if m1_raw else 0)
        p1 = m_range.group(5) or lead_p or m_range.group(9) or ""
        h2 = int(m_range.group(6))
        m2_raw = m_range.group(7) or m_range.group(8)
        min2 = 30 if m2_raw == "rưỡi" else (int(m2_raw) if m2_raw else 0)
        p2 = m_range.group(9) or m_range.group(5) or lead_p or ""
        start_t = _normalize_hour(h1, min1, p1)
        end_t = _normalize_hour(h2, min2, p2)
        if time_to_minutes(end_t) <= time_to_minutes(start_t) and h2 < 12 and not p2:
            end_t = _normalize_hour(h2, min2, "chiều")
        cleaned = (cleaned[: m_range.start()] + " " + cleaned[m_range.end() :]).strip()
        return {
            "mode": "fixed_range",
            "start_time": start_t,
            "end_time": end_t,
            "deadline_time": None,
            "duration_minutes": max(15, time_to_minutes(end_t) - time_to_minutes(start_t)),
            "has_explicit_start": True,
            "has_explicit_duration": True,
            "cleaned_title": cleaned,
        }

    # 2. Duration extraction: "khoảng 45 phút", "2 tiếng", "1.5 giờ"
    duration_minutes = 60
    has_explicit_duration = False
    dur_pat = re.compile(r"(?:khoảng|tầm)?\s*(\d+(?:[.,]\d+)?)\s*(phút|tiếng|giờ)", re.IGNORECASE)
    # Only treat "X giờ" as duration if not preceded by "trước"/"lúc" and X <= 6 with decimal or "tiếng"/"phút"
    for m_dur in dur_pat.finditer(lower):
        unit = m_dur.group(2).lower()
        prefix = lower[max(0, m_dur.start() - 10) : m_dur.start()]
        if unit == "phút":
            duration_minutes = max(10, int(float(m_dur.group(1).replace(",", "."))))
            has_explicit_duration = True
            cleaned = (cleaned[: m_dur.start()] + " " + cleaned[m_dur.end() :]).strip()
            break
        elif unit == "tiếng" or ("." in m_dur.group(1) or "," in m_dur.group(1)):
            duration_minutes = max(15, int(float(m_dur.group(1).replace(",", ".")) * 60))
            has_explicit_duration = True
            cleaned = (cleaned[: m_dur.start()] + " " + cleaned[m_dur.end() :]).strip()
            break
        elif "trước" not in prefix and "lúc" not in prefix and "từ" not in prefix:
            val = float(m_dur.group(1).replace(",", "."))
            if val <= 4:
                duration_minutes = int(val * 60)
                has_explicit_duration = True
                cleaned = (cleaned[: m_dur.start()] + " " + cleaned[m_dur.end() :]).strip()
                break

    # 3. Deadline before time: "trước 5 giờ", "trước 17h30", "hạn 20:00"
    dl_pat = re.compile(
        r"(?:trước|hạn|deadline|xong\s+trước)\s+(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?",
        re.IGNORECASE,
    )
    m_dl = dl_pat.search(cleaned.lower())
    if m_dl:
        h = int(m_dl.group(1))
        mins = 30 if m_dl.group(2) == "rưỡi" else (int(m_dl.group(2)) if m_dl.group(2) else 0)
        period = m_dl.group(3) or ""
        dl_time = _normalize_hour(h, mins, period)
        cleaned = (cleaned[: m_dl.start()] + " " + cleaned[m_dl.end() :]).strip()
        return {
            "mode": "before_deadline",
            "start_time": None,
            "end_time": None,
            "deadline_time": dl_time,
            "duration_minutes": duration_minutes,
            "has_explicit_start": False,
            "has_explicit_duration": has_explicit_duration,
            "cleaned_title": cleaned,
        }

    # 4. Exact start time: "lúc 14h30", "vào 9h", "8 giờ sáng", "8 rưỡi", "tối 8 rưỡi"
    at_pat = re.compile(
        r"(?:(sáng|trưa|chiều|tối|đêm)\s+)?(?:lúc|vào)?\s*(\d{1,2})\s*(?:(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?|\s+(rưỡi))\s*(sáng|trưa|chiều|tối|đêm)?",
        re.IGNORECASE,
    )
    m_at = at_pat.search(cleaned.lower())
    if m_at:
        lead_p = m_at.group(1) or ""
        h = int(m_at.group(2))
        m_raw = m_at.group(3) or m_at.group(4)
        mins = 30 if m_raw == "rưỡi" else (int(m_raw) if m_raw else 0)
        period = m_at.group(5) or lead_p or ""
        start_t = _normalize_hour(h, mins, period)
        end_t = minutes_to_time(min(1440, time_to_minutes(start_t) + duration_minutes))
        cleaned = (cleaned[: m_at.start()] + " " + cleaned[m_at.end() :]).strip()
        return {
            "mode": "fixed_start",
            "start_time": start_t,
            "end_time": end_t,
            "deadline_time": None,
            "duration_minutes": duration_minutes,
            "has_explicit_start": True,
            "has_explicit_duration": has_explicit_duration,
            "cleaned_title": cleaned,
        }

    # 5. Period hint ("sáng hôm nay", "chiều hôm nay", "tối hôm nay", "trưa nay", ...)
    period_window = None
    if re.search(r"\b(?:buổi\s+sáng|sáng\s+hôm\s+nay|sáng\s+nay|sáng\s+mai|sáng)\b", lower):
        period_window = (390, 720)
    elif re.search(r"\b(?:buổi\s+trưa|trưa\s+hôm\s+nay|trưa\s+nay|trưa\s+mai|trưa)\b", lower):
        period_window = (720, 810)
    elif re.search(r"\b(?:buổi\s+chiều|chiều\s+hôm\s+nay|chiều\s+nay|chiều\s+mai|chiều)\b", lower):
        period_window = (810, 1080)
    elif re.search(r"\b(?:buổi\s+tối|tối\s+hôm\s+nay|tối\s+nay|đêm\s+nay|tối\s+mai|tối)\b", lower):
        period_window = (1110, 1380)

    return {
        "mode": "flexible",
        "start_time": None,
        "end_time": None,
        "deadline_time": None,
        "period_window": period_window,
        "duration_minutes": duration_minutes,
        "has_explicit_start": False,
        "has_explicit_duration": has_explicit_duration,
        "cleaned_title": cleaned,
    }


def _clean_task_title(raw: str) -> str:
    text = re.sub(
        r"^(?:buổi\s+(?:sáng|trưa|chiều|tối)|(?:sáng|trưa|chiều|tối|đêm)\s+(?:hôm\s+nay|nay|mai)|hôm\s+nay|ngày\s+mai|ngày\s+kia|tôi|mình)\s+",
        "",
        raw.strip(),
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"^(?:tôi|mình)?\s*(?:cần|phải|muốn|sẽ|dự định|nên)?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+", " ", text).strip(" ,.;:-")
    if not text:
        return raw.strip(" ,.;:-")
    return text[0].upper() + text[1:]


class VoicePlannerService:
    """Turns Vietnamese voice transcripts into conflict-checked, goal-aligned schedule proposals."""

    def __init__(self, ctx: AppContext, transport: Any = None) -> None:
        self.ctx = ctx
        self.transport = transport

    def list_lexicon(self, limit: int = 80) -> list[dict[str, Any]]:
        """List learned personal voice spelling/vocabulary rules stored compactly in SQLite."""
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT id, wrong_phrase, correct_phrase, category, hit_count, updated_at FROM voice_lexicon ORDER BY hit_count DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def lexicon_markdown(self, limit: int = 40) -> str:
        """Render personal voice lexicon as ultra-compact Markdown for prompt injection or inspection."""
        entries = self.list_lexicon(limit=limit)
        if not entries:
            return ""
        return "\n".join(f"- {e['wrong_phrase']} => {e['correct_phrase']}" for e in entries)

    def learn_lexicon_entry(self, wrong_phrase: str, correct_phrase: str, category: str = "general") -> dict[str, Any]:
        """Store or increment a personal pronunciation/proper-noun correction in SQLite."""
        from core.database import utc_now_iso

        wrong = re.sub(r"\s+", " ", (wrong_phrase or "").strip())[:120]
        correct = re.sub(r"\s+", " ", (correct_phrase or "").strip())[:120]
        if len(wrong) < 2 or not correct or wrong.lower() == correct.lower():
            raise ValueError("Cụm từ gốc và cụm từ sửa phải hợp lệ và khác nhau.")
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO voice_lexicon(wrong_phrase, correct_phrase, category, hit_count, updated_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(wrong_phrase) DO UPDATE SET
                    correct_phrase = excluded.correct_phrase,
                    category = excluded.category,
                    hit_count = voice_lexicon.hit_count + 1,
                    updated_at = excluded.updated_at
                """,
                (wrong.lower(), correct, (category or "general").strip()[:32], now),
            )
            row = conn.execute("SELECT * FROM voice_lexicon WHERE wrong_phrase = ?", (wrong.lower(),)).fetchone()
        return dict(row)

    def learn_from_correction_diff(self, original_text: str, corrected_text: str) -> list[dict[str, Any]]:
        """Automatically detect differing phrases when user edits a voice transcript and learn them."""
        orig_words = re.findall(r"[^\s,.;:!?]+", normalize_vietnamese_voice_text(original_text))
        corr_words = re.findall(r"[^\s,.;:!?]+", normalize_vietnamese_voice_text(corrected_text))
        if not orig_words or not corr_words or orig_words == corr_words:
            return []
        from difflib import SequenceMatcher

        learned: list[dict[str, Any]] = []
        sm = SequenceMatcher(a=orig_words, b=corr_words)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "replace" and 1 <= (i2 - i1) <= 4 and 1 <= (j2 - j1) <= 4:
                wrong_p = " ".join(orig_words[i1:i2]).strip()
                corr_p = " ".join(corr_words[j1:j2]).strip()
                if len(wrong_p) >= 2 and wrong_p != corr_p:
                    try:
                        learned.append(self.learn_lexicon_entry(wrong_p, corr_p, category="user_edit"))
                    except ValueError:
                        continue
        return learned

    def delete_lexicon_entry(self, entry_id: int) -> bool:
        with self.ctx.db.session() as conn:
            cur = conn.execute("DELETE FROM voice_lexicon WHERE id = ?", (entry_id,))
            return cur.rowcount > 0

    def apply_personal_lexicon(self, text: str) -> str:
        """Apply learned user-specific vocabulary fixes on top of base Vietnamese voice normalization."""
        out = normalize_vietnamese_voice_text(text)
        if not out:
            return out
        entries = self.list_lexicon(limit=100)
        # Apply longer phrases first so multi-word proper nouns win over substrings
        for e in sorted(entries, key=lambda x: -len(x["wrong_phrase"])):
            wp = e["wrong_phrase"]
            cp = e["correct_phrase"]
            pat = re.compile(rf"(?<![A-Za-zÀ-ỹ0-9_]){re.escape(wp)}(?![A-Za-zÀ-ỹ0-9_])", re.IGNORECASE)
            out = pat.sub(cp, out)
        return re.sub(r"\s+", " ", out).strip()

    def transcribe_audio_in_ram(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> str:
        """Transcribe Vietnamese speech strictly in RAM without ever writing an audio file to disk."""
        if not audio_bytes or len(audio_bytes) < 64:
            raise ValueError("Dữ liệu âm thanh quá ngắn hoặc không có tiếng.")

        gemini_store = self.ctx.get_service("gemini_store")
        if gemini_store is None or not gemini_store.is_active():
            raise RuntimeError(
                "Trình nhận dạng giọng nói trực tiếp trên WebView2 chưa nhận được chữ và chưa bật Gemini API Key để giải mã âm thanh từ RAM."
            )

        import base64
        from modules.capture.gemini_client import post_generate_content_with_fallback

        lex_md = self.lexicon_markdown(limit=30)
        lex_hint = f"\nTừ điển cá nhân của ký chủ (ưu tiên viết đúng các từ sau):\n{lex_md}" if lex_md else ""
        goals_svc = self.ctx.get_service("goals")
        goal_titles = [g["title"] for g in (goals_svc.get_current_context().get("goals", []) if goals_svc else [])[:6]]
        goal_hint = f"\nCác mục tiêu/môn học hiện tại: {', '.join(goal_titles)}." if goal_titles else ""
        prefs_mgr = self.ctx.get_service("preferences") if self.ctx else None
        from core.preferences import get_user_addressing
        app_title = get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})["app_title"]

        b64_data = ""
        ram_buf = bytearray(audio_bytes)
        try:
            b64_data = base64.b64encode(ram_buf).decode("ascii")
            body = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"inlineData": {"mimeType": mime_type, "data": b64_data}},
                            {
                                "text": (
                                    "Nghe chính xác đoạn ghi âm tiếng Việt (có thể nói liền một mạch nhiều công việc/khung giờ, nói nhanh hoặc giọng vùng miền), lọc bỏ tạp âm/khoảng lặng và chuyển thành văn bản tiếng Việt rõ ràng, đúng chính tả. "
                                    f"Tự nối các mảnh câu nếu ngập ngừng, bỏ tiếng đệm ('ừm', 'ờ', 'à'), và chuẩn hóa đúng tên riêng/thuật ngữ (ví dụ: '{app_title}', 'deadline', 'Gemini', 'Pomodoro'). "
                                    f"{goal_hint}{lex_hint}\n"
                                    "Chỉ trả về đúng nội dung văn bản đã chuẩn hóa, không thêm bình luận hay dấu ngoặc kép."
                                )
                            },
                        ],
                    }
                ],
                "generationConfig": {"temperature": 0.1},
            }
            data, _used_model = post_generate_content_with_fallback(
                gemini_store,
                body=body,
                transport=self.transport,
                timeout_seconds=25.0,
            )
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError("Không nhận dạng được nội dung giọng nói.")
            parts = candidates[0].get("content", {}).get("parts", [])
            transcript = " ".join(p.get("text", "") for p in parts if p.get("text")).strip()
            if not transcript:
                raise RuntimeError("Không nghe rõ nội dung giọng nói.")
            return self.apply_personal_lexicon(transcript) or transcript
        finally:
            # Zero and wipe in-memory audio buffers immediately after transcription (zero disk writes)
            for i in range(len(ram_buf)):
                ram_buf[i] = 0
            ram_buf.clear()
            b64_data = ""
            del audio_bytes

    def _match_goal(self, text: str, goals: list[dict[str, Any]]) -> dict[str, Any] | None:
        norm_text = strip_accents(text.lower())
        tokens = {t for t in re.findall(r"[a-z0-9]+", norm_text) if len(t) >= 2 and t not in STOPWORDS}
        best_goal = None
        best_score = 0

        for g in goals:
            haystack = strip_accents(f"{g.get('title', '')} {g.get('description', '')} {g.get('keywords', '')}".lower())
            g_tokens = {t for t in re.findall(r"[a-z0-9]+", haystack) if len(t) >= 2}
            overlap = len(tokens & g_tokens)
            # Also direct substring match on goal title
            g_title_norm = strip_accents(g.get("title", "").lower()).strip()
            if g_title_norm and g_title_norm in norm_text:
                overlap += 3
            if overlap > best_score:
                best_score = overlap
                best_goal = g
        return best_goal if best_score > 0 else None

    def _detect_target_date(
        self,
        transcript: str,
        explicit_date: str | None,
        now_dt: datetime | None = None,
    ) -> tuple[str, str]:
        """Auto-detect target date: explicit 'hôm nay' -> Today; 'ngày mai' or NO date mentioned -> Tomorrow."""
        today = now_dt.date() if now_dt else date.today()
        tomorrow = today + timedelta(days=1)
        day_after = today + timedelta(days=2)

        def _label_for(iso_d: str) -> str:
            if iso_d == today.isoformat():
                return "Hôm nay"
            if iso_d == tomorrow.isoformat():
                return "Ngày mai"
            if iso_d == day_after.isoformat():
                return "Ngày kia"
            try:
                d_obj = date.fromisoformat(iso_d)
                return d_obj.strftime("%d/%m")
            except ValueError:
                return iso_d

        if explicit_date:
            return explicit_date, _label_for(explicit_date)

        lower = (transcript or "").lower()
        # Explicit TODAY cues
        if re.search(
            r"\b(hôm\s+nay|sáng\s+nay|trưa\s+nay|chiều\s+nay|tối\s+nay|đêm\s+nay|"
            r"sáng\s+hôm\s+nay|trưa\s+hôm\s+nay|chiều\s+hôm\s+nay|tối\s+hôm\s+nay|bây\s+giờ|lát\s+nữa)\b",
            lower,
        ):
            return today.isoformat(), "Hôm nay"
        if "ngày kia" in lower:
            return day_after.isoformat(), "Ngày kia"
        # Explicit TOMORROW cues OR no date mentioned at all -> default Tomorrow
        return tomorrow.isoformat(), "Ngày mai"

    def _split_clauses(self, transcript: str) -> list[str]:
        """Split a spoken/typed stream into multiple distinct tasks (both timed and untimed)
        while keeping a single cohesive task with 1 time window intact."""
        cleaned = transcript.strip()
        if len(cleaned) < 2:
            return []

        # 1. Explicit hard breaks: semicolon, newline, or sentence boundary
        raw_parts = [p.strip(" ,.;:-") for p in re.split(r"[\r\n;]+|(?<=[.!?])\s+", cleaned) if p.strip(" ,.;:-")]
        time_cue = re.compile(
            r"(?:từ\s+\d{1,2}|lúc\s+\d{1,2}|trước\s+\d{1,2}|\d{1,2}\s*(?:h|:|giờ|rưỡi)|\d+\s*(?:phút|tiếng)|"
            r"\b(?:sáng|trưa|chiều|tối|đêm)\s+(?:nay|mai|\d|học|làm|họp|đọc|tập|chạy|nộp|ôn|ăn|viết|code))",
            re.IGNORECASE,
        )

        # 2. Split on commas, explicit sequence markers ("sau đó", "tiếp theo", "xong thì", "ngoài ra", "thêm việc"), or "rồi/và" before a time/action cue
        final_clauses: list[str] = []
        seq_split = re.compile(
            r"(?:,\s*(?:sau đó|tiếp theo|tiếp đến|ngoài ra|thêm việc|xong thì|rồi|còn|và|xong rồi)?\s*|"
            r"\s+(?:sau đó|tiếp theo|tiếp đến|ngoài ra|xong rồi|xong thì)\s+|"
            r"\s+(?:rồi|và)\s+(?=(?:sáng|trưa|chiều|tối|đêm|lúc\s+\d|từ\s+\d|\d{1,2}\s*(?:h|:|giờ|rưỡi))))",
            re.IGNORECASE,
        )
        for part in raw_parts:
            candidates = [c.strip(" ,.;:-") for c in seq_split.split(part) if c and c.strip(" ,.;:-")]
            if len(candidates) <= 1:
                final_clauses.append(part)
                continue
            timed_count = sum(1 for c in candidates if time_cue.search(c))
            has_explicit_sep = ("," in part) or bool(re.search(r"\b(?:sau đó|tiếp theo|tiếp đến|ngoài ra|xong rồi|xong thì)\b", part, re.IGNORECASE))
            if timed_count >= 2 or (has_explicit_sep and len(candidates) >= 2 and all(len(c) >= 4 for c in candidates)):
                merged: list[str] = []
                for c in candidates:
                    if len(c) < 5 and merged:
                        merged[-1] = f"{merged[-1]}, {c}"
                    else:
                        merged.append(c)
                final_clauses.extend(merged)
            else:
                final_clauses.append(part)

        return [c for c in final_clauses if len(c) >= 2]

    def _parse_with_gemini_context(
        self,
        cleaned_transcript: str,
        now: datetime,
        resolved_date: str,
        goals: list[dict[str, Any]],
        base_timeline: dict[str, Any],
    ) -> list[dict[str, Any]] | None:
        """Optionally enrich multi-task parsing using Gemini AI + current day context + personal lexicon."""
        cfg_store = GeminiConfigStore(self.ctx.config.gemini_secret_path)
        if not cfg_store.is_active():
            return None
        try:
            goals_txt = ", ".join(g.get("title", "") for g in goals[:6]) or "Chưa có"
            busy_txt = ", ".join(
                f"{b.get('start_time')}-{b.get('end_time')} {b.get('title')}"
                for b in (base_timeline.get("timeline") or [])[:10]
                if b.get("item_type") != "free_optimized"
            ) or "Trống"
            lex_txt = self.lexicon_markdown(limit=20)
            prefs_mgr = self.ctx.get_service("preferences") if self.ctx else None
            from core.preferences import get_user_addressing
            addr = get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})
            prompt = (
                f"Hôm nay: {now.strftime('%Y-%m-%d %H:%M')}. Ngày đích mặc định: {resolved_date}. Người dùng: {addr['full_address']}.\n"
                f"Mục tiêu hiện tại: {goals_txt}\n"
                f"Lịch đã có trong ngày {resolved_date}: {busy_txt}\n"
                f"Từ điển cá nhân:\n{lex_txt}\n\n"
                f"Phân tích câu nhập/nói tiếng Việt sau thành danh sách công việc JSON:\n"
                f'"{cleaned_transcript}"\n\n'
                'Trả về JSON: {"items": [{"title": "...", "target_date": "YYYY-MM-DD", '
                '"start_time": "HH:MM hoặc null", "end_time": "HH:MM hoặc null", '
                '"duration_minutes": 60, "time_category": "sleep"|"work"|"free", '
                '"item_type": "voice_plan"|"deadline"}]}'
            )
            body = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
            }
            data, _ = post_generate_content_with_fallback(
                cfg_store, body=body, transport=self.transport, timeout_seconds=12.0
            )
            raw_txt = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = _extract_json_block(raw_txt)
            items = parsed.get("items")
            return items if isinstance(items, list) and items else None
        except Exception:
            return None

    def plan_from_transcript(
        self,
        transcript: str,
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Parse Vietnamese speech transcript into 1 or multiple task proposals (requiring explicit Ôkê/Vứt approval)."""
        cleaned_transcript = self.apply_personal_lexicon(transcript)
        if not cleaned_transcript:
            return {
                "error": "Nội dung giọng nói đang trống.",
                "proposed_items": [],
                "conflicts": [],
                "clarification_questions": [],
                "pending_approval": False,
            }

        now = now_dt or datetime.now()
        resolved_date, resolved_date_label = self._detect_target_date(cleaned_transcript, target_date, now_dt=now)

        # Extract any finance transactions first (even if spoken mixed with schedule items)
        from modules.finance.parser import parse_finance_transcript
        fin_svc = self.ctx.get_service("finance")
        fin_accounts = fin_svc.list_accounts() if fin_svc else []
        today_iso = now.strftime("%Y-%m-%d")
        fin_parsed = parse_finance_transcript(cleaned_transcript, accounts=fin_accounts, default_date=today_iso)
        proposed_finance_items = fin_parsed.get("finance_items") or []
        schedule_source_text = (
            fin_parsed.get("remaining_schedule_text") or ""
            if proposed_finance_items
            else cleaned_transcript
        )

        goals_svc = self.ctx.get_service("goals")
        scheduler_svc = self.ctx.get_service("scheduler")

        goals_ctx = goals_svc.get_current_context() if goals_svc else {"goals": [], "onboarding_completed": False}
        goals = goals_ctx.get("goals", [])

        base_timeline = scheduler_svc.build_daily_timeline(target_date_str=resolved_date, now_dt=now)
        existing_busy = [
            (b["start_min"], b["end_min"], b["title"])
            for b in base_timeline["timeline"]
            if b["item_type"] != "free_optimized" and b.get("status") != "done"
        ]
        # Also protect sleep/fixed intervals even when not expanded as timeline items
        for ps, pe, ptitle in scheduler_svc._protected_intervals_for_date(resolved_date):
            if (ps, pe, ptitle) not in existing_busy:
                existing_busy.append((ps, pe, ptitle))

        # Starting cursor if planning for today: don't schedule flexible tasks in the past
        min_cursor = 420  # 07:00
        if resolved_date == now.strftime("%Y-%m-%d"):
            min_cursor = max(min_cursor, ((now.hour * 60 + now.minute + 14) // 15) * 15)

        clauses = self._split_clauses(schedule_source_text) if schedule_source_text else []
        proposed_items: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        clarification_questions: list[dict[str, Any]] = []
        allocated_busy = list(existing_busy)

        # If local splitter yields only 1 clause for a long multi-verb sentence, try Gemini context parser when active
        ai_items = None
        if schedule_source_text and len(clauses) <= 1 and len(schedule_source_text.split()) >= 8:
            ai_items = self._parse_with_gemini_context(schedule_source_text, now, resolved_date, goals, base_timeline)

        if ai_items:
            from modules.scheduler.engine import classify_time_group
            for idx, ai_it in enumerate(ai_items):
                t_str = str(ai_it.get("title") or "").strip()
                if not t_str:
                    continue
                t_date = str(ai_it.get("target_date") or resolved_date)
                s_t = ai_it.get("start_time") or None
                e_t = ai_it.get("end_time") or None
                dur = max(10, int(ai_it.get("duration_minutes") or 60))
                if s_t and not e_t:
                    e_t = minutes_to_time(min(1440, time_to_minutes(s_t) + dur))
                matched_goal = self._match_goal(t_str, goals)
                it_type = str(ai_it.get("item_type") or "voice_plan")
                cat_val = classify_time_group(
                    t_str,
                    item_type=it_type,
                    explicit_category=str(ai_it.get("time_category") or ""),
                    goal_id=matched_goal["id"] if matched_goal else None,
                )
                proposed_items.append(
                    {
                        "temp_id": idx + 1,
                        "title": t_str,
                        "target_date": t_date,
                        "start_time": s_t,
                        "end_time": e_t,
                        "duration_minutes": dur,
                        "item_type": it_type,
                        "time_category": cat_val,
                        "priority": 4 if it_type == "deadline" else 3,
                        "goal_id": matched_goal["id"] if matched_goal else None,
                        "goal_title": matched_goal["title"] if matched_goal else None,
                        "notes": f"Liên kết mục tiêu: {matched_goal['title']}" if matched_goal else "",
                        "mode": "fixed_range" if s_t else "flexible",
                        "deadline_time": None,
                        "has_explicit_start": bool(s_t),
                        "has_explicit_duration": True,
                    }
                )
            clauses = []

        for idx, clause in enumerate(clauses):
            info = _extract_time_constraints(clause)
            title = _clean_task_title(info["cleaned_title"])
            if not title:
                continue

            matched_goal = self._match_goal(clause, goals)
            priority = 4 if info["mode"] == "before_deadline" else 3
            if matched_goal:
                priority = max(priority, int(matched_goal.get("priority", 3)))

            duration = int(info["duration_minutes"])
            assigned_start: str | None = info.get("start_time")
            assigned_end: str | None = info.get("end_time")
            item_type = "deadline" if info["mode"] == "before_deadline" else "voice_plan"
            note_parts: list[str] = []
            if matched_goal:
                note_parts.append(f"Liên kết mục tiêu: {matched_goal['title']}")

            if info["mode"] in ("fixed_range", "fixed_start") and assigned_start and assigned_end:
                s_min = time_to_minutes(assigned_start)
                e_min = time_to_minutes(assigned_end)
                for bs, be, btitle in allocated_busy:
                    if max(s_min, bs) < min(e_min, be):
                        conflicts.append(
                            {
                                "task": title,
                                "with_task": btitle,
                                "window": f"{minutes_to_time(max(s_min, bs))}–{minutes_to_time(min(e_min, be))}",
                                "message": f"Xung đột giờ: '{title}' ({assigned_start}–{assigned_end}) trùng với '{btitle}' ({minutes_to_time(bs)}–{minutes_to_time(be)}).",
                            }
                        )
                allocated_busy.append((s_min, e_min, title))

            elif info["mode"] == "before_deadline" and info.get("deadline_time"):
                dl_min = time_to_minutes(info["deadline_time"])
                note_parts.append(f"Cần xong trước {info['deadline_time']}")
                slot = self._find_first_free_slot(
                    allocated_busy,
                    duration=duration,
                    earliest=min_cursor,
                    latest=dl_min,
                )
                if slot:
                    s_min, e_min = slot
                    assigned_start = minutes_to_time(s_min)
                    assigned_end = minutes_to_time(e_min)
                    allocated_busy.append((s_min, e_min, title))
                else:
                    conflicts.append(
                        {
                            "task": title,
                            "with_task": f"Hạn {info['deadline_time']}",
                            "window": f"Trước {info['deadline_time']}",
                            "message": f"Không đủ khoảng trống ({duration} phút) trước {info['deadline_time']} cho '{title}'. Hãy cân nhắc dời lịch khác.",
                        }
                    )

            else:
                # If an explicit period cue (sáng/trưa/chiều/tối) was given, slot into that window;
                # otherwise leave untimed (None) so it saves cleanly to Lịch trình & displays directly on Sơ đồ lộ trình!
                win = info.get("period_window")
                if win:
                    earliest = max(min_cursor, win[0])
                    latest = win[1]
                    slot = self._find_first_free_slot(allocated_busy, duration=duration, earliest=earliest, latest=latest)
                    if not slot:
                        slot = self._find_first_free_slot(allocated_busy, duration=duration, earliest=min_cursor, latest=1380)
                    if slot:
                        s_min, e_min = slot
                        assigned_start = minutes_to_time(s_min)
                        assigned_end = minutes_to_time(e_min)
                        allocated_busy.append((s_min, e_min, title))

            missing_start = not bool(info.get("has_explicit_start"))
            missing_duration = not bool(info.get("has_explicit_duration"))
            if missing_start and missing_duration:
                clarification_questions.append(
                    {
                        "temp_id": idx + 1,
                        "title": title,
                        "missing_start": True,
                        "missing_duration": True,
                        "suggested_start": assigned_start or "",
                        "suggested_duration": duration,
                        "question": f"Với việc '{title}', bạn muốn bắt đầu lúc mấy giờ và dự kiến làm trong bao lâu?",
                    }
                )
            elif missing_start:
                clarification_questions.append(
                    {
                        "temp_id": idx + 1,
                        "title": title,
                        "missing_start": True,
                        "missing_duration": False,
                        "suggested_start": assigned_start or "",
                        "suggested_duration": duration,
                        "question": f"Với việc '{title}' (khoảng {duration} phút), bạn dự định bắt đầu lúc mấy giờ?",
                    }
                )
            elif missing_duration:
                clarification_questions.append(
                    {
                        "temp_id": idx + 1,
                        "title": title,
                        "missing_start": False,
                        "missing_duration": True,
                        "suggested_start": assigned_start or info.get("deadline_time") or "",
                        "suggested_duration": duration,
                        "question": f"Với việc '{title}' (lúc {assigned_start or info.get('deadline_time')}), bạn dự kiến thực hiện trong khoảng bao nhiêu phút?",
                    }
                )

            from modules.scheduler.engine import classify_time_group

            proposed_items.append(
                {
                    "temp_id": idx + 1,
                    "title": title,
                    "target_date": resolved_date,
                    "start_time": assigned_start,
                    "end_time": assigned_end,
                    "duration_minutes": duration,
                    "item_type": item_type,
                    "time_category": classify_time_group(title, item_type=item_type, goal_id=matched_goal["id"] if matched_goal else None),
                    "priority": min(4, max(1, priority)),
                    "goal_id": matched_goal["id"] if matched_goal else None,
                    "goal_title": matched_goal["title"] if matched_goal else None,
                    "notes": " | ".join(note_parts),
                    "mode": info["mode"],
                    "deadline_time": info.get("deadline_time"),
                    "has_explicit_start": not missing_start,
                    "has_explicit_duration": not missing_duration,
                }
            )

        # Compute remaining free slots after placing voice tasks and propose Current-Goals activities
        remaining_busy_blocks = [
            {"start_min": s, "end_min": e, "status": "pending"}
            for s, e, _ in allocated_busy
        ]
        free_intervals = scheduler_svc.compute_free_slots(remaining_busy_blocks)
        free_suggestions: list[dict[str, Any]] = []
        for idx, (fs, fe) in enumerate(free_intervals):
            slot_len = fe - fs
            sug = scheduler_svc._suggest_for_free_slot(slot_len, goals_ctx, idx)
            free_suggestions.append(
                {
                    "start_time": minutes_to_time(fs),
                    "end_time": minutes_to_time(fe),
                    "duration_minutes": slot_len,
                    "suggestion": sug,
                }
            )

        has_any_proposal = bool(proposed_items or proposed_finance_items)
        if proposed_finance_items and proposed_items:
            prompt_msg = "Phát hiện giao dịch tài chính và nhiệm vụ lịch trình. Ký chủ duyệt bên dưới nhé."
        elif proposed_finance_items:
            prompt_msg = "Phát hiện giao dịch tài chính. Ký chủ bấm Ôkê để ghi vào sổ hoặc Vứt để bỏ qua."
        else:
            prompt_msg = "Phát hiện nhiệm vụ hàng ngày của ký chủ. Bạn có chấp nhận đưa hoạt động này vào lịch trình hay không?"

        return {
            "transcript": cleaned_transcript,
            "target_date": resolved_date,
            "detected_date_label": resolved_date_label,
            "onboarding_completed": goals_ctx.get("onboarding_completed", False),
            "pending_approval": has_any_proposal,
            "confirmation_prompt": prompt_msg,
            "proposed_items": sorted(
                proposed_items,
                key=lambda x: (x["start_time"] or "99:99", -x["priority"]),
            ),
            "proposed_finance_items": proposed_finance_items,
            "conflicts": conflicts,
            "clarification_questions": clarification_questions,
            "needs_clarification": bool(clarification_questions),
            "remaining_free_slots": free_suggestions,
        }

    @staticmethod
    def _find_first_free_slot(
        busy: list[tuple[int, int, str]],
        duration: int,
        earliest: int,
        latest: int,
    ) -> tuple[int, int] | None:
        if latest - earliest < duration:
            return None
        intervals = sorted(
            (max(earliest, s), min(latest, e))
            for s, e, _ in busy
            if e > earliest and s < latest
        )
        cursor = earliest
        for s, e in intervals:
            if s - cursor >= duration:
                return (cursor, cursor + duration)
            cursor = max(cursor, e)
        if latest - cursor >= duration:
            return (cursor, cursor + duration)
        return None

    def apply_plan(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        """Persist approved voice plan items into SQLite, blocking fixed/sleep overlaps with suggestions."""
        from modules.scheduler.engine import FixedConflictError

        scheduler_svc = self.ctx.get_service("scheduler")
        saved: list[dict[str, Any]] = []
        blocked_conflicts: list[dict[str, Any]] = []
        skipped = 0
        for item in items:
            try:
                res = scheduler_svc.add_item(
                    title=item["title"],
                    target_date=item["target_date"],
                    start_time=item.get("start_time"),
                    end_time=item.get("end_time"),
                    duration_minutes=int(item.get("duration_minutes", 60)),
                    item_type=item.get("item_type", "voice_plan"),
                    priority=int(item.get("priority", 3)),
                    source="voice",
                    goal_id=item.get("goal_id"),
                    notes=item.get("notes", ""),
                    time_category=item.get("time_category", ""),
                    skip_if_duplicate=True,
                    enforce_fixed_conflict=True,
                    allow_routine_override=True,
                )
            except FixedConflictError as exc:
                blocked_conflicts.append(
                    {
                        "title": item["title"],
                        "target_date": item["target_date"],
                        "duration_minutes": int(item.get("duration_minutes", 60)),
                        "item_type": item.get("item_type", "voice_plan"),
                        "priority": int(item.get("priority", 3)),
                        "message": str(exc),
                        "suggested_slot": exc.suggested_slot,
                    }
                )
                continue
            if res.get("duplicate_skipped"):
                skipped += 1
            else:
                saved.append(res)
        if saved and self.ctx:
            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": "voice_planned",
                    "title": f"Lên lịch kế hoạch ({len(saved)} việc)",
                    "details": ", ".join(s["title"] for s in saved[:3]),
                    "log_date": saved[0]["target_date"],
                },
            )
        return {
            "saved_count": len(saved),
            "skipped_duplicates": skipped,
            "saved_items": saved,
            "blocked_conflicts": blocked_conflicts,
        }
