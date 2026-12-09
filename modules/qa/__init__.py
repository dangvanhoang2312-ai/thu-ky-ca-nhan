"""Quick Q&A Service (with image attachment + error diagnostics), Router, and Module."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core.database import utc_now_iso
from core.plugin_manager import AppContext, BaseModule
from core.preferences import get_user_addressing
from modules.capture.gemini_client import IMAGE_EXTENSIONS
from modules.qa.classifier import SemanticQAClassifier
from modules.qa.diagnostics import QAError, diagnose_qa_failure
from modules.qa.search_client import WebSearchClient


class AskQuestionPayload(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    force_mode: str | None = None


class QARestoreItem(BaseModel):
    subtopic: str = ""
    question: str = Field(..., min_length=1)
    answer: str = ""
    sources: list[dict[str, Any]] = Field(default_factory=list)
    classification_reason: str = ""
    search_engine: str = ""


class QARestorePayload(BaseModel):
    category_name: str = Field(..., min_length=1)
    essence_summary: str = ""
    domain_key: str = ""
    items: list[QARestoreItem] = Field(..., min_length=1)


class QAService:
    """Orchestrates live Google/Web search (text + image), semantic classification, diagnostics, and SQLite storage."""

    def __init__(
        self,
        ctx: AppContext,
        search_client: WebSearchClient | None = None,
        classifier: SemanticQAClassifier | None = None,
    ) -> None:
        self.ctx = ctx
        self.gemini_store = ctx.get_service("gemini_store")
        self.search_client = search_client or WebSearchClient(gemini_store=self.gemini_store)
        self.classifier = classifier or SemanticQAClassifier(gemini_store=self.gemini_store)

    def _fetch_categories_for_classification(self) -> list[dict[str, Any]]:
        with self.ctx.db.session() as conn:
            cats = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT * FROM qa_categories ORDER BY updated_at DESC, id DESC").fetchall()
            )
            for c in cats:
                rows = conn.execute(
                    "SELECT subtopic, question FROM qa_items WHERE category_id = ? ORDER BY id DESC LIMIT 6",
                    (c["id"],),
                ).fetchall()
                c["subtopics"] = list({r["subtopic"] for r in rows if r["subtopic"]})
                c["sample_questions"] = [r["question"] for r in rows]
        return cats

    def ask_and_store(
        self,
        question: str,
        image_path: Path | None = None,
        force_mode: str | None = None,
        persist_image: bool = True,
        image_paths: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Search online for text/image(s) question, classify by essence, or return structured diagnostics on error."""
        all_images: list[Path] = []
        for p in [image_path, *(image_paths or [])]:
            if p is not None and p not in all_images:
                all_images.append(p)
        primary_img = all_images[0] if all_images else None

        cleaned_q = (question or "").strip()
        stage = "validation"
        cfg_status = self.gemini_store.load() if self.gemini_store else {"enabled": False, "model": ""}
        diag_ctx = {
            "gemini_enabled": bool(cfg_status.get("enabled") and cfg_status.get("api_key")),
            "model": cfg_status.get("model", "gemini-2.5-flash"),
            "has_image": bool(all_images),
        }

        try:
            if not cleaned_q and not all_images:
                raise QAError("invalid_input", "validation", "Câu hỏi đang trống. Hãy nhập câu hỏi hoặc đính kèm ảnh.")
            if not cleaned_q and all_images:
                cleaned_q = (
                    f"Phân tích và giải đáp nội dung {len(all_images)} hình ảnh đính kèm"
                    if len(all_images) > 1
                    else "Phân tích và giải đáp nội dung trong hình ảnh"
                )
            elif len(cleaned_q) < 2 and not all_images:
                raise QAError("invalid_input", "validation", "Câu hỏi quá ngắn (cần ít nhất 2 ký tự).")

            stage = "search"
            from modules.proactive.service import is_personal_reflection_question

            proactive_svc = self.ctx.get_service("proactive")
            if not all_images and proactive_svc is not None and is_personal_reflection_question(cleaned_q):
                personal = proactive_svc.answer_personal_question(cleaned_q)
                answer = personal["answer"]
                sources = []
                search_engine = "local_self_analytics"
                image_ocr = ""
                decision = {
                    "action": "create",
                    "category_id": None,
                    "category_name": "Phân tích bản thân",
                    "subtopic": personal.get("scope", "day"),
                    "essence_summary": "Tổng hợp tiến độ, hiệu suất thực làm, thói quen và cảm xúc cá nhân từ SQLite.",
                    "domain_key": "personal_analytics",
                    "reason": "Câu hỏi về dữ liệu cá nhân trong ứng dụng — trả lời trực tiếp từ SQLite cục bộ.",
                }
            else:
                prefs_mgr = self.ctx.get_service("preferences")
                user_addr = get_user_addressing(prefs_mgr.get_all() if prefs_mgr else {})["full_address"]
                search_res = self.search_client.answer_question(
                    cleaned_q,
                    image_path=primary_img,
                    force_mode=force_mode,
                    image_paths=all_images,
                    user_address=user_addr,
                )
                from modules.voice.parser import compact_markdown, normalize_vietnamese_voice_text

                cleaned_q = normalize_vietnamese_voice_text(cleaned_q) or cleaned_q
                answer = compact_markdown(search_res["answer"], max_len=1600) or search_res["answer"]
                sources = search_res.get("sources", [])
                search_engine = search_res.get("search_engine", "web")
                image_ocr = search_res.get("image_ocr_text", "")

                stage = "classification"
                existing_cats = self._fetch_categories_for_classification()
                classify_input = f"{cleaned_q} {image_ocr}".strip()
                if force_mode == "direct_web":
                    decision = self.classifier._classify_local(classify_input, answer, existing_cats)
                else:
                    decision = self.classifier.classify(classify_input, answer, existing_cats)

            stage = "storage"
            now = utc_now_iso()
            created_new_category = False
            stored_image_path = str(image_path) if (image_path and persist_image) else ""

            with self.ctx.db.session() as conn:
                if decision["action"] == "match" and decision.get("category_id"):
                    category_id = int(decision["category_id"])
                    cat_row = conn.execute("SELECT * FROM qa_categories WHERE id = ?", (category_id,)).fetchone()
                    if cat_row is None:
                        raise RuntimeError("Mục phân loại không tồn tại.")
                    conn.execute("UPDATE qa_categories SET updated_at = ? WHERE id = ?", (now, category_id))
                else:
                    cat_name = decision["category_name"]
                    existing_same = conn.execute(
                        "SELECT * FROM qa_categories WHERE LOWER(name) = LOWER(?)",
                        (cat_name,),
                    ).fetchone()
                    if existing_same:
                        category_id = int(existing_same["id"])
                        conn.execute("UPDATE qa_categories SET updated_at = ? WHERE id = ?", (now, category_id))
                    else:
                        cur_cat = conn.execute(
                            """
                            INSERT INTO qa_categories(name, essence_summary, domain_key, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                cat_name,
                                decision.get("essence_summary", ""),
                                decision.get("domain_key", ""),
                                now,
                                now,
                            ),
                        )
                        category_id = int(cur_cat.lastrowid)
                        created_new_category = True

                cur_item = conn.execute(
                    """
                    INSERT INTO qa_items(
                        category_id, subtopic, question, answer, image_path, sources_json,
                        classification_reason, search_engine, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        category_id,
                        decision.get("subtopic", ""),
                        cleaned_q,
                        answer,
                        stored_image_path,
                        json.dumps(sources, ensure_ascii=False),
                        decision.get("reason", ""),
                        search_engine,
                        now,
                    ),
                )
                item_id = int(cur_item.lastrowid)
                cat_dict = dict(conn.execute("SELECT * FROM qa_categories WHERE id = ?", (category_id,)).fetchone())

            self.ctx.emit_event(
                "activity_recorded",
                {
                    "event_type": "qa_answered",
                    "title": cleaned_q,
                    "details": f"Lĩnh vực: {cat_dict['name']}",
                },
            )

            return {
                "ok": True,
                "id": item_id,
                "question": cleaned_q,
                "answer": answer,
                "has_image": bool(image_path),
                "image_url": f"/api/qa/image/{item_id}" if stored_image_path else None,
                "sources": sources,
                "search_engine": search_engine,
                "category": cat_dict,
                "subtopic": decision.get("subtopic", ""),
                "created_new_category": created_new_category,
                "classification_reason": decision.get("reason", ""),
                "created_at": now,
            }

        except Exception as exc:
            diagnostics = diagnose_qa_failure(exc, stage=stage, context=diag_ctx)
            return {
                "ok": False,
                "question": cleaned_q,
                "error": diagnostics["root_cause"],
                "diagnostics": diagnostics,
                "has_image": image_path is not None,
            }

    def list_categories_with_items(self) -> list[dict[str, Any]]:
        """Return all categories along with their grouped Q&A items."""
        with self.ctx.db.session() as conn:
            cats = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT * FROM qa_categories ORDER BY updated_at DESC, id DESC").fetchall()
            )
            items = self.ctx.db.rows_to_dicts(
                conn.execute("SELECT * FROM qa_items ORDER BY id DESC").fetchall()
            )

        by_cat: dict[int, list[dict[str, Any]]] = {}
        for it in items:
            it["sources"] = json.loads(it.pop("sources_json", "[]") or "[]")
            img_p = it.pop("image_path", "") or ""
            it["has_image"] = bool(img_p and Path(img_p).exists())
            it["image_url"] = f"/api/qa/image/{it['id']}" if it["has_image"] else None
            by_cat.setdefault(it["category_id"], []).append(it)

        for c in cats:
            c["items"] = by_cat.get(c["id"], [])
            c["item_count"] = len(c["items"])
        return cats

    def get_item_image_path(self, item_id: int) -> Path | None:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT image_path FROM qa_items WHERE id = ?", (item_id,)).fetchone()
        if not row or not row["image_path"]:
            return None
        p = Path(row["image_path"])
        return p if p.exists() else None

    def delete_item(self, item_id: int) -> bool:
        with self.ctx.db.session() as conn:
            row = conn.execute("SELECT category_id FROM qa_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return False
            cat_id = row["category_id"]
            conn.execute("DELETE FROM qa_items WHERE id = ?", (item_id,))
            remaining = conn.execute("SELECT COUNT(*) AS cnt FROM qa_items WHERE category_id = ?", (cat_id,)).fetchone()
            if remaining and remaining["cnt"] == 0:
                conn.execute("DELETE FROM qa_categories WHERE id = ?", (cat_id,))
        return True

    def delete_category(self, category_id: int) -> bool:
        with self.ctx.db.session() as conn:
            cur = conn.execute("DELETE FROM qa_categories WHERE id = ?", (category_id,))
            return cur.rowcount > 0

    def restore_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Restore deleted Q&A category and its items into SQLite (Ctrl+Z undo)."""
        now = utc_now_iso()
        cat_name = payload["category_name"].strip()
        with self.ctx.db.session() as conn:
            existing = conn.execute(
                "SELECT id FROM qa_categories WHERE LOWER(name) = LOWER(?)",
                (cat_name,),
            ).fetchone()
            if existing:
                cat_id = int(existing["id"])
                conn.execute("UPDATE qa_categories SET updated_at = ? WHERE id = ?", (now, cat_id))
            else:
                cur = conn.execute(
                    """
                    INSERT INTO qa_categories(name, essence_summary, domain_key, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (cat_name, payload.get("essence_summary", ""), payload.get("domain_key", ""), now, now),
                )
                cat_id = int(cur.lastrowid)

            restored_ids: list[int] = []
            for it in payload.get("items", []):
                cur_it = conn.execute(
                    """
                    INSERT INTO qa_items(
                        category_id, subtopic, question, answer, image_path, sources_json,
                        classification_reason, search_engine, created_at
                    )
                    VALUES (?, ?, ?, ?, '', ?, ?, ?, ?)
                    """,
                    (
                        cat_id,
                        it.get("subtopic", ""),
                        it["question"],
                        it.get("answer", ""),
                        json.dumps(it.get("sources") or [], ensure_ascii=False),
                        it.get("classification_reason", ""),
                        it.get("search_engine", ""),
                        now,
                    ),
                )
                restored_ids.append(int(cur_it.lastrowid))
        return {"ok": True, "category_id": cat_id, "restored_count": len(restored_ids)}


def create_qa_router(service: QAService, qa_images_dir: Path) -> APIRouter:
    router = APIRouter(prefix="/api/qa", tags=["qa"])

    @router.post("/ask")
    def ask_question(payload: AskQuestionPayload) -> dict[str, Any]:
        return service.ask_and_store(payload.question, force_mode=payload.force_mode)

    @router.post("/ask-with-image")
    async def ask_question_with_image(
        question: str = Form(default=""),
        force_mode: str | None = Form(default=None),
        file: UploadFile | None = File(default=None),
        files: list[UploadFile] | None = File(default=None),
    ) -> dict[str, Any]:
        upload_list = [f for f in (files or []) if f is not None and f.filename]
        if file is not None and file.filename:
            upload_list.append(file)

        tmp_paths: list[Path] = []
        try:
            for up in upload_list:
                suffix = Path(up.filename or "pasted.png").suffix.lower() or ".png"
                if suffix not in IMAGE_EXTENSIONS:
                    return {
                        "ok": False,
                        "question": question,
                        "error": f"Định dạng ảnh '{suffix}' chưa hỗ trợ.",
                        "diagnostics": diagnose_qa_failure(
                            QAError("invalid_input", "validation", f"Định dạng ảnh '{suffix}' chưa hỗ trợ."),
                            stage="validation",
                        ),
                    }
                content = await up.read()
                if not content:
                    return {
                        "ok": False,
                        "question": question,
                        "error": "Tệp ảnh đính kèm đang rỗng.",
                        "diagnostics": diagnose_qa_failure(
                            QAError("invalid_input", "validation", "Tệp ảnh đính kèm đang rỗng."),
                            stage="validation",
                        ),
                    }
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                    tf.write(content)
                    tmp_paths.append(Path(tf.name))
                content = b""

            res = service.ask_and_store(
                question=question,
                image_path=tmp_paths[0] if tmp_paths else None,
                image_paths=tmp_paths,
                force_mode=force_mode,
                persist_image=False,
            )
            res["image_count"] = len(tmp_paths)
            return res
        finally:
            for tp in tmp_paths:
                tp.unlink(missing_ok=True)

    @router.get("/image/{item_id}")
    def get_qa_image(item_id: int):
        p = service.get_item_image_path(item_id)
        if p is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy ảnh.")
        return FileResponse(p)

    @router.get("/categories")
    def list_categories() -> list[dict[str, Any]]:
        return service.list_categories_with_items()

    @router.delete("/items/{item_id}")
    def delete_item(item_id: int) -> dict[str, Any]:
        if not service.delete_item(item_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy câu hỏi.")
        return {"ok": True}

    @router.delete("/categories/{category_id}")
    def delete_category(category_id: int) -> dict[str, Any]:
        if not service.delete_category(category_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy chủ đề.")
        return {"ok": True}

    @router.post("/restore")
    def restore_qa(payload: QARestorePayload) -> dict[str, Any]:
        return service.restore_snapshot(payload.model_dump())

    return router


class QAModule(BaseModule):
    name = "qa"
    version = "1.1.0"
    description = "Hỏi nhanh tra Google/Web (kèm ảnh, tự chẩn đoán lỗi) & tự phân loại theo bản chất lĩnh vực."

    def __init__(self) -> None:
        self.service: QAService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = QAService(ctx)
        ctx.register_service("qa", self.service)
        qa_images_dir = ctx.config.captures_dir / "qa_images"
        self._router = create_qa_router(self.service, qa_images_dir)

    def get_router(self) -> APIRouter | None:
        return self._router
