"""Quick Q&A Service, FastAPI Router, and BaseModule definition."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core.database import utc_now_iso
from core.plugin_manager import AppContext, BaseModule
from modules.qa.classifier import SemanticQAClassifier
from modules.qa.search_client import WebSearchClient


class AskQuestionPayload(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


class QAService:
    """Orchestrates live Google/Web search, essence-based classification, and persistent Q&A storage."""

    def __init__(
        self,
        ctx: AppContext,
        search_client: WebSearchClient | None = None,
        classifier: SemanticQAClassifier | None = None,
    ) -> None:
        self.ctx = ctx
        gemini_store = ctx.get_service("gemini_store")
        self.search_client = search_client or WebSearchClient(gemini_store=gemini_store)
        self.classifier = classifier or SemanticQAClassifier(gemini_store=gemini_store)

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

    def ask_and_store(self, question: str) -> dict[str, Any]:
        """Search online for the question, classify by essence, and store into SQLite."""
        cleaned_q = question.strip()
        if not cleaned_q:
            raise ValueError("Vui lòng nhập câu hỏi.")

        search_res = self.search_client.answer_question(cleaned_q)
        answer = search_res["answer"]
        sources = search_res.get("sources", [])
        search_engine = search_res.get("search_engine", "web")

        existing_cats = self._fetch_categories_for_classification()
        decision = self.classifier.classify(cleaned_q, answer, existing_cats)

        now = utc_now_iso()
        created_new_category = False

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
                    category_id, subtopic, question, answer, sources_json,
                    classification_reason, search_engine, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    category_id,
                    decision.get("subtopic", ""),
                    cleaned_q,
                    answer,
                    json.dumps(sources, ensure_ascii=False),
                    decision.get("reason", ""),
                    search_engine,
                    now,
                ),
            )
            item_id = int(cur_item.lastrowid)
            cat_dict = dict(conn.execute("SELECT * FROM qa_categories WHERE id = ?", (category_id,)).fetchone())

        return {
            "id": item_id,
            "question": cleaned_q,
            "answer": answer,
            "sources": sources,
            "search_engine": search_engine,
            "category": cat_dict,
            "subtopic": decision.get("subtopic", ""),
            "created_new_category": created_new_category,
            "classification_reason": decision.get("reason", ""),
            "created_at": now,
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
            by_cat.setdefault(it["category_id"], []).append(it)

        for c in cats:
            c["items"] = by_cat.get(c["id"], [])
            c["item_count"] = len(c["items"])
        return cats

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


def create_qa_router(service: QAService) -> APIRouter:
    router = APIRouter(prefix="/api/qa", tags=["qa"])

    @router.post("/ask")
    def ask_question(payload: AskQuestionPayload) -> dict[str, Any]:
        try:
            return service.ask_and_store(payload.question)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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

    return router


class QAModule(BaseModule):
    name = "qa"
    version = "1.0.0"
    description = "Hỏi nhanh tra cứu Google/Web trực tuyến và tự phân loại theo bản chất lĩnh vực."

    def __init__(self) -> None:
        self.service: QAService | None = None
        self._router: APIRouter | None = None

    def on_register(self, ctx: AppContext) -> None:
        self.service = QAService(ctx)
        ctx.register_service("qa", self.service)
        self._router = create_qa_router(self.service)

    def get_router(self) -> APIRouter | None:
        return self._router
