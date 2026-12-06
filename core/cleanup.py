"""Data preservation helper (automatic deletion is strictly disabled).

Per `.agent/rules/project-rules.md`, all user tasks, notes, captures, logs, and SQLite
records must remain 100% preserved unless explicitly deleted by the user.
"""

from __future__ import annotations

from typing import Any

from core.config import AppConfig
from core.database import DatabaseManager


def run_periodic_cleanup(
    config: AppConfig,
    db: DatabaseManager | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """No-op stub retained for API compatibility; never deletes files or SQLite rows."""
    _ = (config, db, now_ts)
    return {
        "removed_temp_files": [],
        "removed_superseded_files": [],
        "purged_capture_rows": 0,
        "auto_delete_disabled": True,
    }
