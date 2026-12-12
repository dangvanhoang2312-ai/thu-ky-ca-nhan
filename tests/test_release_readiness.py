"""Tests for clean multi-platform release readiness (Windows/PWA/Android), first-run onboarding, and privacy barrier."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from core.config import AppConfig
from core.server import create_app
from modules import build_default_modules

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_first_run_status_lifecycle(tmp_path: Path) -> None:
    cfg = AppConfig(
        host="127.0.0.1",
        port=8798,
        db_path=tmp_path / "fresh.db",
        captures_dir=tmp_path / "captures",
        gemini_secret_path=tmp_path / "gemini_secret.json",
    )
    modules = build_default_modules(enable_desktop_hotkey=False, enable_tray=False, send_os_toast=False)
    app, _registry, _ctx = create_app(cfg, modules, start_backgrounds=False)
    with TestClient(app) as client:
        res = client.get("/api/first-run-status")
        assert res.status_code == 200
        assert res.json() == {"needs_setup": True}

        patch_res = client.patch(
            "/api/preferences",
            json={"profile": {"user_name": "Lan", "pronoun": "chị"}},
        )
        assert patch_res.status_code == 200

        res_after = client.get("/api/first-run-status")
        assert res_after.status_code == 200
        assert res_after.json() == {"needs_setup": False}


def test_mobile_pwa_clean_icons_and_cache_version() -> None:
    mobile_dir = REPO_ROOT / "mobile"
    for forbidden_name in (".env", "assistant.db", "gemini_secret.json"):
        assert not (mobile_dir / forbidden_name).exists()

    for file_path in mobile_dir.rglob("*"):
        if file_path.is_file() and file_path.suffix in {".html", ".js", ".css", ".json"}:
            text = file_path.read_text(encoding="utf-8")
            assert "AIzaSy" not in text

    sw_text = (mobile_dir / "service-worker.js").read_text(encoding="utf-8")
    assert 'CACHE_NAME = "thuky-andromeda-pwa-v3"' in sw_text

    manifest = json.loads((mobile_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "Thư ký cá nhân"

    assert (mobile_dir / "icons" / "apple-touch-icon.png").exists()
    assert (mobile_dir / "icons" / "icon-192.png").exists()
    assert (mobile_dir / "icons" / "icon-512.png").exists()

    html_text = (mobile_dir / "index.html").read_text(encoding="utf-8")
    assert "apple-touch-icon" in html_text
    assert "m-welcome-modal" in html_text


def test_release_workflows_gitignore_and_guide() -> None:
    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "release/" in gitignore_text

    pages_yml = REPO_ROOT / ".github" / "workflows" / "deploy-pages.yml"
    assert pages_yml.exists()
    pages_text = pages_yml.read_text(encoding="utf-8")
    assert "actions/deploy-pages@v4" in pages_text
    assert "path: mobile" in pages_text

    apk_yml = REPO_ROOT / ".github" / "workflows" / "build-android-apk.yml"
    assert apk_yml.exists()
    apk_text = apk_yml.read_text(encoding="utf-8")
    assert "ThuKyCaNhan_Android.apk" in apk_text
    assert "actions/upload-artifact@v4" in apk_text

    guide = REPO_ROOT / "HUONG_DAN_GUI_BAN_BE.md"
    assert guide.exists()
    guide_lines = guide.read_text(encoding="utf-8").splitlines()
    assert len(guide_lines) < 25
    guide_text = "\n".join(guide_lines)
    assert "ThuKyCaNhan_Windows.zip" in guide_text
    assert "ThuKyCaNhan_Android.apk" in guide_text
