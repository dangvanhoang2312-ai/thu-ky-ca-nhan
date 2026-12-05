"""Online Google / Web search client for Quick Q&A (supports Gemini Google Search Grounding + Direct Web Search)."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from modules.capture.gemini_client import DEFAULT_GEMINI_MODEL, GEMINI_API_BASE, GeminiConfigStore

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


class WebSearchClient:
    """Fetches real-time web/Google information and synthesizes concise Vietnamese answers."""

    def __init__(
        self,
        gemini_store: GeminiConfigStore | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.gemini_store = gemini_store
        self.transport = transport
        self.timeout_seconds = timeout_seconds

    def answer_question(self, question: str) -> dict[str, Any]:
        """Query Google Search (via Gemini Grounding if enabled, or live Web Search) and return answer + sources."""
        cleaned = question.strip()
        if not cleaned:
            raise ValueError("Câu hỏi không được để trống.")

        if self.gemini_store is not None and self.gemini_store.is_active():
            try:
                return self._search_with_gemini_grounding(cleaned)
            except Exception as exc:
                logger.warning("Gemini Google Search grounding failed (%s); falling back to direct web search.", exc)

        return self._search_direct_web(cleaned)

    def _search_with_gemini_grounding(self, question: str) -> dict[str, Any]:
        assert self.gemini_store is not None
        cfg = self.gemini_store.load()
        model = cfg["model"] or DEFAULT_GEMINI_MODEL
        url = f"{GEMINI_API_BASE}/{model}:generateContent"

        prompt = (
            "Hãy tra cứu Google để lấy thông tin mới và chính xác nhất, sau đó trả lời ngắn gọn, "
            "rõ ràng, súc tích bằng tiếng Việt (tối đa 4-6 câu hoặc gạch đầu dòng ngắn) cho câu hỏi sau:\n"
            f"{question}"
        )
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
        }
        headers = {
            "x-goog-api-key": cfg["api_key"],
            "Content-Type": "application/json",
        }

        with httpx.Client(timeout=self.timeout_seconds, transport=self.transport) as client:
            resp = client.post(url, headers=headers, json=body)
            if resp.status_code >= 400:
                raise RuntimeError(f"Gemini Google Search HTTP {resp.status_code}: {resp.text[:250]}")
            data = resp.json()

        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini không trả về nội dung.")

        cand = candidates[0]
        parts = cand.get("content", {}).get("parts", [])
        answer_text = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
        if not answer_text:
            raise RuntimeError("Câu trả lời từ Gemini đang rỗng.")

        sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        gm = cand.get("groundingMetadata") or {}
        for chunk in gm.get("groundingChunks") or []:
            web = chunk.get("web") or {}
            uri = str(web.get("uri") or "").strip()
            title = str(web.get("title") or uri).strip()
            if uri and uri not in seen_urls:
                seen_urls.add(uri)
                sources.append({"title": title[:120], "url": uri})

        return {
            "answer": answer_text,
            "sources": sources[:5],
            "search_engine": f"google_grounding:{model}",
        }

    def _search_direct_web(self, question: str) -> dict[str, Any]:
        """Direct HTTP web lookup (Google HTML -> DuckDuckGo HTML -> Wikipedia API fallback)."""
        results: list[dict[str, str]] = []
        engine_used = "web_search"

        with httpx.Client(
            timeout=self.timeout_seconds,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            transport=self.transport,
        ) as client:
            # 1. Try Google Search HTML
            results = self._try_google_html(client, question)
            if results:
                engine_used = "google_search"

            # 2. Fallback to DuckDuckGo HTML if Google returned JS/consent wall
            if not results:
                results = self._try_duckduckgo_html(client, question)
                if results:
                    engine_used = "duckduckgo_web"

            # 3. Enrich or fallback with Wikipedia Vietnamese/English summary API
            if not results:
                results = self._try_wikipedia(client, question)
                if results:
                    engine_used = "wikipedia_api"

        if not results:
            return {
                "answer": (
                    "Chưa lấy được kết quả tìm kiếm trực tuyến cho câu hỏi này "
                    "(có thể do mất kết nối mạng hoặc bộ lọc tìm kiếm). "
                    "Bạn có thể bật Gemini API Key trong ⚙️ Cài đặt để dùng Google Search Grounding trực tiếp."
                ),
                "sources": [],
                "search_engine": "offline_fallback",
            }

        snippets = [r["snippet"] for r in results if r.get("snippet")]
        if snippets:
            top_lines = snippets[:3]
            answer_text = "\n".join(f"• {ln}" for ln in top_lines)
        else:
            answer_text = " • ".join(r["title"] for r in results[:3])

        sources = [{"title": r["title"][:120], "url": r["url"]} for r in results[:5] if r.get("url")]
        return {
            "answer": answer_text,
            "sources": sources,
            "search_engine": engine_used,
        }

    @staticmethod
    def _try_google_html(client: httpx.Client, question: str) -> list[dict[str, str]]:
        try:
            resp = client.get("https://www.google.com/search", params={"q": question, "hl": "vi", "num": "5"})
            if resp.status_code != 200:
                return []
            soup = BeautifulSoup(resp.text, "html.parser")
            items: list[dict[str, str]] = []
            for block in soup.select("div.g, div.tF2Cxc"):
                a = block.select_one("a[href]")
                h3 = block.select_one("h3")
                if not a or not h3:
                    continue
                href = str(a.get("href") or "")
                if href.startswith("/url?"):
                    qs = parse_qs(urlparse(href).query)
                    href = qs.get("q", [""])[0]
                if not href.startswith("http"):
                    continue
                snippet_el = block.select_one("div.VwiC3b, span.aCOpRe, div[data-sncf]")
                snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
                items.append({"title": h3.get_text(" ", strip=True), "url": href, "snippet": snippet})
            return items[:5]
        except Exception:
            return []

    @staticmethod
    def _try_duckduckgo_html(client: httpx.Client, question: str) -> list[dict[str, str]]:
        try:
            resp = client.post("https://html.duckduckgo.com/html/", data={"q": question, "kl": "vn-vi"})
            if resp.status_code != 200:
                return []
            soup = BeautifulSoup(resp.text, "html.parser")
            items: list[dict[str, str]] = []
            for res in soup.select("div.result"):
                a = res.select_one("a.result__a")
                snip = res.select_one("a.result__snippet, div.result__snippet")
                if not a:
                    continue
                href = str(a.get("href") or "")
                if "uddg=" in href:
                    qs = parse_qs(urlparse(href).query)
                    href = unquote(qs.get("uddg", [href])[0])
                if not href.startswith("http"):
                    continue
                items.append(
                    {
                        "title": a.get_text(" ", strip=True),
                        "url": href,
                        "snippet": snip.get_text(" ", strip=True) if snip else "",
                    }
                )
            return items[:5]
        except Exception:
            return []

    @staticmethod
    def _try_wikipedia(client: httpx.Client, question: str) -> list[dict[str, str]]:
        for lang in ("vi", "en"):
            try:
                resp = client.get(
                    f"https://{lang}.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": question,
                        "format": "json",
                        "utf8": "1",
                        "srlimit": "3",
                    },
                )
                if resp.status_code != 200:
                    continue
                hits = resp.json().get("query", {}).get("search") or []
                if not hits:
                    continue
                out: list[dict[str, str]] = []
                for h in hits:
                    title = str(h.get("title", "")).strip()
                    clean_snip = re.sub(r"<[^>]+>", "", str(h.get("snippet", ""))).strip()
                    out.append(
                        {
                            "title": f"{title} (Wikipedia)",
                            "url": f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}",
                            "snippet": clean_snip,
                        }
                    )
                return out
            except Exception:
                continue
        return []
