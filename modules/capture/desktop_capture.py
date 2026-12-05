"""Desktop Smart Region Capture (Ctrl+Shift+S), Non-Blocking Snipping Overlay, and Floating Popup."""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from modules.capture.analyzer import CaptureService

logger = logging.getLogger(__name__)

VK_ESCAPE = 0x1B


def _enable_windows_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _is_esc_pressed_globally() -> bool:
    """Check physical ESC state via Win32 so ESC closes overlay even if focus moved to another app."""
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
    except Exception:
        return False


class DesktopCaptureManager:
    """Runs global Ctrl+Shift+S hotkey listener, non-blocking region overlay, and floating popup."""

    def __init__(
        self,
        capture_service: CaptureService,
        captures_dir: Path,
        dashboard_url_provider: Callable[[], str],
        on_open_dashboard: Callable[[], None] | None = None,
    ) -> None:
        self.capture_service = capture_service
        self.captures_dir = Path(captures_dir)
        self.dashboard_url_provider = dashboard_url_provider
        self.on_open_dashboard = on_open_dashboard

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._stop_event = threading.Event()
        self._ui_thread: threading.Thread | None = None
        self._hotkey_listener: Any = None
        self._capturing_lock = threading.Lock()
        self._last_trigger_ts = 0.0
        self._cancel_active_overlay: Callable[[], None] | None = None
        self.hotkey_active = False

    def start(self) -> None:
        """Start UI worker thread and global Ctrl+Shift+S hotkey listener."""
        self._stop_event.clear()
        self._ui_thread = threading.Thread(target=self._ui_loop, daemon=True, name="CaptureUIThread")
        self._ui_thread.start()
        self._start_hotkey_listener()

    def stop(self) -> None:
        """Stop hotkey listener and UI thread cleanly."""
        self._stop_event.set()
        self.cancel_active_capture()
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None
        self.hotkey_active = False
        try:
            self._ui_queue.put_nowait(("quit", None))
        except Exception:
            pass

    def _start_hotkey_listener(self) -> None:
        try:
            from pynput import keyboard

            self._hotkey_listener = keyboard.GlobalHotKeys(
                {"<ctrl>+<shift>+s": self.trigger_region_capture}
            )
            self._hotkey_listener.daemon = True
            self._hotkey_listener.start()
            self.hotkey_active = True
            logger.info("Global hotkey Ctrl+Shift+S registered.")
        except Exception as exc:
            self.hotkey_active = False
            logger.warning("Could not register global Ctrl+Shift+S hotkey: %s", exc)

    def cancel_active_capture(self) -> bool:
        """Cancel an open snipping overlay immediately if active."""
        cb = self._cancel_active_overlay
        if cb is not None:
            try:
                cb()
            except Exception:
                pass
            return True
        return False

    def trigger_region_capture(self, delay_seconds: float = 0.0) -> None:
        """Queue a screen region capture overlay (or toggle off if already open)."""
        now = time.monotonic()
        if now - self._last_trigger_ts < 0.35:
            return
        self._last_trigger_ts = now

        # Pressing Ctrl+Shift+S while overlay is already open cancels it immediately
        if self._cancel_active_overlay is not None and delay_seconds == 0.0:
            self.cancel_active_capture()
            return

        self._ui_queue.put(("capture_region", delay_seconds))

    def show_floating_result(self, capture_result: dict[str, Any]) -> None:
        """Queue displaying the compact floating popup with capture results."""
        self._ui_queue.put(("show_popup", capture_result))

    def _ui_loop(self) -> None:
        """Dedicated thread owning all Tkinter windows."""
        _enable_windows_dpi_awareness()
        while not self._stop_event.is_set():
            try:
                cmd, payload = self._ui_queue.get(timeout=0.35)
            except queue.Empty:
                continue

            if cmd == "quit":
                break
            elif cmd == "capture_region":
                delay = float(payload or 0.0)
                if delay > 0:
                    # Sleep while letting user switch freely to Portal / other apps
                    end_t = time.monotonic() + delay
                    while time.monotonic() < end_t and not self._stop_event.is_set():
                        time.sleep(0.1)
                if not self._stop_event.is_set() and self._capturing_lock.acquire(blocking=False):
                    try:
                        self._run_snipping_overlay()
                    finally:
                        self._cancel_active_overlay = None
                        self._capturing_lock.release()
            elif cmd == "show_popup" and payload is not None:
                self._show_floating_popup_window(payload)

    def _run_snipping_overlay(self) -> None:
        """Capture screen snapshot FIRST, then show lightweight, easily dismissible region selector."""
        try:
            import tkinter as tk
            import mss
            from PIL import Image, ImageEnhance, ImageTk
        except Exception as exc:
            logger.error("Missing GUI/capture dependencies: %s", exc)
            return

        # 1. Capture screen BEFORE opening overlay so the user's actual desktop/portal is frozen cleanly
        with mss.mss() as sct:
            monitor = sct.monitors[0]
            raw_shot = sct.grab(monitor)
            full_img = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

        dimmed = ImageEnhance.Brightness(full_img).enhance(0.55)

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{monitor['width']}x{monitor['height']}+{monitor['left']}+{monitor['top']}")
        root.configure(cursor="crosshair")

        canvas = tk.Canvas(root, width=monitor["width"], height=monitor["height"], highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        tk_bg = ImageTk.PhotoImage(dimmed)
        canvas.create_image(0, 0, anchor="nw", image=tk_bg)

        state: dict[str, Any] = {
            "sx": 0,
            "sy": 0,
            "rect": None,
            "crop_box": None,
            "dragging": False,
            "closed": False,
            "defer_delay": 0.0,
        }

        def close_overlay(defer: float = 0.0) -> None:
            if state["closed"]:
                return
            state["closed"] = True
            state["defer_delay"] = defer
            try:
                root.withdraw()
                root.update_idletasks()
                root.destroy()
            except Exception:
                pass

        self._cancel_active_overlay = lambda: root.after(0, close_overlay)

        # Top control pill: lets user cancel or delay 3s to Alt+Tab to Portal browser freely
        bar = tk.Frame(root, bg="#0F172A", highlightbackground="#38BDF8", highlightthickness=1, padx=10, pady=6)
        tk.Label(
            bar,
            text="Kéo chọn vùng  •  ESC / Chuột phải / Alt+Tab để thoát",
            bg="#0F172A",
            fg="#E2E8F0",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 10))
        tk.Button(
            bar,
            text="⏱ Chờ 3s chuyển app",
            command=lambda: close_overlay(defer=3.0),
            bg="#1E293B",
            fg="#38BDF8",
            bd=0,
            padx=8,
            pady=3,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            bar,
            text="✕ Hủy",
            command=lambda: close_overlay(defer=0.0),
            bg="#334155",
            fg="#F8FAFC",
            bd=0,
            padx=8,
            pady=3,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(side="left")
        canvas.create_window(monitor["width"] // 2, 28, window=bar, anchor="n")

        def on_press(event):
            state["dragging"] = True
            state["sx"], state["sy"] = event.x, event.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(
                event.x, event.y, event.x, event.y,
                outline="#22D3EE", width=2, fill="",
            )

        def on_drag(event):
            if state["dragging"] and state["rect"]:
                canvas.coords(state["rect"], state["sx"], state["sy"], event.x, event.y)

        def on_release(event):
            if not state["dragging"]:
                return
            state["dragging"] = False
            x1, y1 = min(state["sx"], event.x), min(state["sy"], event.y)
            x2, y2 = max(state["sx"], event.x), max(state["sy"], event.y)
            if x2 - x1 >= 12 and y2 - y1 >= 12:
                state["crop_box"] = (x1, y1, x2, y2)
            close_overlay()

        def on_focus_out(_event):
            # If user Alt+Tabs or clicks taskbar/another app, release immediately without locking
            if not state["dragging"] and not state["closed"]:
                root.after(80, lambda: close_overlay() if not state["dragging"] else None)

        def poll_global_esc():
            if state["closed"]:
                return
            if _is_esc_pressed_globally():
                close_overlay()
                return
            root.after(80, poll_global_esc)

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        canvas.bind("<Button-3>", lambda _e: close_overlay())
        root.bind_all("<Escape>", lambda _e: close_overlay())
        root.bind("<FocusOut>", on_focus_out)

        root.after(80, poll_global_esc)
        root.lift()
        root.mainloop()

        self._cancel_active_overlay = None

        if state["defer_delay"] > 0:
            self._ui_queue.put(("capture_region", state["defer_delay"]))
            return

        crop_box = state["crop_box"]
        if not crop_box:
            return

        self.captures_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        save_path = self.captures_dir / f"region_{ts}.png"
        cropped = full_img.crop(crop_box)
        cropped.save(save_path, format="PNG")

        result = self.capture_service.process_input(
            input_type="region_capture",
            file_path=save_path,
            user_prompt="",
        )
        self._show_floating_popup_window(result)

    def _show_floating_popup_window(self, result: dict[str, Any]) -> None:
        """Render a compact, non-intrusive floating popup card without stealing focus."""
        try:
            import tkinter as tk
        except Exception:
            return

        analysis = result.get("analysis", {})
        cat = analysis.get("category", "unclear")
        badge_colors = {
            "schedule": "#0EA5E9",
            "exercise": "#6366F1",
            "note": "#10B981",
            "unclear": "#F59E0B",
        }

        win = tk.Tk()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#0B0F17")

        width, height = 410, 310
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        win.geometry(f"{width}x{height}+{sw - width - 20}+{sh - height - 64}")

        outer = tk.Frame(win, bg="#0B0F17", highlightbackground="#334155", highlightthickness=1, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg="#0B0F17")
        header.pack(fill="x")
        tk.Label(
            header,
            text=analysis.get("category_label", "Phân tích vùng chụp"),
            bg=badge_colors.get(cat, "#0284C7"),
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=2,
        ).pack(side="left")

        tk.Button(
            header,
            text="✕",
            command=win.destroy,
            bg="#0B0F17",
            fg="#94A3B8",
            bd=0,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            outer,
            text=analysis.get("headline", ""),
            bg="#0B0F17",
            fg="#F8FAFC",
            font=("Segoe UI", 10, "bold"),
            wraplength=375,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 4))

        body_lines: list[str] = []
        if cat == "schedule":
            for ev in analysis.get("events", [])[:4]:
                dup = " (Đã có)" if ev.get("already_exists") else ""
                t_str = f"{ev.get('start_time') or '--:--'}"
                body_lines.append(f"• {ev['target_date']} {t_str} — {ev['title']}{dup}")
        elif cat == "exercise":
            body_lines.extend(f"• {h}" for h in analysis.get("solution_hints", [])[:3])
        elif cat == "note":
            body_lines.append(analysis.get("summary", "")[:240])
        else:
            body_lines.extend(f"? {q}" for q in analysis.get("clarifying_questions", [])[:2])

        body_text = "\n".join(body_lines) or analysis.get("extracted_text", "")[:220]
        tk.Label(
            outer,
            text=body_text,
            bg="#111723",
            fg="#E2E8F0",
            font=("Segoe UI", 9),
            wraplength=365,
            justify="left",
            anchor="nw",
            padx=8,
            pady=8,
        ).pack(fill="both", expand=True, pady=(4, 8))

        status_lbl = tk.Label(outer, text="", bg="#0B0F17", fg="#34D399", font=("Segoe UI", 8))
        status_lbl.pack(fill="x")

        btns = tk.Frame(outer, bg="#0B0F17")
        btns.pack(fill="x")

        if cat == "schedule" and analysis.get("events"):
            def _save_sched():
                res = self.capture_service.confirm_capture(result["id"], "save_schedule")
                status_lbl.config(text=f"Đã lưu {res['saved_count']} mục (bỏ qua {res['skipped_duplicates']} trùng).")

            tk.Button(
                btns, text="Xác nhận lưu lịch", command=_save_sched,
                bg="#0284C7", fg="#FFFFFF", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side="left", padx=(0, 6))

        elif cat in ("note", "unclear"):
            def _save_note():
                self.capture_service.confirm_capture(result["id"], "save_note")
                status_lbl.config(text="Đã lưu vào Kho ghi chú!")

            tk.Button(
                btns, text="Lưu vào Ghi chú", command=_save_note,
                bg="#059669", fg="#FFFFFF", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side="left", padx=(0, 6))

        def _open_dash():
            if self.on_open_dashboard:
                self.on_open_dashboard()
            else:
                webbrowser.open(self.dashboard_url_provider())
            win.destroy()

        tk.Button(
            btns, text="Mở ứng dụng", command=_open_dash,
            bg="#1E293B", fg="#F8FAFC", bd=0, padx=10, pady=5, font=("Segoe UI", 9), cursor="hand2"
        ).pack(side="right")

        win.after(20000, lambda: win.destroy() if win.winfo_exists() else None)
        win.mainloop()
