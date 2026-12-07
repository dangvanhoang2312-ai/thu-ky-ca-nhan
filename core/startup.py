"""Manage user-level Windows Startup shortcut (.lnk) without requiring Admin rights."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from core.config import BASE_DIR
from core.win_icon import APP_USER_MODEL_ID

STARTUP_SHORTCUT_NAME = "Thư ký của Hoàng.lnk"


def get_windows_startup_dir(startup_dir: Path | None = None) -> Path:
    """Return the per-user Windows Startup folder (no Admin permissions needed)."""
    if startup_dir is not None:
        return Path(startup_dir)
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def get_startup_shortcut_path(startup_dir: Path | None = None) -> Path:
    return get_windows_startup_dir(startup_dir) / STARTUP_SHORTCUT_NAME


def is_windows_startup_enabled(startup_dir: Path | None = None) -> bool:
    return get_startup_shortcut_path(startup_dir).exists()


def set_windows_startup(
    enabled: bool,
    project_dir: Path | None = None,
    startup_dir: Path | None = None,
) -> dict[str, Any]:
    """Create or remove the user-level Windows Startup shortcut launching minimized to Tray."""
    dest = get_startup_shortcut_path(startup_dir)
    if not enabled:
        removed = False
        if dest.exists():
            dest.unlink()
            removed = True
        return {
            "enabled": False,
            "removed": removed,
            "shortcut_path": str(dest),
        }

    proj = (project_dir or BASE_DIR).resolve()
    pythonw = proj / ".venv" / "Scripts" / "pythonw.exe"
    vbs = proj / "launch_silent.vbs"
    icon_path = proj / "assets" / "icon.ico"

    target_exe = str(pythonw if pythonw.exists() else Path(sys.executable).with_name("pythonw.exe"))
    arguments = "main.py --start-minimized"
    if not Path(target_exe).exists():
        if vbs.exists():
            target_exe = "wscript.exe"
            arguments = f'"{vbs}" --start-minimized'
        else:
            target_exe = sys.executable
            arguments = "main.py --start-minimized"

    esc = lambda s: s.replace("'", "''")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        ascii_tmp_lnk = Path(tmpdir) / "startup_assistant.lnk"
        icon_loc = f"{icon_path},0" if icon_path.exists() else f"{target_exe},0"
        ps_lines = [
            "$ErrorActionPreference = 'Stop'",
            "$ws = New-Object -ComObject WScript.Shell",
            f"$sc = $ws.CreateShortcut('{esc(str(ascii_tmp_lnk))}')",
            f"$sc.TargetPath = '{esc(target_exe)}'",
            f"$sc.Arguments = '{esc(arguments)}'",
            f"$sc.WorkingDirectory = '{esc(str(proj))}'",
            f"$sc.IconLocation = '{esc(icon_loc)}'",
            "$sc.Description = 'Thu ky cua Hoang - Khoi dong ngam'",
            "$sc.WindowStyle = 7",
            "$sc.Save()",
        ]
        encoded = base64.b64encode("\n".join(ps_lines).encode("utf-16le")).decode("ascii")
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not ascii_tmp_lnk.exists():
            raise RuntimeError(f"Không tạo được shortcut Startup: {res.stderr.strip() or res.stdout.strip()}")
        shutil.copy2(ascii_tmp_lnk, dest)

    return {
        "enabled": True,
        "created": True,
        "shortcut_path": str(dest),
        "app_id": APP_USER_MODEL_ID,
    }
