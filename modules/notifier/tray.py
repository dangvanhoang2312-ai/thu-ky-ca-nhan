"""System Tray integration using pystray and dynamically generated Pillow icon."""

from __future__ import annotations

import logging
import threading
import webbrowser
from typing import Callable

logger = logging.getLogger(__name__)


def _create_tray_image():
    from pathlib import Path
    from PIL import Image, ImageDraw

    icon_png = Path(__file__).resolve().parent.parent.parent / "assets" / "icon.png"
    if icon_png.exists():
        try:
            return Image.open(icon_png).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
        except Exception:
            pass

    img = Image.new("RGBA", (64, 64), (11, 17, 32, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(14, 165, 233, 255))
    draw.polygon([(32, 14), (48, 23), (48, 41), (32, 50), (16, 41), (16, 23)], outline=(255, 255, 255, 255), width=3)
    return img


class SystemTrayController:
    """Manages background System Tray icon and quick menu actions."""

    def __init__(
        self,
        app_name: str,
        dashboard_url_provider: Callable[[], str],
        on_open_dashboard: Callable[[], None] | None = None,
        on_capture_region: Callable[[], None] | None = None,
        on_show_next_action: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self.app_name = app_name
        self.dashboard_url_provider = dashboard_url_provider
        self.on_open_dashboard = on_open_dashboard
        self.on_capture_region = on_capture_region
        self.on_show_next_action = on_show_next_action
        self.on_quit = on_quit
        self._icon = None
        self._thread: threading.Thread | None = None
        self.running = False

    def start(self) -> None:
        try:
            import pystray
        except Exception as exc:
            logger.warning("pystray unavailable (%s); system tray disabled.", exc)
            return

        def _open_dashboard(_icon, _item):
            if self.on_open_dashboard:
                self.on_open_dashboard()
            else:
                webbrowser.open(self.dashboard_url_provider())

        def _capture(_icon, _item):
            if self.on_capture_region:
                self.on_capture_region()

        def _next_action(_icon, _item):
            if self.on_show_next_action:
                self.on_show_next_action()

        def _quit(icon, _item):
            icon.stop()
            if self.on_quit:
                self.on_quit()

        menu_items = [
            pystray.MenuItem("Mở Thư ký của Hoàng", _open_dashboard, default=True),
            pystray.MenuItem("Nhắc việc cần làm ngay", _next_action),
        ]
        if self.on_capture_region:
            menu_items.append(pystray.MenuItem("Chụp vùng màn hình", _capture))
        menu_items.extend([
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Thoát Thư ký của Hoàng", _quit),
        ])
        menu = pystray.Menu(*menu_items)

        self._icon = pystray.Icon("local_personal_assistant", _create_tray_image(), self.app_name, menu)
        self._thread = threading.Thread(target=self._run_icon, daemon=True, name="SystemTrayThread")
        self._thread.start()

    def _run_icon(self) -> None:
        self.running = True
        try:
            if self._icon is not None:
                self._icon.run()
        except Exception as exc:
            logger.warning("System tray loop ended: %s", exc)
        finally:
            self.running = False

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
        self.running = False
