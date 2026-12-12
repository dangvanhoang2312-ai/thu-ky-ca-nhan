"""FastAPI application shell mounting core security, auth routes, modules, and local web UI."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.config import ALLOWED_HOST, AppConfig
from core.database import DatabaseManager
from core.plugin_manager import AppContext, BaseModule, ModuleRegistry
from core.preferences import AUTO_BACKUP_MAX_FILES, PreferencesManager
from core.search import global_search
from core.security import SESSION_COOKIE_NAME, LocalhostAndAuthMiddleware, SecurityManager
from core.startup import is_windows_startup_enabled, set_windows_startup


class PinAuthPayload(BaseModel):
    pin: str = Field(..., min_length=4, max_length=64)


class PinChangePayload(BaseModel):
    current_pin: str = Field(default="")
    new_pin: str = Field(..., min_length=4, max_length=64)


class StartupTogglePayload(BaseModel):
    enabled: bool


def _create_auth_router(security: SecurityManager, registry: ModuleRegistry, context: AppContext) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["core"])

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "host": ALLOWED_HOST,
            "local_only": True,
            "app_birthday": getattr(context.config, "app_birthday", "05/12/2026"),
            "modules": [m.health() for m in registry.modules],
        }

    @router.get("/first-run-status")
    def first_run_status() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        has_prefs = False
        goals_cnt = 0
        sched_cnt = 0
        with context.db.session() as conn:
            pref_row = conn.execute(
                "SELECT 1 FROM user_preferences WHERE pref_key = ? LIMIT 1",
                (prefs_mgr.PREF_KEY,),
            ).fetchone()
            has_prefs = pref_row is not None
            goals_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM goals").fetchone()["c"])
            sched_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM schedule_items").fetchone()["c"])

        has_gemini_key = False
        sec_path = context.config.gemini_secret_path
        if sec_path.exists():
            try:
                sec_data = json.loads(sec_path.read_text(encoding="utf-8"))
                has_gemini_key = bool(str(sec_data.get("api_key") or "").strip())
            except Exception:
                has_gemini_key = False

        needs_setup = (not has_prefs) and (goals_cnt == 0) and (sched_cnt == 0) and (not has_gemini_key)
        return {"needs_setup": needs_setup}

    @router.get("/auth/status")
    def auth_status(request: Request) -> dict[str, Any]:
        pin_enabled = security.is_pin_enabled()
        authenticated = security.is_request_authenticated(request)
        return {
            "pin_enabled": pin_enabled,
            "authenticated": authenticated,
            "locked": pin_enabled and not authenticated,
        }

    @router.post("/auth/setup")
    def auth_setup(payload: PinChangePayload, response: Response) -> dict[str, Any]:
        if security.is_pin_enabled() and not security.verify_pin(payload.current_pin):
            raise HTTPException(status_code=403, detail="Mã PIN hiện tại không đúng.")
        try:
            security.set_pin(payload.new_pin)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        token = security.issue_session_token()
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="strict",
        )
        return {"ok": True, "pin_enabled": True, "authenticated": True, "token": token}

    @router.post("/auth/login")
    def auth_login(payload: PinAuthPayload, response: Response) -> dict[str, Any]:
        if not security.verify_pin(payload.pin):
            raise HTTPException(status_code=401, detail="Sai mã PIN/mật khẩu.")
        token = security.issue_session_token()
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="strict",
        )
        return {"ok": True, "authenticated": True, "token": token}

    @router.post("/auth/disable")
    def auth_disable(payload: PinAuthPayload, response: Response) -> dict[str, Any]:
        if not security.disable_pin(payload.pin):
            raise HTTPException(status_code=403, detail="Mã PIN hiện tại không đúng.")
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"ok": True, "pin_enabled": False}

    @router.post("/auth/lock")
    def auth_lock(response: Response) -> dict[str, Any]:
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"ok": True, "locked": security.is_pin_enabled()}

    @router.get("/preferences")
    def get_preferences() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        return prefs_mgr.get_all()

    @router.patch("/preferences")
    def update_preferences(payload: dict[str, Any]) -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        updated = prefs_mgr.update(payload)
        context.emit_event("preferences_updated", updated)
        return updated

    @router.post("/preferences/reset")
    def reset_preferences() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        updated = prefs_mgr.reset_defaults()
        context.emit_event("preferences_updated", updated)
        return updated

    @router.get("/backup/export")
    def export_backup() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        return prefs_mgr.export_backup()

    @router.post("/backup/restore")
    def restore_backup(payload: dict[str, Any]) -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        try:
            return prefs_mgr.restore_backup(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/backup/auto-list")
    def list_auto_backups() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        return {
            "backups": prefs_mgr.list_auto_backups(),
            "max_keep": AUTO_BACKUP_MAX_FILES,
        }

    @router.post("/backup/auto-now")
    def create_auto_backup_now() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        return prefs_mgr.create_auto_backup(max_keep=AUTO_BACKUP_MAX_FILES, min_interval_seconds=0)

    @router.post("/backup/auto-restore/{filename}")
    def restore_auto_backup(filename: str) -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        try:
            return prefs_mgr.restore_auto_backup(filename)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/search")
    def search_all(q: str = "", limit: int = 24, types: str = "") -> dict[str, Any]:
        type_list = [t.strip() for t in str(types or "").split(",") if t.strip()] or None
        return global_search(context.db, q, limit=limit, types=type_list)

    @router.get("/system/startup")
    def get_startup_status() -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        actual_enabled = is_windows_startup_enabled()
        return {
            "enabled": actual_enabled,
            "pref_enabled": bool((prefs_mgr.get_all().get("system") or {}).get("run_on_windows_startup", False)),
        }

    @router.post("/system/startup")
    def toggle_startup_status(payload: StartupTogglePayload) -> dict[str, Any]:
        prefs_mgr: PreferencesManager = context.get_service("preferences")
        try:
            res = set_windows_startup(enabled=bool(payload.enabled))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        prefs_mgr.update({"system": {"run_on_windows_startup": bool(res["enabled"])}})
        return res

    @router.get("/system/storage")
    def get_storage_stats() -> dict[str, Any]:
        return context.db.get_storage_stats()

    @router.post("/system/vacuum")
    def optimize_storage() -> dict[str, Any]:
        return context.db.optimize_storage(
            captures_dir=context.config.captures_dir,
            log_path=context.config.db_path.parent / "desktop_runtime.log",
        )

    return router


def create_app(
    config: AppConfig,
    modules: list[BaseModule],
    start_backgrounds: bool = False,
) -> tuple[FastAPI, ModuleRegistry, AppContext]:
    """Build and wire the FastAPI app with core services and feature modules."""
    if config.host != ALLOWED_HOST:
        raise ValueError(f"SECURITY VIOLATION: Refusing to start on non-loopback host '{config.host}'.")

    config.ensure_dirs()
    db = DatabaseManager(config.db_path)
    security = SecurityManager(db)
    prefs_mgr = PreferencesManager(db)
    context = AppContext(config=config, db=db, security=security)
    context.register_service("preferences", prefs_mgr)
    registry = ModuleRegistry(context)

    for mod in modules:
        registry.register(mod)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_backgrounds:
            try:
                prefs_mgr.create_auto_backup(max_keep=AUTO_BACKUP_MAX_FILES, min_interval_seconds=6 * 3600)
            except Exception:
                pass
            registry.start_all_backgrounds()
        try:
            yield
        finally:
            if start_backgrounds:
                registry.stop_all_backgrounds()

    app = FastAPI(
        title=config.app_name,
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.context = context
    app.state.registry = registry

    app.add_middleware(LocalhostAndAuthMiddleware, security=security)
    app.include_router(_create_auth_router(security, registry, context))

    for mod in registry.modules:
        router = mod.get_router()
        if router is not None:
            app.include_router(router)

    if config.web_dir.exists():
        @app.get("/", include_in_schema=False)
        def serve_index():
            return FileResponse(config.web_dir / "index.html")

        app.mount("/static", StaticFiles(directory=str(config.web_dir)), name="static")

    if config.assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(config.assets_dir)), name="assets")

    mobile_dir = config.web_dir.parent / "mobile"
    if mobile_dir.exists():
        app.mount("/mobile", StaticFiles(directory=str(mobile_dir), html=True), name="mobile")

    return app, registry, context
