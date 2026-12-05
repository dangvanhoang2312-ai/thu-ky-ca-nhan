"""Automatic startup cleanup for temporary logs, leftover captures, and superseded upgrade artifacts.

Strictly preserves SQLite database files, condensed notes, and local Gemini API keys.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from core.config import AppConfig
from core.database import DatabaseManager

TEMP_MAX_AGE_SECONDS = 3 * 86400        # 3 days for temp/log/system files
UPGRADE_MAX_AGE_SECONDS = 1 * 86400     # 1 day for superseded upgrade files/rows
PROTECTED_FILENAMES = frozenset({
    "assistant.db",
    "assistant.db-wal",
    "assistant.db-shm",
    "gemini_secret.json",
})


def run_periodic_cleanup(
    config: AppConfig,
    db: DatabaseManager | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Delete expired temp/log files (>3d) and superseded upgrade files/records (>1d) safely."""
    now = now_ts if now_ts is not None else time.time()
    removed_temp: list[str] = []
    removed_superseded: list[str] = []
    purged_capture_rows = 0

    data_dir = Path(config.db_path).parent
    captures_dir = Path(config.captures_dir)
    root_dir = Path(__file__).resolve().parent.parent

    # 1. Remove temp/log/cache files older than 3 days (never touch protected files)
    temp_dirs = [data_dir, captures_dir, captures_dir / "qa_images"]
    for folder in temp_dirs:
        if not folder.exists() or not folder.is_dir():
            continue
        for entry in folder.iterdir():
            if not entry.is_file():
                continue
            if entry.name in PROTECTED_FILENAMES:
                continue
            is_temp_target = (
                folder == captures_dir
                or folder.name == "qa_images"
                or entry.suffix.lower() in (".log", ".tmp", ".temp")
            )
            if not is_temp_target:
                continue
            try:
                age = now - entry.stat().st_mtime
                if age >= TEMP_MAX_AGE_SECONDS:
                    entry.unlink(missing_ok=True)
                    removed_temp.append(entry.name)
            except OSError:
                pass

    # 2. Remove superseded legacy/upgrade files older than 1 day
    upgrade_targets = [
        p for d in (root_dir, data_dir) if d.exists()
        for p in d.iterdir()
        if p.is_file()
        and p.name not in PROTECTED_FILENAMES
        and (
            p.name.startswith("TroLyLichTrinh")
            or p.suffix.lower() in (".bak", ".old", ".orig")
        )
    ]
    for entry in upgrade_targets:
        try:
            age = now - entry.stat().st_mtime
            if age >= UPGRADE_MAX_AGE_SECONDS:
                entry.unlink(missing_ok=True)
                removed_superseded.append(entry.name)
        except OSError:
            pass

    # 3. Purge superseded processed capture drafts older than 1 day (preserves notes & schedule_items)
    if db is not None:
        cutoff_iso = (datetime.fromtimestamp(now) - timedelta(seconds=UPGRADE_MAX_AGE_SECONDS)).isoformat(timespec="seconds")
        try:
            with db.session() as conn:
                cur = conn.execute(
                    """
                    DELETE FROM captures
                    WHERE status IN ('confirmed', 'dismissed') AND created_at < ?
                    """,
                    (cutoff_iso,),
                )
                purged_capture_rows = cur.rowcount or 0
        except Exception:
            purged_capture_rows = 0

    return {
        "removed_temp_files": removed_temp,
        "removed_superseded_files": removed_superseded,
        "purged_capture_rows": purged_capture_rows,
    }
