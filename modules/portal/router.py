"""FastAPI routes for 2-Tier school Portal sync (DOM+iframes -> RAM Gemini Vision) & deduplicated approval."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.portal.service import PortalService


class PortalOpenPayload(BaseModel):
    portal_url: str | None = Field(default=None, max_length=300)
    persist_url: bool = True


class PortalSaveUrlPayload(BaseModel):
    portal_url: str = Field(..., min_length=4, max_length=300)


class PortalScanPayload(BaseModel):
    page_url: str = Field(default="https://portal.ut.edu.vn", max_length=500)
    page_title: str = Field(default="", max_length=300)
    html: str = Field(default="", max_length=3_000_000)
    text: str = Field(default="", max_length=600_000)
    tables: list[list[list[str]]] | None = None
    iframes: list[dict[str, Any]] | None = None
    cross_origin_iframes: int = Field(default=0, ge=0)
    image_base64: str | None = Field(default=None, max_length=12_000_000)
    mime_type: str = Field(default="image/png", max_length=64)


class PortalApplyPayload(BaseModel):
    schedule_items: list[dict[str, Any]] | None = None
    announcements: list[dict[str, Any]] | None = None
    tuition_items: list[dict[str, Any]] | None = None


def _decode_ram_base64(raw_b64: str | None) -> bytes | None:
    if not raw_b64:
        return None
    s = raw_b64.strip()
    if s.startswith("data:") and "," in s:
        s = s.split(",", 1)[1]
    try:
        return base64.b64decode(s, validate=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Dữ liệu ảnh RAM base64 không hợp lệ: {exc}") from exc


def create_portal_router(service: PortalService) -> APIRouter:
    router = APIRouter(prefix="/api/portal", tags=["portal"])

    @router.get("/config")
    def get_portal_config() -> dict[str, Any]:
        return service.get_config()

    @router.post("/config")
    def save_portal_config(payload: PortalSaveUrlPayload) -> dict[str, Any]:
        saved = service.save_portal_url(payload.portal_url)
        return {"ok": True, "portal_url": saved, "preset_urls": list(service.PRESET_URLS)}

    @router.post("/open")
    def open_portal(payload: PortalOpenPayload | None = None) -> dict[str, Any]:
        url = payload.portal_url if payload else None
        persist = payload.persist_url if payload else True
        return service.open_portal_window(override_url=url, persist_url=persist)

    @router.post("/scan-dom")
    def scan_dom_or_two_tier(payload: PortalScanPayload) -> dict[str, Any]:
        ram_bytes = _decode_ram_base64(payload.image_base64)
        return service.scan_portal(
            page_url=payload.page_url,
            page_title=payload.page_title,
            html=payload.html,
            text=payload.text,
            tables=payload.tables,
            iframes=payload.iframes,
            cross_origin_iframes=payload.cross_origin_iframes,
            image_bytes=ram_bytes,
            mime_type=payload.mime_type,
        )

    @router.post("/scan-vision-ram")
    def scan_vision_ram_only(payload: PortalScanPayload) -> dict[str, Any]:
        ram_bytes = _decode_ram_base64(payload.image_base64)
        return service.scan_vision_ram(
            image_bytes=ram_bytes or b"",
            mime_type=payload.mime_type,
            page_url=payload.page_url,
            page_title=payload.page_title,
        )

    @router.get("/status")
    def get_portal_status() -> dict[str, Any]:
        pending_info = service.get_pending_scan()
        return {
            "window_open": service.is_window_open(),
            "portal_url": service.get_portal_url(),
            "scan_seq": pending_info["scan_seq"],
            "has_pending": bool(pending_info["pending"]),
        }

    @router.post("/scan-open")
    def scan_open_portal() -> dict[str, Any]:
        return service.scan_open_window()

    @router.get("/pending")
    def get_pending() -> dict[str, Any]:
        return service.get_pending_scan()

    @router.post("/apply")
    def apply_scan(payload: PortalApplyPayload | None = None) -> dict[str, Any]:
        if payload is None:
            return service.apply_scan()
        return service.apply_scan(
            schedule_items=payload.schedule_items,
            announcements=payload.announcements,
            tuition_items=payload.tuition_items,
        )

    @router.post("/dismiss")
    def dismiss_pending() -> dict[str, Any]:
        return service.dismiss_pending()

    return router
