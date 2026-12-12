"""Proactive Assistant Service: Dynamic Flow Check-ins, Idle Recovery, Plan vs Actual, Task Prompts, Summary Reminders & Moods."""

from __future__ import annotations

import ctypes
import json
import re
import sys
from datetime import date, datetime, timedelta
from typing import Any

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import get_user_addressing
from modules.notifier.toast import build_proactive_toast_payload, send_windows_toast
from modules.scheduler.engine import (
    DateLockedError,
    assert_date_editable,
    classify_time_group,
    is_elearning_event,
    minutes_to_time,
    routine_applies_to_date,
    strip_stale_time_range,
    time_to_minutes,
)
from modules.voice.parser import compact_markdown


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def get_windows_idle_seconds() -> float:
    """Return OS idle duration in seconds on Windows via GetLastInputInfo (0.0 fallback)."""
    if sys.platform != "win32":
        return 0.0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        tick = ctypes.windll.kernel32.GetTickCount()
        elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
        return round(elapsed_ms / 1000.0, 1)
    except Exception:
        return 0.0


FLOW_CELEBRATIONS: tuple[str, ...] = (
    "Gọn gàng. Một nhịp Flow trọn vẹn vừa khép lại với «{title}» — giữ nhịp này nhé {addr}.",
    "Đẹp rồi {addr}. «{title}» đã xong êm ru, đầu óc nhẹ đi một phần để bước tiếp.",
    "Chuẩn chỉnh. Hoàn tất «{title}» đúng chất tập trung — nghỉ mắt 1 phút rồi đi tiếp nhé.",
    "Một điểm cộng thật cho hôm nay: «{title}» đã chốt xong.",
)

LAZY_NUDGES: tuple[str, ...] = (
    "Đã ghi +1 lần lười cho «{title}». Trì hoãn hôm nay chỉ làm ngày mai nặng thêm thôi {addr} — kéo lại nhịp ngay nhé.",
    "Ghi nhận +1 lần lệch kế hoạch với «{title}». Mỗi lần bỏ ngang là một lần tự nợ chính mình đó {addr}.",
    "Đã cộng +1 lần lười («{title}»). Đừng để danh sách tồn đọng phình to thêm — xử lý gọn hoặc chốt dời rõ ràng nhé {addr}.",
)

MOOD_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "key": "roi_boi",
        "label": "Rối bời & Mông lung",
        "valence": 2,
        "words": ("Chơi vơi", "Mông lung", "Lửng lơ", "Ngổn ngang", "Bế tắc", "Giằng xé"),
    },
    {
        "key": "buon",
        "label": "Buồn & Tổn thương",
        "valence": 2,
        "words": ("Hụt hẫng", "Tủi thân", "Chạnh lòng", "Trống rỗng", "Day dứt", "Ngậm ngùi"),
    },
    {
        "key": "tuc_gian",
        "label": "Tức giận & Khó chịu",
        "valence": 2,
        "words": ("Ấm ức", "Bứt rứt", "Ngột ngạt", "Bức bối", "Phẫn uất", "Hậm hực"),
    },
    {
        "key": "lo_au",
        "label": "Lo âu & Sợ hãi",
        "valence": 2,
        "words": ("Bất an", "Thấp thỏm", "Hoang mang", "E dè", "Choáng ngợp"),
    },
    {
        "key": "binh_yen",
        "label": "Bình yên & Tích cực",
        "valence": 5,
        "words": ("Nhẹ nhõm", "Thanh thản", "Lâng lâng", "Mãn nguyện", "Hứng khởi", "Đồng điệu"),
    },
)

MOOD_INTENSITIES: tuple[str, ...] = ("thoáng qua", "âm ỉ", "trào dâng", "dữ dội")

MOOD_GROUP_LABELS: dict[str, str] = {g["key"]: g["label"] for g in MOOD_GROUPS}
MOOD_WORD_TO_GROUP: dict[str, tuple[str, str, str, int]] = {
    w.lower(): (w, g["key"], g["label"], int(g["valence"]))
    for g in MOOD_GROUPS
    for w in g["words"]
}

MOOD_RULES: tuple[tuple[str, int, str, re.Pattern[str]], ...] = (
    ("focused", 5, "Tập trung / Flow", re.compile(r"\b(tập trung|flow|vào guồng|hiệu quả|sáng suốt|mượt|năng lượng)\b", re.I)),
    ("happy", 5, "Vui / Hào hứng", re.compile(r"\b(vui|hào hứng|phấn khởi|tuyệt|hạnh phúc|tốt|khỏe|yêu đời)\b", re.I)),
    ("calm", 4, "Bình tĩnh / Ổn", re.compile(r"\b(ổn|bình thường|bình tĩnh|thoải mái|nhẹ nhàng|đỡ hơn)\b", re.I)),
    ("tired", 2, "Mệt / Buồn ngủ", re.compile(r"\b(mệt|buồn ngủ|uể oải|kiệt sức|hết pin|đau đầu|thiếu ngủ)\b", re.I)),
    ("stressed", 2, "Căng thẳng / Áp lực", re.compile(r"\b(căng thẳng|stress|áp lực|lo lắng|bực|khó chịu|rối|quá tải)\b", re.I)),
    ("distracted", 2, "Xao nhãng / Chán", re.compile(r"\b(xao nhãng|lười|chán|mất tập trung|lướt|phân tâm|nản)\b", re.I)),
)

PERSONAL_Q_PATTERN = re.compile(
    r"(?:"
    r"\b(?:hôm nay|hôm qua|tuần này|tháng này|dạo này)\b.*\b(?:mình|tôi|anh|chị|em|bản thân)\b|"
    r"\b(?:mình|tôi|anh|chị|bản thân)\b.*\b(?:làm được gì|đã làm gì|lười|sai lầm|cảm xúc|tâm trạng|hiệu suất|tiến độ|tổng kết|biến động|bao nhiêu giờ|bao nhiêu lần)\b|"
    r"\b(?:cảm xúc|tâm trạng)\s+(?:hôm nay|hôm qua|tuần này|của mình|của tôi)\b|"
    r"\b(?:lười|lệch kế hoạch|sai lầm)\s+(?:bao nhiêu|mấy lần)\b"
    r")",
    re.IGNORECASE,
)


def is_personal_reflection_question(question: str) -> bool:
    """Return True if the question asks about the user's own tasks, mood, laziness, or performance."""
    return bool(PERSONAL_Q_PATTERN.search((question or "").strip()))


def analyze_mood_text(mood_label: str = "", note: str = "", score: int | None = None) -> tuple[str, int, str]:
    """Classify mood label & score cleanly from user input or preset chip."""
    raw = f"{mood_label} {note}".strip()
    preset_map = {
        "focused": ("focused", 5, "Tập trung / Flow"),
        "happy": ("happy", 5, "Vui / Hào hứng"),
        "calm": ("calm", 4, "Bình tĩnh / Ổn"),
        "neutral": ("calm", 3, "Bình thường"),
        "tired": ("tired", 2, "Mệt / Buồn ngủ"),
        "stressed": ("stressed", 2, "Căng thẳng / Áp lực"),
        "distracted": ("distracted", 2, "Xao nhãng / Chán"),
    }
    lbl_clean = (mood_label or "").strip().lower()
    if lbl_clean in preset_map:
        m_key, default_score, vi_lbl = preset_map[lbl_clean]
        return m_key, (int(score) if score is not None else default_score), vi_lbl

    for m_key, sc, vi_lbl, pat in MOOD_RULES:
        if pat.search(raw):
            return m_key, (int(score) if score is not None else sc), vi_lbl
    return "calm", (int(score) if score is not None else 3), "Bình thường"


def format_mood_expression(
    words: list[str] | None = None,
    intensity: str = "",
    mood_label: str = "",
    note: str = "",
    score: int | None = None,
) -> dict[str, Any]:
    """Build 1-word or cross-group 2-word ('Vừa A vừa B') nuanced mood metadata with intensity."""
    cleaned_words: list[str] = []
    groups: list[str] = []
    valences: list[int] = []
    seen: set[str] = set()
    for raw_w in (words or []):
        w_str = str(raw_w or "").strip()
        if not w_str:
            continue
        low = w_str.lower()
        if low in seen:
            continue
        seen.add(low)
        info = MOOD_WORD_TO_GROUP.get(low)
        if info:
            canon_w, g_key, _g_lbl, val = info
            cleaned_words.append(canon_w)
            if g_key not in groups:
                groups.append(g_key)
            valences.append(val)
        else:
            cleaned_words.append(w_str[:32])
            if "custom" not in groups:
                groups.append("custom")
            valences.append(3)
        if len(cleaned_words) >= 2:
            break

    int_clean = ""
    int_low = (intensity or "").strip().lower()
    for candidate in MOOD_INTENSITIES:
        if int_low == candidate:
            int_clean = candidate
            break

    if cleaned_words:
        if not int_clean:
            int_clean = "âm ỉ"
        phrase = f"Vừa {cleaned_words[0]} vừa {cleaned_words[1]}" if len(cleaned_words) == 2 else cleaned_words[0]
        if score is not None:
            eff_score = max(1, min(5, int(score)))
        else:
            avg_v = sum(valences) / len(valences)
            if avg_v >= 4.0:
                eff_score = 4 if int_clean == "thoáng qua" else 5
            elif avg_v <= 2.2:
                if int_clean == "dữ dội":
                    eff_score = 1
                elif int_clean == "thoáng qua":
                    eff_score = 3
                else:
                    eff_score = 2
            else:
                eff_score = 3
        return {
            "is_nuanced": True,
            "words": cleaned_words,
            "groups": groups,
            "intensity": int_clean,
            "phrase": phrase,
            "mood_label": "+".join(groups) or (mood_label or "nuanced"),
            "score": eff_score,
        }

    m_key, m_score, vi_lbl = analyze_mood_text(mood_label=mood_label, note=note, score=score)
    return {
        "is_nuanced": False,
        "words": [],
        "groups": [],
        "intensity": int_clean,
        "phrase": vi_lbl,
        "mood_label": m_key,
        "score": max(1, min(5, int(m_score))),
    }


def _snap_5_floor(m: int) -> int:
    return max(0, min(1435, (int(m) // 5) * 5))


def _snap_5_round(m: int) -> int:
    return max(0, min(1440, int(round(int(m) / 5.0)) * 5))


def _snap_5_ceil(m: int, min_val: int = 5) -> int:
    return max(min_val, min(1440, ((int(m) + 4) // 5) * 5))


def _build_5m_chunks(start_min: int, end_min: int, default_category: str = "free") -> list[dict[str, Any]]:
    """Build suggested editable chunks rounded strictly to 5-minute multiples."""
    s = _snap_5_floor(start_min)
    e = max(s + 5, min(1440, _snap_5_round(end_min)))
    span = e - s
    step = 5 if span <= 30 else (15 if span <= 120 else 30)
    chunks: list[dict[str, Any]] = []
    cur = s
    while cur < e:
        nxt = min(e, cur + step)
        chunks.append(
            {
                "start_time": minutes_to_time(cur),
                "end_time": "24:00" if nxt >= 1440 else minutes_to_time(nxt),
                "start_min": cur,
                "end_min": nxt,
                "category": default_category,
            }
        )
        cur = nxt
    return chunks


_build_15m_chunks = _build_5m_chunks


def _parse_iso_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        return datetime.fromisoformat(str(val))
    except Exception:
        return None


_COMMUTE_IN_RE = re.compile(
    r"\b(trường|lớp|đi học|học trên|thi|khám|bệnh viện|công ty|văn phòng|lên lớp|ra ngoài|gặp|họp trực tiếp|tập gym|sân|đi làm|di chuyển)\b",
    re.IGNORECASE,
)
_REMOTE_ONLY_RE = re.compile(r"\b(online|tại nhà|ở nhà|zoom|google meet|teams)\b", re.IGNORECASE)


def _event_needs_commute(title: str, item_type: str = "", location: str = "") -> bool:
    """Detect whether tomorrow's morning event requires outside commute."""
    if is_elearning_event(title=title, location=location, item_type=item_type):
        return False
    if (location or "").strip():
        return True
    if _REMOTE_ONLY_RE.search(title or "") and item_type not in ("fixed_class", "exam"):
        return False
    if item_type in ("fixed_class", "exam"):
        return True
    return bool(_COMMUTE_IN_RE.search(title or ""))


def _is_night_sleep_gap(
    start_dt: datetime,
    end_dt: datetime,
    sleep_start_hhmm: str = "00:00",
    sleep_end_hhmm: str = "08:00",
) -> bool:
    """Return True when a shutdown/sleep gap falls into the night / sleep window."""
    if end_dt <= start_dt:
        return False
    if start_dt.date() != end_dt.date():
        if start_dt.hour >= 19 or end_dt.hour < 12:
            return True
    s_min = start_dt.hour * 60 + start_dt.minute
    e_min = end_dt.hour * 60 + end_dt.minute
    if s_min >= 21 * 60 + 30:
        return True
    if s_min < 7 * 60 and e_min <= 9 * 60 + 30:
        return True
    cfg_s = time_to_minutes(sleep_start_hhmm)
    cfg_e = time_to_minutes(sleep_end_hhmm)
    sleep_intervals: list[tuple[int, int]] = []
    if cfg_e > cfg_s:
        sleep_intervals.append((cfg_s, cfg_e))
    elif cfg_e < cfg_s:
        sleep_intervals.extend([(0, cfg_e), (cfg_s, 1440)])
    if sleep_intervals and start_dt.date() == end_dt.date() and e_min > s_min:
        overlap = sum(max(0, min(e_min, ie) - max(s_min, is_)) for is_, ie in sleep_intervals)
        if overlap * 2 >= (e_min - s_min):
            return True
    return False


class ProactiveService:
    """Orchestrates dynamic Flow check-ins, idle gap recovery, Plan vs Actual sync, task prompts & self Q&A."""

    STATE_KEY = "proactive_runtime_state"

    def __init__(self, ctx: AppContext, send_os_toast: bool = True) -> None:
        self.ctx = ctx
        self.send_os_toast = send_os_toast

    def _get_prefs(self) -> dict[str, Any]:
        prefs_mgr = self.ctx.get_service("preferences")
        all_p = prefs_mgr.get_all() if prefs_mgr else {}
        return dict(all_p.get("proactive") or {
            "enabled": True,
            "base_interval_minutes": 10,
            "toast_multiplier": 2.0,
            "work_flow_multiplier": 2.0,
            "free_nudge_multiplier": 1.2,
            "idle_threshold_minutes": 5,
            "mood_every_n_pings": 4,
        })

    def _get_all_prefs(self) -> dict[str, Any]:
        prefs_mgr = self.ctx.get_service("preferences")
        return prefs_mgr.get_all() if prefs_mgr else {}

    def _addr(self) -> dict[str, str]:
        return get_user_addressing(self._get_all_prefs())

    def _subtract_logged_actual_intervals(
        self,
        target_date: str,
        start_min: int,
        end_min: int,
        min_span: int = 5,
    ) -> list[tuple[int, int]]:
        """Return uncovered sub-intervals of [start_min, end_min) not already logged in actual_time_logs."""
        s_m = max(0, min(1435, int(start_min)))
        e_m = max(s_m, min(1440, int(end_min)))
        if e_m <= s_m:
            return []
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                """
                SELECT start_min, end_min FROM actual_time_logs
                WHERE log_date = ? AND end_min > ? AND start_min < ?
                ORDER BY start_min ASC, end_min ASC
                """,
                (target_date, s_m, e_m),
            ).fetchall()
        cur = s_m
        uncovered: list[tuple[int, int]] = []
        for r in rows:
            rs = max(s_m, int(r["start_min"]))
            re_m = min(e_m, int(r["end_min"]))
            if rs > cur and (rs - cur) >= min_span:
                uncovered.append((cur, rs))
            cur = max(cur, re_m)
        if e_m > cur and (e_m - cur) >= min_span:
            uncovered.append((cur, e_m))
        return uncovered

    def _load_state(self) -> dict[str, Any]:
        raw = self.ctx.db.get_setting(self.STATE_KEY, "{}")
        try:
            st = json.loads(raw or "{}")
            return st if isinstance(st, dict) else {}
        except Exception:
            return {}

    def _save_state(self, st: dict[str, Any]) -> None:
        self.ctx.db.set_setting(self.STATE_KEY, json.dumps(st, ensure_ascii=False))

    def _compute_intervals_for_category(self, category: str) -> tuple[float, float, str, float]:
        """Return (raw_in_app_minutes, toast_minutes, flow_mode, frequency_factor) for a category."""
        prefs = self._get_prefs()
        base = max(1.0, float(prefs.get("base_interval_minutes", 10)))
        toast_mult = max(1.0, float(prefs.get("toast_multiplier", 2.0)))
        work_mult = max(1.0, float(prefs.get("work_flow_multiplier", 2.0)))
        free_mult = max(1.0, float(prefs.get("free_nudge_multiplier", 1.2)))
        cat = (category or "").strip().lower()

        if cat == "work":
            raw_in_app = base * work_mult  # Halve frequency (2x interval) to protect Flow
            flow_mode = "deep_flow"
            freq_factor = round(1.0 / work_mult, 2)
        elif cat == "sleep":
            raw_in_app = base * work_mult  # Halve frequency (2x interval) during Sleep/Fixed
            flow_mode = "sleep_quiet"
            freq_factor = round(1.0 / work_mult, 2)
        elif cat == "free":
            raw_in_app = base / free_mult  # 1.2x higher frequency to gently nudge back
            flow_mode = "nudge_back"
            freq_factor = round(free_mult, 2)
        else:
            raw_in_app = base
            flow_mode = "baseline"
            freq_factor = 1.0

        return raw_in_app, raw_in_app * toast_mult, flow_mode, freq_factor

    def _schedule_next_prompts(self, st: dict[str, Any], category: str, now: datetime) -> dict[str, Any]:
        """Persist Single Source of Truth next_prompt_at timestamp into SQLite runtime state."""
        raw_in_app, _raw_toast, _mode, _factor = self._compute_intervals_for_category(category)
        next_dt = now + timedelta(minutes=raw_in_app)
        next_iso = next_dt.isoformat(timespec="seconds")
        st["last_checkin_at"] = now.isoformat(timespec="seconds")
        st["last_activity_at"] = now.isoformat(timespec="seconds")
        st["next_prompt_at"] = next_iso
        st["next_inapp_prompt_at"] = next_iso
        st["next_toast_prompt_at"] = next_iso
        return st

    # ==================== 1. DYNAMIC FLOW CADENCE ====================
    def compute_cadence(self, now_dt: datetime | None = None) -> dict[str, Any]:
        """Compute current dynamic in-app & Windows Toast intervals + persisted next_prompt_at timestamp."""
        prefs = self._get_prefs()
        st = self._load_state()
        base = max(1.0, float(prefs.get("base_interval_minutes", 10)))
        last_cat = str(st.get("last_category") or "")
        raw_in_app, raw_toast, flow_mode, freq_factor = self._compute_intervals_for_category(last_cat)

        in_app = round(raw_in_app, 2)
        toast_interval = round(raw_toast, 2)
        next_prompt_iso = st.get("next_prompt_at") or st.get("next_inapp_prompt_at")
        next_prompt_dt = _parse_iso_dt(next_prompt_iso)
        return {
            "enabled": bool(prefs.get("enabled", True)),
            "base_interval_minutes": base,
            "in_app_interval_minutes": in_app,
            "toast_interval_minutes": toast_interval,
            "last_category": last_cat or None,
            "flow_mode": flow_mode,
            "frequency_factor": freq_factor,
            "idle_threshold_minutes": int(prefs.get("idle_threshold_minutes", 5)),
            "last_checkin_at": st.get("last_checkin_at"),
            "next_prompt_at": next_prompt_iso,
            "next_inapp_prompt_at": next_prompt_iso,
            "next_toast_prompt_at": next_prompt_iso,
            "next_prompt_hhmm": next_prompt_dt.strftime("%H:%M") if next_prompt_dt else None,
        }

    # ==================== 2. HEARTBEAT & IDLE / ABSENCE DETECTION ====================
    def heartbeat(
        self,
        now_dt: datetime | None = None,
        idle_seconds: float | None = None,
        client_idle_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Single Source of Truth active/idle detector. Never regenerates an already-resolved gap."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        prefs = self._get_prefs()
        idle_thresh_sec = int(prefs.get("idle_threshold_minutes", 5)) * 60

        if idle_seconds is not None:
            eff_idle = float(idle_seconds)
        elif client_idle_seconds is not None:
            os_idle = get_windows_idle_seconds()
            # If Windows OS reports recent keyboard/mouse input (user working in another app), PC is active!
            eff_idle = min(float(client_idle_seconds), os_idle) if sys.platform == "win32" else float(client_idle_seconds)
        else:
            eff_idle = get_windows_idle_seconds()

        st = self._load_state()
        prev_hb_dt = _parse_iso_dt(st.get("last_heartbeat_at"))
        if st.get("active_date") != today_str:
            st["active_date"] = today_str
            st["paused_for_idle"] = False
            st["idle_started_min"] = None
            st["idle_started_at"] = None
            st["pending_gap"] = None
            st["resolved_gap_until"] = None
            st["resolved_gap_ids"] = []
            st["last_active_min"] = now_min
            st["last_activity_at"] = now.isoformat(timespec="seconds")
            cutoff_iso = (now.date() - timedelta(days=14)).isoformat()
            ssr = dict(st.get("short_sleep_records") or {})
            st["short_sleep_records"] = {k: v for k, v in ssr.items() if str(k) >= cutoff_iso}
            nsh = list(st.get("nap_suggestions_handled") or [])
            st["nap_suggestions_handled"] = [d for d in nsh if str(d) >= cutoff_iso][-20:]

        if eff_idle >= idle_thresh_sec:
            if not st.get("paused_for_idle"):
                st["paused_for_idle"] = True
                approx_start_dt = now - timedelta(seconds=eff_idle)
                approx_start_min = max(0, now_min - int(eff_idle // 60))
                prev_active = st.get("last_active_min")
                gap_start_min = min(prev_active, approx_start_min) if prev_active is not None else approx_start_min
                # Never extend a new idle window backward into an already-resolved gap or prior check-in
                res_until = _parse_iso_dt(st.get("resolved_gap_until")) or _parse_iso_dt(st.get("last_checkin_at"))
                if res_until and res_until.strftime("%Y-%m-%d") == today_str and res_until <= now:
                    res_min = res_until.hour * 60 + res_until.minute
                    gap_start_min = max(gap_start_min, res_min)
                    if approx_start_dt < res_until:
                        approx_start_dt = res_until
                st["idle_started_min"] = gap_start_min
                st["idle_started_at"] = approx_start_dt.isoformat(timespec="seconds")
            st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
            self._save_state(st)
            return {
                "is_idle": True,
                "paused": True,
                "idle_seconds": eff_idle,
                "idle_started_time": minutes_to_time(int(st.get("idle_started_min") or now_min)),
            }

        # User is active! Check if returning from an idle pause OR a >=15m shutdown/sleep gap
        resolved_until_dt = _parse_iso_dt(st.get("resolved_gap_until"))
        resolved_ids = set(st.get("resolved_gap_ids") or [])
        if (
            prev_hb_dt is not None
            and not st.get("paused_for_idle")
            and (now - prev_hb_dt).total_seconds() >= 900
        ):
            all_p = self._get_all_prefs()
            m888 = dict(all_p.get("model_888") or {})
            sleep_s_cfg = str(m888.get("sleep_start") or "00:00")
            sleep_e_cfg = str(m888.get("sleep_end") or "08:00")
            sd_gap_id = f"shutdown:{prev_hb_dt.strftime('%Y-%m-%d:%H:%M')}:{now.strftime('%Y-%m-%d:%H:%M')}"
            if sd_gap_id not in resolved_ids:
                s_hb_min = _snap_5_floor(prev_hb_dt.hour * 60 + prev_hb_dt.minute)
                e_hb_min = min(1440, _snap_5_round(now_min))
                if _is_night_sleep_gap(prev_hb_dt, now, sleep_s_cfg, sleep_e_cfg):
                    cross_mid = prev_hb_dt.date() != now.date()
                    days_diff = (now.date() - prev_hb_dt.date()).days
                    if cross_mid:
                        if days_diff == 1:
                            total_sleep_min = max(15, (1440 - s_hb_min) + e_hb_min)
                        else:
                            total_sleep_min = max(15, e_hb_min)
                        disp_start = minutes_to_time(s_hb_min) if days_diff == 1 else "00:00"
                    else:
                        e_hb_min = min(1440, max(s_hb_min + 15, e_hb_min))
                        total_sleep_min = max(15, e_hb_min - s_hb_min)
                        disp_start = minutes_to_time(s_hb_min)
                    disp_end = "24:00" if e_hb_min >= 1440 else minutes_to_time(e_hb_min)
                    total_h = round(total_sleep_min / 60.0, 2)
                    triggers_nap = total_sleep_min <= 300
                    addr = self._addr()
                    st["pending_shutdown_sleep"] = {
                        "gap_id": sd_gap_id,
                        "date": today_str,
                        "prev_date": prev_hb_dt.strftime("%Y-%m-%d"),
                        "cross_midnight": cross_mid and days_diff == 1,
                        "start_min": s_hb_min,
                        "end_min": e_hb_min,
                        "start_time": disp_start,
                        "end_time": disp_end,
                        "total_sleep_minutes": total_sleep_min,
                        "total_sleep_hours": total_h,
                        "triggers_nap": triggers_nap,
                        "message": (
                            f"Máy tắt từ {disp_start}–{disp_end} (~{total_h}h) — "
                            f"tính là giấc ngủ thực tế nhé {addr['full_address']}?"
                            + (" (Ngủ ≤ 5h, sẽ gợi ý ngủ bù trưa)" if triggers_nap else "")
                        ),
                    }
                    if triggers_nap:
                        ssr = dict(st.get("short_sleep_records") or {})
                        ssr[today_str] = {
                            "hours": total_h,
                            "minutes": total_sleep_min,
                            "source": "shutdown_sleep",
                            "detected_at": now.isoformat(timespec="seconds"),
                        }
                        st["short_sleep_records"] = ssr
                else:
                    if prev_hb_dt.date() != now.date():
                        day_s = 0
                        day_e = min(1440, max(15, e_hb_min))
                    else:
                        day_s = s_hb_min
                        day_e = min(1440, max(day_s + 15, e_hb_min))
                    uncovered = self._subtract_logged_actual_intervals(today_str, day_s, day_e, min_span=5)
                    if uncovered:
                        eff_s = _snap_5_floor(uncovered[0][0])
                        eff_e = min(1440, max(eff_s + 5, _snap_5_round(uncovered[-1][1])))
                        if eff_e - eff_s >= 15 and sd_gap_id not in resolved_ids:
                            chunks_sd: list[dict[str, Any]] = []
                            for us, ue in uncovered:
                                chunks_sd.extend(_build_5m_chunks(us, ue))
                            if not chunks_sd:
                                chunks_sd = _build_5m_chunks(eff_s, eff_e)
                            s_lbl = minutes_to_time(eff_s)
                            e_lbl = "24:00" if eff_e >= 1440 else minutes_to_time(eff_e)
                            addr = self._addr()
                            st["pending_gap"] = {
                                "gap_id": sd_gap_id,
                                "date": today_str,
                                "start_min": eff_s,
                                "end_min": eff_e,
                                "start_time": s_lbl,
                                "end_time": e_lbl,
                                "reason": "shutdown_day",
                                "message": f"Từ {s_lbl}–{e_lbl} máy tắt, {addr['full_address']} tính vào nhóm nào?",
                                "suggested_chunks": chunks_sd,
                            }

        if st.get("paused_for_idle") and st.get("idle_started_min") is not None:
            raw_gap_s = int(st["idle_started_min"])
            same_day_res = bool(resolved_until_dt and resolved_until_dt.strftime("%Y-%m-%d") == today_str and resolved_until_dt <= now)
            if same_day_res and resolved_until_dt is not None:
                raw_gap_s = max(raw_gap_s, resolved_until_dt.hour * 60 + resolved_until_dt.minute)
            gap_s = _snap_5_floor(raw_gap_s)
            gap_e = min(1440, max(gap_s + 5, _snap_5_round(now_min)))
            st["paused_for_idle"] = False
            st["idle_started_min"] = None
            st["idle_started_at"] = None

            uncovered_spans = self._subtract_logged_actual_intervals(today_str, gap_s, gap_e, min_span=5)
            already_covered = bool(same_day_res and resolved_until_dt is not None and (gap_e <= (resolved_until_dt.hour * 60 + resolved_until_dt.minute)))
            if uncovered_spans and not already_covered:
                eff_s = _snap_5_floor(uncovered_spans[0][0])
                eff_e = min(1440, max(eff_s + 5, _snap_5_round(uncovered_spans[-1][1])))
                gap_id = f"idle:{today_str}:{eff_s}:{eff_e}"
                if gap_id not in resolved_ids and eff_e > eff_s:
                    chunks: list[dict[str, Any]] = []
                    for us, ue in uncovered_spans:
                        chunks.extend(_build_5m_chunks(us, ue))
                    if not chunks:
                        chunks = _build_5m_chunks(eff_s, eff_e)
                    s_lbl = minutes_to_time(eff_s)
                    e_lbl = "24:00" if eff_e >= 1440 else minutes_to_time(eff_e)
                    addr = self._addr()
                    st["pending_gap"] = {
                        "gap_id": gap_id,
                        "date": today_str,
                        "start_min": eff_s,
                        "end_min": eff_e,
                        "start_time": s_lbl,
                        "end_time": e_lbl,
                        "reason": "idle_return",
                        "message": f"Nãy giờ {addr['full_address']} làm gì mà không trả lời em? Từ {s_lbl}–{e_lbl} {addr['pronoun']} vắng mặt, tính vào nhóm nào?",
                        "suggested_chunks": chunks,
                    }

        # Guard: if an existing pending_gap was already resolved by ID or covered by actual_time_logs, clear it
        cur_gap = st.get("pending_gap")
        if cur_gap:
            cg_id = cur_gap.get("gap_id")
            if cg_id and cg_id in resolved_ids:
                st["pending_gap"] = None
            elif not self._subtract_logged_actual_intervals(
                str(cur_gap.get("date") or today_str),
                int(cur_gap.get("start_min") or 0),
                int(cur_gap.get("end_min") or 0),
                min_span=5,
            ):
                st["pending_gap"] = None

        cur_sd = st.get("pending_shutdown_sleep")
        if cur_sd and cur_sd.get("gap_id") in resolved_ids:
            st["pending_shutdown_sleep"] = None

        st["last_active_min"] = now_min
        st["last_activity_at"] = now.isoformat(timespec="seconds")
        st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
        self._save_state(st)
        return {
            "is_idle": False,
            "paused": False,
            "idle_seconds": eff_idle,
            "pending_gap": st.get("pending_gap"),
            "pending_shutdown_sleep": st.get("pending_shutdown_sleep"),
        }

    def mark_ping_ignored(
        self,
        start_time: str | None = None,
        end_time: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Mark an unanswered/ignored prompt -> pause auto accumulation and queue return gap question."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        st = self._load_state()

        s_min = _snap_5_floor(time_to_minutes(start_time) if start_time else int(st.get("last_answered_min") or max(0, now_min - 15)))
        e_min = _snap_5_round(time_to_minutes(end_time) if end_time else max(s_min + 15, now_min))
        e_min = min(1440, max(s_min + 5, e_min))
        s_str = minutes_to_time(s_min)
        e_str = "24:00" if e_min >= 1440 else minutes_to_time(e_min)
        gap_id = f"ignored:{today_str}:{s_min}:{e_min}"

        addr = self._addr()
        gap = {
            "gap_id": gap_id,
            "date": today_str,
            "start_min": s_min,
            "end_min": e_min,
            "start_time": s_str,
            "end_time": e_str,
            "reason": "unanswered_ping",
            "message": f"Nãy giờ {addr['full_address']} làm gì mà không trả lời em? Từ {s_str}–{e_str} {addr['pronoun']} vắng mặt, tính vào nhóm nào?",
            "suggested_chunks": _build_5m_chunks(s_min, e_min),
        }
        st["active_date"] = today_str
        st["paused_for_idle"] = True
        st["idle_started_min"] = s_min
        st["idle_started_at"] = now.isoformat(timespec="seconds")
        st["pending_gap"] = gap
        self._save_state(st)

        with self.ctx.db.session() as conn:
            conn.execute(
                """
                INSERT INTO proactive_pings(ping_date, ping_time, ping_min, channel, response_category, responded_at, created_at)
                VALUES (?, ?, ?, 'in_app', '', '', ?)
                """,
                (today_str, s_str, s_min, utc_now_iso()),
            )
        return {"ok": True, "paused": True, "pending_gap": gap}

    # ==================== 3. ACTUAL TIME LOGGING, OVERLAP CARVE/MERGE & PLAN VS ACTUAL ====================
    def _upsert_or_merge_actual_log(
        self,
        log_date: str,
        start_min: int,
        end_min: int,
        category: str,
        source: str = "checkin",
        task_id: int | None = None,
        plan_conflict: int = 0,
        note: str = "",
    ) -> dict[str, Any]:
        """Carve/trim any overlapping old Actual blocks in [start_min, end_min), insert the new 5m-snapped
        Actual block, and merge touching adjacent same-category blocks so zero overlaps remain."""
        s_m = _snap_5_floor(int(start_min))
        e_m = _snap_5_ceil(int(end_min), min_val=s_m + 5)
        e_m = min(1440, max(s_m + 5, e_m))
        s_str = minutes_to_time(s_m)
        e_str = "24:00" if e_m >= 1440 else minutes_to_time(e_m)
        now = utc_now_iso()
        clean_note = (note or f"Thực tế: {_cat_vi(category)} ({s_str}–{e_str})").strip()[:240]

        with self.ctx.db.session() as conn:
            # 1) Carve/trim/delete ONLY overlapping slice of older actual_time_logs in [s_m, e_m)
            overlaps = conn.execute(
                """
                SELECT * FROM actual_time_logs
                WHERE log_date = ? AND start_min < ? AND end_min > ?
                ORDER BY start_min ASC, id ASC
                """,
                (log_date, e_m, s_m),
            ).fetchall()
            for old in overlaps:
                os_m = int(old["start_min"])
                oe_m = int(old["end_min"])
                old_id = int(old["id"])
                if os_m >= s_m and oe_m <= e_m:
                    conn.execute("DELETE FROM actual_time_logs WHERE id = ?", (old_id,))
                elif os_m < s_m and oe_m > e_m:
                    # Split old row into left [os_m, s_m) and right [e_m, oe_m)
                    conn.execute(
                        "UPDATE actual_time_logs SET end_time = ?, end_min = ? WHERE id = ?",
                        (minutes_to_time(s_m), s_m, old_id),
                    )
                    rs_str = minutes_to_time(e_m)
                    re_str = "24:00" if oe_m >= 1440 else minutes_to_time(oe_m)
                    conn.execute(
                        """
                        INSERT INTO actual_time_logs(
                            log_date, start_time, end_time, start_min, end_min,
                            category, source, task_id, plan_conflict, note, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            log_date, rs_str, re_str, e_m, oe_m,
                            old["category"], old["source"], old["task_id"],
                            int(old["plan_conflict"] or 0), old["note"] or "", old["created_at"] or now,
                        ),
                    )
                elif os_m < s_m < oe_m <= e_m:
                    conn.execute(
                        "UPDATE actual_time_logs SET end_time = ?, end_min = ? WHERE id = ?",
                        (minutes_to_time(s_m), s_m, old_id),
                    )
                elif s_m <= os_m < e_m < oe_m:
                    conn.execute(
                        "UPDATE actual_time_logs SET start_time = ?, start_min = ? WHERE id = ?",
                        (minutes_to_time(e_m), e_m, old_id),
                    )

            # 2) Insert the new clean Actual block
            cur = conn.execute(
                """
                INSERT INTO actual_time_logs(
                    log_date, start_time, end_time, start_min, end_min,
                    category, source, task_id, plan_conflict, note, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (log_date, s_str, e_str, s_m, e_m, category, source, task_id, int(plan_conflict), clean_note, now),
            )
            target_id = int(cur.lastrowid)

            # 3) Coalesce touching/adjacent rows of the exact same category within compatible ruler/task families
            rows = conn.execute(
                "SELECT * FROM actual_time_logs WHERE log_date = ? ORDER BY start_min ASC, end_min ASC, id ASC",
                (log_date,),
            ).fetchall()
            ruler_sources = {"checkin", "toast", "idle_split", "shutdown_sleep", "nap_recovery", "manual"}
            prev_row: dict[str, Any] | None = None
            for r in rows:
                rd = dict(r)
                if prev_row is not None:
                    same_family = (
                        (prev_row["source"] in ruler_sources and rd["source"] in ruler_sources)
                        or (prev_row["source"] == rd["source"] and prev_row["task_id"] == rd["task_id"])
                    )
                    if (
                        same_family
                        and prev_row["category"] == rd["category"]
                        and int(prev_row["end_min"]) >= int(rd["start_min"])
                    ):
                        ns = min(int(prev_row["start_min"]), int(rd["start_min"]))
                        ne = max(int(prev_row["end_min"]), int(rd["end_min"]))
                        ns_str = minutes_to_time(ns)
                        ne_str = "24:00" if ne >= 1440 else minutes_to_time(ne)
                        merged_conflict = max(int(prev_row.get("plan_conflict") or 0), int(rd.get("plan_conflict") or 0))
                        merged_note = str(rd.get("note") or prev_row.get("note") or "")
                        if merged_note.startswith("Thực tế:"):
                            merged_note = f"Thực tế: {_cat_vi(category)} ({ns_str}–{ne_str})"
                        # Keep whichever row is earlier (prev_row), absorb rd into prev_row
                        conn.execute(
                            """
                            UPDATE actual_time_logs
                            SET start_time = ?, end_time = ?, start_min = ?, end_min = ?,
                                plan_conflict = ?, note = ?
                            WHERE id = ?
                            """,
                            (ns_str, ne_str, ns, ne, merged_conflict, merged_note[:240], prev_row["id"]),
                        )
                        conn.execute("DELETE FROM actual_time_logs WHERE id = ?", (rd["id"],))
                        if int(rd["id"]) == target_id:
                            target_id = int(prev_row["id"])
                        prev_row["start_min"] = ns
                        prev_row["end_min"] = ne
                        prev_row["start_time"] = ns_str
                        prev_row["end_time"] = ne_str
                        prev_row["plan_conflict"] = merged_conflict
                        prev_row["note"] = merged_note[:240]
                        continue
                prev_row = rd

            final_row = conn.execute("SELECT * FROM actual_time_logs WHERE id = ?", (target_id,)).fetchone()
            if final_row is None:
                final_row = conn.execute(
                    """
                    SELECT * FROM actual_time_logs
                    WHERE log_date = ? AND start_min <= ? AND end_min >= ?
                    ORDER BY start_min ASC LIMIT 1
                    """,
                    (log_date, s_m, e_m),
                ).fetchone()
        return dict(final_row) if final_row else {
            "id": target_id,
            "log_date": log_date,
            "start_time": s_str,
            "end_time": e_str,
            "start_min": s_m,
            "end_min": e_m,
            "category": category,
            "source": source,
        }

    def _insert_actual_log(
        self,
        log_date: str,
        start_min: int,
        end_min: int,
        category: str,
        source: str = "checkin",
        task_id: int | None = None,
        plan_conflict: int = 0,
        note: str = "",
    ) -> dict[str, Any]:
        return self._upsert_or_merge_actual_log(
            log_date=log_date,
            start_min=start_min,
            end_min=end_min,
            category=category,
            source=source,
            task_id=task_id,
            plan_conflict=plan_conflict,
            note=note,
        )

    def _snapshot_day_actuals(self, log_date: str) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM actual_time_logs WHERE log_date = ? ORDER BY start_min ASC, id ASC",
                (log_date,),
            ).fetchall()
        return [dict(r) for r in rows]

    def _snapshot_day_schedule(self, target_date: str) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_items WHERE target_date = ? ORDER BY id ASC",
                (target_date,),
            ).fetchall()
        return [dict(r) for r in rows]

    def _build_day_undo_bundle(
        self,
        log_date: str,
        before_actual: list[dict[str, Any]],
        before_sched: list[dict[str, Any]],
    ) -> dict[str, Any]:
        after_actual = self._snapshot_day_actuals(log_date)
        after_sched = self._snapshot_day_schedule(log_date)
        before_map = {int(r["id"]): r for r in before_sched}
        after_map = {int(r["id"]): r for r in after_sched}
        before_schedule_items = [r for rid, r in before_map.items() if rid not in after_map or after_map[rid] != r]
        after_schedule_items = [r for rid, r in after_map.items() if rid not in before_map or before_map[rid] != r]
        created_schedule_ids = [rid for rid in after_map if rid not in before_map]
        deleted_schedule_ids = [rid for rid in before_map if rid not in after_map]
        return {
            "log_date": log_date,
            "before_actual": before_actual,
            "after_actual": after_actual,
            "before_schedule_items": before_schedule_items,
            "after_schedule_items": after_schedule_items,
            "created_schedule_ids": created_schedule_ids,
            "deleted_schedule_ids": deleted_schedule_ids,
        }

    def carve_plan_by_actual(
        self,
        target_date: str,
        actual_start_min: int,
        actual_end_min: int,
        actual_category: str,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Single-lane enforcement: push unfinished planned work tasks (for free/sleep),
        then carve/trim/split any remaining overlapping schedule_items in [actual_start_min, actual_end_min)."""
        s_m = max(0, min(1440, int(actual_start_min)))
        e_m = max(s_m, min(1440, int(actual_end_min)))
        plan_conflict: dict[str, Any] = {"conflict_detected": False, "pushed_tasks": [], "discipline_events": []}
        if actual_category in ("free", "sleep"):
            plan_conflict = self.handle_plan_vs_actual_conflict(
                target_date=target_date,
                actual_start_min=s_m,
                actual_end_min=e_m,
                actual_category=actual_category,
                now_dt=now_dt,
            )

        now_iso = utc_now_iso()
        carved_count = 0
        with self.ctx.db.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM schedule_items
                WHERE target_date = ? AND status != 'cancelled' AND start_time IS NOT NULL AND start_time != ''
                ORDER BY start_time ASC, id ASC
                """,
                (target_date,),
            ).fetchall()
            for r in rows:
                it = dict(r)
                ts = time_to_minutes(it["start_time"])
                te = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, ts + max(5, int(it.get("duration_minutes") or 60)))
                if te <= ts or max(ts, s_m) >= min(te, e_m):
                    continue
                carved_count += 1
                item_id = int(it["id"])
                if ts >= s_m and te <= e_m:
                    conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))
                elif ts < s_m and te > e_m:
                    left_dur = s_m - ts
                    right_dur = te - e_m
                    if left_dur >= 5:
                        conn.execute(
                            "UPDATE schedule_items SET end_time = ?, duration_minutes = ?, updated_at = ? WHERE id = ?",
                            (minutes_to_time(s_m), left_dur, now_iso, item_id),
                        )
                        if right_dur >= 5:
                            rs_str = minutes_to_time(e_m)
                            re_str = "23:59" if te >= 1440 else minutes_to_time(te)
                            conn.execute(
                                """
                                INSERT INTO schedule_items(
                                    title, item_type, target_date, start_time, end_time,
                                    duration_minutes, priority, status, source, goal_id,
                                    location, notes, time_category, fingerprint, created_at, updated_at
                                )
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                                """,
                                (
                                    it["title"], it["item_type"], it["target_date"], rs_str, re_str,
                                    right_dur, it["priority"], it["status"], it["source"], it["goal_id"],
                                    it["location"], it["notes"], it["time_category"], it["created_at"], now_iso,
                                ),
                            )
                    elif right_dur >= 5:
                        rs_str = minutes_to_time(e_m)
                        conn.execute(
                            "UPDATE schedule_items SET start_time = ?, duration_minutes = ?, updated_at = ? WHERE id = ?",
                            (rs_str, right_dur, now_iso, item_id),
                        )
                    else:
                        conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))
                elif ts < s_m < te <= e_m:
                    left_dur = s_m - ts
                    if left_dur >= 5:
                        conn.execute(
                            "UPDATE schedule_items SET end_time = ?, duration_minutes = ?, updated_at = ? WHERE id = ?",
                            (minutes_to_time(s_m), left_dur, now_iso, item_id),
                        )
                    else:
                        conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))
                elif s_m <= ts < e_m < te:
                    right_dur = te - e_m
                    if right_dur >= 5:
                        conn.execute(
                            "UPDATE schedule_items SET start_time = ?, duration_minutes = ?, updated_at = ? WHERE id = ?",
                            (minutes_to_time(e_m), right_dur, now_iso, item_id),
                        )
                    else:
                        conn.execute("DELETE FROM schedule_items WHERE id = ?", (item_id,))

        return {"plan_conflict": plan_conflict, "carved_count": carved_count}

    def restore_undo_bundle(
        self,
        log_date: str,
        actual_rows: list[dict[str, Any]],
        restore_schedule_items: list[dict[str, Any]] | None = None,
        delete_schedule_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Atomically restore Actual logs + carved/pushed schedule_items for Ctrl+Z / Ctrl+Y."""
        with self.ctx.db.session() as conn:
            keep_actual_ids = {int(r["id"]) for r in (actual_rows or []) if r.get("id") is not None}
            existing_actual_ids = {
                int(r["id"])
                for r in conn.execute("SELECT id FROM actual_time_logs WHERE log_date = ?", (log_date,)).fetchall()
            }
            for eid in existing_actual_ids - keep_actual_ids:
                conn.execute("DELETE FROM actual_time_logs WHERE id = ?", (eid,))

            for r in actual_rows or []:
                rid = r.get("id")
                exists = False
                if rid is not None:
                    exists = conn.execute("SELECT 1 FROM actual_time_logs WHERE id = ?", (int(rid),)).fetchone() is not None
                if exists:
                    conn.execute(
                        """
                        UPDATE actual_time_logs
                        SET log_date = ?, start_time = ?, end_time = ?, start_min = ?, end_min = ?,
                            category = ?, source = ?, task_id = ?, plan_conflict = ?, note = ?, created_at = ?
                        WHERE id = ?
                        """,
                        (
                            r.get("log_date") or log_date,
                            r["start_time"],
                            r["end_time"],
                            int(r["start_min"]),
                            int(r["end_min"]),
                            r["category"],
                            r.get("source") or "checkin",
                            r.get("task_id"),
                            int(r.get("plan_conflict") or 0),
                            r.get("note") or "",
                            r.get("created_at") or utc_now_iso(),
                            int(rid),
                        ),
                    )
                else:
                    cols = [
                        "log_date", "start_time", "end_time", "start_min", "end_min",
                        "category", "source", "task_id", "plan_conflict", "note", "created_at",
                    ]
                    vals = [
                        r.get("log_date") or log_date,
                        r["start_time"],
                        r["end_time"],
                        int(r["start_min"]),
                        int(r["end_min"]),
                        r["category"],
                        r.get("source") or "checkin",
                        r.get("task_id"),
                        int(r.get("plan_conflict") or 0),
                        r.get("note") or "",
                        r.get("created_at") or utc_now_iso(),
                    ]
                    if rid is not None:
                        cols = ["id"] + cols
                        vals = [int(rid)] + vals
                    placeholders = ", ".join(["?"] * len(cols))
                    conn.execute(f"INSERT INTO actual_time_logs({', '.join(cols)}) VALUES ({placeholders})", vals)

            for did in delete_schedule_ids or []:
                conn.execute("DELETE FROM schedule_items WHERE id = ?", (int(did),))

            for it in restore_schedule_items or []:
                iid = it.get("id")
                exists = False
                if iid is not None:
                    exists = conn.execute("SELECT 1 FROM schedule_items WHERE id = ?", (int(iid),)).fetchone() is not None
                if exists:
                    conn.execute(
                        """
                        UPDATE schedule_items
                        SET title = ?, item_type = ?, target_date = ?, start_time = ?, end_time = ?,
                            duration_minutes = ?, priority = ?, status = ?, source = ?, goal_id = ?,
                            location = ?, notes = ?, time_category = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            it["title"],
                            it.get("item_type") or "task",
                            it.get("target_date") or log_date,
                            it.get("start_time"),
                            it.get("end_time"),
                            int(it.get("duration_minutes") or 60),
                            int(it.get("priority") or 3),
                            it.get("status") or "pending",
                            it.get("source") or "manual",
                            it.get("goal_id"),
                            it.get("location") or "",
                            it.get("notes") or "",
                            it.get("time_category") or "",
                            utc_now_iso(),
                            int(iid),
                        ),
                    )
                else:
                    cols = [
                        "title", "item_type", "target_date", "start_time", "end_time",
                        "duration_minutes", "priority", "status", "source", "goal_id",
                        "location", "notes", "time_category", "fingerprint", "created_at", "updated_at",
                    ]
                    vals = [
                        it["title"],
                        it.get("item_type") or "task",
                        it.get("target_date") or log_date,
                        it.get("start_time"),
                        it.get("end_time"),
                        int(it.get("duration_minutes") or 60),
                        int(it.get("priority") or 3),
                        it.get("status") or "pending",
                        it.get("source") or "manual",
                        it.get("goal_id"),
                        it.get("location") or "",
                        it.get("notes") or "",
                        it.get("time_category") or "",
                        None,
                        it.get("created_at") or utc_now_iso(),
                        utc_now_iso(),
                    ]
                    if iid is not None:
                        cols = ["id"] + cols
                        vals = [int(iid)] + vals
                    placeholders = ", ".join(["?"] * len(cols))
                    conn.execute(f"INSERT INTO schedule_items({', '.join(cols)}) VALUES ({placeholders})", vals)

        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        return {
            "ok": True,
            "analytics": journal_svc.compute_daily_time_analytics(log_date) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=log_date) if journal_svc else None,
            "timeline": scheduler_svc.build_daily_timeline(target_date_str=log_date) if scheduler_svc else None,
        }

    def create_actual_log(
        self,
        log_date: str,
        start_time: str,
        end_time: str,
        category: str,
        note: str = "",
        source: str = "checkin",
    ) -> dict[str, Any]:
        """Directly create a 5m-snapped Actual log entry (carving Plan & Actual overlaps) and return undo_bundle."""
        assert_date_editable(log_date)
        cat = (category or "").strip().lower()
        if cat not in ("sleep", "work", "free"):
            raise ValueError("Nhóm Thực tế phải là 'sleep', 'work' hoặc 'free'.")
        s_m = _snap_5_round(time_to_minutes(start_time))
        e_m = 1440 if end_time in ("24:00", "23:59") and time_to_minutes(end_time) >= 1439 else _snap_5_round(time_to_minutes(end_time))
        if e_m <= s_m:
            e_m = min(1440, s_m + 5)

        before_actual = self._snapshot_day_actuals(log_date)
        before_sched = self._snapshot_day_schedule(log_date)
        log = self._upsert_or_merge_actual_log(
            log_date=log_date,
            start_min=s_m,
            end_min=e_m,
            category=cat,
            source=source,
            note=note,
        )
        self.carve_plan_by_actual(log_date, s_m, e_m, cat)
        undo_bundle = self._build_day_undo_bundle(log_date, before_actual, before_sched)
        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        return {
            "ok": True,
            "log": log,
            "undo_bundle": undo_bundle,
            "analytics": journal_svc.compute_daily_time_analytics(log_date) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=log_date) if journal_svc else None,
            "timeline": scheduler_svc.build_daily_timeline(target_date_str=log_date) if scheduler_svc else None,
        }

    def update_actual_log(
        self,
        log_id: int,
        start_time: str | None = None,
        end_time: str | None = None,
        category: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Edit an existing Actual block on the 24h ruler (re-carves Plan & Actual overlaps, merges neighbors)."""
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM actual_time_logs WHERE id = ?", (log_id,)).fetchone()
            if not row:
                raise ValueError("Không tìm thấy khối Thực tế cần sửa.")
            prev = dict(row)
        d_str = prev["log_date"]
        assert_date_editable(d_str)
        before_actual = self._snapshot_day_actuals(d_str)
        before_sched = self._snapshot_day_schedule(d_str)

        with self.ctx.db.session() as conn:
            conn.execute("DELETE FROM actual_time_logs WHERE id = ?", (log_id,))

        cat = (category or prev["category"] or "work").strip().lower()
        if cat not in ("sleep", "work", "free"):
            raise ValueError("Nhóm Thực tế phải là 'sleep', 'work' hoặc 'free'.")
        s_str = start_time or prev["start_time"]
        e_str = end_time or prev["end_time"]
        s_m = _snap_5_round(time_to_minutes(s_str))
        e_m = 1440 if e_str in ("24:00", "23:59") and time_to_minutes(e_str) >= 1439 else _snap_5_round(time_to_minutes(e_str))
        if e_m <= s_m:
            e_m = min(1440, s_m + 5)

        updated = self._upsert_or_merge_actual_log(
            log_date=d_str,
            start_min=s_m,
            end_min=e_m,
            category=cat,
            source=prev.get("source") or "checkin",
            task_id=prev.get("task_id"),
            plan_conflict=int(prev.get("plan_conflict") or 0),
            note=note if note is not None else "",
        )
        self.carve_plan_by_actual(d_str, s_m, e_m, cat)
        undo_bundle = self._build_day_undo_bundle(d_str, before_actual, before_sched)
        u_s = int(updated.get("start_min", s_m))
        u_e = int(updated.get("end_min", e_m))
        affected_previous = [
            r
            for r in before_actual
            if int(r["id"]) == log_id or (int(r["start_min"]) < u_e and int(r["end_min"]) > u_s)
        ]
        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        return {
            "ok": True,
            "log": updated,
            "previous": prev,
            "affected_previous": affected_previous,
            "undo_bundle": undo_bundle,
            "analytics": journal_svc.compute_daily_time_analytics(d_str) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=d_str) if journal_svc else None,
            "timeline": scheduler_svc.build_daily_timeline(target_date_str=d_str) if scheduler_svc else None,
        }

    def delete_actual_log(self, log_id: int) -> dict[str, Any]:
        """Delete a specific Actual block when user explicitly deletes it on the 24h ruler (supports Ctrl+Z)."""
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM actual_time_logs WHERE id = ?", (log_id,)).fetchone()
            if not row:
                raise ValueError("Không tìm thấy khối Thực tế cần xóa.")
            prev = dict(row)
            d_str = prev["log_date"]
            assert_date_editable(d_str)
            conn.execute("DELETE FROM actual_time_logs WHERE id = ?", (log_id,))
        journal_svc = self.ctx.get_service("journal")
        return {
            "ok": True,
            "deleted": True,
            "previous": prev,
            "analytics": journal_svc.compute_daily_time_analytics(d_str) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=d_str) if journal_svc else None,
        }

    def _record_discipline(
        self,
        event_date: str,
        event_type: str,
        title: str = "",
        message: str = "",
        task_id: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO discipline_events(event_date, event_type, task_id, title, message, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_date, event_type, task_id, title.strip()[:160], message.strip()[:300], now),
            )
            row = conn.execute("SELECT * FROM discipline_events WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)

    def handle_plan_vs_actual_conflict(
        self,
        target_date: str,
        actual_start_min: int,
        actual_end_min: int,
        actual_category: str,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """When Actual (e.g. Free/Playing) conflicts with Planned Work tasks:
        1) Log plan_conflict discipline event (+1 lệch kế hoạch / lười)
        2) Automatically push unfinished scheduled work tasks into later free slots on target_date
        3) Leave untimed tasks untouched as reminders."""
        if actual_category == "work":
            return {"conflict_detected": False, "pushed_tasks": [], "discipline_events": []}

        scheduler_svc = self.ctx.get_service("scheduler")
        if not scheduler_svc:
            return {"conflict_detected": False, "pushed_tasks": [], "discipline_events": []}

        now = now_dt or datetime.now()
        now_min = now.hour * 60 + now.minute
        items = scheduler_svc.list_items(target_date=target_date, include_done=False)

        conflicting: list[dict[str, Any]] = []
        for it in items:
            if not it.get("start_time"):
                continue  # Untimed tasks remain reminders
            grp = classify_time_group(
                it["title"],
                it.get("item_type", "task"),
                explicit_category=it.get("time_category", ""),
                goal_id=it.get("goal_id"),
                source=it.get("source", ""),
            )
            if grp != "work":
                continue
            ts = time_to_minutes(it["start_time"])
            te = time_to_minutes(it["end_time"]) if it.get("end_time") else min(1440, ts + int(it.get("duration_minutes") or 60))
            if max(ts, actual_start_min) < min(te, actual_end_min):
                conflicting.append({**it, "_s": ts, "_e": te})

        if not conflicting:
            return {"conflict_detected": False, "pushed_tasks": [], "discipline_events": []}

        # Mark actual_time_logs overlapping this window as plan_conflict = 1
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                UPDATE actual_time_logs
                SET plan_conflict = 1
                WHERE log_date = ? AND start_min < ? AND end_min > ? AND category = ?
                """,
                (target_date, actual_end_min, actual_start_min, actual_category),
            )

        # Build busy intervals to find later free slots on the same day
        day_start_search = min(1410, max(actual_end_min, now_min if target_date == now.strftime("%Y-%m-%d") else actual_end_min))
        day_start_search = ((day_start_search + 14) // 15) * 15

        pushed_tasks: list[dict[str, Any]] = []
        disc_events: list[dict[str, Any]] = []

        for task in sorted(conflicting, key=lambda x: x["_s"]):
            dur = max(15, int(task.get("duration_minutes") or (task["_e"] - task["_s"])))
            tl = scheduler_svc.build_daily_timeline(target_date_str=target_date, now_dt=now)
            busy = [
                {"start_min": b["start_min"], "end_min": b["end_min"], "status": b.get("status", "pending")}
                for b in tl.get("timeline", [])
                if b.get("item_id") != task["id"] and b.get("item_type") != "free_optimized"
            ]
            # Also block the actual conflicting window itself
            busy.append({"start_min": actual_start_min, "end_min": actual_end_min, "status": "fixed"})
            free_slots = scheduler_svc.compute_free_slots(
                busy,
                day_start_min=day_start_search,
                day_end_min=1425,
                min_slot_minutes=min(15, dur),
            )
            chosen_start: int | None = None
            for fs, fe in free_slots:
                if fe - fs >= dur:
                    chosen_start = fs
                    break
            if chosen_start is None and free_slots:
                # Fit into largest remaining slot if day is tight
                best_slot = max(free_slots, key=lambda x: x[1] - x[0])
                chosen_start = best_slot[0]
                dur = max(15, min(dur, best_slot[1] - best_slot[0]))

            msg = (
                f"Thực tế ({minutes_to_time(actual_start_min)}–{minutes_to_time(actual_end_min)}) là "
                f"{'Rảnh/Chơi' if actual_category == 'free' else 'Ngủ/Cố định'} trong khi kế hoạch là «{task['title']}»."
            )
            disc = self._record_discipline(
                event_date=target_date,
                event_type="plan_conflict",
                task_id=task["id"],
                title=task["title"],
                message=msg,
            )
            disc_events.append(disc)

            if chosen_start is not None:
                new_end = min(1440, chosen_start + dur)
                ns_str = minutes_to_time(chosen_start)
                ne_str = "23:59" if new_end >= 1440 else minutes_to_time(new_end)
                scheduler_svc.update_item(
                    item_id=task["id"],
                    updates={
                        "start_time": ns_str,
                        "end_time": ne_str,
                        "duration_minutes": max(15, new_end - chosen_start),
                    },
                    allow_routine_override=True,
                    auto_resolve_conflicts=False,
                )
                pushed_tasks.append(
                    {
                        "id": task["id"],
                        "title": task["title"],
                        "old_start": task["start_time"],
                        "old_end": task["end_time"],
                        "new_start": ns_str,
                        "new_end": ne_str,
                    }
                )
                day_start_search = min(1410, new_end)

        return {
            "conflict_detected": True,
            "pushed_tasks": pushed_tasks,
            "discipline_events": disc_events,
        }

    def respond_status_checkin(
        self,
        category: str,
        channel: str = "in_app",
        now_dt: datetime | None = None,
        ping_id: int | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Handle a status answer (sleep/work/free):
        1) Immediately log/merge 15-min Actual block on 00:00-24:00 ruler (first click logs current 15m slot;
           subsequent same-category clicks seamlessly extend/merge from last_checkin_at to now)
        2) Resolve any pending gap cleanly so it NEVER repeats
        3) Persist hard next_inapp_prompt_at & next_toast_prompt_at timestamps in SQLite
        4) Return full refreshed day analytics, timeline, and period performance for instant UI re-render."""
        cat = (category or "").strip().lower()
        if cat not in ("sleep", "work", "free"):
            raise ValueError("Nhóm phải là 'sleep', 'work' hoặc 'free'.")

        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        hhmm = now.strftime("%H:%M")
        now_iso = utc_now_iso()

        st = self._load_state()
        was_paused = bool(st.get("paused_for_idle"))
        prev_date = st.get("last_answered_date")
        prev_min = st.get("last_answered_min")
        prev_cat = st.get("last_category")

        # Save ping record
        with self.ctx.db.session() as conn:
            if ping_id:
                conn.execute(
                    "UPDATE proactive_pings SET response_category = ?, responded_at = ? WHERE id = ?",
                    (cat, now_iso, ping_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO proactive_pings(ping_date, ping_time, ping_min, channel, response_category, responded_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (today_str, hhmm, now_min, channel, cat, now_iso, now_iso),
                )

        confirmed_log = None
        conflict_split_gap = None
        plan_conflict_res: dict[str, Any] = {"conflict_detected": False, "pushed_tasks": [], "discipline_events": []}
        src = "toast" if channel == "toast" else "checkin"

        slot_s = _snap_5_floor(now_min)
        slot_e = min(1440, slot_s + 15)
        before_actual = self._snapshot_day_actuals(today_str)
        before_sched = self._snapshot_day_schedule(today_str)

        if (
            not was_paused
            and prev_date == today_str
            and prev_min is not None
            and now_min > int(prev_min)
            and prev_cat == cat
        ):
            # Consecutive same-category answer -> extend/merge seamlessly from last_checkin_at to now (5m step)
            p_min = _snap_5_floor(int(prev_min))
            end_m = max(p_min + 15, _snap_5_ceil(now_min, min_val=p_min + 5))
            end_e_str = "24:00" if end_m >= 1440 else minutes_to_time(end_m)
            confirmed_log = self._upsert_or_merge_actual_log(
                log_date=today_str,
                start_min=p_min,
                end_min=end_m,
                category=cat,
                source=src,
                note=note or f"Thực tế: {_cat_vi(cat)} ({minutes_to_time(p_min)}–{end_e_str})",
            )
            block_s, block_e = int(confirmed_log["start_min"]), int(confirmed_log["end_min"])
        else:
            # First answer in session OR category switched -> record 5m-snapped Actual block!
            slot_e_str = "24:00" if slot_e >= 1440 else minutes_to_time(slot_e)
            confirmed_log = self._upsert_or_merge_actual_log(
                log_date=today_str,
                start_min=slot_s,
                end_min=slot_e,
                category=cat,
                source=src,
                note=note or f"Thực tế: {_cat_vi(cat)} ({minutes_to_time(slot_s)}–{slot_e_str})",
            )
            block_s, block_e = int(confirmed_log["start_min"]), int(confirmed_log["end_min"])

        # Single-lane enforcement: push conflicting unfinished planned work tasks (free/sleep) & carve overlapped Plan
        carve_res = self.carve_plan_by_actual(
            target_date=today_str,
            actual_start_min=block_s,
            actual_end_min=block_e,
            actual_category=cat,
            now_dt=now,
        )
        plan_conflict_res = carve_res["plan_conflict"]
        undo_bundle = self._build_day_undo_bundle(today_str, before_actual, before_sched)

        # Resolve any active pending gap cleanly & lock out re-asking for this period
        resolved_ids = list(st.get("resolved_gap_ids") or [])
        if st.get("pending_gap") and st["pending_gap"].get("gap_id"):
            gid = st["pending_gap"]["gap_id"]
            if gid not in resolved_ids:
                resolved_ids.append(gid)
        st["resolved_gap_ids"] = resolved_ids[-30:]
        st["resolved_gap_until"] = now.isoformat(timespec="seconds")
        st["pending_gap"] = None
        st["paused_for_idle"] = False
        st["idle_started_min"] = None
        st["idle_started_at"] = None

        # Update Single Source of Truth runtime state & hard next_prompt timestamps
        st["active_date"] = today_str
        st["last_answered_date"] = today_str
        st["last_answered_min"] = now_min
        st["last_category"] = cat
        st["last_active_min"] = now_min
        st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
        st["pings_since_mood"] = int(st.get("pings_since_mood") or 0) + 1
        self._schedule_next_prompts(st, cat, now)
        self._save_state(st)

        cadence = self.compute_cadence(now_dt=now)
        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        analytics = journal_svc.compute_daily_time_analytics(today_str, now_dt=now) if journal_svc else None
        performance = journal_svc.compute_period_performance(scope="day", target_date=today_str, now_dt=now) if journal_svc else None
        timeline = scheduler_svc.build_daily_timeline(target_date_str=today_str, now_dt=now) if scheduler_svc else None

        next_hhmm = cadence.get("next_prompt_hhmm") or ""
        return {
            "ok": True,
            "category": cat,
            "channel": channel,
            "confirmed_interval": confirmed_log,
            "needs_split": conflict_split_gap is not None,
            "conflict_gap": conflict_split_gap,
            "plan_conflict": plan_conflict_res,
            "undo_bundle": undo_bundle,
            "cadence": cadence,
            "next_prompt_at": cadence.get("next_prompt_at"),
            "next_inapp_prompt_at": cadence.get("next_inapp_prompt_at"),
            "next_toast_prompt_at": cadence.get("next_toast_prompt_at"),
            "status_message": f"Đã ghi nhận {_cat_vi(cat)} • Hỏi lại lúc {next_hhmm}" if next_hhmm else f"Đã ghi nhận {_cat_vi(cat)}",
            "analytics": analytics,
            "performance": performance,
            "timeline": timeline,
        }

    def resolve_gap_segments(
        self,
        segments: list[dict[str, Any]],
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Batch-assign an idle/absent or conflicting gap (1 or many 15-min chunks at once),
        permanently marking the gap resolved and setting hard next_inapp_prompt_at."""
        now = now_dt or datetime.now()
        resolved_date = target_date or now.strftime("%Y-%m-%d")
        logged: list[dict[str, Any]] = []
        all_pushed: list[dict[str, Any]] = []
        last_cat = None
        last_end_min = None
        before_actual = self._snapshot_day_actuals(resolved_date)
        before_sched = self._snapshot_day_schedule(resolved_date)

        for seg in segments:
            cat = str(seg.get("category") or "").strip().lower()
            if cat not in ("sleep", "work", "free"):
                continue
            raw_s = time_to_minutes(str(seg.get("start_time") or "09:00"))
            raw_e = time_to_minutes(str(seg.get("end_time") or "09:15"))
            s_min = _snap_5_round(raw_s)
            e_min = min(1440, _snap_5_round(raw_e))
            if e_min <= s_min:
                if raw_e > raw_s:
                    e_min = min(1440, s_min + 5)
                else:
                    continue
            row = self._upsert_or_merge_actual_log(
                log_date=resolved_date,
                start_min=s_min,
                end_min=e_min,
                category=cat,
                source="idle_split",
                note=str(seg.get("note") or f"Thực tế (bổ sung): {_cat_vi(cat)} ({minutes_to_time(s_min)}–{'24:00' if e_min >= 1440 else minutes_to_time(e_min)})"),
            )
            logged.append(row)
            last_cat = cat
            last_end_min = e_min
            carve_res = self.carve_plan_by_actual(
                target_date=resolved_date,
                actual_start_min=s_min,
                actual_end_min=e_min,
                actual_category=cat,
                now_dt=now,
            )
            all_pushed.extend(carve_res["plan_conflict"].get("pushed_tasks") or [])

        undo_bundle = self._build_day_undo_bundle(resolved_date, before_actual, before_sched)

        st = self._load_state()
        resolved_ids = list(st.get("resolved_gap_ids") or [])
        if st.get("pending_gap") and st["pending_gap"].get("gap_id"):
            gid = st["pending_gap"]["gap_id"]
            if gid not in resolved_ids:
                resolved_ids.append(gid)
        st["resolved_gap_ids"] = resolved_ids[-30:]
        st["resolved_gap_until"] = now.isoformat(timespec="seconds")
        st["paused_for_idle"] = False
        st["idle_started_min"] = None
        st["idle_started_at"] = None
        st["pending_gap"] = None
        st["active_date"] = resolved_date
        st["last_active_min"] = now.hour * 60 + now.minute
        st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
        eff_cat = last_cat or str(st.get("last_category") or "work")
        st["last_category"] = eff_cat
        st["last_answered_date"] = resolved_date
        st["last_answered_min"] = last_end_min if last_end_min is not None else (now.hour * 60 + now.minute)
        self._schedule_next_prompts(st, eff_cat, now)
        self._save_state(st)

        cadence = self.compute_cadence(now_dt=now)
        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        analytics = journal_svc.compute_daily_time_analytics(resolved_date, now_dt=now) if journal_svc else None
        performance = journal_svc.compute_period_performance(scope="day", target_date=resolved_date, now_dt=now) if journal_svc else None
        timeline = scheduler_svc.build_daily_timeline(target_date_str=resolved_date, now_dt=now) if scheduler_svc else None
        next_hhmm = cadence.get("next_prompt_hhmm") or ""
        return {
            "ok": True,
            "logged_count": len(logged),
            "logged_segments": logged,
            "pushed_tasks": all_pushed,
            "undo_bundle": undo_bundle,
            "cadence": cadence,
            "next_prompt_at": cadence.get("next_prompt_at"),
            "next_inapp_prompt_at": cadence.get("next_inapp_prompt_at"),
            "next_toast_prompt_at": cadence.get("next_toast_prompt_at"),
            "status_message": f"Đã cập nhật Thực tế • Hỏi lại lúc {next_hhmm}" if next_hhmm else "Đã cập nhật Thực tế",
            "analytics": analytics,
            "performance": performance,
            "timeline": timeline,
        }

    # ==================== 4. PROACTIVE TASK VERIFICATION (3 CHOICES) ====================
    def respond_task_check(
        self,
        task_id: int,
        decision: str,
        completed_minutes: int | None = None,
        move_to_tomorrow: bool = False,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Handle 'done' (Làm rồi), 'partial' (Mới làm một phần), or 'not_done' (Chưa làm)."""
        dec = (decision or "").strip().lower()
        if dec not in ("done", "partial", "not_done"):
            raise ValueError("Lựa chọn phải là 'done', 'partial' hoặc 'not_done'.")

        scheduler_svc = self.ctx.get_service("scheduler")
        if not scheduler_svc:
            raise RuntimeError("Scheduler chưa sẵn sàng.")
        task = scheduler_svc.get_item(task_id)
        if not task:
            raise ValueError("Không tìm thấy công việc.")

        now = now_dt or datetime.now()
        today_str = task.get("target_date") or now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        title = task["title"]
        dur = max(15, int(task.get("duration_minutes") or 60))
        t_start = time_to_minutes(task["start_time"]) if task.get("start_time") else max(0, now_min - dur)
        t_end = time_to_minutes(task["end_time"]) if task.get("end_time") else min(1440, t_start + dur)
        t_cat = classify_time_group(title, task.get("item_type", "task"), explicit_category=task.get("time_category", ""))

        st = self._load_state()
        asked_map = dict(st.get("asked_tasks") or {})
        asked_map[str(task_id)] = now.isoformat(timespec="minutes")
        st["asked_tasks"] = asked_map

        addr = self._addr()
        result: dict[str, Any] = {"ok": True, "task_id": task_id, "decision": dec, "title": title}

        if dec == "done":
            scheduler_svc.update_item(task_id, {"status": "done"}, allow_routine_override=True, auto_resolve_conflicts=False)
            logged = self._insert_actual_log(
                log_date=today_str,
                start_min=t_start,
                end_min=max(t_start + 15, t_end),
                category=t_cat,
                source="task_done",
                task_id=task_id,
                note=f"Hoàn thành: {title}",
            )
            celebrate = FLOW_CELEBRATIONS[task_id % len(FLOW_CELEBRATIONS)].format(
                title=title, addr=addr["full_address"]
            )
            self._record_discipline(today_str, "task_done", title=title, message=celebrate, task_id=task_id)
            result["message"] = celebrate
            result["celebration"] = celebrate
            result["actual_log"] = logged

        elif dec == "partial":
            done_mins = int(completed_minutes) if completed_minutes is not None else max(15, ((dur // 2 + 14) // 15) * 15)
            done_mins = max(15, min(dur, done_mins))
            logged = self._insert_actual_log(
                log_date=today_str,
                start_min=t_start,
                end_min=min(1440, t_start + done_mins),
                category=t_cat,
                source="task_partial",
                task_id=task_id,
                note=f"Làm một phần ({done_mins}p): {title}",
            )
            remaining = max(15, dur - done_mins)
            pushed_slot = None
            if task.get("start_time"):
                # Push remaining portion into next free slot later today
                tl = scheduler_svc.build_daily_timeline(target_date_str=today_str, now_dt=now)
                busy = [
                    {"start_min": b["start_min"], "end_min": b["end_min"], "status": b.get("status", "pending")}
                    for b in tl.get("timeline", [])
                    if b.get("item_id") != task_id and b.get("item_type") != "free_optimized"
                ]
                search_from = ((max(t_start + done_mins, now_min) + 14) // 15) * 15
                free_slots = scheduler_svc.compute_free_slots(busy, day_start_min=min(1410, search_from), day_end_min=1425, min_slot_minutes=15)
                chosen = next((fs for fs, fe in free_slots if fe - fs >= remaining), free_slots[0][0] if free_slots else None)
                if chosen is not None:
                    ne = min(1440, chosen + remaining)
                    ns_s = minutes_to_time(chosen)
                    ne_s = "23:59" if ne >= 1440 else minutes_to_time(ne)
                    scheduler_svc.update_item(
                        task_id,
                        {"start_time": ns_s, "end_time": ne_s, "duration_minutes": remaining},
                        allow_routine_override=True,
                        auto_resolve_conflicts=False,
                    )
                    pushed_slot = {"start_time": ns_s, "end_time": ne_s, "remaining_minutes": remaining}
            else:
                scheduler_svc.update_item(task_id, {"duration_minutes": remaining}, allow_routine_override=True, auto_resolve_conflicts=False)

            msg = f"Đã ghi nhận {done_mins}p thực làm cho «{title}». Phần còn lại (~{remaining}p) đã giữ lại để {addr['full_address']} làm tiếp."
            if pushed_slot:
                msg = f"Đã ghi nhận {done_mins}p thực làm cho «{title}», phần còn lại ({remaining}p) đã tự dời sang {pushed_slot['start_time']}–{pushed_slot['end_time']}."
            self._record_discipline(today_str, "task_partial", title=title, message=msg, task_id=task_id)
            result["message"] = msg
            result["completed_minutes"] = done_mins
            result["remaining_minutes"] = remaining
            result["pushed_slot"] = pushed_slot
            result["actual_log"] = logged

        else:  # not_done -> +1 laziness & ask to push to tomorrow
            nudge = LAZY_NUDGES[task_id % len(LAZY_NUDGES)].format(
                title=title, addr=addr["full_address"]
            )
            disc = self._record_discipline(today_str, "laziness", title=title, message=nudge, task_id=task_id)
            result["message"] = nudge
            result["laziness_added"] = 1
            result["discipline_event"] = disc
            result["ask_push_tomorrow"] = not move_to_tomorrow
            result["follow_up_question"] = f"Đẩy vào hôm sau nhé {addr['full_address']}?"
            if move_to_tomorrow:
                next_day = (date.fromisoformat(today_str) + timedelta(days=1)).isoformat()
                scheduler_svc.update_item(
                    task_id,
                    {"target_date": next_day},
                    allow_routine_override=True,
                    auto_resolve_conflicts=False,
                )
                result["moved_to_date"] = next_day
                result["message"] = f"{nudge} Đã đẩy «{title}» sang ngày mai ({next_day[8:10]}/{next_day[5:7]})."

        self._save_state(st)
        journal_svc = self.ctx.get_service("journal")
        result["analytics"] = journal_svc.compute_daily_time_analytics(today_str, now_dt=now) if journal_svc else None
        return result

    def push_task_to_tomorrow(self, task_id: int) -> dict[str, Any]:
        """Move an unfinished task to tomorrow when user clicks Ôkê on 'Đẩy vào hôm sau nhé anh?'."""
        scheduler_svc = self.ctx.get_service("scheduler")
        if not scheduler_svc:
            raise RuntimeError("Scheduler chưa sẵn sàng.")
        task = scheduler_svc.get_item(task_id)
        if not task:
            raise ValueError("Không tìm thấy công việc.")
        old_date = task["target_date"]
        next_day = (date.fromisoformat(old_date) + timedelta(days=1)).isoformat()
        updated = scheduler_svc.update_item(
            task_id,
            {"target_date": next_day},
            allow_routine_override=True,
            auto_resolve_conflicts=False,
        )
        return {
            "ok": True,
            "task_id": task_id,
            "old_date": old_date,
            "new_date": next_day,
            "item": updated,
            "message": f"Đã đẩy «{task['title']}» sang ngày {next_day[8:10]}/{next_day[5:7]}.",
        }

    # ==================== 5. SUMMARY REMINDERS (MAX 2 EVENING >= 21:00, MAX 2 NEXT MORNING) ====================
    def check_summary_reminder(self, now_dt: datetime | None = None, consume: bool = True) -> dict[str, Any] | None:
        """Return evening (>=21:00) or next-morning summary reminder (max 2x each; auto-off once summarized)."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        yesterday_str = (now.date() - timedelta(days=1)).isoformat()

        with self.ctx.db.session() as conn:
            has_today_sum = (
                conn.execute("SELECT 1 FROM daily_summaries WHERE summary_date = ?", (today_str,)).fetchone()
                is not None
            )
            has_yday_sum = (
                conn.execute("SELECT 1 FROM daily_summaries WHERE summary_date = ?", (yesterday_str,)).fetchone()
                is not None
            )

        st = self._load_state()
        rem_counts = dict(st.get("summary_reminds") or {})

        # 1. After 21:00: remind about today's summary (max 2 times; off once done)
        if now.hour >= 21:
            if has_today_sum:
                return None
            key = f"evening:{today_str}"
            cnt = int(rem_counts.get(key) or 0)
            if cnt >= 2:
                return None
            if consume:
                rem_counts[key] = cnt + 1
                st["summary_reminds"] = rem_counts
                self._save_state(st)
            addr = self._addr()
            return {
                "type": "summary_reminder",
                "slot": "evening",
                "target_date": today_str,
                "reminder_number": cnt + 1,
                "max_reminders": 2,
                "message": f"{addr['full_address_cap']} ơi vào tổng kết ngày đi",
            }

        # 2. Morning / daytime (<21:00): if yesterday forgot summary -> remind max 2 times; off once done
        if not has_yday_sum:
            key = f"morning:{yesterday_str}"
            cnt = int(rem_counts.get(key) or 0)
            if cnt >= 2:
                return None
            if consume:
                rem_counts[key] = cnt + 1
                st["summary_reminds"] = rem_counts
                self._save_state(st)
            addr = self._addr()
            return {
                "type": "summary_reminder",
                "slot": "morning",
                "target_date": yesterday_str,
                "reminder_number": cnt + 1,
                "max_reminders": 2,
                "message": f"{addr['full_address_cap']} ơi hôm qua chưa tổng kết kìa",
            }
        return None

    # ==================== 5B. END-OF-DAY EXPENSE REMINDER (21:00 & 22:00, MAX 2X, AUTO-STOP ON REPLY) ====================
    def _has_expense_transactions_for_date(self, target_date: str) -> bool:
        """Return True if Finance tab already has at least one spending transaction recorded for target_date."""
        d_str = str(target_date or "")[:10]
        if not d_str:
            return False
        with self.ctx.db.session() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM finance_transactions
                WHERE tx_date = ?
                  AND tx_type IN ('expense_consumption', 'expense_liability', 'expense_asset')
                LIMIT 1
                """,
                (d_str,),
            ).fetchone()
            return row is not None

    def is_expense_checkin_confirmed(self, target_date: str | None = None, now_dt: datetime | None = None) -> bool:
        now = now_dt or datetime.now()
        d_str = (target_date or now.strftime("%Y-%m-%d"))[:10]
        st = self._load_state()
        answered = dict(st.get("expense_checkin_answered") or {})
        return bool(answered.get(d_str)) or self._has_expense_transactions_for_date(d_str)

    def check_evening_expense_reminder(
        self,
        now_dt: datetime | None = None,
        consume: bool = True,
        channel: str = "toast",
    ) -> dict[str, Any] | None:
        """Ask at most 2 times (at 21:00 and 22:00) if today's expenses have not been recorded or confirmed; stop immediately once answered or expense exists."""
        now = now_dt or datetime.now()
        if now.hour not in (21, 22):
            return None

        today_str = now.strftime("%Y-%m-%d")
        if self._has_expense_transactions_for_date(today_str):
            return None

        st = self._load_state()
        answered = dict(st.get("expense_checkin_answered") or {})
        if answered.get(today_str):
            return None

        slot = "21:00" if now.hour == 21 else "22:00"
        state_key = "expense_inapp_slots" if channel == "in_app" else "expense_toast_slots"
        slots_by_day = dict(st.get(state_key) or {})
        sent_slots = list(slots_by_day.get(today_str) or [])
        if slot in sent_slots or len(sent_slots) >= 2:
            return None

        rem_num = len(sent_slots) + 1
        if consume:
            sent_slots.append(slot)
            slots_by_day[today_str] = sent_slots[:2]
            # Keep only recent 14 days of slot tracking metadata
            if len(slots_by_day) > 14:
                for k in sorted(slots_by_day.keys())[:-14]:
                    slots_by_day.pop(k, None)
            st[state_key] = slots_by_day
            self._save_state(st)

        addr = self._addr()
        return {
            "type": "expense_checkin",
            "slot": slot,
            "target_date": today_str,
            "reminder_number": rem_num,
            "max_reminders": 2,
            "title": "Ghi nhận chi tiêu cuối ngày",
            "message": f"{addr['full_address_cap']} hôm nay đã chi tiêu những gì rồi?",
            "placeholder": "VD: ăn trưa 45k tiền mặt, gửi xe 5k",
            "already_entered_label": f"{addr['pronoun_cap']} nhập rồi em ạ",
        }

    def respond_expense_checkin(
        self,
        *,
        decision: str = "submit",
        text: str = "",
        target_date: str | None = None,
        channel: str = "in_app",
        now_dt: datetime | None = None,
        gemini_transport: Any = None,
    ) -> dict[str, Any]:
        """Process direct text reply or 'no_spend' from Windows Toast / In-App card, split into 3 buckets, and stop reminders."""
        from modules.capture.gemini_client import GeminiConfigStore
        from modules.finance.parser import parse_finance_with_ai_or_rules

        now = now_dt or datetime.now()
        d_str = (target_date or now.strftime("%Y-%m-%d"))[:10]
        dec = (decision or "submit").strip().lower()
        clean_text = (text or "").strip()

        no_spend_phrases = {"0", "0k", "0đ", "0d", "khong", "không", "không chi", "khong chi", "hôm nay không chi", "chưa chi", "ko", "ko chi"}
        already_phrases = {"nhập rồi", "nhap roi", "đã nhập", "da nhap"}
        if dec in ("already_entered", "already", "done") or clean_text.lower() in already_phrases:
            st = self._load_state()
            answered = dict(st.get("expense_checkin_answered") or {})
            answered[d_str] = {
                "decision": "already_entered",
                "channel": channel,
                "saved_count": 0,
                "answered_at": now.isoformat(timespec="seconds"),
            }
            if len(answered) > 30:
                for k in sorted(answered.keys())[:-30]:
                    answered.pop(k, None)
            st["expense_checkin_answered"] = answered
            self._save_state(st)
            addr = self._addr()
            return {
                "ok": True,
                "confirmed": True,
                "decision": "already_entered",
                "target_date": d_str,
                "saved_count": 0,
                "total_amount": 0.0,
                "transactions": [],
                "status_message": f"Dạ vâng, em đã chốt xong chi tiêu hôm nay của {addr['full_address']} và tắt nhắc trong ngày.",
            }

        if dec in ("no_spend", "none", "zero") or clean_text.lower() in no_spend_phrases:
            st = self._load_state()
            answered = dict(st.get("expense_checkin_answered") or {})
            answered[d_str] = {
                "decision": "no_spend",
                "channel": channel,
                "saved_count": 0,
                "answered_at": now.isoformat(timespec="seconds"),
            }
            if len(answered) > 30:
                for k in sorted(answered.keys())[:-30]:
                    answered.pop(k, None)
            st["expense_checkin_answered"] = answered
            self._save_state(st)
            return {
                "ok": True,
                "confirmed": True,
                "decision": "no_spend",
                "target_date": d_str,
                "saved_count": 0,
                "total_amount": 0.0,
                "transactions": [],
                "status_message": "Đã ghi nhận hôm nay không phát sinh chi tiêu.",
            }

        if not clean_text:
            return {
                "ok": False,
                "confirmed": False,
                "decision": "submit",
                "target_date": d_str,
                "saved_count": 0,
                "total_amount": 0.0,
                "transactions": [],
                "status_message": "Chưa có nội dung chi tiêu. Hãy nhập ví dụ «ăn trưa 45k tiền mặt, gửi xe 5k» hoặc chọn «Hôm nay không chi».",
            }

        finance_svc = self.ctx.get_service("finance")
        if finance_svc is None:
            raise RuntimeError("Module Tài chính chưa sẵn sàng.")

        accounts = finance_svc.list_accounts()
        cfg_store = GeminiConfigStore(self.ctx.config.gemini_secret_path)
        parsed = parse_finance_with_ai_or_rules(
            clean_text,
            accounts=accounts,
            default_date=d_str,
            gemini_config_store=cfg_store,
            transport=gemini_transport,
        )
        items = parsed.get("finance_items") or []
        if not items:
            return {
                "ok": False,
                "confirmed": False,
                "decision": "submit",
                "target_date": d_str,
                "saved_count": 0,
                "total_amount": 0.0,
                "transactions": [],
                "status_message": f"Chưa nhận diện được số tiền từ «{clean_text[:80]}». Hãy ghi kèm số tiền (vd: ăn trưa 45k, gửi xe 5k).",
            }

        saved_txs: list[dict[str, Any]] = []
        total_amt = 0.0
        src_tag = "toast_expense" if channel == "toast" else "proactive_expense"
        for it in items:
            amt = float(it.get("amount") or 0.0)
            if amt <= 0:
                continue
            res_tx = finance_svc.create_transaction(
                tx_type=str(it.get("tx_type") or "expense_consumption"),
                amount=amt,
                account_id=it.get("account_id"),
                target_account_id=it.get("target_account_id"),
                counterparty=str(it.get("counterparty") or ""),
                description=str(it.get("description") or clean_text)[:240],
                tx_date=str(it.get("tx_date") or d_str)[:10],
                source=src_tag,
                prevent_duplicate=True,
            )
            tx_obj = res_tx.get("transaction")
            if tx_obj:
                saved_txs.append(tx_obj)
                total_amt += amt

        st = self._load_state()
        answered = dict(st.get("expense_checkin_answered") or {})
        answered[d_str] = {
            "decision": "submit",
            "channel": channel,
            "saved_count": len(saved_txs),
            "total_amount": round(total_amt, 2),
            "answered_at": now.isoformat(timespec="seconds"),
        }
        if len(answered) > 30:
            for k in sorted(answered.keys())[:-30]:
                answered.pop(k, None)
        st["expense_checkin_answered"] = answered
        self._save_state(st)

        fmt_total = f"{int(round(total_amt)):,}".replace(",", ".") + "đ"
        return {
            "ok": True,
            "confirmed": True,
            "decision": "submit",
            "target_date": d_str,
            "engine": parsed.get("engine", "local_rules"),
            "saved_count": len(saved_txs),
            "total_amount": round(total_amt, 2),
            "transactions": saved_txs,
            "status_message": f"Đã lưu {len(saved_txs)} giao dịch ({fmt_total}) vào Tab Tài chính.",
        }

    # ==================== 6. COMPACT MOOD / EMOTION TRACKING ====================
    def get_mood_catalog(self) -> dict[str, Any]:
        """Return the 5 mood groups (29 Vietnamese nuanced words) and 4 intensities."""
        return {
            "groups": [
                {"key": g["key"], "label": g["label"], "words": list(g["words"])}
                for g in MOOD_GROUPS
            ],
            "intensities": list(MOOD_INTENSITIES),
        }

    def record_mood(
        self,
        mood_label: str = "",
        note: str = "",
        score: int | None = None,
        words: list[str] | None = None,
        intensity: str = "",
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Analyze and store a nuanced 1-or-2-word + intensity or brief emotion check-in in compact SQLite form."""
        now = now_dt or datetime.now()
        d_str = now.strftime("%Y-%m-%d")
        t_str = now.strftime("%H:%M")
        parsed = format_mood_expression(
            words=words,
            intensity=intensity,
            mood_label=mood_label,
            note=note,
            score=score,
        )
        m_key = parsed["mood_label"]
        m_score = int(parsed["score"])
        vi_lbl = parsed["phrase"]
        eff_words = parsed["words"]
        eff_groups = parsed["groups"]
        eff_int = parsed["intensity"]

        if parsed["is_nuanced"]:
            compact_md = f"- **{t_str}** {vi_lbl} ({eff_int})"
        else:
            clean_note = compact_markdown(note or "", max_len=160)
            compact_md = f"- **{t_str} [{vi_lbl}]:** {clean_note}" if clean_note else f"- **{t_str} [{vi_lbl}]**"

        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO mood_entries(
                    entry_date, entry_time, mood_label, score, compact_note,
                    mood_words, mood_groups, intensity, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    d_str,
                    t_str,
                    m_key,
                    max(1, min(5, m_score)),
                    compact_md,
                    "|".join(eff_words),
                    ",".join(eff_groups),
                    eff_int,
                    utc_now_iso(),
                ),
            )
            row = conn.execute("SELECT * FROM mood_entries WHERE id = ?", (cur.lastrowid,)).fetchone()
        st = self._load_state()
        st["pings_since_mood"] = 0
        self._save_state(st)
        return {
            "ok": True,
            "entry": dict(row),
            "label_vi": vi_lbl,
            "phrase": vi_lbl,
            "words": eff_words,
            "groups": eff_groups,
            "intensity": eff_int,
        }

    def list_moods(self, start_date: str | None = None, end_date: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            if start_date and end_date:
                rows = conn.execute(
                    "SELECT * FROM mood_entries WHERE entry_date BETWEEN ? AND ? ORDER BY entry_date DESC, entry_time ASC LIMIT ?",
                    (start_date, end_date, limit),
                ).fetchall()
            elif start_date:
                rows = conn.execute(
                    "SELECT * FROM mood_entries WHERE entry_date = ? ORDER BY entry_time ASC LIMIT ?",
                    (start_date, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM mood_entries ORDER BY entry_date DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return self.ctx.db.rows_to_dicts(rows)

    # ==================== 6B. CAUSAL THINKING: TOMORROW WAKE ANCHOR & 4-TIER SLEEP WARNINGS ====================
    def _get_sleep_causal_prefs(self) -> dict[str, Any]:
        all_p = self._get_all_prefs()
        sc = dict(all_p.get("sleep_causal") or {})
        return {
            "prep_minutes": max(0, min(120, int(sc.get("prep_minutes", 15)))),
            "commute_minutes": max(0, min(180, int(sc.get("commute_minutes", 25)))),
            "target_sleep_hours": round(max(4.0, min(12.0, float(sc.get("target_sleep_hours", 8.0)))), 1),
            "default_wake_time": str((all_p.get("model_888") or {}).get("sleep_end") or "08:00"),
        }

    def compute_tomorrow_wake_anchor(self, now_dt: datetime | None = None) -> dict[str, Any]:
        """Find tomorrow's earliest non-sleep morning event, subtract prep + commute buffer,
        and return the Wake Anchor + recommended 8h bedtime + remaining sleep hours."""
        now = now_dt or datetime.now()
        wake_date = now.date() + timedelta(days=1) if now.hour >= 5 else now.date()
        wake_date_str = wake_date.isoformat()
        sc = self._get_sleep_causal_prefs()
        prep_m = sc["prep_minutes"]
        commute_m = sc["commute_minutes"]
        target_sleep_h = sc["target_sleep_hours"]

        candidates: list[tuple[int, str, bool]] = []
        with self.ctx.db.session() as conn:
            sched_rows = conn.execute(
                """
                SELECT id, title, start_time, item_type, time_category, goal_id, source, location
                FROM schedule_items
                WHERE target_date = ? AND status != 'cancelled' AND start_time IS NOT NULL AND start_time != ''
                """,
                (wake_date_str,),
            ).fetchall()
            for r in sched_rows:
                if is_elearning_event(r["title"], r["location"] or "", r["item_type"] or ""):
                    continue
                sm = time_to_minutes(r["start_time"])
                if not (240 <= sm <= 780):
                    continue
                grp = classify_time_group(
                    r["title"],
                    r["item_type"] or "task",
                    explicit_category=r["time_category"] or "",
                    goal_id=r["goal_id"],
                    source=r["source"] or "",
                )
                needs_c = _event_needs_commute(r["title"], r["item_type"] or "task", r["location"] or "")
                if grp == "sleep" and not needs_c:
                    continue
                candidates.append((sm, r["title"], needs_c))

            routines = conn.execute("SELECT * FROM fixed_routines WHERE is_active = 1").fetchall()
            ov_rows = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ?",
                (wake_date_str,),
            ).fetchall()
            overrides = {row["routine_key"]: dict(row) for row in ov_rows}
            for rt in routines:
                if not routine_applies_to_date(rt["days_of_week"] or "daily", wake_date_str):
                    continue
                rk = f"routine-{rt['id']}"
                ov = overrides.get(rk)
                st_str = ov["start_time"] if ov else rt["start_time"]
                raw_title = ov["title"] if ov else rt["title"]
                cat_exp = ov.get("category", "") if ov else (rt["category"] or "")
                clean_title = strip_stale_time_range(raw_title)
                if not st_str or "tổng kết" in clean_title.lower():
                    continue
                sm = time_to_minutes(st_str)
                if not (240 <= sm <= 780):
                    continue
                needs_c = _event_needs_commute(clean_title, "fixed_routine")
                grp = classify_time_group(clean_title, "fixed_routine", explicit_category=cat_exp)
                if grp == "sleep" and not needs_c:
                    continue
                if re.search(r"\b(ngủ|sleep)\b", clean_title, re.I) and not needs_c:
                    continue
                candidates.append((sm, clean_title, needs_c))

        if candidates:
            candidates.sort(key=lambda x: x[0])
            earliest_start_min, earliest_title, needs_commute = candidates[0]
            buffer_min = prep_m + (commute_m if needs_commute else 0)
            wake_anchor_min = max(240, _snap_5_floor(earliest_start_min - buffer_min))
            earliest_start_str = minutes_to_time(earliest_start_min)
            source = "tomorrow_schedule"
        else:
            earliest_title = None
            earliest_start_str = None
            needs_commute = False
            wake_anchor_min = _snap_5_floor(time_to_minutes(sc["default_wake_time"]))
            source = "default_wake"

        wake_str = minutes_to_time(wake_anchor_min)
        target_sleep_mins = int(round(target_sleep_h * 60))
        bedtime_min = (wake_anchor_min - target_sleep_mins) % 1440
        bedtime_str = minutes_to_time(bedtime_min)

        wake_dt = datetime.combine(wake_date, datetime.min.time()) + timedelta(minutes=wake_anchor_min)
        remaining_hours = round((wake_dt - now).total_seconds() / 3600.0, 2)
        target_h_lbl = int(target_sleep_h) if float(target_sleep_h).is_integer() else target_sleep_h
        if earliest_title:
            commute_note = f" + {commute_m}p đi" if needs_commute else ""
            summary_text = (
                f"Neo dậy mai: {wake_str} (trước {earliest_start_str} «{earliest_title}», trừ {prep_m}p CB{commute_note}) "
                f"→ ngủ trước {bedtime_str} để đủ {target_h_lbl}h"
            )
        else:
            summary_text = f"Neo dậy mai: {wake_str} (mặc định) → ngủ trước {bedtime_str} để đủ {target_h_lbl}h"

        return {
            "wake_date": wake_date_str,
            "wake_anchor_time": wake_str,
            "wake_anchor_min": wake_anchor_min,
            "recommended_bedtime_8h": bedtime_str,
            "earliest_event_title": earliest_title,
            "earliest_start_time": earliest_start_str,
            "needs_commute": needs_commute,
            "prep_minutes": prep_m,
            "commute_minutes": commute_m,
            "target_sleep_hours": target_sleep_h,
            "remaining_sleep_hours": remaining_hours,
            "source": source,
            "summary_text": summary_text,
        }

    def check_causal_sleep_warning(
        self,
        now_dt: datetime | None = None,
        consume: bool = True,
    ) -> dict[str, Any] | None:
        """Evaluate 4-tier causal evening/night sleep warnings tied to tomorrow's wake anchor.
        Fires at most ONCE per tier per night when PC is active."""
        now = now_dt or datetime.now()
        if not (now.hour >= 19 or now.hour < 5):
            return None

        anchor = self.compute_tomorrow_wake_anchor(now_dt=now)
        rem = float(anchor["remaining_sleep_hours"])
        if not (0.5 <= rem <= 8.5):
            return None

        addr = self._addr()
        wake_hhmm = anchor["wake_anchor_time"]
        if rem >= 8.0:
            tier = 1
            tier_key = "tier_1"
            severity = "good"
            headline = f"Ngủ lúc này đủ 8 tiếng — ngon luôn {addr['full_address']}!"
        elif rem >= 7.0:
            tier = 2
            tier_key = "tier_2"
            severity = "ok"
            headline = f"Còn khoảng 7 tiếng — vẫn coi là ok đấy, tắt máy đi ngủ thôi {addr['full_address']}."
        elif rem >= 6.0:
            tier = 3
            tier_key = "tier_3"
            severity = "warn"
            headline = f"Còn khoảng 6 tiếng — không ổn rồi nha {addr['full_address']}, mai dậy lúc {wake_hhmm} đấy!"
        else:
            tier = 4
            tier_key = "tier_4"
            severity = "critical"
            headline = f"Còn có ~5 tiếng — báo động đỏ rồi {addr['full_address']}, ngủ ngay và mai nhớ ngủ bù liền cho em!"

        night_key = f"{anchor['wake_date']}:{tier_key}"
        st = self._load_state()
        sent_list = list(st.get("sleep_warnings_sent") or [])
        if night_key in sent_list:
            return None

        if consume:
            sent_list.append(night_key)
            st["sleep_warnings_sent"] = sent_list[-40:]
            if tier == 4:
                ssr = dict(st.get("short_sleep_records") or {})
                ssr[anchor["wake_date"]] = {
                    "hours": round(rem, 2),
                    "minutes": int(round(rem * 60)),
                    "source": "red_warning",
                    "detected_at": now.isoformat(timespec="seconds"),
                }
                st["short_sleep_records"] = ssr
            self._save_state(st)

        if anchor.get("earliest_event_title"):
            reason = f"Mai {anchor['earliest_start_time']} có «{anchor['earliest_event_title']}», cần dậy lúc {wake_hhmm}."
        else:
            reason = f"Mai cần dậy lúc {wake_hhmm}."

        return {
            "type": "sleep_warning",
            "tier": tier,
            "tier_key": tier_key,
            "severity": severity,
            "night_key": night_key,
            "remaining_sleep_hours": rem,
            "wake_anchor": anchor,
            "title": f"Cảnh báo giấc ngủ (Mức {tier}/4)",
            "message": f"{reason} {headline}",
        }

    # ==================== 6B. CAUSAL MIDDAY NAP RECOVERY & SHUTDOWN SLEEP ====================
    def find_midday_nap_slot(
        self,
        target_date: str,
        duration_minutes: int = 45,
        min_start_min: int | None = None,
    ) -> dict[str, Any] | None:
        """Find a free 5m-snapped midday slot on target_date (preferring 11:30-14:00, fallback 11:00-15:30)."""
        dur = max(15, min(120, int(duration_minutes or 45)))
        target_d = date.fromisoformat(target_date)
        busy: list[tuple[int, int]] = []
        with self.ctx.db.session() as conn:
            sched_rows = conn.execute(
                """
                SELECT start_time, end_time, duration_minutes, item_type
                FROM schedule_items
                WHERE target_date = ? AND status != 'cancelled' AND start_time IS NOT NULL AND start_time != ''
                """,
                (target_date,),
            ).fetchall()
            for r in sched_rows:
                if r["item_type"] == "free_optimized":
                    continue
                s = time_to_minutes(r["start_time"])
                e = time_to_minutes(r["end_time"]) if r["end_time"] else min(1440, s + max(5, int(r["duration_minutes"] or 60)))
                if e > s:
                    busy.append((s, e))

            routines = conn.execute("SELECT * FROM fixed_routines WHERE is_active = 1").fetchall()
            ov_rows = conn.execute(
                "SELECT * FROM daily_routine_overrides WHERE override_date = ?",
                (target_date,),
            ).fetchall()
            overrides = {row["routine_key"]: dict(row) for row in ov_rows}
            for rt in routines:
                if not routine_applies_to_date(rt["days_of_week"] or "daily", target_d):
                    continue
                rk = f"routine-{rt['id']}"
                ov = overrides.get(rk)
                st_str = ov["start_time"] if ov else rt["start_time"]
                et_str = ov["end_time"] if ov else rt["end_time"]
                s = time_to_minutes(st_str)
                e = time_to_minutes(et_str)
                if e > s:
                    busy.append((s, e))

            actual_rows = conn.execute(
                "SELECT start_min, end_min FROM actual_time_logs WHERE log_date = ?",
                (target_date,),
            ).fetchall()
            for al in actual_rows:
                as_m, ae_m = int(al["start_min"]), int(al["end_min"])
                if ae_m > as_m:
                    busy.append((as_m, ae_m))

        # Merge busy intervals
        busy.sort()
        merged: list[tuple[int, int]] = []
        for s, e in busy:
            if not merged or s > merged[-1][1]:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        def _search_window(w_start: int, w_end: int) -> dict[str, Any] | None:
            eff_start = w_start
            if min_start_min is not None:
                eff_start = max(w_start, _snap_5_ceil(int(min_start_min), min_val=0))
            if eff_start + dur > w_end:
                return None
            cur = eff_start
            for bs, be in merged:
                if be <= cur:
                    continue
                if bs >= w_end:
                    break
                if bs - cur >= dur:
                    cand_s = ((cur + 4) // 5) * 5
                    if cand_s + dur <= bs and cand_s + dur <= w_end:
                        return {
                            "start_min": cand_s,
                            "end_min": cand_s + dur,
                            "start_time": minutes_to_time(cand_s),
                            "end_time": minutes_to_time(cand_s + dur),
                            "duration_minutes": dur,
                        }
                cur = max(cur, be)
            cand_s = ((cur + 4) // 5) * 5
            if cand_s + dur <= w_end:
                return {
                    "start_min": cand_s,
                    "end_min": cand_s + dur,
                    "start_time": minutes_to_time(cand_s),
                    "end_time": minutes_to_time(cand_s + dur),
                    "duration_minutes": dur,
                }
            return None

        # Priority 11:30 - 14:00 (690..840), fallback 11:00 - 15:30 (660..930)
        slot = _search_window(690, 840)
        if slot:
            return {**slot, "in_priority_window": True}
        slot_fb = _search_window(660, 930)
        if slot_fb:
            return {**slot_fb, "in_priority_window": False}
        return None

    def check_nap_recovery_suggestion(self, now_dt: datetime | None = None) -> dict[str, Any] | None:
        """If last night's sleep was <= 5h (red warning or night shutdown), suggest a midday recovery nap (30/45/60p)."""
        now = now_dt or datetime.now()
        now_min = now.hour * 60 + now.minute
        if not (360 <= now_min <= 870):  # 06:00 .. 14:30
            return None

        today_str = now.strftime("%Y-%m-%d")
        st = self._load_state()
        if today_str in list(st.get("nap_suggestions_handled") or []):
            return None

        rec = (st.get("short_sleep_records") or {}).get(today_str)
        src = None
        sleep_h = None
        if rec:
            src = str(rec.get("source") or "red_warning")
            sleep_h = float(rec.get("hours") or 0)
            if src != "red_warning" and sleep_h > 5.0:
                return None
            if src == "red_warning" and sleep_h > 6.0:
                return None
        else:
            # Evaluate continuous overnight sleep (D-1 late tail + D morning/day, excluding D late tail)
            journal_svc = self.ctx.get_service("journal") if self.ctx else None
            tot_m = 0
            if journal_svc is not None and hasattr(journal_svc, "compute_overnight_sleep_minutes"):
                ov_actual = journal_svc.compute_overnight_sleep_minutes(today_str, actual_only=True)
                tot_m = int(ov_actual.get("night_sleep_minutes") or ov_actual.get("total_minutes") or 0)
                if tot_m <= 0:
                    prev_day_str = (now.date() - timedelta(days=1)).isoformat()
                    with self.ctx.db.session() as conn:
                        has_explicit = bool(
                            conn.execute("SELECT 1 FROM daily_morning_logs WHERE log_date = ?", (today_str,)).fetchone()
                            or conn.execute(
                                "SELECT 1 FROM daily_routine_overrides WHERE (override_date = ? AND routine_key LIKE 'sleep-%') OR (override_date = ? AND routine_key LIKE 'sleep-overnight%')",
                                (today_str, prev_day_str),
                            ).fetchone()
                        )
                    if has_explicit:
                        ov_planned = journal_svc.compute_overnight_sleep_minutes(today_str, actual_only=False)
                        tot_m = int(ov_planned.get("night_sleep_minutes") or ov_planned.get("total_minutes") or 0)
            else:
                prev_day_str = (now.date() - timedelta(days=1)).isoformat()
                with self.ctx.db.session() as conn:
                    prev_rows = conn.execute(
                        "SELECT start_min, end_min FROM actual_time_logs WHERE log_date = ? AND category = 'sleep' AND end_min >= 1435 AND start_min >= 1080",
                        (prev_day_str,),
                    ).fetchall()
                    rows = conn.execute(
                        "SELECT start_min, end_min FROM actual_time_logs WHERE log_date = ? AND category = 'sleep' AND start_min < 660",
                        (today_str,),
                    ).fetchall()
                tot_m = sum(max(0, int(r["end_min"]) - int(r["start_min"])) for r in prev_rows) + sum(
                    max(0, int(r["end_min"]) - int(r["start_min"])) for r in rows
                )
            if not (0 < tot_m <= 300):
                return None
            src = "overnight_actual"
            sleep_h = round(tot_m / 60.0, 2)

        min_s = now_min if now_min > 690 else None
        options: list[dict[str, Any]] = []
        for dur in (30, 45, 60):
            slot = self.find_midday_nap_slot(today_str, duration_minutes=dur, min_start_min=min_s)
            if slot:
                options.append(slot)
        if not options:
            return None

        default_opt = next((o for o in options if o["duration_minutes"] == 45), options[0])
        h_lbl = f"{sleep_h:.1f}h" if sleep_h is not None else "≤ 5h"
        addr = self._addr()
        return {
            "type": "nap_suggestion",
            "date": today_str,
            "source": src,
            "last_night_sleep_hours": sleep_h,
            "default_duration": default_opt["duration_minutes"],
            "default_slot": default_opt,
            "options": options,
            "title": "Đề xuất Ngủ bù trưa",
            "message": (
                f"Đêm qua ngủ chỉ ~{h_lbl} (≤ 5 tiếng). Trưa nay {addr['full_address']} trống khung "
                f"{default_opt['start_time']}–{default_opt['end_time']}, chèn Ngủ bù {default_opt['duration_minutes']}p nhé?"
            ),
        }

    def respond_nap_suggestion(
        self,
        action: str,
        duration_minutes: int = 45,
        start_time: str | None = None,
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Accept ('accept' / Ôkê) or dismiss ('dismiss' / Vứt) the causal midday nap recovery card."""
        now = now_dt or datetime.now()
        d_str = target_date or now.strftime("%Y-%m-%d")
        act = (action or "").strip().lower()

        st = self._load_state()
        handled = list(st.get("nap_suggestions_handled") or [])
        if d_str not in handled:
            handled.append(d_str)
        st["nap_suggestions_handled"] = handled[-20:]

        if act in ("dismiss", "reject", "vut"):
            self._save_state(st)
            return {"ok": True, "dismissed": True, "date": d_str}

        dur = int(duration_minutes or 45)
        if dur not in (30, 45, 60):
            dur = 45
        if start_time:
            s_m = _snap_5_round(time_to_minutes(start_time))
            e_m = min(1440, s_m + dur)
        else:
            now_min = now.hour * 60 + now.minute
            slot = self.find_midday_nap_slot(d_str, duration_minutes=dur, min_start_min=now_min if now_min > 690 else None)
            if not slot:
                raise ValueError("Không còn khoảng trống buổi trưa phù hợp để chèn Ngủ bù.")
            s_m = int(slot["start_min"])
            e_m = int(slot["end_min"])

        before_actual = self._snapshot_day_actuals(d_str)
        before_sched = self._snapshot_day_schedule(d_str)
        log = self._upsert_or_merge_actual_log(
            log_date=d_str,
            start_min=s_m,
            end_min=e_m,
            category="sleep",
            source="nap_recovery",
            note=f"Ngủ bù trưa ({dur}p)",
        )
        self.carve_plan_by_actual(d_str, s_m, e_m, "sleep", now_dt=now)
        undo_bundle = self._build_day_undo_bundle(d_str, before_actual, before_sched)
        st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
        self._save_state(st)

        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        return {
            "ok": True,
            "accepted": True,
            "log": log,
            "undo_bundle": undo_bundle,
            "analytics": journal_svc.compute_daily_time_analytics(d_str, now_dt=now) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=d_str, now_dt=now) if journal_svc else None,
            "timeline": scheduler_svc.build_daily_timeline(target_date_str=d_str, now_dt=now) if scheduler_svc else None,
        }

    def respond_shutdown_sleep(
        self,
        action: str,
        start_time: str | None = None,
        end_time: str | None = None,
        target_date: str | None = None,
        now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        """Confirm ('confirm' / Ôkê), adjust ('adjust' / Chỉnh lại) or dismiss a night shutdown/sleep gap."""
        now = now_dt or datetime.now()
        st = self._load_state()
        sd = st.get("pending_shutdown_sleep")
        act = (action or "").strip().lower()
        d_str = target_date or (sd.get("date") if sd else None) or now.strftime("%Y-%m-%d")

        resolved_ids = list(st.get("resolved_gap_ids") or [])
        if sd and sd.get("gap_id") and sd["gap_id"] not in resolved_ids:
            resolved_ids.append(sd["gap_id"])
        st["resolved_gap_ids"] = resolved_ids[-30:]
        st["pending_shutdown_sleep"] = None

        if act == "dismiss":
            self._save_state(st)
            return {"ok": True, "dismissed": True}

        s_str = start_time or (sd.get("start_time") if sd else "00:00")
        e_str = end_time or (sd.get("end_time") if sd else now.strftime("%H:%M"))
        s_m = _snap_5_floor(time_to_minutes(s_str))
        e_m = 1440 if e_str in ("24:00", "23:59") and time_to_minutes(e_str) >= 1439 else min(1440, _snap_5_round(time_to_minutes(e_str)))

        cross_mid = s_m >= e_m
        if not cross_mid and sd and sd.get("cross_midnight") and not start_time and not end_time:
            cross_mid = True

        before_actual = self._snapshot_day_actuals(d_str)
        before_sched = self._snapshot_day_schedule(d_str)
        logs: list[dict[str, Any]] = []

        if cross_mid:
            prev_d = (date.fromisoformat(d_str) - timedelta(days=1)).isoformat()
            total_sleep_m = max(15, (1440 - s_m) + e_m)
            if 1440 - s_m >= 5:
                logs.append(
                    self._upsert_or_merge_actual_log(
                        log_date=prev_d,
                        start_min=s_m,
                        end_min=1440,
                        category="sleep",
                        source="shutdown_sleep",
                        note=f"Ngủ qua đêm ({minutes_to_time(s_m)}–24:00)",
                    )
                )
                self.carve_plan_by_actual(prev_d, s_m, 1440, "sleep", now_dt=now)
            if e_m >= 5:
                logs.append(
                    self._upsert_or_merge_actual_log(
                        log_date=d_str,
                        start_min=0,
                        end_min=e_m,
                        category="sleep",
                        source="shutdown_sleep",
                        note=f"Ngủ thực tế qua đêm (00:00–{minutes_to_time(e_m)})",
                    )
                )
                self.carve_plan_by_actual(d_str, 0, e_m, "sleep", now_dt=now)
        else:
            if e_m <= s_m:
                e_m = min(1440, s_m + 15)
            total_sleep_m = max(5, e_m - s_m)
            logs.append(
                self._upsert_or_merge_actual_log(
                    log_date=d_str,
                    start_min=s_m,
                    end_min=e_m,
                    category="sleep",
                    source="shutdown_sleep",
                    note=f"Ngủ thực tế ({minutes_to_time(s_m)}–{'24:00' if e_m >= 1440 else minutes_to_time(e_m)})",
                )
            )
            self.carve_plan_by_actual(d_str, s_m, e_m, "sleep", now_dt=now)

        undo_bundle = self._build_day_undo_bundle(d_str, before_actual, before_sched)
        journal_svc = self.ctx.get_service("journal")
        if journal_svc is not None and hasattr(journal_svc, "compute_overnight_sleep_minutes"):
            ov_now = journal_svc.compute_overnight_sleep_minutes(d_str, actual_only=True)
            ov_night_m = int(ov_now.get("night_sleep_minutes") or 0)
            if ov_night_m > 0:
                total_sleep_m = ov_night_m
        total_h = round(total_sleep_m / 60.0, 2)
        ssr = dict(st.get("short_sleep_records") or {})
        if total_sleep_m <= 300:
            ssr[d_str] = {
                "hours": total_h,
                "minutes": total_sleep_m,
                "source": "shutdown_sleep",
                "detected_at": now.isoformat(timespec="seconds"),
            }
        elif ssr.get(d_str, {}).get("source") == "shutdown_sleep":
            ssr.pop(d_str, None)
        st["short_sleep_records"] = ssr
        st["resolved_gap_until"] = now.isoformat(timespec="seconds")
        st["last_heartbeat_at"] = now.isoformat(timespec="seconds")
        self._save_state(st)

        nap_sug = self.check_nap_recovery_suggestion(now_dt=now)
        journal_svc = self.ctx.get_service("journal")
        scheduler_svc = self.ctx.get_service("scheduler")
        return {
            "ok": True,
            "logs": logs,
            "log": logs[-1] if logs else None,
            "total_sleep_minutes": total_sleep_m,
            "total_sleep_hours": total_h,
            "nap_suggestion": nap_sug,
            "undo_bundle": undo_bundle,
            "analytics": journal_svc.compute_daily_time_analytics(d_str, now_dt=now) if journal_svc else None,
            "performance": journal_svc.compute_period_performance(scope="day", target_date=d_str, now_dt=now) if journal_svc else None,
            "timeline": scheduler_svc.build_daily_timeline(target_date_str=d_str, now_dt=now) if scheduler_svc else None,
        }

    # ==================== 7. PROACTIVE POLL & WINDOWS TOAST DISPATCH ====================
    def poll_next_prompt(
        self,
        now_dt: datetime | None = None,
        idle_seconds: float | None = None,
        client_idle_seconds: float | None = None,
        force_status: bool = False,
    ) -> dict[str, Any]:
        """Return the active bottom-left assistant prompt strictly respecting Single Source of Truth cooldowns."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        hb = self.heartbeat(now_dt=now, idle_seconds=idle_seconds, client_idle_seconds=client_idle_seconds)
        cadence = self.compute_cadence(now_dt=now)

        notifier_svc = self.ctx.get_service("notifier")
        ui_sync = notifier_svc.get_ui_sync_state() if notifier_svc else {"toast_event_seq": 0, "last_toast_event": None}
        base_resp = {
            "active": not bool(hb.get("is_idle")) and bool(cadence.get("enabled")),
            "is_idle": bool(hb.get("is_idle")),
            "should_prompt": False,
            "next_prompt_at": cadence.get("next_prompt_at"),
            "next_inapp_prompt_at": cadence.get("next_inapp_prompt_at"),
            "next_toast_prompt_at": cadence.get("next_toast_prompt_at"),
            "next_prompt_hhmm": cadence.get("next_prompt_hhmm"),
            "cadence": cadence,
            "prompt": None,
            "toast_event_seq": ui_sync["toast_event_seq"],
            "last_toast_event": ui_sync["last_toast_event"],
        }

        if hb.get("is_idle") or not cadence.get("enabled"):
            return base_resp

        st = self._load_state()
        next_prompt_dt = _parse_iso_dt(st.get("next_prompt_at") or st.get("next_inapp_prompt_at"))
        # HARD 20p WORK FLOW LOCK: once user selected "Học tập & Làm việc", strictly suppress ALL prompts before next_prompt_at
        if not force_status and next_prompt_dt is not None and now < next_prompt_dt and st.get("last_category") == "work":
            return base_resp

        # Priority 1A: Overnight Shutdown/Sleep confirmation
        if hb.get("pending_shutdown_sleep"):
            return {
                **base_resp,
                "should_prompt": True,
                "prompt": {"type": "shutdown_sleep", **hb["pending_shutdown_sleep"]},
            }

        # Priority 1: Genuinely unresolved Idle / Absence / Daytime Shutdown Gap Recovery
        if hb.get("pending_gap"):
            return {
                **base_resp,
                "should_prompt": True,
                "prompt": {"type": "idle_gap", **hb["pending_gap"]},
            }

        # Priority 1B: Causal 4-Tier Evening/Night Sleep Warning (max once per tier per night when PC active)
        if not force_status:
            sw = self.check_causal_sleep_warning(now_dt=now, consume=True)
            if sw:
                return {
                    **base_resp,
                    "should_prompt": True,
                    "prompt": sw,
                }

        # Priority 1C: Causal Midday Nap Recovery (when last night's sleep <= 5h)
        if not force_status:
            nap_sug = self.check_nap_recovery_suggestion(now_dt=now)
            if nap_sug:
                return {
                    **base_resp,
                    "should_prompt": True,
                    "prompt": nap_sug,
                }

        # Priority 1D: End-of-Day Expense Check-in (21:00 & 22:00, max 2x/day, synced with Windows Toast)
        if not force_status:
            exp_rem = self.check_evening_expense_reminder(now_dt=now, consume=True, channel="in_app")
            if exp_rem:
                return {
                    **base_resp,
                    "should_prompt": True,
                    "prompt": exp_rem,
                }

        # HARD COOLDOWN GATE: before next_prompt_at, strictly FORBID popping up another prompt unless forced!
        st = self._load_state()
        next_inapp_dt = _parse_iso_dt(st.get("next_prompt_at") or st.get("next_inapp_prompt_at"))
        if not force_status and next_inapp_dt is not None and now < next_inapp_dt:
            return base_resp

        # Priority 2: Summary Reminder (Evening >=21:00 or Morning next day, max 2x each)
        sum_rem = self.check_summary_reminder(now_dt=now, consume=False)
        if sum_rem and not force_status:
            last_rem_min = st.get("last_summary_rem_min")
            if last_rem_min is None or abs(now_min - int(last_rem_min)) >= 30:
                sum_rem = self.check_summary_reminder(now_dt=now, consume=True)
                if sum_rem:
                    st = self._load_state()
                    st["last_summary_rem_min"] = now_min
                    self._save_state(st)
                    return {**base_resp, "should_prompt": True, "prompt": sum_rem}

        # Priority 3: Due / Past-end pending task verification
        addr = self._addr()
        scheduler_svc = self.ctx.get_service("scheduler")
        asked_map = dict(st.get("asked_tasks") or {})
        if scheduler_svc and not force_status:
            pending = scheduler_svc.list_items(target_date=today_str, include_done=False)
            for it in pending:
                if str(it["id"]) in asked_map:
                    continue
                if it.get("end_time") and time_to_minutes(it["end_time"]) <= now_min:
                    return {
                        **base_resp,
                        "should_prompt": True,
                        "prompt": {
                            "type": "task_check",
                            "task_id": it["id"],
                            "title": it["title"],
                            "start_time": it.get("start_time"),
                            "end_time": it.get("end_time"),
                            "duration_minutes": int(it.get("duration_minutes") or 60),
                            "message": f"Công việc «{it['title']}» {addr['full_address']} đã làm chưa?",
                        },
                    }

        # Priority 4: Periodic brief Mood / Emotion check-in
        prefs = self._get_prefs()
        mood_every = int(prefs.get("mood_every_n_pings", 4))
        if not force_status and int(st.get("pings_since_mood") or 0) >= mood_every:
            return {
                **base_resp,
                "should_prompt": True,
                "prompt": {
                    "type": "mood_check",
                    "message": f"Lúc này {addr['full_address']} đang cảm thấy thế nào?",
                },
            }

        # Priority 5: Dynamic Flow Status Ping (never re-ask if current 5m slot is already covered in Actual logs!)
        slot_s = _snap_5_floor(now_min)
        slot_already_answered = (
            not force_status
            and not self._subtract_logged_actual_intervals(today_str, slot_s, min(1440, slot_s + 5), min_span=5)
        )
        due_status = force_status or (next_inapp_dt is None) or (now >= next_inapp_dt)
        if due_status and not slot_already_answered:
            return {
                **base_resp,
                "should_prompt": True,
                "prompt": {
                    "type": "status_check",
                    "message": f"Hiện tại {addr['full_address']} đang làm gì?",
                    "flow_mode": cadence["flow_mode"],
                    "next_interval_minutes": cadence["in_app_interval_minutes"],
                },
            }

        return base_resp

    def dispatch_windows_toast_checkin(
        self,
        now_dt: datetime | None = None,
        force: bool = False,
        idle_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Send a 3-button Windows Toast check-in strictly honoring next_toast_prompt_at (2x in-app interval)."""
        now = now_dt or datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        now_min = now.hour * 60 + now.minute
        hb = self.heartbeat(now_dt=now, idle_seconds=idle_seconds)
        cadence = self.compute_cadence(now_dt=now)

        if hb.get("is_idle") and not force:
            return {"sent": False, "reason": "idle", "cadence": cadence}

        st = self._load_state()
        next_toast_dt = _parse_iso_dt(st.get("next_prompt_at") or st.get("next_toast_prompt_at"))
        if not force and next_toast_dt is not None and now < next_toast_dt:
            return {
                "sent": False,
                "reason": "cooldown_active",
                "next_prompt_at": st.get("next_prompt_at") or st.get("next_toast_prompt_at"),
                "next_toast_prompt_at": st.get("next_toast_prompt_at"),
                "cadence": cadence,
            }

        with self.ctx.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO proactive_pings(ping_date, ping_time, ping_min, channel, response_category, responded_at, created_at)
                VALUES (?, ?, ?, 'toast', '', '', ?)
                """,
                (today_str, now.strftime("%H:%M"), now_min, utc_now_iso()),
            )
            ping_id = int(cur.lastrowid)

        addr = self._addr()
        payload = build_proactive_toast_payload(
            title=f"{addr['app_title']} hỏi thăm",
            message=f"Hiện tại {addr['full_address']} đang làm gì? Bấm trực tiếp để cập nhật ngầm vào app.",
            ping_id=ping_id,
        )

        os_sent = False
        if self.send_os_toast:
            notifier_svc = self.ctx.get_service("notifier")
            os_sent = send_windows_toast(
                title=payload["title"],
                message=payload["message"],
                app_id=self.ctx.config.app_id,
                actions=payload["buttons"],
                display_name=addr["app_title"],
                on_activated=(notifier_svc.handle_toast_activation if notifier_svc else None),
            )

        st["last_toast_date"] = today_str
        st["last_toast_min"] = now_min
        if not force or next_toast_dt is None or now >= next_toast_dt:
            next_iso = (now + timedelta(minutes=cadence["in_app_interval_minutes"])).isoformat(timespec="seconds")
            st["next_prompt_at"] = next_iso
            st["next_inapp_prompt_at"] = next_iso
            st["next_toast_prompt_at"] = next_iso
        self._save_state(st)
        return {
            "sent": True,
            "os_toast_dispatched": os_sent,
            "ping_id": ping_id,
            "payload": payload,
            "cadence": self.compute_cadence(now_dt=now),
        }

    # ==================== 8. SELF-REFLECTION PERSONAL Q&A (GROUNDED IN SQLITE) ====================
    def answer_personal_question(self, question: str, now_dt: datetime | None = None) -> dict[str, Any]:
        """Answer personal questions about tasks, mood fluctuations, laziness count & efficiency from SQLite."""
        now = now_dt or datetime.now()
        low = (question or "").lower()

        if "tuần này" in low or "tuần" in low:
            scope = "week"
            target_d = now.strftime("%Y-%m-%d")
            scope_lbl = "Tuần này"
        elif "tháng này" in low or "tháng" in low:
            scope = "month"
            target_d = now.strftime("%Y-%m-%d")
            scope_lbl = f"Tháng {now.strftime('%m')}"
        elif "hôm qua" in low:
            scope = "day"
            target_d = (now.date() - timedelta(days=1)).isoformat()
            scope_lbl = f"Hôm qua ({target_d[8:10]}/{target_d[5:7]})"
        else:
            scope = "day"
            target_d = now.strftime("%Y-%m-%d")
            scope_lbl = f"Hôm nay ({target_d[8:10]}/{target_d[5:7]})"

        journal_svc = self.ctx.get_service("journal")
        perf = (
            journal_svc.compute_period_performance(scope=scope, target_date=target_d, now_dt=now)
            if journal_svc
            else {}
        )
        start_d = perf.get("start_date", target_d)
        end_d = perf.get("end_date", target_d)

        with self.ctx.db.session() as conn:
            done_tasks = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT title, target_date, start_time, end_time, duration_minutes
                    FROM schedule_items
                    WHERE target_date BETWEEN ? AND ? AND status = 'done'
                    ORDER BY target_date DESC, COALESCE(start_time, '99:99') ASC
                    """,
                    (start_d, end_d),
                ).fetchall()
            )
            pending_tasks = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT title, target_date, start_time, end_time
                    FROM schedule_items
                    WHERE target_date BETWEEN ? AND ? AND status NOT IN ('done', 'cancelled')
                    ORDER BY target_date ASC, COALESCE(start_time, '99:99') ASC
                    """,
                    (start_d, end_d),
                ).fetchall()
            )
            disc_rows = self.ctx.db.rows_to_dicts(
                conn.execute(
                    """
                    SELECT event_date, event_type, title, message
                    FROM discipline_events
                    WHERE event_date BETWEEN ? AND ? AND event_type IN ('laziness', 'plan_conflict')
                    ORDER BY id DESC
                    """,
                    (start_d, end_d),
                ).fetchall()
            )
        moods = self.list_moods(start_date=start_d, end_date=end_d, limit=25)

        addr = self._addr()
        lines: list[str] = [f"Tổng quan cá nhân của {addr['full_address']} — {scope_lbl}:"]
        lines.append(
            f"- Giờ thực làm (Actual): {perf.get('actual_work_hours', 0)}h / mục tiêu {perf.get('target_work_hours', 8)}h "
            f"(Hiệu suất thực: {perf.get('efficiency_pct', 0)}%)"
        )
        lines.append(
            f"- Hoàn thành: {len(done_tasks)} việc xong • Còn {len(pending_tasks)} việc chưa xong • "
            f"Lười / lệch kế hoạch: {len(disc_rows)} lần"
        )

        if done_tasks:
            top_done = ", ".join(f"{t['title']} ({t.get('duration_minutes') or 60}p)" for t in done_tasks[:6])
            lines.append(f"- Việc đã làm được: {top_done}")
        else:
            lines.append("- Việc đã làm được: Chưa có đầu việc nào hoàn thành trong giai đoạn này.")

        if disc_rows and ("lười" in low or "sai lầm" in low or "lệch" in low or len(disc_rows) > 0):
            top_lazy = "; ".join(f"{r['title'] or r['message']}" for r in disc_rows[:4])
            lines.append(f"- Chi tiết lười / lệch kế hoạch ({len(disc_rows)} lần): {top_lazy}")

        if moods or "cảm xúc" in low or "tâm trạng" in low:
            if moods:
                avg_sc = round(sum(int(m.get("score") or 3) for m in moods) / len(moods), 1)
                mood_parts: list[str] = []
                group_counts: dict[str, int] = {}
                for m in moods[:8]:
                    m_words = [w.strip() for w in str(m.get("mood_words") or "").split("|") if w.strip()]
                    if m_words:
                        phrase = f"Vừa {m_words[0]} vừa {m_words[1]}" if len(m_words) >= 2 else m_words[0]
                        m_int = str(m.get("intensity") or "").strip()
                        lbl_txt = f"{phrase} • {m_int}" if m_int else phrase
                    else:
                        lbl_txt = _mood_vi(m.get("mood_label"))
                    mood_parts.append(f"{m['entry_time']} ({lbl_txt})")
                for m in moods:
                    for gk in str(m.get("mood_groups") or "").split(","):
                        gk_c = gk.strip()
                        if gk_c and gk_c in MOOD_GROUP_LABELS:
                            group_counts[MOOD_GROUP_LABELS[gk_c]] = group_counts.get(MOOD_GROUP_LABELS[gk_c], 0) + 1
                mood_chain = " → ".join(mood_parts[:6])
                top_grp = (
                    f" • Nổi bật: {max(group_counts.items(), key=lambda kv: kv[1])[0]}"
                    if group_counts
                    else ""
                )
                lines.append(f"- Biến động cảm xúc ({len(moods)} mốc, TB {avg_sc}/5{top_grp}): {mood_chain}")
            else:
                lines.append("- Biến động cảm xúc: Chưa có ghi nhận cảm xúc nào trong giai đoạn này.")

        answer_md = compact_markdown("\n".join(lines), max_len=1400)
        return {
            "is_personal_qa": True,
            "scope": scope,
            "start_date": start_d,
            "end_date": end_d,
            "question": question,
            "answer": answer_md,
            "stats": {
                "actual_work_hours": perf.get("actual_work_hours", 0),
                "efficiency_pct": perf.get("efficiency_pct", 0),
                "done_count": len(done_tasks),
                "pending_count": len(pending_tasks),
                "laziness_count": len(disc_rows),
                "mood_count": len(moods),
            },
        }


def _cat_vi(cat: str | None) -> str:
    if cat == "sleep":
        return "Cố định / Ngủ"
    if cat == "work":
        return "Học tập & Làm việc"
    if cat == "free":
        return "Sinh hoạt & Rảnh"
    return "chưa rõ"


def _mood_vi(lbl: str | None) -> str:
    m = {
        "focused": "Tập trung",
        "happy": "Vui",
        "calm": "Ổn",
        "tired": "Mệt",
        "stressed": "Căng thẳng",
        "distracted": "Xao nhãng",
    }
    return m.get(lbl or "", "Bình thường")
