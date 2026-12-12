"""Local-only configuration and strict network security enforcement."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = BASE_DIR

ASSETS_DIR = BUNDLE_DIR / "assets"
WEB_DIR = BUNDLE_DIR / "web"
DATA_DIR = BASE_DIR / "data"
CAPTURES_DIR = DATA_DIR / "captures"
DEFAULT_DB_PATH = DATA_DIR / "assistant.db"
DEFAULT_GEMINI_SECRET_PATH = DATA_DIR / "gemini_secret.json"

# Absolute security constraint: local loopback ONLY.
ALLOWED_HOST = "127.0.0.1"
ALLOWED_CLIENT_HOSTS = {"127.0.0.1", "::1", "testclient"}
DEFAULT_PORT = 8765


@dataclass(frozen=True)
class AppConfig:
    """Immutable application configuration enforcing local-only execution."""

    host: str = ALLOWED_HOST
    port: int = DEFAULT_PORT
    db_path: Path = DEFAULT_DB_PATH
    captures_dir: Path = CAPTURES_DIR
    web_dir: Path = WEB_DIR
    assets_dir: Path = ASSETS_DIR
    gemini_secret_path: Path = DEFAULT_GEMINI_SECRET_PATH
    hotkey: str = "<ctrl>+<shift>+s"
    app_name: str = "Thư ký của Hoàng"
    app_id: str = "hoang.local.assistant.v2"
    app_birthday: str = "05/12/2026"

    def __post_init__(self) -> None:
        if self.host != ALLOWED_HOST:
            raise ValueError(
                f"SECURITY VIOLATION: Host must strictly be '{ALLOWED_HOST}', got '{self.host}'. "
                "Binding to 0.0.0.0 or external interfaces is strictly forbidden."
            )

    def ensure_dirs(self) -> None:
        """Create local storage directories if they do not exist."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.gemini_secret_path.parent.mkdir(parents=True, exist_ok=True)


def load_config(port: int | None = None, db_path: Path | None = None) -> AppConfig:
    """Load configuration while rejecting any non-127.0.0.1 host override."""
    env_host = os.environ.get("LPA_HOST", ALLOWED_HOST).strip()
    if env_host != ALLOWED_HOST:
        raise ValueError(
            f"SECURITY VIOLATION: LPA_HOST='{env_host}' is forbidden. Only '{ALLOWED_HOST}' is allowed."
        )
    env_port = port if port is not None else int(os.environ.get("LPA_PORT", DEFAULT_PORT))
    resolved_db = db_path if db_path is not None else Path(os.environ.get("LPA_DB_PATH", str(DEFAULT_DB_PATH)))
    secret_path = resolved_db.parent / "gemini_secret.json"
    cfg = AppConfig(host=ALLOWED_HOST, port=env_port, db_path=resolved_db, gemini_secret_path=secret_path)
    cfg.ensure_dirs()
    return cfg
