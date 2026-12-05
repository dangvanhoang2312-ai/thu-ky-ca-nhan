"""Main entry point for the Local-Only Personal Assistant (127.0.0.1)."""

from __future__ import annotations

import argparse
import os
import socket
import threading
import time
import webbrowser

import uvicorn

from core.config import ALLOWED_HOST, load_config
from core.server import create_app
from modules import build_default_modules


def _find_free_loopback_port(preferred_port: int) -> int:
    """Bind strictly on 127.0.0.1 to verify port availability."""
    for candidate in [preferred_port] + list(range(preferred_port + 1, preferred_port + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((ALLOWED_HOST, candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError(f"Không tìm thấy cổng trống trên {ALLOWED_HOST}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Trợ lý Cá nhân & Tối ưu Lịch trình Cục bộ (127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Cổng cục bộ trên 127.0.0.1 (mặc định 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt khi khởi động")
    parser.add_argument("--headless", action="store_true", help="Tắt System Tray và Hotkey nền")
    args = parser.parse_args()

    preliminary = load_config(port=args.port)
    chosen_port = _find_free_loopback_port(preliminary.port)
    config = load_config(port=chosen_port)

    server_ref: dict[str, uvicorn.Server] = {}

    def _shutdown():
        srv = server_ref.get("server")
        if srv is not None:
            srv.should_exit = True

    modules = build_default_modules(
        enable_desktop_hotkey=not args.headless,
        enable_tray=not args.headless,
        send_os_toast=not args.headless,
        on_quit=_shutdown,
    )

    app, _registry, _ctx = create_app(
        config=config,
        modules=modules,
        start_backgrounds=not args.headless,
    )

    uv_config = uvicorn.Config(
        app=app,
        host=ALLOWED_HOST,  # Strictly 127.0.0.1 — never 0.0.0.0
        port=config.port,
        log_level="info",
    )
    server = uvicorn.Server(uv_config)
    server_ref["server"] = server

    url = f"http://{ALLOWED_HOST}:{config.port}/"
    print(f"============================================================")
    print(f" {config.app_name}")
    print(f" Đang chạy cục bộ duy nhất tại: {url}")
    print(f" Dữ liệu SQLite: {config.db_path}")
    if not args.headless:
        print(f" Phím tắt chụp vùng màn hình: Ctrl + Shift + S")
    print(f"============================================================")

    if not args.no_browser:
        def _open_browser():
            time.sleep(1.1)
            webbrowser.open(url)
        threading.Thread(target=_open_browser, daemon=True).start()

    server.run()


if __name__ == "__main__":
    main()
