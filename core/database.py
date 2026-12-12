"""SQLite database management, schema definition, and thread-safe access."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
PRAGMA auto_vacuum = INCREMENTAL;
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
    keywords TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'day',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fixed_routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    days_of_week TEXT NOT NULL DEFAULT 'daily',
    category TEXT NOT NULL DEFAULT 'routine',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS free_time_activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    est_minutes INTEGER NOT NULL DEFAULT 30 CHECK(est_minutes > 0),
    priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'task',
    target_date TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    duration_minutes INTEGER NOT NULL DEFAULT 60,
    priority INTEGER NOT NULL DEFAULT 3 CHECK(priority BETWEEN 1 AND 5),
    status TEXT NOT NULL DEFAULT 'pending',
    source TEXT NOT NULL DEFAULT 'manual',
    goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    location TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    time_category TEXT NOT NULL DEFAULT '',
    fingerprint TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_date_status ON schedule_items(target_date, status);
CREATE INDEX IF NOT EXISTS idx_schedule_date_start ON schedule_items(target_date, start_time);
CREATE INDEX IF NOT EXISTS idx_schedule_goal ON schedule_items(goal_id);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'manual',
    capture_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notes_created ON notes(created_at DESC);

CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_type TEXT NOT NULL,
    file_path TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL DEFAULT '',
    user_prompt TEXT NOT NULL DEFAULT '',
    inferred_category TEXT NOT NULL DEFAULT 'unclear',
    analysis_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending_review',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_captures_created ON captures(created_at DESC);

CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    essence_summary TEXT NOT NULL DEFAULT '',
    domain_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES qa_categories(id) ON DELETE CASCADE,
    subtopic TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    image_path TEXT NOT NULL DEFAULT '',
    sources_json TEXT NOT NULL DEFAULT '[]',
    classification_reason TEXT NOT NULL DEFAULT '',
    search_engine TEXT NOT NULL DEFAULT 'web',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qa_items_category ON qa_items(category_id, id DESC);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date TEXT NOT NULL,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_date ON activity_logs(log_date, id DESC);

CREATE TABLE IF NOT EXISTS daily_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    summary_date TEXT NOT NULL UNIQUE,
    completed_count INTEGER NOT NULL DEFAULT 0,
    pending_count INTEGER NOT NULL DEFAULT 0,
    total_completed_minutes INTEGER NOT NULL DEFAULT 0,
    summary_text TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_morning_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date TEXT NOT NULL UNIQUE,
    sleep_time TEXT NOT NULL,
    wake_time TEXT NOT NULL,
    morning_summary TEXT NOT NULL DEFAULT '',
    sleep_minutes INTEGER NOT NULL DEFAULT 420,
    hygiene_minutes INTEGER NOT NULL DEFAULT 45,
    work_offset_minutes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS time_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date TEXT NOT NULL,
    checkin_time TEXT NOT NULL,
    category TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 30,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_time_checkins_date ON time_checkins(log_date, id DESC);

CREATE TABLE IF NOT EXISTS daily_knowledge_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_date TEXT NOT NULL UNIQUE,
    raw_input TEXT NOT NULL DEFAULT '',
    core_points_json TEXT NOT NULL DEFAULT '[]',
    condensed_text TEXT NOT NULL DEFAULT '',
    source_engine TEXT NOT NULL DEFAULT 'local',
    updated_at TEXT NOT NULL,
    is_locked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS daily_routine_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    override_date TEXT NOT NULL,
    routine_key TEXT NOT NULL,
    title TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'routine',
    updated_at TEXT NOT NULL,
    UNIQUE(override_date, routine_key)
);

CREATE INDEX IF NOT EXISTS idx_routine_overrides_date ON daily_routine_overrides(override_date);
CREATE INDEX IF NOT EXISTS idx_routine_overrides_date_key ON daily_routine_overrides(override_date, routine_key);

CREATE TABLE IF NOT EXISTS user_preferences (
    pref_key TEXT PRIMARY KEY,
    pref_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voice_lexicon (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wrong_phrase TEXT NOT NULL UNIQUE,
    correct_phrase TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    hit_count INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actual_time_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    start_min INTEGER NOT NULL,
    end_min INTEGER NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'checkin',
    task_id INTEGER REFERENCES schedule_items(id) ON DELETE SET NULL,
    plan_conflict INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_actual_time_logs_date ON actual_time_logs(log_date, start_min);
CREATE INDEX IF NOT EXISTS idx_actual_time_logs_date_cat ON actual_time_logs(log_date, category, start_min);

CREATE TABLE IF NOT EXISTS discipline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_date TEXT NOT NULL,
    event_type TEXT NOT NULL,
    task_id INTEGER REFERENCES schedule_items(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_discipline_events_date ON discipline_events(event_date, event_type);

CREATE TABLE IF NOT EXISTS mood_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    mood_label TEXT NOT NULL DEFAULT 'neutral',
    score INTEGER NOT NULL DEFAULT 3,
    compact_note TEXT NOT NULL,
    mood_words TEXT NOT NULL DEFAULT '',
    mood_groups TEXT NOT NULL DEFAULT '',
    intensity TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mood_entries_date ON mood_entries(entry_date, id DESC);

CREATE TABLE IF NOT EXISTS daily_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_date TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_daily_notes_date ON daily_notes(note_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS proactive_pings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ping_date TEXT NOT NULL,
    ping_time TEXT NOT NULL,
    ping_min INTEGER NOT NULL,
    channel TEXT NOT NULL DEFAULT 'in_app',
    response_category TEXT NOT NULL DEFAULT '',
    responded_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_proactive_pings_date ON proactive_pings(ping_date, id DESC);

CREATE TABLE IF NOT EXISTS finance_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    account_group TEXT NOT NULL,
    asset_subtype TEXT NOT NULL DEFAULT 'general',
    balance REAL NOT NULL DEFAULT 0,
    stock_symbol TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL DEFAULT 0,
    cost_price REAL NOT NULL DEFAULT 0,
    current_price REAL NOT NULL DEFAULT 0,
    last_price_at TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS finance_debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    debt_type TEXT NOT NULL,
    counterparty TEXT NOT NULL,
    principal REAL NOT NULL CHECK(principal > 0),
    remaining REAL NOT NULL CHECK(remaining >= 0),
    account_id INTEGER REFERENCES finance_accounts(id) ON DELETE SET NULL,
    debt_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_debts_type_status ON finance_debts(debt_type, status);

CREATE TABLE IF NOT EXISTS finance_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_date TEXT NOT NULL,
    tx_type TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount > 0),
    account_id INTEGER REFERENCES finance_accounts(id) ON DELETE SET NULL,
    target_account_id INTEGER REFERENCES finance_accounts(id) ON DELETE SET NULL,
    debt_id INTEGER REFERENCES finance_debts(id) ON DELETE SET NULL,
    counterparty TEXT NOT NULL DEFAULT '',
    stock_quantity REAL NOT NULL DEFAULT 0,
    stock_price REAL NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    undo_meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_tx_date ON finance_transactions(tx_date DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_finance_tx_type_date ON finance_transactions(tx_type, tx_date);

CREATE TABLE IF NOT EXISTS finance_nav_snapshots (
    snapshot_date TEXT PRIMARY KEY,
    total_assets REAL NOT NULL DEFAULT 0,
    total_receivables REAL NOT NULL DEFAULT 0,
    total_liabilities REAL NOT NULL DEFAULT 0,
    nav REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS finance_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_type TEXT NOT NULL,
    period_key TEXT NOT NULL UNIQUE,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    total_income REAL NOT NULL DEFAULT 0,
    expense_consumption REAL NOT NULL DEFAULT 0,
    expense_liability REAL NOT NULL DEFAULT 0,
    expense_asset REAL NOT NULL DEFAULT 0,
    real_spend REAL NOT NULL DEFAULT 0,
    net_cashflow REAL NOT NULL DEFAULT 0,
    accumulation_rate_pct REAL NOT NULL DEFAULT 0,
    nav_start REAL NOT NULL DEFAULT 0,
    nav_end REAL NOT NULL DEFAULT 0,
    nav_delta REAL NOT NULL DEFAULT 0,
    nav_delta_pct REAL NOT NULL DEFAULT 0,
    ai_commentary TEXT NOT NULL DEFAULT '',
    source_engine TEXT NOT NULL DEFAULT 'local',
    report_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    target_date TEXT NOT NULL DEFAULT '',
    start_time TEXT,
    end_time TEXT,
    duration_minutes INTEGER NOT NULL DEFAULT 60,
    status TEXT NOT NULL DEFAULT 'pending',
    schedule_item_id INTEGER REFERENCES schedule_items(id) ON DELETE SET NULL,
    source_note_id INTEGER,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plan_steps_goal ON plan_steps(goal_id, sort_order, id);
CREATE INDEX IF NOT EXISTS idx_plan_steps_sched ON plan_steps(schedule_item_id);
"""


def utc_now_iso() -> str:
    """Return local ISO-8601 timestamp string."""
    return datetime.now().isoformat(timespec="seconds")


class DatabaseManager:
    """Thread-safe SQLite manager with row factory and clean transaction handling."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """Provide a transactional SQLite connection."""
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create database tables and apply non-destructive schema migrations."""
        with self.session() as conn:
            if int(conn.execute("PRAGMA page_count;").fetchone()[0]) == 0:
                conn.execute("PRAGMA auto_vacuum = INCREMENTAL;")
            conn.executescript(SCHEMA_SQL)
            # Safe additive migration for existing DBs
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(qa_items)").fetchall()}
            if "image_path" not in cols:
                conn.execute("ALTER TABLE qa_items ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")
            goal_cols = {r["name"] for r in conn.execute("PRAGMA table_info(goals)").fetchall()}
            if "scope" not in goal_cols:
                conn.execute("ALTER TABLE goals ADD COLUMN scope TEXT NOT NULL DEFAULT 'day'")
            if "est_minutes" not in goal_cols:
                conn.execute("ALTER TABLE goals ADD COLUMN est_minutes INTEGER NOT NULL DEFAULT 60")
            if "parent_id" not in goal_cols:
                conn.execute("ALTER TABLE goals ADD COLUMN parent_id INTEGER")
            if "source_note_id" not in goal_cols:
                conn.execute("ALTER TABLE goals ADD COLUMN source_note_id INTEGER")
            if "period_label" not in goal_cols:
                conn.execute("ALTER TABLE goals ADD COLUMN period_label TEXT NOT NULL DEFAULT ''")
            kr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(daily_knowledge_reviews)").fetchall()}
            if "is_locked" not in kr_cols:
                conn.execute("ALTER TABLE daily_knowledge_reviews ADD COLUMN is_locked INTEGER NOT NULL DEFAULT 0")
            morning_cols = {r["name"] for r in conn.execute("PRAGMA table_info(daily_morning_logs)").fetchall()}
            if "work_offset_minutes" not in morning_cols:
                conn.execute("ALTER TABLE daily_morning_logs ADD COLUMN work_offset_minutes INTEGER NOT NULL DEFAULT 0")
            sched_cols = {r["name"] for r in conn.execute("PRAGMA table_info(schedule_items)").fetchall()}
            if "time_category" not in sched_cols:
                conn.execute("ALTER TABLE schedule_items ADD COLUMN time_category TEXT NOT NULL DEFAULT ''")
            mood_cols = {r["name"] for r in conn.execute("PRAGMA table_info(mood_entries)").fetchall()}
            if "mood_words" not in mood_cols:
                conn.execute("ALTER TABLE mood_entries ADD COLUMN mood_words TEXT NOT NULL DEFAULT ''")
            if "mood_groups" not in mood_cols:
                conn.execute("ALTER TABLE mood_entries ADD COLUMN mood_groups TEXT NOT NULL DEFAULT ''")
            if "intensity" not in mood_cols:
                conn.execute("ALTER TABLE mood_entries ADD COLUMN intensity TEXT NOT NULL DEFAULT ''")

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Fetch a single setting value by key."""
        with self.session() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        """Insert or update a setting value."""
        now = utc_now_iso()
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO app_settings(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )

    @staticmethod
    def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        """Convert SQLite rows into plain dictionaries."""
        return [dict(r) for r in rows]

    def _measure_db_disk_bytes(self) -> dict[str, int]:
        """Measure actual disk bytes of the SQLite file and its WAL/SHM sidecars."""
        db_b = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal_path = Path(f"{self.db_path}-wal")
        shm_path = Path(f"{self.db_path}-shm")
        wal_b = wal_path.stat().st_size if wal_path.exists() else 0
        shm_b = shm_path.stat().st_size if shm_path.exists() else 0
        return {
            "db_bytes": int(db_b),
            "wal_bytes": int(wal_b),
            "shm_bytes": int(shm_b),
            "total_bytes": int(db_b + wal_b + shm_b),
        }

    def get_storage_stats(self) -> dict[str, Any]:
        """Return SQLite storage size, auto_vacuum mode, page count, and freelist stats."""
        disk = self._measure_db_disk_bytes()
        with self.session() as conn:
            av = int(conn.execute("PRAGMA auto_vacuum;").fetchone()[0])
            pc = int(conn.execute("PRAGMA page_count;").fetchone()[0])
            fc = int(conn.execute("PRAGMA freelist_count;").fetchone()[0])
        mode_map = {0: "NONE", 1: "FULL", 2: "INCREMENTAL"}
        return {
            **disk,
            "auto_vacuum_mode": mode_map.get(av, str(av)),
            "page_count": pc,
            "freelist_count": fc,
        }

    def optimize_storage(
        self,
        captures_dir: Path | None = None,
        log_path: Path | None = None,
    ) -> dict[str, Any]:
        """Safely reclaim unused SQLite space (VACUUM + INCREMENTAL) and trim runtime logs/temp files without deleting any user data."""
        before_disk = self._measure_db_disk_bytes()
        db_bytes_before = before_disk["total_bytes"]

        conn = sqlite3.connect(str(self.db_path), timeout=20.0, isolation_level=None)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL;")
            conn.execute("PRAGMA optimize;")
            conn.execute("VACUUM;")
            conn.execute("PRAGMA incremental_vacuum;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            qc_row = conn.execute("PRAGMA quick_check;").fetchone()
            integrity_ok = bool(qc_row and str(qc_row[0]).lower() == "ok")
            av = int(conn.execute("PRAGMA auto_vacuum;").fetchone()[0])
        finally:
            conn.close()

        temp_files_removed = 0
        if captures_dir is not None and Path(captures_dir).exists():
            for fp in Path(captures_dir).iterdir():
                if fp.is_file():
                    try:
                        fp.unlink()
                        temp_files_removed += 1
                    except OSError:
                        pass

        log_trimmed_bytes = 0
        if log_path is not None and Path(log_path).exists() and Path(log_path).is_file():
            try:
                raw_log = Path(log_path).read_bytes()
                if len(raw_log) > 64 * 1024:
                    tail = raw_log[-(32 * 1024) :]
                    # Align to first newline to avoid cutting mid-UTF8 line
                    nl = tail.find(b"\n")
                    if nl != -1 and nl + 1 < len(tail):
                        tail = tail[nl + 1 :]
                    log_trimmed_bytes = max(0, len(raw_log) - len(tail))
                    Path(log_path).write_bytes(tail)
            except OSError:
                pass

        after_disk = self._measure_db_disk_bytes()
        db_bytes_after = after_disk["total_bytes"]
        mode_map = {0: "NONE", 1: "FULL", 2: "INCREMENTAL"}
        return {
            "ok": integrity_ok,
            "db_bytes_before": db_bytes_before,
            "db_bytes_after": db_bytes_after,
            "saved_bytes": max(0, db_bytes_before - db_bytes_after),
            "log_trimmed_bytes": log_trimmed_bytes,
            "temp_files_removed": temp_files_removed,
            "auto_vacuum_mode": mode_map.get(av, str(av)),
            "integrity_ok": integrity_ok,
            "details": after_disk,
        }
