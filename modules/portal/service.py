"""School Portal sync service with 100% SQLite deduplication and manual approval workflow."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import PreferencesManager
from core.search import fold_vn
from modules.portal.parser import parse_portal_dom
from modules.scheduler.engine import is_elearning_event, make_fingerprint, strip_stale_time_range


def _normalize_subject_key(title: str) -> str:
    s = strip_stale_time_range(str(title or ""))
    s = re.sub(r"\(\s*(?:phòng|p\.?|room|e[\s\-]?learning)[^)]*\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", fold_vn(s)).strip(" -|:,.;")
    return s


class PortalService:
    """Handles manual-login Portal window launch, DOM scan, 100% dedup, and Ôkê/Vứt approval."""

    DEFAULT_URL = "https://portal.edu.ut.edu.vn"

    def __init__(
        self,
        ctx: AppContext,
        on_open_portal_window: Callable[[str], bool] | None = None,
    ) -> None:
        self.ctx = ctx
        self.prefs = PreferencesManager(ctx.db)
        self.on_open_portal_window = on_open_portal_window
        self._pending_scan: dict[str, Any] | None = None
        self._scan_seq: int = 0

    def get_portal_url(self) -> str:
        prefs = self.prefs.get_all()
        url = str((prefs.get("portal") or {}).get("url") or self.DEFAULT_URL).strip()
        return url or self.DEFAULT_URL

    def open_portal_window(self, override_url: str | None = None) -> dict[str, Any]:
        url = (override_url or "").strip() or self.get_portal_url()
        opened_native = False
        if self.on_open_portal_window is not None:
            try:
                opened_native = bool(self.on_open_portal_window(url))
            except Exception:
                opened_native = False
        return {
            "ok": True,
            "portal_url": url,
            "opened_native": opened_native,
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

    def scan_dom(
        self,
        *,
        page_url: str,
        page_title: str = "",
        html: str = "",
        text: str = "",
        tables: list[list[list[str]]] | None = None,
        reference_date: date | None = None,
    ) -> dict[str, Any]:
        """Parse current Portal DOM, remove 100% duplicates against SQLite, and stage Ôkê/Vứt card."""
        parsed = parse_portal_dom(
            page_url=page_url,
            page_title=page_title,
            html=html,
            text=text,
            tables=tables,
            reference_date=reference_date,
        )
        deduped = self._deduplicate_scan(parsed)
        self._scan_seq += 1
        deduped["scan_seq"] = self._scan_seq
        deduped["scanned_at"] = utc_now_iso()

        if deduped["new_count"] > 0:
            self._pending_scan = deduped
            self.ctx.emit_event("portal_scan_ready", deduped)
        else:
            self._pending_scan = None

        if deduped["new_count"] == 0 and deduped["duplicate_count"] > 0:
            msg = f"Đã quét Portal: toàn bộ {deduped['duplicate_count']} mục đều đã có sẵn trong Thư ký (chống trùng 100%)."
        elif deduped["new_count"] == 0:
            msg = "Chưa tìm thấy Lịch học, Lịch thi, Thông báo hoặc Học phí trên trang Portal hiện tại."
        else:
            msg = (
                f"Đã quét Portal: {len(deduped['schedule_items'])} lịch, "
                f"{len(deduped['announcements'])} thông báo, {len(deduped['tuition_items'])} học phí mới"
                + (f" (đã lọc {deduped['duplicate_count']} trùng)." if deduped["duplicate_count"] else ".")
            )
        deduped["ok"] = True
        deduped["message"] = msg
        return deduped

    def get_pending_scan(self) -> dict[str, Any]:
        return {
            "scan_seq": self._scan_seq,
            "pending": self._pending_scan,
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
