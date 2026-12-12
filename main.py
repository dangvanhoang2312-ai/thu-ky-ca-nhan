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

from core.andromeda_icon import sync_andromeda_icons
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
    try:
        sync_andromeda_icons(BASE_DIR, only_if_needed=True)
    except Exception:
        pass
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

    _PORTAL_COLLECT_DOM_JS = r"""
    (() => {
      function extractTablesFromDoc(doc) {
        const out = [];
        const tbls = Array.from(doc.querySelectorAll('table')).filter(t => !t.querySelector('table'));
        for (const tbl of tbls) {
          const rows = [];
          for (const tr of Array.from(tbl.querySelectorAll('tr'))) {
            const cells = Array.from(tr.querySelectorAll('th,td')).map(td => {
              const cards = Array.from(td.querySelectorAll('.lich-item,.tkb-item,.schedule-card,.event-item,.content-color,div.box-tkb'));
              if (cards.length >= 2) {
                return cards.map(c => (c.innerText || c.textContent || '').trim()).filter(Boolean).join(' ||| ');
              }
              return (td.innerText || td.textContent || '').replace(/[ \t]+/g, ' ').trim();
            });
            if (cells.some(Boolean)) rows.push(cells);
          }
          if (rows.length > 0) out.push(rows);
        }
        return out;
      }
      function sanitizeHtml(doc) {
        try {
          const clone = doc.documentElement.cloneNode(true);
          clone.querySelector('#lpa-portal-bar')?.remove();
          clone.querySelectorAll('input[type="password"]').forEach(el => el.remove());
          return (clone.outerHTML || '').slice(0, 700000);
        } catch (_) {
          return '';
        }
      }
      const iframes = [];
      let crossOriginIframes = 0;
      function walkFrames(doc, depth) {
        if (depth > 3) return;
        for (const fr of Array.from(doc.querySelectorAll('iframe,frame'))) {
          try {
            const fdoc = fr.contentDocument || fr.contentWindow?.document;
            if (!fdoc || !fdoc.documentElement) {
              crossOriginIframes += 1;
              continue;
            }
            iframes.push({
              url: String(fr.src || ''),
              html: sanitizeHtml(fdoc),
              text: String(fdoc.body?.innerText || '').slice(0, 120000),
              tables: extractTablesFromDoc(fdoc)
            });
            walkFrames(fdoc, depth + 1);
          } catch (_) {
            crossOriginIframes += 1;
          }
        }
      }
      walkFrames(document, 1);
      return {
        url: location.href,
        title: document.title || '',
        html: sanitizeHtml(document),
        text: String(document.body?.innerText || '').slice(0, 180000),
        tables: extractTablesFromDoc(document),
        iframes: iframes,
        cross_origin_iframes: crossOriginIframes
      };
    })()
    """

    def _capture_portal_window_png_ram(portal_win) -> bytes | None:
        """Capture Portal WebView2 viewport strictly in RAM (System.IO.MemoryStream PNG, zero disk writes)."""
        native = getattr(portal_win, "native", None)
        if native is None:
            return None
        captured: dict[str, bytes | None] = {"png": None}
        done = threading.Event()

        def _capture_on_ui() -> None:
            try:
                import System
                import System.IO
                import Microsoft.Web.WebView2.Core as WV2

                wv = getattr(native, "webview", None)
                cwv2 = getattr(wv, "CoreWebView2", None) if wv is not None else None
                if cwv2 is not None:
                    ms = System.IO.MemoryStream()

                    def _on_preview_done(task) -> None:
                        try:
                            if not getattr(task, "IsFaulted", True):
                                arr = ms.ToArray()
                                captured["png"] = bytes(arr)
                        except Exception:
                            pass
                        finally:
                            try:
                                ms.Dispose()
                            except Exception:
                                pass
                            done.set()

                    t = cwv2.CapturePreviewAsync(WV2.CoreWebView2CapturePreviewImageFormat.Png, ms)
                    t.ContinueWith(System.Action[System.Threading.Tasks.Task](_on_preview_done))
                    return
            except Exception:
                pass

            # Secondary RAM-only fallback: WinForms screen copy of client viewport into MemoryStream
            try:
                import System.Drawing
                import System.Drawing.Imaging
                import System.IO

                target_ctrl = getattr(native, "webview", None) or native
                rect = target_ctrl.RectangleToScreen(target_ctrl.ClientRectangle)
                w = max(1, int(rect.Width))
                h = max(1, int(rect.Height))
                bmp = System.Drawing.Bitmap(w, h)
                gfx = System.Drawing.Graphics.FromImage(bmp)
                ms2 = System.IO.MemoryStream()
                try:
                    gfx.CopyFromScreen(rect.Left, rect.Top, 0, 0, bmp.Size)
                    bmp.Save(ms2, System.Drawing.Imaging.ImageFormat.Png)
                    captured["png"] = bytes(ms2.ToArray())
                finally:
                    ms2.Dispose()
                    gfx.Dispose()
                    bmp.Dispose()
            except Exception:
                pass
            finally:
                done.set()

        try:
            import System

            if getattr(native, "InvokeRequired", False):
                native.BeginInvoke(System.Action(_capture_on_ui))
            else:
                _capture_on_ui()
            done.wait(timeout=6.0)
        except Exception:
            return None
        return captured["png"]

    def _normalize_nav_url(raw_url: str) -> str:
        u = str(raw_url or "").strip()
        if not u:
            return "https://portal.ut.edu.vn"
        if not u.lower().startswith(("http://", "https://")):
            u = "https://" + u.lstrip("/")
        return u

    def _persist_portal_url_and_sync_ui(url_str: str) -> str:
        ctx_obj = state.get("ctx")
        portal_svc = ctx_obj.get_service("portal") if ctx_obj is not None else None
        saved = portal_svc.save_portal_url(url_str) if portal_svc is not None else _normalize_nav_url(url_str)
        win = state.get("window")
        if win is not None and state.get("window_loaded") and not state.get("quitting"):
            u_js = json.dumps(saved, ensure_ascii=False)
            threading.Thread(
                target=lambda: win.evaluate_js(
                    f"(() => {{ const el=document.getElementById('pref-portal-url'); if(el) el.value={u_js}; "
                    f"if(window.state && state.prefs && state.prefs.portal) state.prefs.portal.url={u_js}; }})();"
                ),
                daemon=True,
            ).start()
        return saved

    def _run_two_tier_portal_scan(portal_win, status_cb=None) -> dict:
        ctx_obj = state.get("ctx")
        portal_svc = ctx_obj.get_service("portal") if ctx_obj is not None else None
        if portal_svc is None:
            return {"ok": False, "message": "Dịch vụ Portal chưa sẵn sàng."}

        if status_cb:
            status_cb("Đang quét Tầng 1 (DOM trang chính + mọi iframe cùng nguồn)...", "info")

        snap: dict = {}
        dom_err = ""
        try:
            raw_res = portal_win.evaluate_js(_PORTAL_COLLECT_DOM_JS)
            if isinstance(raw_res, dict):
                snap = raw_res
        except Exception as exc:
            dom_err = str(exc)

        cur_url = str(snap.get("url") or getattr(portal_win, "get_current_url", lambda: "")() or portal_svc.get_portal_url())
        cur_title = str(snap.get("title") or "")
        cross_cnt = int(snap.get("cross_origin_iframes") or 0)

        dom_res = portal_svc.scan_dom(
            page_url=cur_url,
            page_title=cur_title,
            html=str(snap.get("html") or ""),
            text=str(snap.get("text") or ""),
            tables=snap.get("tables") if isinstance(snap.get("tables"), list) else None,
            iframes=snap.get("iframes") if isinstance(snap.get("iframes"), list) else None,
            cross_origin_iframes=cross_cnt,
        )
        if dom_res.get("total_detected", 0) > 0:
            return dom_res

        if dom_res.get("is_login_screen") and cross_cnt == 0 and not dom_err:
            return dom_res

        if status_cb:
            reason_hint = (
                f"phát hiện {cross_cnt} iframe khác nguồn"
                if cross_cnt > 0
                else ("lỗi đọc DOM" if dom_err else "trang SPA/khung nhìn động")
            )
            status_cb(
                f"Tầng 1 chưa trích được chữ ({reason_hint}) → Đang chụp khung hình RAM gửi Gemini Vision (Tầng 2)...",
                "warn",
            )

        png_bytes = _capture_portal_window_png_ram(portal_win)
        if not png_bytes:
            msg = (
                f"Tầng 1 (DOM) không đọc được bảng ({dom_err or 'trang không có bảng DOM'}) "
                "và Tầng 2 không chụp được khung hình RAM."
            )
            return {**dom_res, "ok": False, "fallback_triggered": True, "message": msg}

        fb_reason = (
            f"Trang chứa {cross_cnt} iframe khác nguồn."
            if cross_cnt > 0
            else (f"Lỗi truy cập DOM ({dom_err})." if dom_err else "Trang SPA không trích được bảng chữ qua DOM.")
        )
        return portal_svc.scan_vision_ram(
            image_bytes=png_bytes,
            mime_type="image/png",
            page_url=cur_url,
            page_title=cur_title,
            fallback_reason=fb_reason,
        )

    class _PortalJsApi:
        def scan_dom(self, snapshot: dict | None = None) -> dict:
            ctx_obj = state.get("ctx")
            portal_svc = ctx_obj.get_service("portal") if ctx_obj is not None else None
            if portal_svc is None:
                return {"ok": False, "message": "Dịch vụ Portal chưa sẵn sàng."}
            pwin = state.get("portal_window")
            snap = snapshot if isinstance(snapshot, dict) else {}
            return portal_svc.scan_portal(
                page_url=str(snap.get("url") or ""),
                page_title=str(snap.get("title") or ""),
                html=str(snap.get("html") or ""),
                text=str(snap.get("text") or ""),
                tables=snap.get("tables") if isinstance(snap.get("tables"), list) else None,
                iframes=snap.get("iframes") if isinstance(snap.get("iframes"), list) else None,
                cross_origin_iframes=int(snap.get("cross_origin_iframes") or 0),
                capture_ram_fn=(lambda: _capture_portal_window_png_ram(pwin)) if pwin is not None else None,
            )

        def navigate_url(self, target_url: str = "") -> dict:
            saved = _persist_portal_url_and_sync_ui(target_url)
            pwin = state.get("portal_window")
            if pwin is not None:
                try:
                    pwin.load_url(saved)
                except Exception as exc:
                    return {"ok": False, "url": saved, "message": f"Không mở được URL: {exc}"}
            return {"ok": True, "url": saved}

        def reload_page(self) -> dict:
            pwin = state.get("portal_window")
            if pwin is not None:
                try:
                    pwin.evaluate_js("location.reload();")
                except Exception:
                    pass
            return {"ok": True}

        def close_portal(self) -> None:
            pwin = state.get("portal_window")
            if pwin is not None:
                try:
                    pwin.destroy()
                except Exception:
                    pass
                state["portal_window"] = None

    def _attach_native_portal_toolbar(portal_win, initial_url: str) -> bool:
        """Attach a WinForms native top URL + 2-Tier Scan toolbar above WebView2 (immune to CSP, SPA & DNS errors)."""
        native = getattr(portal_win, "native", None)
        for _ in range(40):
            if native is not None and getattr(native, "webview", None) is not None:
                break
            time.sleep(0.05)
            native = getattr(portal_win, "native", None)
        if native is None:
            return False

        attached_flag = {"ok": False}
        ready_ev = threading.Event()

        def _build_ui() -> None:
            try:
                import System
                import System.Drawing as Drawing
                import System.Windows.Forms as WinForms

                if getattr(portal_win, "_has_native_toolbar", False):
                    attached_flag["ok"] = True
                    return

                ico_p = config.assets_dir / "icon.ico"
                if ico_p.exists():
                    try:
                        native.ShowIcon = True
                        native.Icon = Drawing.Icon(str(ico_p))
                    except Exception:
                        pass

                panel = WinForms.Panel()
                panel.Height = 76
                panel.Dock = WinForms.DockStyle.Top
                panel.BackColor = Drawing.Color.FromArgb(15, 23, 42)
                panel.Padding = WinForms.Padding(10, 6, 10, 6)

                font_reg = Drawing.Font("Segoe UI", 9.2)
                font_bold = Drawing.Font("Segoe UI", 9.2, Drawing.FontStyle.Bold)
                font_small = Drawing.Font("Segoe UI", 8.5)

                # Row 1: Direct URL box + Tải lại + Quick presets (portal.ut.edu.vn / sv.ut.edu.vn)
                lbl_url = WinForms.Label()
                lbl_url.Text = "URL:"
                lbl_url.ForeColor = Drawing.Color.FromArgb(56, 189, 248)
                lbl_url.Font = font_bold
                lbl_url.AutoSize = True
                lbl_url.Location = Drawing.Point(10, 11)

                right_cluster_w = 340
                pw = max(840, int(native.ClientSize.Width))

                txt_url = WinForms.TextBox()
                txt_url.Text = initial_url or "https://portal.ut.edu.vn"
                txt_url.Font = font_reg
                txt_url.BackColor = Drawing.Color.FromArgb(30, 41, 59)
                txt_url.ForeColor = Drawing.Color.FromArgb(248, 250, 252)
                txt_url.BorderStyle = WinForms.BorderStyle.FixedSingle
                txt_url.Location = Drawing.Point(50, 8)
                txt_url.Size = Drawing.Size(max(220, pw - right_cluster_w - 60), 25)
                txt_url.Anchor = (
                    WinForms.AnchorStyles.Top | WinForms.AnchorStyles.Left | WinForms.AnchorStyles.Right
                )

                def _make_btn(text: str, x: int, y: int, w: int, h: int, bg_rgb: tuple[int, int, int], bold: bool = False):
                    b = WinForms.Button()
                    b.Text = text
                    b.Font = font_bold if bold else font_small
                    b.FlatStyle = WinForms.FlatStyle.Flat
                    b.FlatAppearance.BorderSize = 1
                    b.FlatAppearance.BorderColor = Drawing.Color.FromArgb(51, 65, 85)
                    b.BackColor = Drawing.Color.FromArgb(*bg_rgb)
                    b.ForeColor = Drawing.Color.FromArgb(248, 250, 252)
                    b.Location = Drawing.Point(x, y)
                    b.Size = Drawing.Size(w, h)
                    b.Cursor = WinForms.Cursors.Hand
                    b.Anchor = WinForms.AnchorStyles.Top | WinForms.AnchorStyles.Right
                    return b

                btn_reload = _make_btn("↻ Tải lại", pw - 332, 7, 82, 26, (30, 58, 138), bold=True)
                btn_ut1 = _make_btn("portal.ut.edu.vn", pw - 244, 7, 120, 26, (30, 41, 59))
                btn_ut2 = _make_btn("sv.ut.edu.vn", pw - 118, 7, 106, 26, (30, 41, 59))

                # Row 2: Live Status + Quét về Thư ký (2-Tier) + Đóng
                lbl_status = WinForms.Label()
                lbl_status.Text = "Đăng nhập tay qua CAPTCHA, mở Thời khóa biểu / Lịch thi / Học phí rồi bấm «Quét về Thư ký»."
                lbl_status.ForeColor = Drawing.Color.FromArgb(203, 213, 225)
                lbl_status.Font = font_small
                lbl_status.AutoEllipsis = True
                lbl_status.Location = Drawing.Point(10, 44)
                lbl_status.Size = Drawing.Size(max(260, pw - 260), 22)
                lbl_status.Anchor = (
                    WinForms.AnchorStyles.Top | WinForms.AnchorStyles.Left | WinForms.AnchorStyles.Right
                )

                btn_scan = _make_btn("Quét về Thư ký", pw - 244, 40, 154, 28, (14, 165, 233), bold=True)
                btn_close = _make_btn("Đóng", pw - 84, 40, 72, 28, (51, 65, 85))

                def _set_status(msg: str, tone: str = "info") -> None:
                    def _apply() -> None:
                        lbl_status.Text = str(msg or "")
                        if tone == "ok":
                            lbl_status.ForeColor = Drawing.Color.FromArgb(94, 234, 212)
                        elif tone == "warn":
                            lbl_status.ForeColor = Drawing.Color.FromArgb(253, 224, 71)
                        elif tone == "err":
                            lbl_status.ForeColor = Drawing.Color.FromArgb(252, 165, 165)
                        else:
                            lbl_status.ForeColor = Drawing.Color.FromArgb(203, 213, 225)

                    if getattr(native, "InvokeRequired", False):
                        native.BeginInvoke(System.Action(_apply))
                    else:
                        _apply()

                def _navigate_to(raw_target: str, force_reload_if_same: bool = False) -> None:
                    clean_target = _persist_portal_url_and_sync_ui(raw_target)
                    txt_url.Text = clean_target
                    _set_status(f"Đang tải {clean_target} ...", "info")
                    wv = getattr(native, "webview", None)
                    try:
                        cwv2 = getattr(wv, "CoreWebView2", None) if wv is not None else None
                        cur_src = str(wv.Source) if (wv is not None and getattr(wv, "Source", None) is not None) else ""
                        if force_reload_if_same and cwv2 is not None and cur_src.rstrip("/") == clean_target.rstrip("/"):
                            cwv2.Reload()
                        elif wv is not None:
                            wv.Source = System.Uri(clean_target)
                        else:
                            portal_win.load_url(clean_target)
                    except Exception as exc:
                        _set_status(f"Không thể mở địa chỉ '{clean_target}': {exc}", "err")

                def _on_url_keydown(_s, e) -> None:
                    if e.KeyCode == WinForms.Keys.Enter:
                        e.SuppressKeyPress = True
                        _navigate_to(txt_url.Text, force_reload_if_same=True)

                txt_url.KeyDown += _on_url_keydown
                btn_reload.Click += lambda _s, _e: _navigate_to(txt_url.Text, force_reload_if_same=True)
                btn_ut1.Click += lambda _s, _e: _navigate_to("https://portal.ut.edu.vn", force_reload_if_same=False)
                btn_ut2.Click += lambda _s, _e: _navigate_to("https://sv.ut.edu.vn", force_reload_if_same=False)
                btn_close.Click += lambda _s, _e: _PortalJsApi().close_portal()

                def _on_scan_click(_s, _e) -> None:
                    btn_scan.Enabled = False
                    btn_scan.Text = "Đang quét..."

                    def _worker() -> None:
                        try:
                            res = _run_two_tier_portal_scan(portal_win, status_cb=_set_status)
                            msg = str(res.get("message") or "Đã hoàn tất quét Portal.")
                            tone = (
                                "ok"
                                if res.get("new_count", 0) > 0
                                else ("warn" if res.get("ok") else "err")
                            )
                            _set_status(msg, tone)
                            # Push status feedback to main window if 0 new items (when >0, portal_scan_ready already pushes card)
                            win = state.get("window")
                            if (
                                res.get("new_count", 0) == 0
                                and win is not None
                                and state.get("window_loaded")
                                and not state.get("quitting")
                            ):
                                m_js = json.dumps(msg, ensure_ascii=False)
                                is_err = "false" if res.get("ok") else "true"
                                try:
                                    win.evaluate_js(f"window.showBanner && window.showBanner({m_js}, {is_err});")
                                except Exception:
                                    pass
                        except Exception as exc:
                            _set_status(f"Lỗi quét Portal: {exc}", "err")
                        finally:
                            def _restore_btn() -> None:
                                btn_scan.Enabled = True
                                btn_scan.Text = "Quét về Thư ký"

                            if getattr(native, "InvokeRequired", False):
                                native.BeginInvoke(System.Action(_restore_btn))
                            else:
                                _restore_btn()

                    threading.Thread(target=_worker, daemon=True, name="PortalTwoTierScan").start()

                btn_scan.Click += _on_scan_click

                wv = getattr(native, "webview", None)
                if wv is not None:
                    def _on_nav_completed(_sender, nav_args) -> None:
                        try:
                            src = str(wv.Source) if getattr(wv, "Source", None) is not None else ""
                            if src and not src.startswith("chrome-error://"):
                                txt_url.Text = src
                            is_ok = bool(getattr(nav_args, "IsSuccess", True))
                            if is_ok:
                                _set_status(
                                    "Đã tải trang — Đăng nhập tay qua CAPTCHA, mở Thời khóa biểu / Lịch thi / Học phí rồi bấm «Quét về Thư ký».",
                                    "info",
                                )
                            else:
                                err_status = str(getattr(nav_args, "WebErrorStatus", "Không kết nối được"))
                                _set_status(
                                    f"Không tải được trang ({err_status}). Hãy kiểm tra mạng hoặc bấm chọn nhanh portal.ut.edu.vn / sv.ut.edu.vn ở trên.",
                                    "err",
                                )
                        except Exception:
                            pass

                    wv.NavigationCompleted += _on_nav_completed

                for ctrl in (lbl_url, txt_url, btn_reload, btn_ut1, btn_ut2, lbl_status, btn_scan, btn_close):
                    panel.Controls.Add(ctrl)

                native.Controls.Add(panel)
                panel.SendToBack()
                if wv is not None:
                    wv.BringToFront()
                setattr(portal_win, "_has_native_toolbar", True)
                setattr(portal_win, "_portal_url_box", txt_url)
                attached_flag["ok"] = True
            except Exception:
                attached_flag["ok"] = False
            finally:
                ready_ev.set()

        try:
            import System

            if getattr(native, "InvokeRequired", False):
                native.BeginInvoke(System.Action(_build_ui))
            else:
                _build_ui()
            ready_ev.wait(timeout=4.0)
        except Exception:
            return False
        return attached_flag["ok"]

    def _inject_portal_toolbar(portal_win) -> None:
        if getattr(portal_win, "_has_native_toolbar", False):
            return
        collect_fn_js = _PORTAL_COLLECT_DOM_JS.strip()
        js_code = f"""
        (() => {{
          if (document.getElementById('lpa-portal-bar')) return;
          const bar = document.createElement('div');
          bar.id = 'lpa-portal-bar';
          bar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:linear-gradient(90deg,#0f172a,#1e293b);color:#f8fafc;border-bottom:2px solid #38bdf8;padding:8px 12px;display:flex;flex-direction:column;gap:6px;font-family:Segoe UI,sans-serif;font-size:12.5px;box-shadow:0 4px 16px rgba(0,0,0,0.45);';
          bar.innerHTML = `
            <div style="display:flex;align-items:center;gap:6px;">
              <strong style="color:#38bdf8;white-space:nowrap;">URL:</strong>
              <input id="lpa-portal-url-input" type="url" style="flex:1;min-width:160px;background:#1e293b;color:#f8fafc;border:1px solid #475569;border-radius:6px;padding:4px 8px;font-size:12.5px;" />
              <button id="lpa-btn-reload" type="button" style="background:#1e3a8a;color:#fff;border:1px solid #3b82f6;border-radius:6px;padding:4px 10px;cursor:pointer;font-weight:600;">↻ Tải lại</button>
              <button type="button" data-preset="https://portal.ut.edu.vn" style="background:#1e293b;color:#e2e8f0;border:1px solid #475569;border-radius:6px;padding:4px 8px;cursor:pointer;">portal.ut.edu.vn</button>
              <button type="button" data-preset="https://sv.ut.edu.vn" style="background:#1e293b;color:#e2e8f0;border:1px solid #475569;border-radius:6px;padding:4px 8px;cursor:pointer;">sv.ut.edu.vn</button>
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <span id="lpa-portal-status" style="color:#cbd5e1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">Đăng nhập tay qua CAPTCHA, mở Thời khóa biểu / Lịch thi / Học phí rồi bấm Quét về Thư ký.</span>
              <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
                <button id="lpa-btn-scan-dom" type="button" style="background:#0ea5e9;color:#fff;border:none;border-radius:7px;padding:5px 13px;font-weight:700;cursor:pointer;">Quét về Thư ký</button>
                <button id="lpa-btn-close-portal" type="button" style="background:rgba(255,255,255,0.12);color:#e2e8f0;border:1px solid rgba(255,255,255,0.2);border-radius:7px;padding:5px 10px;cursor:pointer;">Đóng</button>
              </div>
            </div>
          `;
          document.documentElement.appendChild(bar);
          if (document.body) document.body.style.paddingTop = '74px';
          const urlInput = document.getElementById('lpa-portal-url-input');
          urlInput.value = location.href;
          const statusEl = document.getElementById('lpa-portal-status');
          const scanBtn = document.getElementById('lpa-btn-scan-dom');
          const goUrl = async (u) => {{
            statusEl.textContent = 'Đang tải ' + u + ' ...';
            await window.pywebview.api.navigate_url(u);
          }};
          urlInput.addEventListener('keydown', (e) => {{ if (e.key === 'Enter') {{ e.preventDefault(); goUrl(urlInput.value); }} }});
          document.getElementById('lpa-btn-reload').addEventListener('click', () => {{
            if (urlInput.value && urlInput.value.trim() !== location.href) goUrl(urlInput.value.trim());
            else window.pywebview.api.reload_page();
          }});
          bar.querySelectorAll('[data-preset]').forEach(btn => btn.addEventListener('click', () => goUrl(btn.getAttribute('data-preset'))));
          scanBtn.addEventListener('click', async () => {{
            scanBtn.disabled = true;
            scanBtn.textContent = 'Đang quét...';
            statusEl.textContent = 'Đang quét Tầng 1 (DOM + iframe) & dự phòng Tầng 2 (Vision RAM)...';
            statusEl.style.color = '#fde047';
            try {{
              const snap = {collect_fn_js};
              const res = await window.pywebview.api.scan_dom(snap);
              statusEl.textContent = res?.message || 'Đã quét xong!';
              statusEl.style.color = res?.ok === false ? '#fca5a5' : '#5eead4';
            }} catch (err) {{
              statusEl.textContent = 'Lỗi quét Portal: ' + (err?.message || err);
              statusEl.style.color = '#fca5a5';
            }} finally {{
              scanBtn.disabled = false;
              scanBtn.textContent = 'Quét về Thư ký';
            }}
          }});
          document.getElementById('lpa-btn-close-portal').addEventListener('click', () => {{
            window.pywebview.api.close_portal();
          }});
        }})();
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

        target_url = _normalize_nav_url(portal_url or "https://portal.ut.edu.vn")
        existing = state.get("portal_window")
        if existing is not None:
            try:
                existing.show()
                existing.restore()
                if target_url:
                    url_box = getattr(existing, "_portal_url_box", None)
                    if url_box is not None:
                        try:
                            url_box.Text = target_url
                        except Exception:
                            pass
                    existing.load_url(target_url)
                return True
            except Exception:
                state["portal_window"] = None

        try:
            pwin = webview.create_window(
                title="Đồng bộ Portal trường — Đăng nhập & bấm Quét về Thư ký",
                url=target_url,
                width=1200,
                height=780,
                min_size=(860, 580),
                js_api=_PortalJsApi(),
                background_color="#0b0f17",
            )
            state["portal_window"] = pwin

            def _on_portal_closed(*_a) -> None:
                state["portal_window"] = None

            pwin.events.closed += _on_portal_closed
            if hasattr(pwin.events, "shown"):
                pwin.events.shown += lambda *_a: threading.Thread(
                    target=_attach_native_portal_toolbar,
                    args=(pwin, target_url),
                    daemon=True,
                ).start()
            if hasattr(pwin.events, "loaded"):
                pwin.events.loaded += lambda *_a: (
                    _attach_native_portal_toolbar(pwin, target_url) or _inject_portal_toolbar(pwin)
                )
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
