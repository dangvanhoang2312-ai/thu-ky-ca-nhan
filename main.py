"""Main entry point for the Local-Only Standalone Desktop Personal Assistant (127.0.0.1)."""

from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from core.config import ALLOWED_HOST, BASE_DIR, DATA_DIR, load_config
from core.server import create_app
from core.win_icon import APP_USER_MODEL_ID, apply_window_icon_and_app_id, set_process_app_user_model_id
from modules import build_default_modules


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
    for candidate in [preferred_port] + list(range(preferred_port + 1, preferred_port + 100)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((ALLOWED_HOST, candidate))
                return candidate
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((ALLOWED_HOST, 0))
        return int(s.getsockname()[1])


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
    parser.add_argument("--start-minimized", action="store_true", help="Khởi động ẩn xuống khay hệ thống (System Tray)")
    args = parser.parse_args()

    preliminary = load_config(port=args.port)
    chosen_port = _find_free_loopback_port(preliminary.port)
    config = load_config(port=chosen_port)
    # Must be called before any window/tray handle is created so Windows Taskbar uses our custom icon
    set_process_app_user_model_id(APP_USER_MODEL_ID)

    state: dict[str, object] = {
        "server": None,
        "window": None,
        "window_loaded": False,
        "window_visible": not bool(args.start_minimized),
        "quitting": False,
    }

    def _open_dashboard() -> None:
        win = state.get("window")
        if win is not None:
            try:
                win.show()
                win.restore()
                win.maximize()
                state["window_visible"] = True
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
        enable_desktop_hotkey=False,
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

    def _notify_window_toast_update(event_payload: object) -> None:
        """Silently refresh open UI when a Windows Toast button is clicked — never steal focus or open browser."""
        win = state.get("window")
        if (
            win is None
            or not state.get("window_loaded")
            or not state.get("window_visible")
            or state.get("quitting")
        ):
            return
        payload_js = json.dumps(event_payload if isinstance(event_payload, dict) else {}, ensure_ascii=False)

        def _push_js() -> None:
            try:
                win.evaluate_js(f"window.onNativeToastAction && window.onNativeToastAction({payload_js});")
            except Exception:
                pass

        threading.Thread(target=_push_js, daemon=True, name="ToastUiSync").start()

    _ctx.subscribe_event("toast_action_handled", _notify_window_toast_update)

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
        maximized=True,
        hidden=bool(args.start_minimized),
        background_color="#0b0f17",
    )
    state["window"] = window

    ico_path = config.assets_dir / "icon.ico"
    icon_arg = str(ico_path) if ico_path.exists() else None
    pythonw_exe = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    relaunch_cmd = (
        f'"{pythonw_exe}" "{BASE_DIR / "main.py"}"'
        if pythonw_exe.exists()
        else f'"{sys.executable}" "{BASE_DIR / "main.py"}"'
    )

    def _apply_native_icon(*_args) -> None:
        native = getattr(window, "native", None)
        if native is None or not icon_arg:
            return

        def _apply_on_ui_thread() -> None:
            try:
                import System.Drawing

                native.ShowIcon = True
                native.Icon = System.Drawing.Icon(icon_arg)
            except Exception:
                pass
            try:
                hwnd = int(native.Handle.ToInt64())
                apply_window_icon_and_app_id(
                    hwnd=hwnd,
                    icon_path=ico_path,
                    app_name=config.app_name,
                    relaunch_cmd=relaunch_cmd,
                    app_id=APP_USER_MODEL_ID,
                )
            except Exception:
                pass

        try:
            import System

            if getattr(native, "InvokeRequired", False):
                native.BeginInvoke(System.Action(_apply_on_ui_thread))
            else:
                _apply_on_ui_thread()
        except Exception:
            _apply_on_ui_thread()

    def _on_started() -> None:
        native = getattr(window, "native", None)
        for _ in range(30):
            if native is not None:
                break
            time.sleep(0.1)
            native = getattr(window, "native", None)
        if native is None:
            return

        # 1. Apply WinForms Form.Icon + Win32 HICON/ClassIcon + Taskbar AppUserModelID PropertyStore
        _apply_native_icon()

        # 2. Grant Microphone & ClipboardRead permissions for local 127.0.0.1 inside Edge WebView2
        try:
            import System
            import Microsoft.Web.WebView2.Core as WV2

            allowed_origin = f"http://{ALLOWED_HOST}:{config.port}"

            def _on_perm(_sender, perm_args) -> None:
                try:
                    uri = str(perm_args.Uri or "")
                    if uri.startswith(allowed_origin) and perm_args.PermissionKind in (
                        WV2.CoreWebView2PermissionKind.Microphone,
                        WV2.CoreWebView2PermissionKind.ClipboardRead,
                    ):
                        perm_args.State = WV2.CoreWebView2PermissionState.Allow
                        perm_args.Handled = True
                except Exception:
                    pass

            def _attach_wv2_permissions() -> None:
                try:
                    wv = getattr(native, "webview", None)
                    if wv is None:
                        return
                    if getattr(wv, "CoreWebView2", None) is not None:
                        wv.CoreWebView2.PermissionRequested += _on_perm
                    else:
                        def _on_init(_s, init_args):
                            if getattr(init_args, "IsSuccess", False) and getattr(wv, "CoreWebView2", None) is not None:
                                wv.CoreWebView2.PermissionRequested += _on_perm
                        wv.CoreWebView2InitializationCompleted += _on_init
                except Exception:
                    pass

            if getattr(native, "InvokeRequired", False):
                native.BeginInvoke(System.Action(_attach_wv2_permissions))
            else:
                _attach_wv2_permissions()
        except Exception:
            pass

    def _on_closing() -> bool:
        # Hide to System Tray when user closes the window unless explicitly quitting from Tray
        if not state["quitting"]:
            try:
                window.hide()
                state["window_visible"] = False
                return False
            except Exception:
                return True
        return True

    def _ensure_maximized(*_args) -> None:
        state["window_visible"] = True
        try:
            window.maximize()
        except Exception:
            pass

    def _mark_window_loaded(*_args) -> None:
        state["window_loaded"] = True

    window.events.closing += _on_closing
    window.events.shown += _apply_native_icon
    window.events.shown += _ensure_maximized
    if hasattr(window.events, "loaded"):
        window.events.loaded += _apply_native_icon
        window.events.loaded += _mark_window_loaded
    else:
        state["window_loaded"] = True

    try:
        webview.start(func=_on_started, icon=icon_arg)
    finally:
        state["quitting"] = True
        server.should_exit = True
        registry.stop_all_backgrounds()


if __name__ == "__main__":
    main()
