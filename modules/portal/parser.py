"""DOM/HTML parser for school Portal sync (https://portal.edu.ut.edu.vn)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from bs4 import BeautifulSoup

from core.search import fold_vn
from modules.scheduler.engine import is_elearning_event, make_fingerprint

_PERIOD_BOUNDS: dict[int, tuple[str, str]] = {
    1: ("06:45", "07:35"),
    2: ("07:35", "08:25"),
    3: ("08:25", "09:15"),
    4: ("09:25", "10:15"),
    5: ("10:15", "11:05"),
    6: ("11:05", "11:55"),
    7: ("12:30", "13:20"),
    8: ("13:20", "14:10"),
    9: ("14:10", "15:00"),
    10: ("15:10", "16:00"),
    11: ("16:00", "16:50"),
    12: ("16:50", "17:40"),
    13: ("18:00", "18:50"),
    14: ("18:50", "19:40"),
    15: ("19:40", "20:30"),
}

_DATE_FULL_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")
_DATE_SHORT_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")
_TIME_RANGE_RE = re.compile(
    r"(\d{1,2})\s*(?:h|:)\s*(\d{2})?\s*(?:-|–|->|đến|tới)\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})?",
    re.IGNORECASE,
)
_SINGLE_TIME_RE = re.compile(r"(?:lúc|vào|giờ|ca)?\s*(\d{1,2})\s*(?:h|:)\s*(\d{2})\b", re.IGNORECASE)
_TIET_RANGE_RE = re.compile(r"(?:tiết|t\.?)\s*(\d{1,2})\s*(?:-|–|->|đến|tới)\s*(\d{1,2})", re.IGNORECASE)
_TIET_SINGLE_RE = re.compile(r"(?:tiết)\s*(\d{1,2})\b", re.IGNORECASE)
_ELEARNING_PORTAL_RE = re.compile(r"\b(?:e[\s\-]?learning|trực\s*tuyến|online|lms|ms\s*teams|zoom)\b", re.IGNORECASE)
_ROOM_TOKEN_RE = re.compile(r"\b([A-Z]{1,3}[\.\-]?\d{2,4}[A-Z]?|[A-Z]\d{2,4}|\d{3,4})\b")
_WEEKDAY_RE = re.compile(r"\b(?:thứ|thu|t)\s*([2-7])\b|\b(?:chủ\s*nhật|chu\s*nhat|cn)\b", re.IGNORECASE)
_MONEY_RE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d{6,9})\s*(?:đ|vnđ|vnd|d)?", re.IGNORECASE)


def _normalize_date(raw_date: str, ref: date) -> str:
    s = raw_date.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    sep = "/" if "/" in s else "-"
    parts = s.split(sep)
    if len(parts) == 3:
        d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
        if y < 100:
            y += 2000
        try:
            return date(y, m, d).isoformat()
        except ValueError:
            pass
    return ref.isoformat()


def _resolve_weekday(text: str, ref: date) -> str | None:
    m = _WEEKDAY_RE.search(text)
    if not m:
        return None
    if m.group(1):
        wd = int(m.group(1)) - 2  # Thứ 2 -> 0 .. Thứ 7 -> 5
    else:
        wd = 6  # Chủ nhật
    delta = (wd - ref.weekday()) % 7
    return (ref + timedelta(days=delta)).isoformat()


def _fmt_hhmm(h_str: str, m_str: str | None) -> str:
    h = max(0, min(23, int(h_str)))
    m = max(0, min(59, int(m_str))) if m_str else 0
    return f"{h:02d}:{m:02d}"


def _extract_time_window(text: str, default_duration_min: int = 90) -> tuple[str | None, str | None]:
    tr = _TIME_RANGE_RE.search(text)
    if tr:
        s = _fmt_hhmm(tr.group(1), tr.group(2))
        e = _fmt_hhmm(tr.group(3), tr.group(4))
        return s, e

    tiet_r = _TIET_RANGE_RE.search(text)
    if tiet_r:
        p1 = max(1, min(15, int(tiet_r.group(1))))
        p2 = max(p1, min(15, int(tiet_r.group(2))))
        return _PERIOD_BOUNDS[p1][0], _PERIOD_BOUNDS[p2][1]

    tiet_s = _TIET_SINGLE_RE.search(text)
    if tiet_s:
        p = max(1, min(15, int(tiet_s.group(1))))
        return _PERIOD_BOUNDS[p]

    st = _SINGLE_TIME_RE.search(text)
    if st:
        s = _fmt_hhmm(st.group(1), st.group(2))
        sh, sm = map(int, s.split(":"))
        end_m = min(1440, sh * 60 + sm + default_duration_min)
        e = "24:00" if end_m >= 1440 else f"{end_m // 60:02d}:{end_m % 60:02d}"
        return s, e

    return None, None


def _clean_cell(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "")).strip()


def _extract_location(cells: list[str], col_map: dict[str, int], row_text: str) -> tuple[str, bool]:
    room_raw = ""
    if "room" in col_map and col_map["room"] < len(cells):
        room_raw = cells[col_map["room"]]
    combined = f"{room_raw} {row_text}".strip()
    if _ELEARNING_PORTAL_RE.search(combined) or is_elearning_event(title=row_text, location=room_raw):
        return "E-learning", True
    if room_raw:
        m = _ROOM_TOKEN_RE.search(room_raw)
        if m:
            return m.group(1), False
        cleaned = re.sub(r"^(?:phòng|p\.?|room)[:\s]*", "", room_raw, flags=re.IGNORECASE).strip()
        if cleaned and cleaned not in ("-", "--", "N/A"):
            return cleaned[:40], False
    m_loc = re.search(r"(?:phòng|p\.|room|địa điểm)[:\s]*([A-Za-z0-9.\-]+)", row_text, re.IGNORECASE)
    if m_loc:
        tok = m_loc.group(1)
        if _ELEARNING_PORTAL_RE.search(tok):
            return "E-learning", True
        return tok[:40], False
    m_code = _ROOM_TOKEN_RE.search(row_text)
    if m_code:
        cand = m_code.group(1)
        if not re.fullmatch(r"\d{4}", cand):  # avoid years like 2026
            return cand, False
    return "", False


def _detect_columns(header_cells: list[str]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    for idx, raw in enumerate(header_cells):
        f = fold_vn(raw)
        if not f:
            continue
        if any(k in f for k in ("mon hoc", "hoc phan", "ten mon", "subject", "course", "su kien")):
            col_map.setdefault("title", idx)
        elif any(k in f for k in ("ngay thi", "ngay hoc", "ngay", "date")):
            col_map.setdefault("date", idx)
        elif any(k in f for k in ("thu", "day")) and "date" not in col_map:
            col_map.setdefault("weekday", idx)
        elif any(k in f for k in ("gio", "thoi gian", "tiet", "ca thi", "time")):
            col_map.setdefault("time", idx)
        elif any(k in f for k in ("phong", "dia diem", "co so", "room")):
            col_map.setdefault("room", idx)
        elif any(k in f for k in ("giang vien", "gv", "lecturer")):
            col_map.setdefault("teacher", idx)
        elif any(k in f for k in ("tieu de", "noi dung", "thong bao")):
            col_map.setdefault("announcement", idx)
        elif any(k in f for k in ("hoc phi", "phai dong", "con no", "so tien", "thanh toan")):
            col_map.setdefault("amount", idx)
    return col_map


def _parse_money_vnd(raw: str) -> float:
    best = 0.0
    for m in _MONEY_RE.finditer(raw):
        digits = re.sub(r"[^\d]", "", m.group(1))
        if not digits:
            continue
        val = float(digits)
        if val >= 50_000 and val > best:
            best = val
    return best


def parse_portal_dom(
    page_url: str,
    page_title: str = "",
    html: str = "",
    text: str = "",
    tables: list[list[list[str]]] | None = None,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Parse school Portal DOM/HTML/text into schedule classes, exams, announcements, and tuition hints."""
    ref = reference_date or date.today()
    soup = BeautifulSoup(html, "html.parser") if html else None

    extracted_tables: list[list[list[str]]] = list(tables or [])
    if soup is not None and not extracted_tables:
        for tbl in soup.find_all("table"):
            rows_data: list[list[str]] = []
            for tr in tbl.find_all("tr"):
                cells = [_clean_cell(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
                if any(cells):
                    rows_data.append(cells)
            if rows_data:
                extracted_tables.append(rows_data)

    if not text and soup is not None:
        text = soup.get_text("\n", strip=True)

    url_fold = fold_vn(page_url)
    title_fold = fold_vn(page_title)
    page_is_exam = any(k in url_fold or k in title_fold for k in ("lich thi", "lichthi", "exam"))
    page_is_tuition = any(k in url_fold or k in title_fold for k in ("hoc phi", "hocphi", "cong no", "congno", "tuition", "fee"))
    page_is_notice = any(k in url_fold or k in title_fold for k in ("thong bao", "thongbao", "tin tuc", "notice"))

    schedule_items: list[dict[str, Any]] = []
    announcements: list[dict[str, Any]] = []
    tuition_items: list[dict[str, Any]] = []
    seen_sched_fps: set[str] = set()
    seen_notices: set[str] = set()
    seen_tuition: set[tuple[float, str]] = set()

    def _add_schedule_candidate(
        *,
        raw_title: str,
        target_date: str,
        start_time: str | None,
        end_time: str | None,
        location: str,
        is_elearning: bool,
        is_exam: bool,
        notes: str = "",
    ) -> None:
        clean_title = re.sub(r"\s+", " ", raw_title).strip(" -|•:,.;")
        if len(clean_title) < 2:
            return
        if is_exam:
            item_type = "exam"
            priority = 5
            eff_start = start_time
            eff_end = end_time
        elif is_elearning:
            # E-learning class: only roadmap + schedule list (no 24h ruler slot, 0m commute)
            item_type = "elearning"
            priority = 4
            eff_start = None
            eff_end = None
            location = "E-learning"
        else:
            item_type = "fixed_class"
            priority = 4
            eff_start = start_time
            eff_end = end_time

        fp = make_fingerprint(clean_title, target_date, eff_start)
        if fp in seen_sched_fps:
            return
        seen_sched_fps.add(fp)

        dur = 60
        if eff_start and eff_end:
            sh, sm = map(int, eff_start.split(":"))
            eh, em = (24, 0) if eff_end == "24:00" else map(int, eff_end.split(":"))
            dur = max(15, (eh * 60 + em) - (sh * 60 + sm))

        schedule_items.append(
            {
                "title": clean_title[:180],
                "target_date": target_date,
                "start_time": eff_start,
                "end_time": eff_end,
                "duration_minutes": dur,
                "item_type": item_type,
                "priority": priority,
                "location": location,
                "is_elearning": is_elearning and not is_exam,
                "is_exam": is_exam,
                "notes": notes[:240],
                "fingerprint": fp,
            }
        )

    # 1. Parse structured HTML tables
    for tbl_rows in extracted_tables:
        if len(tbl_rows) < 2:
            continue
        header = tbl_rows[0]
        header_fold = " ".join(fold_vn(c) for c in header)
        col_map = _detect_columns(header)

        is_exam_tbl = page_is_exam or any(k in header_fold for k in ("ngay thi", "phong thi", "ca thi", "hinh thuc thi"))
        is_tuition_tbl = any(k in header_fold for k in ("hoc phi", "phai dong", "con no", "da dong", "mien giam"))
        is_sched_tbl = (
            is_exam_tbl
            or "title" in col_map
            or "time" in col_map
            or any(k in header_fold for k in ("mon hoc", "hoc phan", "tiet", "phong", "thoi khoa bieu", "lich hoc"))
        )

        if is_tuition_tbl:
            for row in tbl_rows[1:]:
                joined = " ".join(row)
                amt_text = row[col_map["amount"]] if "amount" in col_map and col_map["amount"] < len(row) else joined
                amt = _parse_money_vnd(amt_text) or _parse_money_vnd(joined)
                if amt >= 50_000:
                    desc = row[0] if row and len(row[0]) >= 3 else "Đóng học phí Portal"
                    if "học phí" not in desc.lower() and "hoc phi" not in fold_vn(desc):
                        desc = f"Học phí: {desc}"
                    key = (amt, fold_vn(desc))
                    if key not in seen_tuition:
                        seen_tuition.add(key)
                        tuition_items.append(
                            {
                                "description": desc[:200],
                                "amount": amt,
                                "tx_type": "expense_consumption",
                                "tx_date": ref.isoformat(),
                            }
                        )
            continue

        if not is_sched_tbl:
            continue

        for row in tbl_rows[1:]:
            if not row or all(not c for c in row):
                continue
            row_joined = " | ".join(c for c in row if c)
            row_fold = fold_vn(row_joined)
            if any(skip in row_fold for skip in ("tong cong", "stt", "hoc ky")) and len(row) <= 3:
                continue

            raw_title = ""
            if "title" in col_map and col_map["title"] < len(row):
                raw_title = row[col_map["title"]]
            elif len(row) >= 2 and not re.fullmatch(r"\d{1,3}", row[0]):
                raw_title = row[0]
            elif len(row) >= 2:
                raw_title = row[1]
            if not raw_title or re.fullmatch(r"\d{1,3}", raw_title):
                continue

            # Date extraction
            date_src = row[col_map["date"]] if "date" in col_map and col_map["date"] < len(row) else row_joined
            d_match = _DATE_FULL_RE.search(date_src) or _DATE_FULL_RE.search(row_joined)
            if d_match:
                target_date = _normalize_date(d_match.group(1), ref)
            else:
                wd_src = row[col_map["weekday"]] if "weekday" in col_map and col_map["weekday"] < len(row) else row_joined
                target_date = _resolve_weekday(wd_src, ref) or _resolve_weekday(row_joined, ref) or ref.isoformat()

            # Time extraction
            time_src = row[col_map["time"]] if "time" in col_map and col_map["time"] < len(row) else row_joined
            start_t, end_t = _extract_time_window(time_src, default_duration_min=90 if not is_exam_tbl else 90)
            if not start_t:
                start_t, end_t = _extract_time_window(row_joined, default_duration_min=90)

            location, is_el = _extract_location(row, col_map, row_joined)
            row_is_exam = is_exam_tbl or any(k in row_fold for k in ("lich thi", "phong thi", "ca thi", "thi cuoi ky", "thi giua ky"))
            teacher = row[col_map["teacher"]] if "teacher" in col_map and col_map["teacher"] < len(row) else ""
            notes = f"GV: {teacher}" if teacher else ""
            if location and not row_is_exam and not is_el:
                notes = f"Phòng {location}" + (f" • {notes}" if notes else "")
            elif location and row_is_exam:
                notes = f"Phòng thi {location}" + (f" • {notes}" if notes else "")

            _add_schedule_candidate(
                raw_title=raw_title,
                target_date=target_date,
                start_time=start_t,
                end_time=end_t,
                location=location,
                is_elearning=is_el,
                is_exam=row_is_exam,
                notes=notes,
            )

    # 2. Parse announcement items from HTML blocks or text lines
    if soup is not None:
        for el in soup.select(".thong-bao, .notice, .announcement, .news-item, li, a"):
            txt = _clean_cell(el.get_text(" ", strip=True))
            if len(txt) < 16 or len(txt) > 360:
                continue
            f = fold_vn(txt)
            if any(k in f for k in ("thong bao", "ke hoach", "nghi hoc", "hoc bu", "dang ky", "hoc bong", "lich thi")):
                d_m = _DATE_FULL_RE.search(txt)
                n_date = _normalize_date(d_m.group(1), ref) if d_m else ref.isoformat()
                norm_k = f[:120]
                if norm_k not in seen_notices:
                    seen_notices.add(norm_k)
                    announcements.append({"title": txt[:120], "content": txt, "date": n_date})

    # 3. Fallback line-by-line scan on plain text (e.g. notices / tuition / unstructured schedule)
    for ln in [re.sub(r"\s+", " ", x).strip() for x in (text or "").splitlines() if x.strip()]:
        f = fold_vn(ln)
        if (page_is_tuition or any(k in f for k in ("hoc phi", "tong phai dong", "so tien con no", "cong no hoc phi"))) and len(ln) <= 220:
            amt = _parse_money_vnd(ln)
            if amt >= 50_000:
                desc = ln[:160]
                key = (amt, fold_vn(desc))
                if key not in seen_tuition:
                    seen_tuition.add(key)
                    tuition_items.append(
                        {
                            "description": desc,
                            "amount": amt,
                            "tx_type": "expense_consumption",
                            "tx_date": ref.isoformat(),
                        }
                    )
        if (page_is_notice or f.startswith("thong bao")) and 16 <= len(ln) <= 360:
            norm_k = f[:120]
            if norm_k not in seen_notices:
                seen_notices.add(norm_k)
                d_m = _DATE_FULL_RE.search(ln)
                n_date = _normalize_date(d_m.group(1), ref) if d_m else ref.isoformat()
                announcements.append({"title": ln[:120], "content": ln, "date": n_date})

    return {
        "page_url": page_url,
        "page_title": page_title,
        "schedule_items": schedule_items,
        "announcements": announcements[:15],
        "tuition_items": tuition_items[:10],
    }
