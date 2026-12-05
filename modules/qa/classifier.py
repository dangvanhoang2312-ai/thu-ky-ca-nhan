"""Essence & Domain Semantic Classifier for Quick Q&A (Gemini Semantic + Local Ontology Fallback)."""

from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from typing import Any

import httpx

from modules.capture.gemini_client import DEFAULT_GEMINI_MODEL, GEMINI_API_BASE, GeminiConfigStore

logger = logging.getLogger(__name__)


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).replace("đ", "d").replace("Đ", "D")


def _tokenize(text: str) -> set[str]:
    norm = _strip_accents(text.lower())
    return {t for t in re.findall(r"[a-z0-9]+", norm) if len(t) >= 2}


# Conceptual domain ontology: maps underlying discipline/essence rather than surface keywords
DOMAIN_ONTOLOGY: dict[str, dict[str, Any]] = {
    "database_systems": {
        "name": "Cơ sở dữ liệu & Tối ưu truy vấn",
        "essence": "Thiết kế bảng, chỉ mục, khóa ngoại, chuẩn hóa dữ liệu và tối ưu hiệu năng truy vấn SQL/NoSQL.",
        "concepts": {
            "sql", "sqlite", "postgres", "postgresql", "mysql", "mariadb", "mongodb", "redis",
            "index", "select", "join", "query", "truy", "van", "bang", "khoa", "ngoai",
            "acid", "transaction", "explain", "btree", "database", "co", "so", "du", "lieu",
            "orm", "migration", "schema", "nosql",
        },
    },
    "software_engineering": {
        "name": "Lập trình & Kỹ thuật phần mềm",
        "essence": "Ngôn ngữ lập trình, kiến trúc ứng dụng, API, gỡ lỗi, thuật toán và công cụ phát triển.",
        "concepts": {
            "python", "javascript", "typescript", "java", "csharp", "cpp", "rust", "golang",
            "fastapi", "django", "flask", "react", "vue", "html", "css", "api", "rest",
            "git", "docker", "kubernetes", "async", "thread", "bug", "debug", "refactor",
            "code", "lap", "trinh", "thuat", "toan", "cau", "truc", "class", "function",
        },
    },
    "ai_data_science": {
        "name": "Trí tuệ nhân tạo & Khoa học dữ liệu",
        "essence": "Mô hình ngôn ngữ lớn (LLM), học máy, xử lý ảnh/OCR, vector embeddings và phân tích dữ liệu.",
        "concepts": {
            "ai", "llm", "gemini", "gpt", "machine", "learning", "deep", "neural", "ocr",
            "rag", "embedding", "vector", "prompt", "model", "onnx", "pandas", "numpy",
            "tri", "tue", "nhan", "tao", "hoc", "may", "du", "lieu",
        },
    },
    "mathematics": {
        "name": "Toán học & Xác suất thống kê",
        "essence": "Giải tích, đại số tuyến tính, phương trình, xác suất thống kê và tư duy chứng minh toán học.",
        "concepts": {
            "toan", "giai", "tich", "dao", "ham", "tich", "phan", "ma", "tran", "xac", "suat",
            "thong", "ke", "phuong", "trinh", "bat", "dang", "thuc", "vecto", "hinh", "hoc",
            "calculus", "matrix", "integral", "derivative", "probability", "eigenvalue",
        },
    },
    "finance_economics": {
        "name": "Tài chính, Đầu tư & Kinh tế",
        "essence": "Lãi suất, lạm phát, dòng tiền, cổ phiếu, trái phiếu, thuế, kế toán và kinh tế vĩ mô/vi mô.",
        "concepts": {
            "tai", "chinh", "kinh", "te", "lai", "suat", "kep", "lam", "phat", "chung", "khoan",
            "co", "phieu", "trai", "phieu", "ngan", "hang", "thue", "ty", "gia", "dau", "tu",
            "tien", "tiet", "kiem", "gdp", "cpi", "fed", "crypto", "vang",
        },
    },
    "languages_academic": {
        "name": "Ngoại ngữ & Kỹ năng ngôn ngữ",
        "essence": "Học tiếng Anh/ngoại ngữ, ngữ pháp, từ vựng, phát âm, IELTS/TOEIC và kỹ năng đọc viết.",
        "concepts": {
            "ielts", "toeic", "toefl", "english", "tieng", "anh", "ngu", "phap", "tu", "vung",
            "phat", "am", "listening", "reading", "writing", "speaking", "grammar", "vocabulary",
            "ngoai", "ngu", "dich", "thuat",
        },
    },
    "systems_networking": {
        "name": "Hệ điều hành, Mạng & Bảo mật",
        "essence": "Windows, Linux, giao thức mạng TCP/IP, DNS, HTTP, tường lửa, bảo mật và phần cứng.",
        "concepts": {
            "windows", "linux", "ubuntu", "powershell", "bash", "tcp", "udp", "http", "https",
            "dns", "ip", "localhost", "port", "cong", "mang", "firewall", "ssl", "tls",
            "ma", "hoa", "hash", "pbkdf2", "hmac", "cpu", "ram", "ssd", "bao", "mat",
        },
    },
    "health_fitness": {
        "name": "Sức khỏe, Dinh dưỡng & Thể chất",
        "essence": "Chế độ dinh dưỡng, giấc ngủ, tập luyện thể thao, sinh lý và chăm sóc sức khỏe.",
        "concepts": {
            "suc", "khoe", "dinh", "duong", "calo", "protein", "vitamin", "giac", "ngu",
            "chay", "bo", "gym", "the", "duc", "cardio", "nhip", "tim", "can", "nang",
        },
    },
    "law_admin": {
        "name": "Pháp luật & Thủ tục hành chính",
        "essence": "Quy định pháp lý, hợp đồng, lao động, bảo hiểm, giấy tờ hành chính và quyền lợi công dân.",
        "concepts": {
            "luat", "nghi", "dinh", "thong", "tu", "hop", "dong", "bao", "hiem", "xa", "hoi",
            "bhxh", "cccd", "ho", "chieu", "lao", "dong", "phap", "ly", "thu", "tuc",
        },
    },
    "productivity_learning": {
        "name": "Phương pháp học & Quản trị bản thân",
        "essence": "Kỹ năng học tập, ghi nhớ, tối ưu thời gian, thói quen và quản lý công việc cá nhân.",
        "concepts": {
            "pomodoro", "flashcard", "anki", "feynman", "ghi", "nho", "tap", "trung",
            "nang", "suat", "lich", "trinh", "muc", "tieu", "thoi", "quen", "phuong", "phap",
        },
    },
}


class SemanticQAClassifier:
    """Classifies Q&A items into existing or newly auto-created domain categories by essence."""

    def __init__(
        self,
        gemini_store: GeminiConfigStore | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.gemini_store = gemini_store
        self.transport = transport

    def classify(
        self,
        question: str,
        answer: str,
        existing_categories: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Return classification decision: match an existing category OR create a new category."""
        if self.gemini_store is not None and self.gemini_store.is_active():
            try:
                return self._classify_with_gemini(question, answer, existing_categories)
            except Exception as exc:
                logger.warning("Gemini semantic classification failed (%s); using local ontology classifier.", exc)

        return self._classify_local(question, answer, existing_categories)

    def _classify_with_gemini(
        self,
        question: str,
        answer: str,
        existing_categories: list[dict[str, Any]],
    ) -> dict[str, Any]:
        assert self.gemini_store is not None
        cfg = self.gemini_store.load()
        model = cfg["model"] or DEFAULT_GEMINI_MODEL
        url = f"{GEMINI_API_BASE}/{model}:generateContent"

        cats_block = (
            "\n".join(
                f"- id={c['id']} | Tên: {c['name']} | Bản chất: {c.get('essence_summary', '')} | Mục con đã có: {', '.join(c.get('subtopics', [])) or 'chưa có'}"
                for c in existing_categories
            )
            if existing_categories
            else "(Chưa có mục nào trong kho hỏi đáp)"
        )

        prompt = f"""Bạn là chuyên gia phân loại tri thức theo BẢN CHẤT và LĨNH VỰC CỐT LÕI (không khớp từ khóa máy móc).

Câu hỏi mới: {question}
Tóm tắt câu trả lời: {answer[:800]}

Các mục chủ đề hiện có:
{cats_block}

Quy tắc bắt buộc:
- Phân tích bản chất học thuật/kỹ thuật/lĩnh vực của câu hỏi (ví dụ: câu hỏi về PostgreSQL và câu hỏi về MySQL đều thuộc cùng bản chất "Cơ sở dữ liệu & Tối ưu truy vấn").
- Nếu đã có mục hiện có cùng bản chất/lĩnh vực: chọn `action = "match"` và chỉ rõ `category_id` + tên `subtopic` ngắn gọn phù hợp bên trong.
- Nếu CHƯA có mục nào cùng bản chất: chọn `action = "create"`, đặt `category_name` ngắn gọn súc tích tiếng Việt, `essence_summary` mô tả bản chất lĩnh vực đó, và `subtopic`.

Trả về DUY NHẤT JSON:
{{
  "action": "match" | "create",
  "category_id": <int hoặc null>,
  "category_name": "<tên mục mới nếu create, hoặc tên mục khớp nếu match>",
  "essence_summary": "<mô tả bản chất lĩnh vực 1 câu>",
  "domain_key": "<slug_tieng_anh_ngan>",
  "subtopic": "<chủ đề con ngắn gọn 2-5 từ>",
  "reason": "<giải thích ngắn gọn vì sao cùng bản chất hoặc vì sao tạo mục mới>"
}}"""

        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        headers = {"x-goog-api-key": cfg["api_key"], "Content-Type": "application/json"}

        with httpx.Client(timeout=20.0, transport=self.transport) as client:
            resp = client.post(url, headers=headers, json=body)
            if resp.status_code >= 400:
                raise RuntimeError(f"Gemini classifier HTTP {resp.status_code}")
            data = resp.json()

        raw_json = data["candidates"][0]["content"]["parts"][0]["text"]
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json.strip())
        parsed = json.loads(cleaned)

        action = parsed.get("action", "create")
        valid_ids = {c["id"] for c in existing_categories}
        cat_id = parsed.get("category_id")
        if action == "match" and cat_id in valid_ids:
            return {
                "action": "match",
                "category_id": int(cat_id),
                "subtopic": str(parsed.get("subtopic") or "").strip(),
                "reason": str(parsed.get("reason") or "Cùng bản chất lĩnh vực theo phân tích Gemini.").strip(),
            }

        cat_name = str(parsed.get("category_name") or "").strip() or "Kiến thức tổng hợp"
        # Guard: if Gemini chose "create" with an identical existing name, match it cleanly
        for c in existing_categories:
            if c["name"].strip().lower() == cat_name.lower():
                return {
                    "action": "match",
                    "category_id": c["id"],
                    "subtopic": str(parsed.get("subtopic") or "").strip(),
                    "reason": str(parsed.get("reason") or "Trùng lĩnh vực mục hiện có.").strip(),
                }

        return {
            "action": "create",
            "category_name": cat_name[:100],
            "essence_summary": str(parsed.get("essence_summary") or "").strip(),
            "domain_key": str(parsed.get("domain_key") or "general").strip(),
            "subtopic": str(parsed.get("subtopic") or "").strip(),
            "reason": str(parsed.get("reason") or "Chưa có mục nào cùng bản chất, tự động tạo mục mới.").strip(),
        }

    def _infer_ontology_domain(self, text: str) -> tuple[str, dict[str, Any], int]:
        tokens = _tokenize(text)
        best_key = ""
        best_meta: dict[str, Any] = {}
        best_score = 0
        for key, meta in DOMAIN_ONTOLOGY.items():
            score = len(tokens & meta["concepts"])
            if score > best_score:
                best_score = score
                best_key = key
                best_meta = meta
        return best_key, best_meta, best_score

    @staticmethod
    def _derive_subtopic(question: str, fallback_name: str) -> str:
        cleaned = re.sub(r"[?!.,:;]+", " ", question).strip()
        words = [w for w in cleaned.split() if len(w) >= 2]
        if len(words) <= 5:
            return " ".join(words) or fallback_name
        # Prefer capitalized technical nouns / key phrase tail
        caps = [w for w in words if w[0].isupper() and w.lower() not in ("làm", "tại", "cách", "khi", "nào")]
        if caps:
            return " ".join(caps[:4])
        return " ".join(words[:5])

    def _classify_local(
        self,
        question: str,
        answer: str,
        existing_categories: list[dict[str, Any]],
    ) -> dict[str, Any]:
        combined = f"{question} {answer[:300]}"
        q_tokens = _tokenize(combined)
        domain_key, domain_meta, domain_score = self._infer_ontology_domain(combined)

        # 1. Check existing categories by semantic domain_key + conceptual token cosine similarity
        best_cat: dict[str, Any] | None = None
        best_sim = 0.0

        for cat in existing_categories:
            if domain_key and cat.get("domain_key") == domain_key and domain_score >= 1:
                best_cat = cat
                best_sim = 1.0
                break

            cat_text = f"{cat['name']} {cat.get('essence_summary', '')} {' '.join(cat.get('sample_questions', []))}"
            c_tokens = _tokenize(cat_text)
            if q_tokens and c_tokens:
                overlap = len(q_tokens & c_tokens)
                cosine = overlap / math.sqrt(len(q_tokens) * len(c_tokens))
                if cosine > best_sim:
                    best_sim = cosine
                    best_cat = cat

        if best_cat is not None and best_sim >= 0.24:
            sub = self._derive_subtopic(question, best_cat["name"])
            reason = (
                f"Cùng bản chất thuộc lĩnh vực '{best_cat['name']}'"
                if best_sim >= 0.99
                else f"Tương đồng về bản chất nội dung với mục '{best_cat['name']}'"
            )
            return {
                "action": "match",
                "category_id": best_cat["id"],
                "subtopic": sub,
                "reason": reason,
            }

        # 2. No matching category by essence -> create a new semantic category
        if domain_key and domain_score >= 1:
            cat_name = domain_meta["name"]
            essence = domain_meta["essence"]
            d_key = domain_key
        else:
            # Synthesize clean Vietnamese category name from the question essence
            sub_words = [
                w for w in re.sub(r"[?!.,:;]+", " ", question).split()
                if w.lower() not in {"là", "gì", "tại", "sao", "như", "thế", "nào", "cách", "làm", "để", "bao", "nhiêu", "khi", "ở", "đâu"}
            ]
            topic_phrase = " ".join(sub_words[:4]).strip() or "Kiến thức tổng hợp"
            cat_name = topic_phrase[0].upper() + topic_phrase[1:]
            essence = f"Chủ đề xoay quanh: {question.strip()[:120]}"
            d_key = f"custom_{'_'.join(_strip_accents(topic_phrase.lower()).split()[:3])}"

        # Final safeguard against unique name collision
        for cat in existing_categories:
            if cat["name"].strip().lower() == cat_name.strip().lower():
                return {
                    "action": "match",
                    "category_id": cat["id"],
                    "subtopic": self._derive_subtopic(question, cat_name),
                    "reason": f"Khớp trực tiếp với mục '{cat['name']}'.",
                }

        return {
            "action": "create",
            "category_name": cat_name[:100],
            "essence_summary": essence,
            "domain_key": d_key,
            "subtopic": self._derive_subtopic(question, cat_name),
            "reason": "Chưa có chủ đề nào cùng bản chất; tự động tạo mục mới.",
        }
