"""FastAPI routes for school Portal sync & deduplicated approval."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from modules.portal.service import PortalService


class PortalOpenPayload(BaseModel):
    portal_url: str | None = Field(default=None, max_length=300)


class PortalScanPayload(BaseModel):
    page_url: str = Field(default="https://portal.edu.ut.edu.vn", max_length=500)
    page_title: str = Field(default="", max_length=300)
    html: str = Field(default="", max_length=2_000_000)
    text: str = Field(default="", max_length=500_000)
    tables: list[list[list[str]]] | None = None


class PortalApplyPayload(BaseModel):
    schedule_items: list[dict[str, Any]] | None = None
    announcements: list[dict[str, Any]] | None = None
    tuition_items: list[dict[str, Any]] | None = None


def create_portal_router(service: PortalService) -> APIRouter:
    router = APIRouter(prefix="/api/portal", tags=["portal"])

    @router.get("/config")
    def get_portal_config() -> dict[str, Any]:
        return {"portal_url": service.get_portal_url()}

    @router.post("/open")
    def open_portal(payload: PortalOpenPayload | None = None) -> dict[str, Any]:
        url = payload.portal_url if payload else None
        return service.open_portal_window(override_url=url)

    @router.post("/scan-dom")
    def scan_dom(payload: PortalScanPayload) -> dict[str, Any]:
        return service.scan_dom(
            page_url=payload.page_url,
            page_title=payload.page_title,
            html=payload.html,
            text=payload.text,
            tables=payload.tables,
        )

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
