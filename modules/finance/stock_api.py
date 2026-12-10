"""Lightweight public Vietnamese stock price fetcher using stdlib urllib only."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

_USER_AGENT = "ThuKyCuaHoang/2.0 (LocalOnly)"


def _normalize_vnd_price(raw_price: float) -> float:
    """VNDirect/TCBS bars often report prices in thousands VND (e.g. 26.5 -> 26500 VND)."""
    if raw_price <= 0:
        return 0.0
    if raw_price < 1000.0:
        return round(raw_price * 1000.0, 2)
    return round(raw_price, 2)


def _fetch_json(url: str, timeout: float = 5.0) -> dict | None:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if getattr(resp, "status", 200) >= 400:
            return None
        raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        return data if isinstance(data, dict) else None


def fetch_vn_stock_price(symbol: str, timeout: float = 5.0) -> float | None:
    """Fetch latest close price (VND) for a Vietnamese stock ticker (e.g. FPT, HPG, VCB).

    Returns None gently on network errors or offline mode so callers keep the last known price.
    """
    sym = str(symbol or "").strip().upper()
    if not sym or not sym.isalnum() or len(sym) > 10:
        return None

    now_ts = int(time.time())
    from_ts = now_ts - 14 * 86400

    # 1. VNDirect lightweight dchart endpoint
    vnd_url = (
        f"https://dchart-api.vndirect.com.vn/dchart/history"
        f"?resolution=D&symbol={sym}&from={from_ts}&to={now_ts}"
    )
    try:
        data = _fetch_json(vnd_url, timeout=timeout)
        closes = data.get("c") if isinstance(data, dict) else None
        if isinstance(closes, list) and closes:
            last_close = float(closes[-1])
            if last_close > 0:
                return _normalize_vnd_price(last_close)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        pass

    # 2. Fallback: TCBS lightweight bars endpoint
    tcbs_url = (
        f"https://apipubaws.tcbs.com.vn/stock-insight/v1/stock/bars-long-term"
        f"?ticker={sym}&type=stock&resolution=D&countBack=2"
    )
    try:
        data = _fetch_json(tcbs_url, timeout=timeout)
        bars = data.get("data") if isinstance(data, dict) else None
        if isinstance(bars, list) and bars:
            last_bar = bars[-1]
            if isinstance(last_bar, dict) and last_bar.get("close") is not None:
                last_close = float(last_bar["close"])
                if last_close > 0:
                    return _normalize_vnd_price(last_close)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        pass

    return None
