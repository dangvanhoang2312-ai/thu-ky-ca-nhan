"""Desktop Smart Region Capture (Ctrl+Shift+S), Snipping Overlay, and Floating Result Popup."""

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


def _enable_windows_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class DesktopCaptureManager:
    """Runs global Ctrl+Shift+S hotkey listener, Tkinter region snipping overlay, and floating popup."""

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

    def trigger_region_capture(self) -> None:
        """Queue a screen region capture overlay (safe from any thread)."""
        self._ui_queue.put(("capture_region", None))

    def show_floating_result(self, capture_result: dict[str, Any]) -> None:
        """Queue displaying the compact floating popup with capture results."""
        self._ui_queue.put(("show_popup", capture_result))

    def _ui_loop(self) -> None:
        """Dedicated thread owning all Tkinter windows (avoids cross-thread Tk errors)."""
        _enable_windows_dpi_awareness()
        while not self._stop_event.is_set():
            try:
                cmd, payload = self._ui_queue.get(timeout=0.4)
            except queue.Empty:
                continue

            if cmd == "quit":
                break
            elif cmd == "capture_region":
                if self._capturing_lock.acquire(blocking=False):
                    try:
                        self._run_snipping_overlay()
                    finally:
                        self._capturing_lock.release()
            elif cmd == "show_popup" and payload is not None:
                self._show_floating_popup_window(payload)

    def _run_snipping_overlay(self) -> None:
        """Capture virtual screen with mss, let user drag-select a region, OCR & show floating popup."""
        try:
            import tkinter as tk
            import mss
            from PIL import Image, ImageEnhance, ImageTk
        except Exception as exc:
            logger.error("Missing GUI/capture dependencies: %s", exc)
            return

        with mss.mss() as sct:
            monitor = sct.monitors[0]  # Full virtual desktop across monitors
            raw_shot = sct.grab(monitor)
            full_img = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

        dimmed = ImageEnhance.Brightness(full_img).enhance(0.45)

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{monitor['width']}x{monitor['height']}+{monitor['left']}+{monitor['top']}")
        root.configure(cursor="crosshair")

        canvas = tk.Canvas(root, width=monitor["width"], height=monitor["height"], highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        tk_bg = ImageTk.PhotoImage(dimmed)
        canvas.create_image(0, 0, anchor="nw", image=tk_bg)
        canvas.create_text(
            monitor["width"] // 2,
            34,
            text="Kéo chuột để chọn vùng cần phân tích  •  Nhấn ESC để hủy",
            fill="#F8FAFC",
            font=("Segoe UI", 12, "bold"),
        )

        state: dict[str, Any] = {"sx": 0, "sy": 0, "rect": None, "crop_box": None}

        def on_press(event):
            state["sx"], state["sy"] = event.x, event.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(
                event.x, event.y, event.x, event.y,
                outline="#38BDF8", width=2, fill="",
            )

        def on_drag(event):
            if state["rect"]:
                canvas.coords(state["rect"], state["sx"], state["sy"], event.x, event.y)

        def on_release(event):
            x1, y1 = min(state["sx"], event.x), min(state["sy"], event.y)
            x2, y2 = max(state["sx"], event.x), max(state["sy"], event.y)
            if x2 - x1 >= 12 and y2 - y1 >= 12:
                state["crop_box"] = (x1, y1, x2, y2)
            root.destroy()

        def on_escape(_event):
            state["crop_box"] = None
            root.destroy()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        root.bind("<Escape>", on_escape)
        root.focus_force()
        root.mainloop()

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
        """Render a compact, non-intrusive floating popup card in the bottom-right corner."""
        try:
            import tkinter as tk
        except Exception:
            return

        analysis = result.get("analysis", {})
        cat = analysis.get("category", "unclear")
        badge_colors = {
            "schedule": "#0EA5E9",
            "exercise": "#A855F7",
            "note": "#10B981",
            "unclear": "#F59E0B",
        }

        win = tk.Tk()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#0F172A")

        width, height = 410, 310
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        win.geometry(f"{width}x{height}+{sw - width - 20}+{sh - height - 64}")

        outer = tk.Frame(win, bg="#0F172A", highlightbackground="#334155", highlightthickness=1, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg="#0F172A")
        header.pack(fill="x")
        tk.Label(
            header,
            text=analysis.get("category_label", "Phân tích vùng chụp"),
            bg=badge_colors.get(cat, "#3B82F6"),
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=2,
        ).pack(side="left")

        tk.Button(
            header,
            text="✕",
            command=win.destroy,
            bg="#0F172A",
            fg="#94A3B8",
            bd=0,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            outer,
            text=analysis.get("headline", ""),
            bg="#0F172A",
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
            bg="#1E293B",
            fg="#E2E8F0",
            font=("Segoe UI", 9),
            wraplength=365,
            justify="left",
            anchor="nw",
            padx=8,
            pady=8,
        ).pack(fill="both", expand=True, pady=(4, 8))

        status_lbl = tk.Label(outer, text="", bg="#0F172A", fg="#34D399", font=("Segoe UI", 8))
        status_lbl.pack(fill="x")

        btns = tk.Frame(outer, bg="#0F172A")
        btns.pack(fill="x")

        if cat == "schedule" and analysis.get("events"):
            def _save_sched():
                res = self.capture_service.confirm_capture(result["id"], "save_schedule")
                status_lbl.config(text=f"Đã lưu {res['saved_count']} mục (bỏ qua {res['skipped_duplicates']} trùng).")

            tk.Button(
                btns, text="Xác nhận lưu lịch", command=_save_sched,
                bg="#0EA5E9", fg="#FFFFFF", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side="left", padx=(0, 6))

        elif cat in ("note", "unclear"):
            def _save_note():
                self.capture_service.confirm_capture(result["id"], "save_note")
                status_lbl.config(text="Đã lưu vào Kho ghi chú!")

            tk.Button(
                btns, text="Lưu vào Ghi chú", command=_save_note,
                bg="#10B981", fg="#FFFFFF", bd=0, padx=10, pady=5, font=("Segoe UI", 9, "bold"), cursor="hand2"
            ).pack(side="left", padx=(0, 6))

        def _open_dash():
            if self.on_open_dashboard:
                self.on_open_dashboard()
            else:
                webbrowser.open(self.dashboard_url_provider())
            win.destroy()

        tk.Button(
            btns, text="Mở Dashboard", command=_open_dash,
            bg="#334155", fg="#F8FAFC", bd=0, padx=10, pady=5, font=("Segoe UI", 9), cursor="hand2"
        ).pack(side="right")

        win.after(22000, lambda: win.destroy() if win.winfo_exists() else None)
        win.mainloop()
