"""Main entry point for the Local-Only Standalone Desktop Personal Assistant (127.0.0.1)."""

from __future__ import annotations

import argparse
import ctypes
import io
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from core.config import ALLOWED_HOST, DATA_DIR, load_config
from core.server import create_app
from modules import build_default_modules


def _set_windows_app_user_model_id(app_id: str) -> None:
    """Detach Windows Taskbar grouping/icon from pythonw.exe using explicit AppUserModelID."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _ensure_safe_stdio_for_pythonw() -> None:
    """When launched via pythonw.exe on Windows, sys.stdout/stderr are None; redirect to local log."""
    if sys.stdout is None or sys.stderr is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log_file = open(DATA_DIR / "desktop_runtime.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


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


def _wait_for_local_server(url: str, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    health_url = f"{url.rstrip('/')}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def main() -> None:
    _ensure_safe_stdio_for_pythonw()

    parser = argparse.ArgumentParser(description="Trợ lý Cá nhân & Tối ưu Lịch trình Cục bộ (127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Cổng cục bộ trên 127.0.0.1 (mặc định 8765)")
    parser.add_argument("--browser", action="store_true", help="Mở bằng trình duyệt thay vì cửa sổ desktop pywebview")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở cửa sổ/trình duyệt")
    parser.add_argument("--headless", action="store_true", help="Chạy server nền thuần (tắt GUI, Tray và Hotkey)")
    args = parser.parse_args()

    preliminary = load_config(port=args.port)
    chosen_port = _find_free_loopback_port(preliminary.port)
    config = load_config(port=chosen_port)
    _set_windows_app_user_model_id(config.app_id)

    state: dict[str, object] = {
        "server": None,
        "window": None,
        "quitting": False,
    }

    def _open_dashboard() -> None:
        win = state.get("window")
        if win is not None:
            try:
                win.show()
                win.restore()
                return
            except Exception:
                pass
        if not args.headless:
            webbrowser.open(f"http://{ALLOWED_HOST}:{config.port}/")

    def _quit_app() -> None:
        state["quitting"] = True
        win = state.get("window")
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        srv = state.get("server")
        if srv is not None:
            srv.should_exit = True

    modules = build_default_modules(
        enable_desktop_hotkey=not args.headless,
        enable_tray=not args.headless,
        send_os_toast=not args.headless,
        on_open_dashboard=_open_dashboard,
        on_quit=_quit_app,
    )

    app, registry, _ctx = create_app(
        config=config,
        modules=modules,
        start_backgrounds=not args.headless,
    )

    uv_config = uvicorn.Config(
        app=app,
        host=ALLOWED_HOST,  # Strictly 127.0.0.1 — never 0.0.0.0
        port=config.port,
        log_level="warning",
        use_colors=False,
    )
    server = uvicorn.Server(uv_config)
    state["server"] = server
    url = f"http://{ALLOWED_HOST}:{config.port}/"

    if args.headless or args.no_browser or args.browser:
        print(f"[{config.app_name}] Local-Only server: {url}")
        if args.browser and not args.no_browser and not args.headless:
            threading.Thread(
                target=lambda: (_wait_for_local_server(url), webbrowser.open(url)),
                daemon=True,
            ).start()
        server.run()
        return

    # Standalone Desktop Window Mode via pywebview
    try:
        import webview
    except Exception:
        # Fallback if pywebview is missing
        threading.Thread(
            target=lambda: (_wait_for_local_server(url), webbrowser.open(url)),
            daemon=True,
        ).start()
        server.run()
        return

    server_thread = threading.Thread(target=server.run, daemon=True, name="LocalUvicornThread")
    server_thread.start()
    _wait_for_local_server(url, timeout=10.0)

    window = webview.create_window(
        title=config.app_name,
        url=url,
        width=1050,
        height=700,
        min_size=(860, 560),
        background_color="#0b0f17",
    )
    state["window"] = window

    ico_path = config.assets_dir / "icon.ico"
    icon_arg = str(ico_path) if ico_path.exists() else None

    def _apply_windows_icon() -> None:
        if not icon_arg:
            return
        try:
            native = getattr(window, "native", None)
            if native is None:
                return
            hwnd = int(native.Handle.ToInt64())
            # Set Win32 HICON directly on HWND (safe across threads for taskbar + titlebar)
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            h_small = ctypes.windll.user32.LoadImageW(None, icon_arg, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            h_big = ctypes.windll.user32.LoadImageW(None, icon_arg, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            if h_small:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
            if h_big:
                ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
        except Exception:
            pass

    def _on_closing() -> bool:
        # Hide to System Tray when user closes the window unless explicitly quitting from Tray
        if not state["quitting"]:
            try:
                window.hide()
                return False
            except Exception:
                return True
        return True

    window.events.closing += _on_closing

    try:
        webview.start(func=_apply_windows_icon, icon=icon_arg)
    finally:
        state["quitting"] = True
        server.should_exit = True
        registry.stop_all_backgrounds()


if __name__ == "__main__":
    main()
