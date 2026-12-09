"""Online Google / Web search client for Quick Q&A (supports text + image, Gemini Grounding + Direct Web Search)."""

from __future__ import annotations

import base64
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from modules.capture.gemini_client import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_API_BASE,
    IMAGE_EXTENSIONS,
    GeminiConfigStore,
    post_generate_content_with_fallback,
)
from modules.capture.ocr_engine import extract_text_from_image
from modules.qa.diagnostics import QAError

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


class WebSearchClient:
    """Fetches real-time web/Google information (supporting text and attached images)."""

    def __init__(
        self,
        gemini_store: GeminiConfigStore | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 25.0,
    ) -> None:
        self.gemini_store = gemini_store
        self.transport = transport
        self.timeout_seconds = timeout_seconds

    def answer_question(
        self,
        question: str,
        image_path: Path | None = None,
        force_mode: str | None = None,
        image_paths: list[Path] | None = None,
        user_address: str = "",
    ) -> dict[str, Any]:
        """Query Google Search (via Gemini Grounding if enabled, or direct web search + OCR) for text + optional image(s)."""
        all_images: list[Path] = []
        for p in [image_path, *(image_paths or [])]:
            if p is not None and p not in all_images:
                all_images.append(p)
        cleaned = question.strip()
        if not cleaned and not all_images:
            raise QAError("invalid_input", "validation", "Vui lòng nhập câu hỏi hoặc đính kèm hình ảnh.")
        if not cleaned and all_images:
            cleaned = (
                f"Phân tích nội dung {len(all_images)} hình ảnh đính kèm và giải đáp chi tiết."
                if len(all_images) > 1
                else "Phân tích nội dung hình ảnh và giải đáp chi tiết."
            )

        if force_mode != "direct_web" and self.gemini_store is not None and self.gemini_store.is_active():
            return self._search_with_gemini_grounding(
                cleaned,
                image_path=image_path,
                image_paths=all_images,
                user_address=user_address,
            )

        return self._search_direct_web(cleaned, image_path=image_path, image_paths=all_images)

    @staticmethod
    def _build_image_part(image_path: Path) -> dict[str, Any]:
        mime_type, _ = mimetypes.guess_type(str(image_path))
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/png"
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return {"inlineData": {"mimeType": mime_type, "data": b64}}

    def _search_with_gemini_grounding(
        self,
        question: str,
        image_path: Path | None = None,
        image_paths: list[Path] | None = None,
        user_address: str = "",
    ) -> dict[str, Any]:
        assert self.gemini_store is not None
        cfg = self.gemini_store.load()
        model = cfg["model"] or DEFAULT_GEMINI_MODEL
        url = f"{GEMINI_API_BASE}/{model}:generateContent"

        all_images: list[Path] = []
        for p in [image_path, *(image_paths or [])]:
            if p is not None and p not in all_images:
                all_images.append(p)

        addr_hint = f" Xưng 'em' và gọi người dùng là '{user_address}'." if user_address else ""
        prompt = (
            "Hãy phân tích kỹ câu hỏi"
            + (f" và {len(all_images)} hình ảnh đính kèm" if len(all_images) > 1 else (" và hình ảnh đính kèm" if all_images else ""))
            + ", tra cứu Google khi cần thông tin thực tế/cập nhật, rồi trả lời rõ ràng, súc tích bằng tiếng Việt "
            f"(tối đa 5-7 câu hoặc gạch đầu dòng ngắn).{addr_hint}\n{question}"
        )

        parts: list[dict[str, Any]] = []
        for img_p in all_images:
            if img_p.exists() and img_p.suffix.lower() in IMAGE_EXTENSIONS:
                try:
                    parts.append(self._build_image_part(img_p))
                except Exception as exc:
                    raise QAError("invalid_input", "image_read", f"Không đọc được tệp ảnh đính kèm: {exc}") from exc
        parts.append({"text": prompt})

        body = {
            "contents": [{"role": "user", "parts": parts}],
            "tools": [{"google_search": {}}],
        }

        try:
            data, used_model = post_generate_content_with_fallback(
                self.gemini_store,
                body=body,
                transport=self.transport,
                timeout_seconds=self.timeout_seconds,
            )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise QAError("network_error", "search", f"Lỗi kết nối mạng tới Gemini: {exc}") from exc
        except RuntimeError as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code == 400 and image_path is not None:
                # Retry multimodal Vision without google_search tool if model disallows combining both
                try:
                    fallback_body = {"contents": [{"role": "user", "parts": parts}]}
                    data, used_model = post_generate_content_with_fallback(
                        self.gemini_store,
                        body=fallback_body,
                        transport=self.transport,
                        timeout_seconds=self.timeout_seconds,
                    )
                except Exception as inner_exc:
                    raise self._map_http_exc(inner_exc, cfg["model"]) from inner_exc
            else:
                raise self._map_http_exc(exc, cfg["model"]) from exc

        candidates = data.get("candidates") or []
        if not candidates:
            raise QAError("search_no_results", "search", "Gemini không trả về câu trả lời nào cho truy vấn này.")

        cand = candidates[0]
        resp_parts = cand.get("content", {}).get("parts", [])
        answer_text = "\n".join(p.get("text", "") for p in resp_parts if p.get("text")).strip()
        if not answer_text:
            raise QAError("search_no_results", "search", "Câu trả lời từ Gemini đang trống.")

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
            "search_engine": f"google_grounding:{used_model}",
            "image_ocr_text": "",
        }

    @staticmethod
    def _map_http_exc(exc: Exception, model: str) -> QAError:
        sc = getattr(exc, "status_code", None)
        if sc in (401, 403):
            return QAError("invalid_api_key", "search", f"Gemini API Key không hợp lệ (HTTP {sc}).")
        if sc == 429:
            return QAError("quota_or_rate_limit", "search", "Gemini API đang vượt giới hạn quota (HTTP 429).")
        if sc == 404:
            return QAError("model_not_found", "search", f"Không tìm thấy model khả dụng (404 từ {model}).")
        return QAError("search_or_api_error", "search", str(exc))

    def _search_direct_web(
        self,
        question: str,
        image_path: Path | None = None,
        image_paths: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Direct HTTP web lookup (with local OCR extraction if image(s) attached)."""
        all_images: list[Path] = []
        for p in [image_path, *(image_paths or [])]:
            if p is not None and p not in all_images:
                all_images.append(p)
        image_ocr_text = ""
        search_query = question
        if all_images:
            ocr_parts: list[str] = []
            for idx, img_p in enumerate(all_images):
                if img_p.exists():
                    try:
                        txt = extract_text_from_image(img_p).strip()
                        if txt:
                            ocr_parts.append(f"[Ảnh {idx + 1}]: {txt}" if len(all_images) > 1 else txt)
                    except Exception as exc:
                        logger.warning("Local OCR on Q&A image failed: %s", exc)
            image_ocr_text = "\n".join(ocr_parts).strip()
            if image_ocr_text:
                compact_ocr = " ".join(image_ocr_text.split())[:180]
                search_query = f"{question} {compact_ocr}".strip()

        results: list[dict[str, str]] = []
        engine_used = "web_search"
        network_failed = False

        try:
            with httpx.Client(
                timeout=self.timeout_seconds,
                headers=DEFAULT_HEADERS,
                follow_redirects=True,
                transport=self.transport,
            ) as client:
                results, net_err = self._try_google_html(client, search_query)
                network_failed = network_failed or net_err
                if results:
                    engine_used = "google_search"

                if not results:
                    results, net_err = self._try_duckduckgo_html(client, search_query)
                    network_failed = network_failed or net_err
                    if results:
                        engine_used = "duckduckgo_web"

                if not results:
                    results, net_err = self._try_wikipedia(client, search_query)
                    network_failed = network_failed or net_err
                    if results:
                        engine_used = "wikipedia_api"
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise QAError("network_error", "search", f"Không kết nối được Internet để tra cứu: {exc}") from exc

        if not results:
            if network_failed:
                raise QAError("network_error", "search", "Kết nối mạng tới công cụ tìm kiếm bị lỗi hoặc quá thời gian chờ.")
            if image_ocr_text:
                return {
                    "answer": f"Đã đọc được nội dung từ ảnh đính kèm:\n{image_ocr_text[:600]}\n\n(Chưa tìm thấy kết quả web bổ sung; hãy bật Gemini API Key để phân tích hình ảnh chuyên sâu.)",
                    "sources": [],
                    "search_engine": "local_ocr",
                    "image_ocr_text": image_ocr_text,
                }
            raise QAError("search_no_results", "search", "Không tìm thấy kết quả phù hợp từ Google/Web cho câu hỏi này.")

        snippets = [r["snippet"] for r in results if r.get("snippet")]
        answer_lines: list[str] = []
        if image_ocr_text:
            answer_lines.append(f"[Nội dung đọc từ ảnh]: {' '.join(image_ocr_text.split())[:220]}")
        if snippets:
            answer_lines.extend(f"• {ln}" for ln in snippets[:3])
        else:
            answer_lines.append(" • ".join(r["title"] for r in results[:3]))

        sources = [{"title": r["title"][:120], "url": r["url"]} for r in results[:5] if r.get("url")]
        return {
            "answer": "\n".join(answer_lines),
            "sources": sources,
            "search_engine": engine_used,
            "image_ocr_text": image_ocr_text,
        }

    @staticmethod
    def _try_google_html(client: httpx.Client, question: str) -> tuple[list[dict[str, str]], bool]:
        try:
            resp = client.get("https://www.google.com/search", params={"q": question, "hl": "vi", "num": "5"})
            if resp.status_code != 200:
                return [], False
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
            return items[:5], False
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError):
            return [], True
        except Exception:
            return [], False

    @staticmethod
    def _try_duckduckgo_html(client: httpx.Client, question: str) -> tuple[list[dict[str, str]], bool]:
        try:
            resp = client.post("https://html.duckduckgo.com/html/", data={"q": question, "kl": "vn-vi"})
            if resp.status_code != 200:
                return [], False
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
            return items[:5], False
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError):
            return [], True
        except Exception:
            return [], False

    @staticmethod
    def _try_wikipedia(client: httpx.Client, question: str) -> tuple[list[dict[str, str]], bool]:
        net_err = False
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
                return out, False
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError):
                net_err = True
                continue
            except Exception:
                continue
        return [], net_err
