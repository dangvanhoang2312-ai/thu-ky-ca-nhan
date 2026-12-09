"""Local Gemini API Key secret store, 404 model auto-fallback, and multimodal Vision/Text analyzer."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import re
from datetime import date
from pathlib import Path
from typing import Any, Callable

import httpx

from modules.scheduler.engine import make_fingerprint

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
RECOMMENDED_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.1-flash-lite",
]
LEGACY_MODEL_REMAP = {
    "gemini-2.5-flash": DEFAULT_GEMINI_MODEL,
    "gemini-2.5-flash-lite": DEFAULT_GEMINI_MODEL,
    "gemini-2.0-flash": DEFAULT_GEMINI_MODEL,
    "gemini-2.5-pro": "gemini-3.8-flash",
}
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}


def mask_api_key(api_key: str) -> str:
    """Return a safely masked representation of an API key."""
    cleaned = (api_key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}••••{cleaned[-4:]}"


def normalize_gemini_model(model_name: str | None) -> str:
    """Normalize model string and migrate deprecated 2.x IDs to active 3.x models."""
    cleaned = (model_name or "").strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    if not cleaned:
        return DEFAULT_GEMINI_MODEL
    return LEGACY_MODEL_REMAP.get(cleaned, cleaned)


class GeminiConfigStore:
    """Persists Gemini API Key locally in a gitignored JSON file."""

    def __init__(self, secret_path: Path) -> None:
        self.secret_path = Path(secret_path)

    def load(self) -> dict[str, Any]:
        if not self.secret_path.exists():
            return {"api_key": "", "model": DEFAULT_GEMINI_MODEL, "enabled": False}
        try:
            data = json.loads(self.secret_path.read_text(encoding="utf-8"))
            raw_model = str(data.get("model", DEFAULT_GEMINI_MODEL)).strip()
            model = normalize_gemini_model(raw_model)
            cfg = {
                "api_key": str(data.get("api_key", "")).strip(),
                "model": model,
                "enabled": bool(data.get("enabled", bool(data.get("api_key")))),
            }
            # Auto-persist migration if legacy deprecated model ID was saved previously
            if raw_model and raw_model != model and cfg["api_key"]:
                self.secret_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            return cfg
        except Exception as exc:
            logger.warning("Failed reading local Gemini config %s: %s", self.secret_path, exc)
            return {"api_key": "", "model": DEFAULT_GEMINI_MODEL, "enabled": False}

    def save(
        self,
        api_key: str | None = None,
        model: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        current = self.load()
        new_key = current["api_key"] if api_key is None else api_key.strip()
        new_model = current["model"] if not model else normalize_gemini_model(model)
        if enabled is None:
            new_enabled = bool(new_key)
        else:
            new_enabled = bool(enabled and new_key)

        self.secret_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "api_key": new_key,
            "model": new_model,
            "enabled": new_enabled,
        }
        self.secret_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.get_public_status()

    def clear(self) -> dict[str, Any]:
        if self.secret_path.exists():
            self.secret_path.unlink()
        return self.get_public_status()

    def is_active(self) -> bool:
        cfg = self.load()
        return bool(cfg["enabled"] and cfg["api_key"])

    def get_public_status(self) -> dict[str, Any]:
        cfg = self.load()
        has_key = bool(cfg["api_key"])
        return {
            "configured": has_key,
            "enabled": bool(cfg["enabled"] and has_key),
            "model": cfg["model"],
            "masked_key": mask_api_key(cfg["api_key"]),
            "secret_file": str(self.secret_path),
            "recommended_models": list(RECOMMENDED_GEMINI_MODELS),
        }


def discover_available_models(
    api_key: str,
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = 10.0,
) -> list[str]:
    """Query Gemini /v1beta/models to find generateContent-capable models enabled for this key."""
    if not api_key:
        return list(RECOMMENDED_GEMINI_MODELS)
    try:
        with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
            resp = client.get(GEMINI_API_BASE, headers={"x-goog-api-key": api_key})
            if resp.status_code >= 400:
                return []
            models_raw = resp.json().get("models") or []
        discovered: list[str] = []
        for m in models_raw:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = str(m.get("name") or "").removeprefix("models/").strip()
            if not name or any(skip in name for skip in ("embedding", "aqa", "imagen", "veo", "tts")):
                continue
            discovered.append(name)

        # Rank flash-lite / flash 3.x models highest
        def _rank(m_name: str) -> tuple[int, str]:
            if m_name in RECOMMENDED_GEMINI_MODELS:
                return (0, str(RECOMMENDED_GEMINI_MODELS.index(m_name)))
            if "flash" in m_name:
                return (1, m_name)
            return (2, m_name)

        return sorted(discovered, key=_rank)
    except Exception:
        return []


def post_generate_content_with_fallback(
    config_store: GeminiConfigStore,
    body: dict[str, Any] | Callable[[str], dict[str, Any]],
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = 30.0,
) -> tuple[dict[str, Any], str]:
    """Call Gemini generateContent and auto-fallback to valid models if HTTP 404 / deprecated model occurs."""
    cfg = config_store.load()
    api_key = cfg["api_key"]
    if not api_key:
        raise RuntimeError("Chưa nhập Gemini API Key.")

    primary_model = normalize_gemini_model(cfg["model"])
    candidates: list[str] = [primary_model]
    for m in RECOMMENDED_GEMINI_MODELS:
        if m not in candidates:
            candidates.append(m)

    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    discovered_added = False
    last_error_resp: httpx.Response | None = None

    with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
        idx = 0
        while idx < len(candidates):
            model = candidates[idx]
            idx += 1
            req_body = body(model) if callable(body) else body
            url = f"{GEMINI_API_BASE}/{model}:generateContent"
            resp = client.post(url, headers=headers, json=req_body)

            if resp.status_code < 400:
                if model != cfg["model"]:
                    # Persist working fallback model automatically
                    config_store.save(model=model)
                return resp.json(), model

            last_error_resp = resp
            low_txt = resp.text.lower()
            is_model_unavailable = resp.status_code == 404 or (
                resp.status_code == 400
                and ("no longer available" in low_txt or "not found" in low_txt or "not supported" in low_txt)
            )
            if not is_model_unavailable:
                # Auth/quota/other error — do not loop blindly over models
                raise _build_http_error(resp, model)

            # On first 404, query /v1beta/models to append dynamically discovered active models
            if not discovered_added:
                discovered_added = True
                for dm in discover_available_models(api_key, transport=transport, timeout_seconds=8.0):
                    if dm not in candidates:
                        candidates.append(dm)

    assert last_error_resp is not None
    raise _build_http_error(last_error_resp, primary_model)


def _build_http_error(resp: httpx.Response, model: str) -> RuntimeError:
    err = RuntimeError(f"Gemini API trả về HTTP {resp.status_code} ({model}): {resp.text[:260]}")
    setattr(err, "status_code", resp.status_code)
    return err


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


class GeminiVisionAnalyzer:
    """Calls Gemini generateContent REST API with inlineData images and structured JSON output."""

    CATEGORY_LABELS = {
        "schedule": "Lịch học / Lịch thi / Deadline",
        "exercise": "Bài tập / Câu hỏi",
        "note": "Tài liệu / Thông tin cần nhớ",
        "unclear": "Thông tin chưa rõ",
    }

    def __init__(
        self,
        config_store: GeminiConfigStore,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.config_store = config_store
        self.transport = transport
        self.timeout_seconds = timeout_seconds

    def _build_prompt(
        self,
        raw_text: str,
        user_prompt: str,
        goals_ctx: dict[str, Any],
        user_address: str = "",
    ) -> str:
        today_str = date.today().isoformat()
        active_goals = [
            f"- [Ưu tiên mức {min(4, max(1, int(g.get('priority', 3))))}] {g.get('title', '')}"
            for g in goals_ctx.get("goals", [])
        ]
        goals_block = "\n".join(active_goals) if active_goals else "- (Người dùng chưa thiết lập mục tiêu)"
        prompt_line = user_prompt.strip() if user_prompt.strip() else "(Không có câu lệnh kèm theo — hãy TỰ SUY LUẬN ngữ cảnh)"
        text_section = f"\nVăn bản/HTML đính kèm:\n{raw_text[:8000]}\n" if raw_text.strip() else ""
        addr_line = f" Xưng 'em' và gọi người dùng là '{user_address}'." if user_address else ""

        return f"""Bạn là trợ lý cá nhân tiếng Việt thông minh. Hôm nay là ngày {today_str}.{addr_line}
Mục tiêu hiện tại của người dùng (CHỈ đối chiếu từ đây, không giả định dữ liệu cũ):
{goals_block}

Yêu cầu người dùng: {prompt_line}
{text_section}
Hãy đọc kỹ ảnh đính kèm (nếu có) và nội dung trên, phân loại chính xác vào 1 trong 4 giá trị `category`:
1. "schedule": Ảnh/văn bản chứa Lịch học, Lịch thi, Thời khóa biểu, Họp, Deadline, Hạn nộp. Hãy bóc tách đầy đủ từng mục vào `events`.
   - QUAN TRỌNG phân biệt phòng học:
     * Nếu phòng học là mã phòng số/tòa nhà thực tế (vd `B101`, `A302`, `C204`, `Phòng 405`): đặt `"is_elearning": false`, giữ nguyên `start_time`, `end_time`, `location` (tên phòng) và `item_type: "fixed_class"` (hoặc `"exam"` nếu là lịch thi).
     * Nếu phòng học ghi `E-learning` (hoặc học trực tuyến tự làm bài trên hệ thống): đặt `"is_elearning": true`, `"location": "E-learning"`, `"item_type": "elearning"`, `"start_time": null`, `"end_time": null` (giờ làm bài linh hoạt, không ghim cố định lên trục 24h).
2. "exercise": Ảnh/văn bản chứa Bài tập, Câu hỏi, Đề thi, Code, Toán. Hãy đưa ra gợi ý hoặc lời giải ngắn gọn, rõ ràng trong `solution_hints`.
3. "note": Tài liệu, thông báo chung, kiến thức cần nhớ. Hãy tóm tắt ý chính ngắn gọn vào `suggested_title`, `key_points`, `summary`.
4. "unclear": Ảnh quá mờ, thiếu dữ kiện, hoặc chưa rõ ý định người dùng. Hãy đặt câu hỏi làm rõ trong `clarifying_questions`.

Trả về DUY NHẤT một JSON object hợp lệ (tiếng Việt) theo đúng cấu trúc sau:
{{
  "category": "schedule" | "exercise" | "note" | "unclear",
  "headline": "Tóm tắt 1 câu kết quả phân tích",
  "extracted_text": "Toàn bộ chữ/bảng đọc được từ ảnh hoặc văn bản",
  "events": [
    {{
      "title": "Tên môn/sự kiện",
      "target_date": "YYYY-MM-DD",
      "start_time": "HH:MM hoặc null",
      "end_time": "HH:MM hoặc null",
      "item_type": "fixed_class" | "elearning" | "exam" | "deadline",
      "priority": 1..5,
      "location": "Phòng/địa điểm hoặc chuỗi rỗng",
      "is_elearning": false
    }}
  ],
  "question_preview": "Tóm tắt đề bài (nếu là exercise)",
  "solution_hints": ["Bước gợi ý / lời giải ngắn gọn"],
  "related_goal": "Tên mục tiêu liên quan trong danh sách Mục tiêu hiện tại hoặc null",
  "suggested_title": "Tiêu đề ghi chú (nếu là note)",
  "key_points": ["Ý chính 1", "Ý chính 2"],
  "summary": "Tóm tắt đoạn văn (nếu là note)",
  "clarifying_questions": ["Câu hỏi làm rõ (nếu là unclear)"]
}}"""

    def _build_parts(
        self,
        prompt_text: str,
        file_path: Path | None,
        file_paths: list[Path] | None = None,
    ) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        candidates: list[Path] = []
        for p in [file_path, *(file_paths or [])]:
            if p is not None and p not in candidates:
                candidates.append(p)
        for p in candidates:
            if p.exists() and p.suffix.lower() in IMAGE_EXTENSIONS:
                mime_type, _ = mimetypes.guess_type(str(p))
                if not mime_type:
                    mime_type = "image/png"
                b64_data = base64.b64encode(p.read_bytes()).decode("ascii")
                parts.append({"inlineData": {"mimeType": mime_type, "data": b64_data}})
        parts.append({"text": prompt_text})
        return parts

    def analyze(
        self,
        raw_text: str,
        user_prompt: str,
        goals_ctx: dict[str, Any],
        existing_items: list[dict[str, Any]],
        table_rows: list[list[str]] | None = None,
        file_path: Path | None = None,
        file_paths: list[Path] | None = None,
        user_address: str = "",
    ) -> dict[str, Any]:
        if not self.config_store.is_active():
            raise RuntimeError("Gemini API chưa được bật hoặc chưa có API Key.")

        prompt_text = self._build_prompt(
            raw_text=raw_text,
            user_prompt=user_prompt,
            goals_ctx=goals_ctx,
            user_address=user_address,
        )
        body = {
            "contents": [{"role": "user", "parts": self._build_parts(prompt_text, file_path, file_paths)}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }

        data, used_model = post_generate_content_with_fallback(
            self.config_store,
            body=body,
            transport=self.transport,
            timeout_seconds=self.timeout_seconds,
        )

        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini API không trả về kết quả nào.")

        text_parts = [
            p.get("text", "")
            for p in candidates[0].get("content", {}).get("parts", [])
            if p.get("text")
        ]
        parsed = _extract_json_block("\n".join(text_parts))

        category = parsed.get("category", "unclear")
        if category not in self.CATEGORY_LABELS:
            category = "unclear"

        existing_fps = {
            item.get("fingerprint") or make_fingerprint(item["title"], item["target_date"], item.get("start_time"))
            for item in existing_items
        }

        normalized_events: list[dict[str, Any]] = []
        for ev in parsed.get("events") or []:
            title = str(ev.get("title", "")).strip()
            if not title:
                continue
            target_date = str(ev.get("target_date") or date.today().isoformat()).strip()
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", target_date):
                target_date = date.today().isoformat()
            start_time = ev.get("start_time")
            if start_time and not re.match(r"^\d{2}:\d{2}$", str(start_time)):
                start_time = None
            end_time = ev.get("end_time")
            if end_time and not re.match(r"^\d{2}:\d{2}$", str(end_time)):
                end_time = None
            item_type = str(ev.get("item_type", "fixed_class") or "fixed_class").strip()
            if item_type not in ("fixed_class", "elearning", "exam", "deadline", "task"):
                item_type = "fixed_class"
            loc_str = str(ev.get("location", "") or "").strip()
            is_el = bool(
                ev.get("is_elearning")
                or item_type == "elearning"
                or re.search(r"\be[\s\-]?learning\b", f"{loc_str} {title}", re.I)
            )
            if is_el:
                item_type = "elearning"
                loc_str = "E-learning"
                start_time = None
                end_time = None
            fp = make_fingerprint(title, target_date, start_time)
            normalized_events.append(
                {
                    "title": title[:180],
                    "target_date": target_date,
                    "start_time": start_time,
                    "end_time": end_time,
                    "item_type": item_type,
                    "priority": max(1, min(5, int(ev.get("priority", 4)))),
                    "location": loc_str,
                    "is_elearning": is_el,
                    "fingerprint": fp,
                    "already_exists": fp in existing_fps,
                }
            )

        result: dict[str, Any] = {
            "category": category,
            "category_label": self.CATEGORY_LABELS[category],
            "headline": str(parsed.get("headline") or f"Gemini ({used_model}) đã phân tích xong").strip(),
            "extracted_text": str(parsed.get("extracted_text") or raw_text).strip(),
            "engine_used": f"gemini:{used_model}",
            "needs_confirmation": False,
        }

        if category == "schedule":
            result["events"] = normalized_events
            result["needs_confirmation"] = bool(normalized_events)
            result["confirm_action"] = "save_schedule"
        elif category == "exercise":
            result["question_preview"] = str(parsed.get("question_preview") or result["extracted_text"][:300])
            result["solution_hints"] = [str(h) for h in (parsed.get("solution_hints") or []) if str(h).strip()]
            result["related_goal"] = parsed.get("related_goal")
        elif category == "note":
            result["suggested_title"] = str(parsed.get("suggested_title") or "Ghi chú từ Gemini").strip()
            result["key_points"] = [str(k) for k in (parsed.get("key_points") or []) if str(k).strip()]
            result["summary"] = str(parsed.get("summary") or " • ".join(result["key_points"])).strip()
            result["needs_confirmation"] = True
            result["confirm_action"] = "save_note"
        else:
            result["clarifying_questions"] = [
                str(q)
                for q in (parsed.get("clarifying_questions") or ["Bạn muốn lưu nội dung này làm lịch hay ghi chú?"])
                if str(q).strip()
            ]

        return result

    def test_connection(self) -> dict[str, Any]:
        """Verify API key validity with automatic 404 model fallback discovery."""
        body = {
            "contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}],
            "generationConfig": {"maxOutputTokens": 10},
        }
        _data, used_model = post_generate_content_with_fallback(
            self.config_store,
            body=body,
            transport=self.transport,
            timeout_seconds=15.0,
        )
        return {"ok": True, "model": used_model, "message": f"Kết nối Gemini ({used_model}) thành công!"}
