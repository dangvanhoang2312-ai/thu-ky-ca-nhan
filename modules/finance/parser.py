"""Vietnamese natural-language finance parser for Mic/Chat unified input."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from modules.finance.service import TX_LABELS

_AMOUNT_RE = re.compile(
    r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|củ|cu|nghìn|nghin|ngàn|ngan|k|đồng|dong|đ|d|vnd)?(?:\s*(\d{1,3}))?(?!\d)",
    re.IGNORECASE,
)

# Match explicit money expressions with unit or >= 4 digits (e.g. 45k, 2tr, 1.5tr, 150000, 150.000đ)
_STRICT_MONEY_RE = re.compile(
    r"(?<!\d)(?:"
    r"\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|củ|cu|nghìn|nghin|ngàn|ngan|k)(?:\s*\d{1,3})?"
    r"|\d{1,3}(?:[.,]\d{3})+\s*(?:đồng|dong|đ|d|vnd)?"
    r"|\d{4,}\s*(?:đồng|dong|đ|d|vnd)?"
    r")(?:\b|(?=\s|$|[.,;!?]))",
    re.IGNORECASE,
)

_TIME_ONLY_RE = re.compile(r"\b\d{1,2}\s*(?:h|giờ|gio|:)\s*(?:\d{1,2}|rưỡi)?\b", re.IGNORECASE)

_FINANCE_ACTION_RE = re.compile(
    r"\b("
    r"chi|tiêu|mua|ăn|uống|cà phê|cafe|trà sữa|đổ xăng|grab|taxi|tiền nhà|tiền điện|tiền nước|"
    r"nạp|đầu tư|cổ phiếu|trái phiếu|tiết kiệm|gửi tiết kiệm|chuyển khoản|ck|rút|"
    r"thu|lương|thưởng|nhận tiền|bán|"
    r"đi vay|vay|mượn|cho vay|cho mượn|trả nợ|thu nợ|"
    r"tiền mặt|ngân hàng|tài khoản"
    r")\b",
    re.IGNORECASE,
)

_SCHEDULE_VERB_RE = re.compile(
    r"\b(họp|nộp|đi học|đi làm|ôn thi|ôn tập|ôn bài|tập thể dục|đọc sách|chạy bộ|ngủ|khám|gặp|code|lịch)\b",
    re.IGNORECASE,
)

_KNOWN_TICKERS_RE = re.compile(r"\b([A-Z]{3,4})\b")


def parse_vn_amount(text: str) -> float | None:
    """Parse Vietnamese money expressions such as 45k, 2tr, 2.5tr, 1tr5, 150.000đ, 50000."""
    if not text:
        return None
    # Remove time expressions like "14h30" or "2 giờ" so we don't confuse hours with money
    cleaned = _TIME_ONLY_RE.sub(" ", text)

    for m in _STRICT_MONEY_RE.finditer(cleaned):
        raw = m.group(0).strip()
        sub = _AMOUNT_RE.match(raw)
        if not sub:
            continue
        num_str = sub.group(1)
        unit = (sub.group(2) or "").lower()
        tail = sub.group(3) or ""

        if unit in ("triệu", "trieu", "tr", "củ", "cu"):
            val = float(num_str.replace(",", "."))
            base = val * 1_000_000.0
            if tail and "." not in num_str and "," not in num_str:
                # e.g. "1tr5" -> 1,500,000; "1tr25" -> 1,250,000
                scale = 10 ** (6 - len(tail))
                base += int(tail) * scale
            return round(base, 2)
        if unit in ("k", "nghìn", "nghin", "ngàn", "ngan"):
            val = float(num_str.replace(",", "."))
            return round(val * 1_000.0, 2)
        # Raw digits / dot-grouped VND (e.g. "150.000đ", "45000")
        digits = re.sub(r"[.,]", "", num_str)
        if digits.isdigit():
            val = float(digits)
            if val >= 1000:
                return round(val, 2)
    return None


def _resolve_clause_date(clause: str, default_date: str) -> str:
    low = clause.lower()
    try:
        base = date.fromisoformat(default_date[:10])
    except ValueError:
        base = date.today()
    if any(k in low for k in ("hôm nay", "sáng nay", "trưa nay", "chiều nay", "tối nay", "nay")):
        return base.isoformat()
    if any(k in low for k in ("hôm qua",)):
        return (base - timedelta(days=1)).isoformat()
    if any(k in low for k in ("ngày mai", "sáng mai", "trưa mai", "chiều mai", "tối mai", "mai")):
        return (base + timedelta(days=1)).isoformat()
    return base.isoformat()


def _match_account(
    clause: str,
    accounts: list[dict[str, Any]],
    *,
    prefer_group: str | None = None,
    exclude_id: int | None = None,
) -> dict[str, Any] | None:
    low = clause.lower()
    candidates = [a for a in accounts if a.get("is_active", 1) and a["id"] != exclude_id]
    if not candidates:
        return None

    # 1. Match explicit stock symbol (e.g. HPG, FPT, VCB)
    tickers = _KNOWN_TICKERS_RE.findall(clause)
    for acc in candidates:
        sym = str(acc.get("stock_symbol") or "").upper()
        if sym and (sym in tickers or re.search(rf"\b{re.escape(sym.lower())}\b", low)):
            return acc

    # 2. Match explicit account name
    for acc in sorted(candidates, key=lambda x: len(str(x.get("name") or "")), reverse=True):
        aname = str(acc.get("name") or "").strip().lower()
        if aname and aname in low:
            return acc

    # 3. Group aliases
    if any(k in low for k in ("tiền mặt", "tien mat", "ví mặt", "cash")):
        for acc in candidates:
            if acc.get("account_group") == "cash":
                return acc
    if any(k in low for k in ("ngân hàng", "ngan hang", "tài khoản", "tai khoan", "bank", "ck", "chuyển khoản", "thẻ")):
        for acc in candidates:
            if acc.get("account_group") == "bank":
                return acc

    if prefer_group:
        for acc in candidates:
            if acc.get("account_group") == prefer_group:
                return acc
    return candidates[0]


def _classify_clause_tx(clause: str, accounts: list[dict[str, Any]]) -> dict[str, Any] | None:
    amount = parse_vn_amount(clause)
    if not amount or amount <= 0:
        return None
    low = clause.lower()

    # Guard: avoid treating pure clock/duration statements without finance cues as finance
    has_action = bool(_FINANCE_ACTION_RE.search(low))
    has_money_unit = bool(re.search(r"\d\s*(?:k|tr|triệu|nghìn|ngàn|củ|đ|đồng|vnd)\b", low))
    if not has_action and not has_money_unit:
        return None

    # Detect target asset/account first for transfer / asset purchase
    target_acc = None
    src_acc = None
    tx_type = "expense_consumption"
    counterparty = ""

    # Split "từ X vào/sang Y" if present
    arrow_m = re.search(r"(?:từ|tu)?\s*(.+?)\s+(?:vào|vao|sang|qua|đến|den|tới|toi)\s+(.+)$", clause, re.IGNORECASE)
    left_part = arrow_m.group(1) if arrow_m else clause
    right_part = arrow_m.group(2) if arrow_m else ""

    if any(k in low for k in ("cho vay", "cho mượn", "cho muon")):
        tx_type = "lend"
        m_party = re.search(r"(?:cho vay|cho mượn|cho muon)\s+([^\d,;]+)", clause, re.IGNORECASE)
        if m_party:
            counterparty = re.sub(r"\b(tiền mặt|ngân hàng|tài khoản)\b", "", m_party.group(1), flags=re.I).strip(" -:")
    elif any(k in low for k in ("đi vay", "di vay", "vay ", "mượn ", "muon ")):
        tx_type = "borrow"
        m_party = re.search(r"(?:đi vay|vay|mượn)\s+([^\d,;]+)", clause, re.IGNORECASE)
        if m_party:
            counterparty = re.sub(r"\b(tiền mặt|ngân hàng|tài khoản)\b", "", m_party.group(1), flags=re.I).strip(" -:")
    elif any(k in low for k in ("chuyển khoản", "chuyen khoan", "chuyển từ", "rút tiền", "rút về")):
        tx_type = "transfer"
    elif any(k in low for k in ("thu nhập", "lương", "thưởng", "nhận tiền", "bán hàng", "thu về", "được cho")):
        tx_type = "income"
    elif any(
        k in low
        for k in (
            "cổ phiếu",
            "co phieu",
            "trái phiếu",
            "trai phieu",
            "tiết kiệm",
            "tiet kiem",
            "nạp ",
            "đầu tư",
            "dau tu",
            "mua tài sản",
            "mua vàng",
            "vào hpg",
            "vào fpt",
            "vào vcb",
        )
    ) or any(
        str(a.get("stock_symbol") or "").upper() in _KNOWN_TICKERS_RE.findall(clause)
        for a in accounts
        if a.get("asset_subtype") == "stock_vn"
    ):
        tx_type = "expense_asset"
    elif any(
        k in low
        for k in (
            "tiêu sản",
            "tieu san",
            "nâng cấp",
            "điện thoại",
            "iphone",
            "laptop",
            "xe máy",
            "ô tô",
            "tivi",
            "đồng hồ",
            "đồ chơi",
            "game",
            "nạp game",
            "du lịch",
            "trả góp",
            "mua sắm xa xỉ",
            "máy ảnh",
        )
    ):
        tx_type = "expense_liability"
    else:
        tx_type = "expense_consumption"

    if tx_type in ("expense_asset", "transfer"):
        src_acc = _match_account(left_part, accounts, prefer_group="bank")
        if right_part:
            target_acc = _match_account(
                right_part,
                accounts,
                prefer_group="other_asset" if tx_type == "expense_asset" else "cash",
                exclude_id=src_acc["id"] if src_acc else None,
            )
        if not target_acc:
            target_acc = _match_account(
                clause,
                accounts,
                prefer_group="other_asset" if tx_type == "expense_asset" else "cash",
                exclude_id=src_acc["id"] if src_acc else None,
            )
        # If matched target_acc happens to be same as src_acc, pick bank/cash as source
        if src_acc and target_acc and src_acc["id"] == target_acc["id"]:
            src_acc = _match_account(clause, accounts, prefer_group="bank", exclude_id=target_acc["id"])
    else:
        src_acc = _match_account(clause, accounts)

    stock_sym = ""
    if target_acc and target_acc.get("asset_subtype") == "stock_vn":
        stock_sym = str(target_acc.get("stock_symbol") or "")
    elif tx_type == "expense_asset":
        tks = _KNOWN_TICKERS_RE.findall(clause)
        if tks:
            stock_sym = tks[0]

    return {
        "tx_type": tx_type,
        "tx_label": TX_LABELS.get(tx_type, tx_type),
        "amount": amount,
        "account_id": src_acc["id"] if src_acc else None,
        "account_name": src_acc["name"] if src_acc else "Tiền tài khoản",
        "target_account_id": target_acc["id"] if target_acc else None,
        "target_account_name": target_acc["name"] if target_acc else "",
        "stock_symbol": stock_sym,
        "counterparty": counterparty[:80],
        "description": clause.strip()[:200],
    }


def has_finance_signal(text: str) -> bool:
    """Detect whether a transcript contains at least one finance transaction cue."""
    if not text:
        return False
    amount = parse_vn_amount(text)
    if not amount:
        return False
    low = text.lower()
    if _FINANCE_ACTION_RE.search(low):
        return True
    return bool(re.search(r"\d\s*(?:k|tr|triệu|nghìn|ngàn|củ|đ|đồng|vnd)\b", low))


def parse_finance_transcript(
    transcript: str,
    accounts: list[dict[str, Any]],
    default_date: str | None = None,
) -> dict[str, Any]:
    """Split mixed schedule + finance utterances into finance items and remaining schedule clauses."""
    base_date = default_date or date.today().isoformat()
    raw_clauses = [c.strip() for c in re.split(r"[,;\n]+|\bvà\b|\brồi\b", transcript or "") if c.strip()]

    finance_items: list[dict[str, Any]] = []
    schedule_clauses: list[str] = []

    for clause in raw_clauses:
        tx = _classify_clause_tx(clause, accounts)
        if tx:
            tx["tx_date"] = _resolve_clause_date(clause, base_date)
            finance_items.append(tx)
            # If clause ALSO has explicit clock time + schedule verb (rare), keep schedule part
            if _TIME_ONLY_RE.search(clause) and _SCHEDULE_VERB_RE.search(clause):
                schedule_clauses.append(clause)
        else:
            schedule_clauses.append(clause)

    return {
        "finance_items": finance_items,
        "remaining_schedule_text": ", ".join(schedule_clauses).strip(),
    }
