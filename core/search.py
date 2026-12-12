"""Accent-insensitive Vietnamese global search across all 4 workspace tabs."""

from __future__ import annotations

import json
import unicodedata
from typing import Any

from core.database import DatabaseManager

SEARCH_TYPES: tuple[str, ...] = (
    "schedule",
    "daily_note",
    "note",
    "knowledge",
    "qa",
    "finance_tx",
    "finance_debt",
)


def fold_vn(text: Any) -> str:
    """Fold Vietnamese diacritics and đ/Đ into lowercase ASCII for accent-insensitive matching."""
    raw = str(text or "")
    if not raw:
        return ""
    raw = raw.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", raw)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower()


def _compact_snippet(text: Any, max_len: int = 140) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


def _match_score(tokens: list[str], title: str, *fields: Any) -> int:
    """Return >0 match score if ALL query tokens appear across title+fields, else 0."""
    if not tokens:
        return 0
    title_f = fold_vn(title)
    combined = " ".join([title_f] + [fold_vn(f) for f in fields if f])
    for tok in tokens:
        if tok not in combined:
            return 0
    joined_q = " ".join(tokens)
    score = 10
    if title_f == joined_q:
        score += 50
    elif title_f.startswith(joined_q):
        score += 30
    elif joined_q in title_f:
        score += 20
    title_hits = sum(1 for tok in tokens if tok in title_f)
    score += title_hits * 5
    return score


def global_search(
    db: DatabaseManager,
    query: str,
    limit: int = 24,
    types: list[str] | None = None,
) -> dict[str, Any]:
    """Search schedule items, daily notes, notes, 5W1H reviews, Q&A, finance transactions & debts."""
    q = str(query or "").strip()
    if not q:
        return {"query": "", "total": 0, "counts": {}, "results": []}

    q_folded = fold_vn(q)
    tokens = [t for t in q_folded.split() if t]
    if not tokens:
        return {"query": q, "total": 0, "counts": {}, "results": []}

    max_results = max(1, min(100, int(limit or 24)))
    active_types = set(t for t in (types or SEARCH_TYPES) if t in SEARCH_TYPES)
    if not active_types:
        active_types = set(SEARCH_TYPES)

    matches: list[tuple[int, str, dict[str, Any]]] = []
    counts: dict[str, int] = {t: 0 for t in SEARCH_TYPES}

    with db.session() as conn:
        if "schedule" in active_types:
            rows = conn.execute(
                """
                SELECT id, title, item_type, target_date, start_time, end_time, status, location, notes
                FROM schedule_items
                ORDER BY target_date DESC, id DESC
                LIMIT 500
                """
            ).fetchall()
            for r in rows:
                sc = _match_score(tokens, r["title"], r["location"], r["notes"], r["target_date"], r["item_type"])
                if sc <= 0:
                    continue
                tw = f"{r['start_time']}–{r['end_time']}" if r["start_time"] and r["end_time"] else (r["start_time"] or "Chưa gán giờ")
                status_lbl = "Đã xong" if r["status"] == "done" else "Chưa xong"
                snippet = _compact_snippet(" • ".join(p for p in (r["location"], r["notes"]) if p) or tw)
                counts["schedule"] += 1
                matches.append((
                    sc,
                    str(r["target_date"] or ""),
                    {
                        "type": "schedule",
                        "id": int(r["id"]),
                        "date": str(r["target_date"] or ""),
                        "title": str(r["title"] or ""),
                        "snippet": snippet,
                        "meta": f"{tw} • {status_lbl}",
                        "tab": "schedule",
                    },
                ))

        if "daily_note" in active_types:
            rows = conn.execute(
                """
                SELECT id, note_date, content, created_at
                FROM daily_notes
                ORDER BY note_date DESC, id DESC
                LIMIT 400
                """
            ).fetchall()
            for r in rows:
                content = str(r["content"] or "")
                first_line = content.splitlines()[0].strip() if content.splitlines() else content
                title = first_line[:60] + ("…" if len(first_line) > 60 else "")
                sc = _match_score(tokens, title, content, r["note_date"])
                if sc <= 0:
                    continue
                counts["daily_note"] += 1
                matches.append((
                    sc,
                    str(r["note_date"] or ""),
                    {
                        "type": "daily_note",
                        "id": int(r["id"]),
                        "date": str(r["note_date"] or ""),
                        "title": title or "Ghi chú",
                        "snippet": _compact_snippet(content),
                        "meta": str(r["note_date"] or ""),
                        "tab": "ai",
                    },
                ))

        if "note" in active_types:
            rows = conn.execute(
                """
                SELECT id, title, summary, content, tags, created_at
                FROM notes
                ORDER BY id DESC
                LIMIT 300
                """
            ).fetchall()
            for r in rows:
                sc = _match_score(tokens, r["title"], r["summary"], r["content"], r["tags"])
                if sc <= 0:
                    continue
                dt = str(r["created_at"] or "")[:10]
                counts["note"] += 1
                matches.append((
                    sc,
                    dt,
                    {
                        "type": "note",
                        "id": int(r["id"]),
                        "date": dt,
                        "title": str(r["title"] or ""),
                        "snippet": _compact_snippet(r["summary"] or r["content"]),
                        "meta": str(r["tags"] or dt),
                        "tab": "ai",
                    },
                ))

        if "knowledge" in active_types:
            rows = conn.execute(
                """
                SELECT id, review_date, core_points_json, condensed_text, source_engine
                FROM daily_knowledge_reviews
                ORDER BY review_date DESC, id DESC
                LIMIT 250
                """
            ).fetchall()
            for r in rows:
                rev_date = str(r["review_date"] or "")
                title = f"Review 5W1H {rev_date}"
                core_text = str(r["condensed_text"] or "")
                try:
                    pts = json.loads(r["core_points_json"] or "[]")
                    if isinstance(pts, list) and pts:
                        core_text = " ".join(str(x) for x in pts) + " " + core_text
                except Exception:
                    pass
                sc = _match_score(tokens, title, core_text, rev_date)
                if sc <= 0:
                    continue
                counts["knowledge"] += 1
                matches.append((
                    sc,
                    rev_date,
                    {
                        "type": "knowledge",
                        "id": int(r["id"]),
                        "date": rev_date,
                        "title": title,
                        "snippet": _compact_snippet(r["condensed_text"] or core_text),
                        "meta": str(r["source_engine"] or "local"),
                        "tab": "ai",
                    },
                ))

        if "qa" in active_types:
            rows = conn.execute(
                """
                SELECT q.id, q.question, q.answer, q.subtopic, q.created_at, c.name AS category_name
                FROM qa_items q
                LEFT JOIN qa_categories c ON c.id = q.category_id
                ORDER BY q.id DESC
                LIMIT 300
                """
            ).fetchall()
            for r in rows:
                sc = _match_score(tokens, r["question"], r["answer"], r["subtopic"], r["category_name"])
                if sc <= 0:
                    continue
                dt = str(r["created_at"] or "")[:10]
                counts["qa"] += 1
                matches.append((
                    sc,
                    dt,
                    {
                        "type": "qa",
                        "id": int(r["id"]),
                        "date": dt,
                        "title": str(r["question"] or ""),
                        "snippet": _compact_snippet(r["answer"]),
                        "meta": str(r["category_name"] or ""),
                        "tab": "ai",
                    },
                ))

        if "finance_tx" in active_types:
            rows = conn.execute(
                """
                SELECT t.id, t.tx_date, t.tx_type, t.amount, t.description, t.counterparty,
                       a.name AS account_name, ta.name AS target_account_name
                FROM finance_transactions t
                LEFT JOIN finance_accounts a ON a.id = t.account_id
                LEFT JOIN finance_accounts ta ON ta.id = t.target_account_id
                ORDER BY t.tx_date DESC, t.id DESC
                LIMIT 500
                """
            ).fetchall()
            for r in rows:
                title = str(r["description"] or r["tx_type"] or "")
                sc = _match_score(
                    tokens,
                    title,
                    r["counterparty"],
                    r["tx_type"],
                    r["account_name"],
                    r["target_account_name"],
                    r["tx_date"],
                )
                if sc <= 0:
                    continue
                route = (
                    f"{r['account_name'] or ''} → {r['target_account_name']}"
                    if r["target_account_name"]
                    else str(r["account_name"] or "")
                )
                snippet = " • ".join(p for p in (route, r["counterparty"]) if p)
                counts["finance_tx"] += 1
                matches.append((
                    sc,
                    str(r["tx_date"] or ""),
                    {
                        "type": "finance_tx",
                        "id": int(r["id"]),
                        "date": str(r["tx_date"] or ""),
                        "title": title,
                        "snippet": _compact_snippet(snippet),
                        "amount": float(r["amount"] or 0.0),
                        "tx_type": str(r["tx_type"] or ""),
                        "meta": str(r["tx_type"] or ""),
                        "tab": "finance",
                    },
                ))

        if "finance_debt" in active_types:
            rows = conn.execute(
                """
                SELECT id, debt_type, counterparty, principal, remaining, debt_date, note, status
                FROM finance_debts
                ORDER BY debt_date DESC, id DESC
                LIMIT 250
                """
            ).fetchall()
            for r in rows:
                sc = _match_score(tokens, r["counterparty"], r["note"], r["debt_type"], r["debt_date"], r["status"])
                if sc <= 0:
                    continue
                counts["finance_debt"] += 1
                matches.append((
                    sc,
                    str(r["debt_date"] or ""),
                    {
                        "type": "finance_debt",
                        "id": int(r["id"]),
                        "date": str(r["debt_date"] or ""),
                        "title": str(r["counterparty"] or ""),
                        "snippet": _compact_snippet(r["note"] or ("Đi vay" if r["debt_type"] == "borrow" else "Cho vay")),
                        "amount": float(r["remaining"] or 0.0),
                        "debt_type": str(r["debt_type"] or ""),
                        "status": str(r["status"] or ""),
                        "meta": str(r["status"] or ""),
                        "tab": "finance",
                    },
                ))

    # Sort descending by score, then descending by date string
    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    results = [item[2] for item in matches[:max_results]]
    non_zero_counts = {k: v for k, v in counts.items() if v > 0}
    return {
        "query": q,
        "total": sum(counts.values()),
        "counts": non_zero_counts,
        "results": results,
    }
