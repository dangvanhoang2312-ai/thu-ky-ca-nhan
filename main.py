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
        log_path = DATA_DIR / "desktop_runtime.log"
        try:
            if log_path.exists() and log_path.stat().st_size > 512 * 1024:
                tail = log_path.read_bytes()[-(64 * 1024) :]
                nl = tail.find(b"\n")
                if nl != -1 and nl + 1 < len(tail):
                    tail = tail[nl + 1 :]
                log_path.write_bytes(tail)
        except OSError:
            pass
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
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
        "portal_window": None,
        "ctx": None,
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
        pwin = state.get("portal_window")
        if pwin is not None:
            try:
                pwin.destroy()
            except Exception:
                pass
        win = state.get("window")
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        srv = state.get("server")
        if srv is not None:
            srv.should_exit = True

    class _PortalJsApi:
        def scan_dom(self, snapshot: dict | None = None) -> dict:
            ctx_obj = state.get("ctx")
            portal_svc = ctx_obj.get_service("portal") if ctx_obj is not None else None
            if portal_svc is None:
                return {"ok": False, "message": "Dịch vụ Portal chưa sẵn sàng."}
            snap = snapshot if isinstance(snapshot, dict) else {}
            return portal_svc.scan_dom(
                page_url=str(snap.get("url") or ""),
                page_title=str(snap.get("title") or ""),
                html=str(snap.get("html") or ""),
                text=str(snap.get("text") or ""),
                tables=snap.get("tables") if isinstance(snap.get("tables"), list) else None,
            )

        def close_portal(self) -> None:
            pwin = state.get("portal_window")
            if pwin is not None:
                try:
                    pwin.destroy()
                except Exception:
                    pass
                state["portal_window"] = None

    def _inject_portal_toolbar(portal_win) -> None:
        js_code = r"""
        (() => {
          if (document.getElementById('lpa-portal-bar')) return;
          const bar = document.createElement('div');
          bar.id = 'lpa-portal-bar';
          bar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:linear-gradient(90deg,#0f172a,#1e293b);color:#f8fafc;border-bottom:2px solid #38bdf8;padding:8px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;font-family:Segoe UI,sans-serif;font-size:13px;box-shadow:0 4px 16px rgba(0,0,0,0.45);';
          bar.innerHTML = '<div style="display:flex;align-items:center;gap:10px;min-width:0;"><strong style="color:#38bdf8;white-space:nowrap;">Thư ký Portal Sync</strong><span id="lpa-portal-status" style="color:#cbd5e1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">Đăng nhập tay qua CAPTCHA, mở trang Lịch học / Lịch thi / Thông báo / Học phí rồi bấm Quét.</span></div><div style="display:flex;align-items:center;gap:8px;flex-shrink:0;"><button id="lpa-btn-scan-dom" type="button" style="background:#0ea5e9;color:#fff;border:none;border-radius:7px;padding:6px 14px;font-weight:700;cursor:pointer;">Quét về Thư ký</button><button id="lpa-btn-close-portal" type="button" style="background:rgba(255,255,255,0.12);color:#e2e8f0;border:1px solid rgba(255,255,255,0.2);border-radius:7px;padding:6px 10px;cursor:pointer;">Đóng</button></div>';
          document.documentElement.appendChild(bar);
          if (document.body) document.body.style.paddingTop = '48px';
          const statusEl = document.getElementById('lpa-portal-status');
          const scanBtn = document.getElementById('lpa-btn-scan-dom');
          scanBtn.addEventListener('click', async () => {
            scanBtn.disabled = true;
            scanBtn.textContent = 'Đang quét...';
            try {
              const tables = Array.from(document.querySelectorAll('table')).map(tbl =>
                Array.from(tbl.querySelectorAll('tr')).map(tr =>
                  Array.from(tr.querySelectorAll('th,td')).map(td => (td.innerText || td.textContent || '').replace(/\s+/g, ' ').trim())
                ).filter(r => r.some(Boolean))
              ).filter(t => t.length > 0);
              const clone = document.documentElement.cloneNode(true);
              clone.querySelector('#lpa-portal-bar')?.remove();
              clone.querySelectorAll('input[type="password"]').forEach(el => el.remove());
              const res = await window.pywebview.api.scan_dom({
                url: location.href,
                title: document.title || '',
                html: clone.outerHTML || '',
                text: (document.body?.innerText || '').slice(0, 120000),
                tables: tables
              });
              statusEl.textContent = res?.message || 'Đã quét xong!';
              statusEl.style.color = '#5eead4';
            } catch (err) {
              statusEl.textContent = 'Lỗi quét DOM: ' + (err?.message || err);
              statusEl.style.color = '#fca5a5';
            } finally {
              scanBtn.disabled = false;
              scanBtn.textContent = 'Quét về Thư ký';
            }
          });
          document.getElementById('lpa-btn-close-portal').addEventListener('click', () => {
            window.pywebview.api.close_portal();
          });
        })();
        """
        try:
            portal_win.evaluate_js(js_code)
        except Exception:
            pass

    def _open_portal_window(portal_url: str) -> bool:
        if args.headless or args.browser or args.no_browser:
            return False
        try:
            import webview
        except Exception:
            return False

        existing = state.get("portal_window")
        if existing is not None:
            try:
                existing.show()
                existing.restore()
                if portal_url:
                    existing.load_url(portal_url)
                return True
            except Exception:
                state["portal_window"] = None

        try:
            pwin = webview.create_window(
                title="Đồng bộ Portal trường — Đăng nhập & bấm Quét về Thư ký",
                url=portal_url or "https://portal.edu.ut.edu.vn",
                width=1180,
                height=760,
                min_size=(840, 560),
                js_api=_PortalJsApi(),
                background_color="#0b0f17",
            )
            state["portal_window"] = pwin

            def _on_portal_closed(*_a) -> None:
                state["portal_window"] = None

            pwin.events.closed += _on_portal_closed
            if hasattr(pwin.events, "loaded"):
                pwin.events.loaded += lambda *_a: _inject_portal_toolbar(pwin)
            return True
        except Exception:
            state["portal_window"] = None
            return False

    modules = build_default_modules(
        enable_desktop_hotkey=False,
        enable_tray=not args.headless,
        send_os_toast=not args.headless,
        on_open_dashboard=_open_dashboard,
        on_quit=_quit_app,
        on_open_portal_window=_open_portal_window,
    )

    app, registry, _ctx = create_app(
        config=config,
        modules=modules,
        start_backgrounds=not args.headless,
    )
    state["ctx"] = _ctx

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

    def _notify_window_portal_scan(event_payload: object) -> None:
        win = state.get("window")
        if win is None or not state.get("window_loaded") or state.get("quitting"):
            return
        payload_js = json.dumps(event_payload if isinstance(event_payload, dict) else {}, ensure_ascii=False)

        def _push_js() -> None:
            try:
                win.evaluate_js(f"window.onPortalScanReady && window.onPortalScanReady({payload_js});")
            except Exception:
                pass

        threading.Thread(target=_push_js, daemon=True, name="PortalUiSync").start()

    _ctx.subscribe_event("toast_action_handled", _notify_window_toast_update)
    _ctx.subscribe_event("portal_scan_ready", _notify_window_portal_scan)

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
