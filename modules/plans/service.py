"""Hierarchical Plans module (Year -> Month -> Week -> Action Steps) with 4-way sync (Notes <-> Plans <-> Schedule <-> Performance)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from core.database import utc_now_iso
from core.plugin_manager import AppContext
from core.preferences import PreferencesManager, get_user_addressing
from modules.scheduler.engine import DateLockedError

_PLAN_INTENT_RE = re.compile(
    r"(?:\b(?:kế hoạch|dự định|mục tiêu|lộ trình|phải làm|sẽ làm|tuần này|tháng này|năm nay|deadline|ôn tập|hoàn thành|triển khai|chuẩn bị|đăng ký|nộp bài)\b)",
    re.IGNORECASE,
)
_TIME_EXPR_RE = re.compile(
    r"(?:từ\s*)?(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?(?:\s*(?:đến|tới|-|–)\s*(\d{1,2})\s*(?:h|:|giờ)\s*(\d{1,2}|rưỡi)?\s*(sáng|trưa|chiều|tối)?)?",
    re.IGNORECASE,
)
_DATE_DM_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")


def _norm_hhmm(h_str: str, m_str: str | None, period: str = "") -> str:
    h = int(h_str)
    mins = 30 if m_str == "rưỡi" else (int(m_str) if m_str else 0)
    p = (period or "").lower().strip()
    if p in ("chiều", "tối", "đêm") and h < 12:
        h += 12
    elif p == "trưa" and 1 <= h <= 10:
        h += 12
    h = max(0, min(23, h))
    mins = max(0, min(59, mins))
    return f"{h:02d}:{mins:02d}"


def detect_plan_intent_from_note(content: str, note_date: str | None = None) -> dict[str, Any] | None:
    """Detect whether a saved Note contains actionable planning intent and extract suggested scope + steps."""
    raw = str(content or "").strip()
    if len(raw) < 6:
        return None
    low = raw.lower()
    has_bullet_steps = bool(re.search(r"(?:^|\n)\s*(?:[-*•]|\d+[.)])\s+\S+", raw))
    has_time = bool(_TIME_EXPR_RE.search(raw))
    has_intent = bool(_PLAN_INTENT_RE.search(raw)) or has_bullet_steps
    if not has_intent and not (has_time and len(raw) >= 12):
        return None

    scope = "week"
    if "năm nay" in low or "cả năm" in low or "năm " in low:
        scope = "year"
    elif "tháng này" in low or "tháng tới" in low or re.search(r"\btháng\s+\d{1,2}\b", low):
        scope = "month"
    elif "hôm nay" in low or "ngày mai" in low:
        scope = "day"

    lines = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ln).strip() for ln in raw.splitlines() if ln.strip()]
    title = re.sub(
        r"^(?:kế hoạch|dự định|mục tiêu|lộ trình)\s*(?:tuần này|tháng này|năm nay|hôm nay)?\s*[:\-–]?\s*",
        "",
        lines[0],
        flags=re.IGNORECASE,
    ).strip() or lines[0]
    title = title[:160]

    steps: list[dict[str, Any]] = []
    step_candidates = lines[1:] if len(lines) > 1 else [
        s.strip() for s in re.split(r"[;]\s*|\s*->\s*|\s*→\s*", lines[0]) if len(s.strip()) >= 4
    ]
    if len(step_candidates) <= 1 and len(lines) == 1:
        step_candidates = [title]

    ref_iso = (note_date or date.today().isoformat())[:10]
    for sc in step_candidates[:8]:
        t_date = ref_iso
        m_dm = _DATE_DM_RE.search(sc)
        if m_dm:
            dd = int(m_dm.group(1))
            mm = int(m_dm.group(2))
            yy = int(m_dm.group(3)) if m_dm.group(3) else int(ref_iso[:4])
            try:
                t_date = date(yy, mm, dd).isoformat()
            except ValueError:
                pass
        s_t = None
        e_t = None
        dur = 60
        m_tm = _TIME_EXPR_RE.search(sc)
        if m_tm:
            p1 = m_tm.group(3) or m_tm.group(6) or ""
            p2 = m_tm.group(6) or m_tm.group(3) or ""
            s_t = _norm_hhmm(m_tm.group(1), m_tm.group(2), p1)
            if m_tm.group(4):
                e_t = _norm_hhmm(m_tm.group(4), m_tm.group(5), p2)
                sh, sm = map(int, s_t.split(":"))
                eh, em = map(int, e_t.split(":"))
                if eh * 60 + em > sh * 60 + sm:
                    dur = max(15, (eh * 60 + em) - (sh * 60 + sm))
            else:
                sh, sm = map(int, s_t.split(":"))
                tot = min(23 * 60 + 55, sh * 60 + sm + 60)
                e_t = f"{tot // 60:02d}:{tot % 60:02d}"
        steps.append(
            {
                "title": sc[:180],
                "target_date": t_date,
                "start_time": s_t,
                "end_time": e_t,
                "duration_minutes": dur,
            }
        )

    scope_labels = {"year": "Năm nay", "month": "Tháng này", "week": "Tuần này", "day": "Hôm nay"}
    return {
        "detected": True,
        "scope": scope,
        "scope_label": scope_labels.get(scope, "Tuần này"),
        "title": title,
        "steps": steps,
        "message": f"Ghi chú này giống một kế hoạch ({scope_labels.get(scope, 'Tuần này')}): «{title}». Đưa sang Tab Kế hoạch nhé?",
    }


class PlanService:
    """Manages hierarchical Plans (Year -> Month -> Week -> Steps) linked 4-ways with Notes, Goals, Schedule & Performance."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.prefs = PreferencesManager(ctx.db)

    def _addr(self) -> dict[str, str]:
        return get_user_addressing(self.prefs.get_all())

    def sync_step_from_schedule_item(self, schedule_item_id: int, new_status: str) -> int:
        """Reverse 4-way sync: when a linked schedule item completes/reopens, update plan_steps automatically."""
        mapped_status = "done" if str(new_status or "").strip().lower() == "done" else "pending"
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute(
                "UPDATE plan_steps SET status = ?, updated_at = ? WHERE schedule_item_id = ?",
                (mapped_status, now, int(schedule_item_id)),
            )
            return int(cur.rowcount)

    def get_plan_tree(self) -> dict[str, Any]:
        """Return hierarchical Year -> Month -> Week -> Day nodes, steps with synced %, and gentle missing-scope prompts."""
        with self.ctx.db.session() as conn:
            goals_rows = conn.execute(
                "SELECT * FROM goals WHERE is_active = 1 ORDER BY priority DESC, id ASC"
            ).fetchall()
            step_rows = conn.execute(
                """
                SELECT ps.*, si.status AS sched_status, si.target_date AS sched_date,
                       si.start_time AS sched_start, si.end_time AS sched_end
                FROM plan_steps ps
                LEFT JOIN schedule_items si ON si.id = ps.schedule_item_id
                ORDER BY ps.sort_order ASC, ps.id ASC
                """
            ).fetchall()
            sched_rows = conn.execute(
                """
                SELECT id, goal_id, title, target_date, start_time, end_time, duration_minutes, status
                FROM schedule_items
                WHERE goal_id IS NOT NULL AND status != 'cancelled'
                ORDER BY target_date ASC, COALESCE(start_time, '99:99') ASC, id ASC
                """
            ).fetchall()

        steps_by_goal: dict[int, list[dict[str, Any]]] = {}
        linked_sched_ids: set[int] = set()
        for sr in step_rows:
            sd = dict(sr)
            if sd.get("schedule_item_id") and sd.get("sched_status"):
                sd["effective_status"] = "done" if sd["sched_status"] == "done" else "pending"
                linked_sched_ids.add(int(sd["schedule_item_id"]))
            else:
                sd["effective_status"] = "done" if sd.get("status") == "done" else "pending"
            steps_by_goal.setdefault(int(sd["goal_id"]), []).append(sd)

        extra_sched_by_goal: dict[int, list[dict[str, Any]]] = {}
        for tr in sched_rows:
            if int(tr["id"]) not in linked_sched_ids:
                extra_sched_by_goal.setdefault(int(tr["goal_id"]), []).append(dict(tr))

        nodes_by_id: dict[int, dict[str, Any]] = {}
        for g in goals_rows:
            gd = dict(g)
            gid = int(gd["id"])
            gd["scope"] = gd.get("scope") or "day"
            gd["steps"] = steps_by_goal.get(gid, [])
            gd["linked_tasks"] = extra_sched_by_goal.get(gid, [])
            gd["children"] = []
            nodes_by_id[gid] = gd

        roots: list[dict[str, Any]] = []
        for gd in nodes_by_id.values():
            pid = gd.get("parent_id")
            if pid and int(pid) in nodes_by_id and int(pid) != int(gd["id"]):
                nodes_by_id[int(pid)]["children"].append(gd)
            else:
                roots.append(gd)

        def _compute_progress(node: dict[str, Any]) -> tuple[int, int]:
            own_steps = node.get("steps") or []
            own_tasks = node.get("linked_tasks") or []
            done_cnt = sum(1 for s in own_steps if s.get("effective_status") == "done") + sum(
                1 for t in own_tasks if t.get("status") == "done"
            )
            total_cnt = len(own_steps) + len(own_tasks)
            for ch in node.get("children") or []:
                cd, ct = _compute_progress(ch)
                done_cnt += cd
                total_cnt += ct
            node["done_steps"] = done_cnt
            node["total_steps"] = total_cnt
            node["progress_pct"] = round((done_cnt / total_cnt) * 100.0) if total_cnt > 0 else 0
            return done_cnt, total_cnt

        for r in roots:
            _compute_progress(r)

        by_scope = {
            "year": [n for n in nodes_by_id.values() if n["scope"] == "year"],
            "month": [n for n in nodes_by_id.values() if n["scope"] == "month"],
            "week": [n for n in nodes_by_id.values() if n["scope"] == "week"],
            "day": [n for n in nodes_by_id.values() if n["scope"] == "day"],
        }

        addr = self._addr()
        missing_prompts: list[dict[str, str]] = []
        scope_hints = (
            ("week", "Tuần này", f"{addr['full_address_cap']} muốn đạt được gì trong tuần này?"),
            ("month", "Tháng này", f"{addr['full_address_cap']} muốn đạt được gì trong tháng này?"),
            ("year", "Năm nay", f"{addr['full_address_cap']} muốn đạt được gì trong năm nay?"),
        )
        for sc_key, sc_lbl, prompt_msg in scope_hints:
            if not by_scope[sc_key]:
                missing_prompts.append(
                    {
                        "scope": sc_key,
                        "scope_label": sc_lbl,
                        "message": prompt_msg,
                    }
                )

        return {
            "roots": roots,
            "by_scope": by_scope,
            "nodes": list(nodes_by_id.values()),
            "missing_prompts": missing_prompts,
            "summary": {
                "year_count": len(by_scope["year"]),
                "month_count": len(by_scope["month"]),
                "week_count": len(by_scope["week"]),
                "day_count": len(by_scope["day"]),
                "total_steps": sum(len(n["steps"]) for n in nodes_by_id.values()),
            },
        }

    def create_node(
        self,
        *,
        title: str,
        scope: str = "week",
        parent_id: int | None = None,
        description: str = "",
        priority: int = 3,
        period_label: str = "",
        source_note_id: int | None = None,
    ) -> dict[str, Any]:
        clean_title = str(title or "").strip()[:200]
        if not clean_title:
            raise ValueError("Tên kế hoạch / mục tiêu không được để trống.")
        norm_scope = scope if scope in ("day", "week", "month", "year") else "week"
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            if parent_id is not None:
                p_exists = conn.execute("SELECT id FROM goals WHERE id = ? AND is_active = 1", (int(parent_id),)).fetchone()
                if not p_exists:
                    parent_id = None
            cur = conn.execute(
                """
                INSERT INTO goals(
                    title, description, priority, keywords, scope, est_minutes,
                    parent_id, source_note_id, period_label, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, '', ?, 60, ?, ?, ?, 1, ?, ?)
                """,
                (
                    clean_title,
                    str(description or "").strip()[:500],
                    max(1, min(5, int(priority or 3))),
                    norm_scope,
                    parent_id,
                    source_note_id,
                    str(period_label or "").strip()[:40],
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM goals WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        self.ctx.db.set_setting("onboarding_completed", "1")
        self.ctx.emit_event("goals_updated", None)
        return dict(row)

    def update_node(self, node_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "description", "priority", "scope", "parent_id", "period_label"}
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        if "scope" in fields and fields["scope"] not in ("day", "week", "month", "year"):
            fields.pop("scope")
        if not fields:
            with self.ctx.db.session() as conn:
                row = conn.execute("SELECT * FROM goals WHERE id = ? AND is_active = 1", (node_id,)).fetchone()
                return dict(row) if row else None
        fields["updated_at"] = utc_now_iso()
        set_sql = ", ".join(f"{k} = ?" for k in fields)
        with self.ctx.db.session() as conn:
            cur = conn.execute(f"UPDATE goals SET {set_sql} WHERE id = ? AND is_active = 1", list(fields.values()) + [node_id])
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM goals WHERE id = ?", (node_id,)).fetchone()
        self.ctx.emit_event("goals_updated", None)
        return dict(row)

    def delete_node(self, node_id: int) -> bool:
        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            cur = conn.execute("UPDATE goals SET is_active = 0, updated_at = ? WHERE id = ?", (now, node_id))
            changed = cur.rowcount > 0
        self.ctx.emit_event("goals_updated", None)
        return changed

    def add_step(
        self,
        *,
        goal_id: int,
        title: str,
        target_date: str = "",
        start_time: str | None = None,
        end_time: str | None = None,
        duration_minutes: int = 60,
        push_to_schedule: bool = False,
        source_note_id: int | None = None,
    ) -> dict[str, Any]:
        clean_title = str(title or "").strip()[:200]
        if not clean_title:
            raise ValueError("Tên bước hành động không được để trống.")
        t_date = str(target_date or "").strip()[:10]
        s_t = str(start_time or "").strip() or None
        e_t = str(end_time or "").strip() or None
        dur = max(5, min(720, int(duration_minutes or 60)))
        now = utc_now_iso()

        with self.ctx.db.session() as conn:
            g_row = conn.execute("SELECT id FROM goals WHERE id = ? AND is_active = 1", (int(goal_id),)).fetchone()
            if not g_row:
                raise KeyError("Không tìm thấy kế hoạch cha.")
            max_ord = conn.execute("SELECT COALESCE(MAX(sort_order), 0) AS m FROM plan_steps WHERE goal_id = ?", (int(goal_id),)).fetchone()["m"]
            cur = conn.execute(
                """
                INSERT INTO plan_steps(
                    goal_id, title, target_date, start_time, end_time, duration_minutes,
                    status, schedule_item_id, source_note_id, sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?, ?, ?)
                """,
                (int(goal_id), clean_title, t_date, s_t, e_t, dur, source_note_id, int(max_ord) + 1, now, now),
            )
            step_id = int(cur.lastrowid)

        should_push = bool(push_to_schedule) or bool(t_date and (s_t or e_t))
        if should_push:
            return self.push_step_to_schedule(step_id)

        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM plan_steps WHERE id = ?", (step_id,)).fetchone()
        return dict(row)

    def push_step_to_schedule(
        self,
        step_id: int,
        *,
        target_date: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
    ) -> dict[str, Any]:
        """Push an action step to Schedule & 24h Performance ruler, linking schedule_item_id for 2-way progress sync."""
        scheduler_svc = self.ctx.get_service("scheduler")
        if scheduler_svc is None:
            raise RuntimeError("Scheduler chưa sẵn sàng.")
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT * FROM plan_steps WHERE id = ?", (step_id,)).fetchone()
            if not row:
                raise KeyError("Không tìm thấy bước hành động.")
            step = dict(row)

        eff_date = str(target_date or step.get("target_date") or date.today().isoformat())[:10]
        eff_start = str(start_time if start_time is not None else (step.get("start_time") or "")).strip() or None
        eff_end = str(end_time if end_time is not None else (step.get("end_time") or "")).strip() or None
        eff_dur = max(5, int(step.get("duration_minutes") or 60))

        sched_id = step.get("schedule_item_id")
        sched_item = None
        if sched_id:
            existing_s = scheduler_svc.get_item(int(sched_id))
            if existing_s:
                sched_item = scheduler_svc.update_item(
                    int(sched_id),
                    {
                        "title": step["title"],
                        "target_date": eff_date,
                        "start_time": eff_start,
                        "end_time": eff_end,
                        "duration_minutes": eff_dur,
                        "goal_id": int(step["goal_id"]),
                    },
                    allow_routine_override=True,
                    auto_resolve_conflicts=True,
                )
        if sched_item is None:
            sched_item = scheduler_svc.add_item(
                title=step["title"],
                target_date=eff_date,
                start_time=eff_start,
                end_time=eff_end,
                duration_minutes=eff_dur,
                item_type="task",
                priority=4,
                source="plan_sync",
                goal_id=int(step["goal_id"]),
                allow_routine_override=True,
                auto_resolve_conflicts=True,
            )

        now = utc_now_iso()
        with self.ctx.db.session() as conn:
            conn.execute(
                """
                UPDATE plan_steps
                SET target_date = ?, start_time = ?, end_time = ?, schedule_item_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (eff_date, eff_start, eff_end, int(sched_item["id"]), now, step_id),
            )
            updated = conn.execute("SELECT * FROM plan_steps WHERE id = ?", (step_id,)).fetchone()
        return {**dict(updated), "schedule_item": sched_item}

    def update_step(self, step_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "target_date", "start_time", "end_time", "duration_minutes", "status"}
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        with self.ctx.db.session() as conn:
            old_row = conn.execute("SELECT * FROM plan_steps WHERE id = ?", (step_id,)).fetchone()
            if not old_row:
                return None
            old = dict(old_row)
            if not fields:
                return old
            fields["updated_at"] = utc_now_iso()
            set_sql = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE plan_steps SET {set_sql} WHERE id = ?", list(fields.values()) + [step_id])
            updated = dict(conn.execute("SELECT * FROM plan_steps WHERE id = ?", (step_id,)).fetchone())

        sched_id = updated.get("schedule_item_id")
        if sched_id and any(k in fields for k in ("status", "title", "target_date", "start_time", "end_time", "duration_minutes")):
            scheduler_svc = self.ctx.get_service("scheduler")
            if scheduler_svc is not None:
                patch_s: dict[str, Any] = {}
                for k in ("status", "title", "target_date", "start_time", "end_time", "duration_minutes"):
                    if k in fields and fields[k] is not None:
                        patch_s[k] = fields[k]
                if patch_s:
                    try:
                        scheduler_svc.update_item(
                            int(sched_id),
                            patch_s,
                            allow_routine_override=True,
                            auto_resolve_conflicts=True,
                        )
                    except DateLockedError:
                        pass
        return updated

    def delete_step(self, step_id: int) -> bool:
        with self.ctx.db.session() as conn:
            cur = conn.execute("DELETE FROM plan_steps WHERE id = ?", (step_id,))
            return cur.rowcount > 0

    def create_plan_from_note(
        self,
        *,
        note_id: int | None = None,
        content: str = "",
        title: str | None = None,
        scope: str | None = None,
        parent_id: int | None = None,
        steps: list[dict[str, Any]] | None = None,
        push_timed_steps: bool = True,
    ) -> dict[str, Any]:
        """1-tap conversion from Note (Ghi chú) -> Plan Node + Action Steps -> Schedule."""
        text = str(content or "").strip()
        if not text and note_id is not None:
            with self.ctx.db.session() as conn:
                nr = conn.execute("SELECT content, note_date FROM daily_notes WHERE id = ?", (int(note_id),)).fetchone()
                if nr:
                    text = str(nr["content"] or "")
        detected = detect_plan_intent_from_note(text) or {}
        eff_title = (str(title or "").strip() or str(detected.get("title") or text[:120])).strip()
        if not eff_title:
            raise ValueError("Thiếu nội dung kế hoạch từ ghi chú.")
        eff_scope = scope if scope in ("day", "week", "month", "year") else str(detected.get("scope") or "week")

        node = self.create_node(
            title=eff_title,
            scope=eff_scope,
            parent_id=parent_id,
            source_note_id=note_id,
        )
        raw_steps = steps if steps is not None else (detected.get("steps") or [{"title": eff_title}])
        created_steps: list[dict[str, Any]] = []
        for st in raw_steps:
            st_title = str(st.get("title") or "").strip()
            if not st_title:
                continue
            has_time = bool(st.get("start_time"))
            created = self.add_step(
                goal_id=int(node["id"]),
                title=st_title,
                target_date=str(st.get("target_date") or date.today().isoformat())[:10],
                start_time=st.get("start_time"),
                end_time=st.get("end_time"),
                duration_minutes=int(st.get("duration_minutes") or 60),
                push_to_schedule=bool(push_timed_steps and has_time),
                source_note_id=note_id,
            )
            created_steps.append(created)
        return {"ok": True, "node": node, "steps": created_steps}
