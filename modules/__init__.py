"""Feature module registry. Add new modules here without modifying core/."""

from __future__ import annotations

from typing import Callable

from core.plugin_manager import BaseModule
from modules.capture import CaptureModule
from modules.finance import FinanceModule
from modules.goals import GoalsModule
from modules.journal import JournalModule
from modules.notifier import NotifierModule
from modules.plans import PlansModule
from modules.portal import PortalModule
from modules.proactive import ProactiveModule
from modules.qa import QAModule
from modules.scheduler import SchedulerModule
from modules.voice import VoiceModule


def build_default_modules(
    enable_desktop_hotkey: bool = True,
    enable_tray: bool = True,
    send_os_toast: bool = True,
    on_open_dashboard: Callable[[], None] | None = None,
    on_quit: Callable[[], None] | None = None,
    on_open_portal_window: Callable[[str], bool] | None = None,
    is_portal_window_open: Callable[[], bool] | None = None,
    on_scan_open_portal_window: Callable[[], dict] | None = None,
) -> list[BaseModule]:
    """Instantiate all registered feature modules in dependency order."""
    return [
        GoalsModule(),
        SchedulerModule(),
        VoiceModule(),
        CaptureModule(
            enable_desktop_hotkey=enable_desktop_hotkey,
            on_open_dashboard=on_open_dashboard,
        ),
        QAModule(),
        JournalModule(),
        PlansModule(),
        FinanceModule(),
        PortalModule(
            on_open_portal_window=on_open_portal_window,
            is_portal_window_open=is_portal_window_open,
            on_scan_open_portal_window=on_scan_open_portal_window,
        ),
        ProactiveModule(send_os_toast=send_os_toast),
        NotifierModule(
            enable_tray=enable_tray,
            send_os_toast=send_os_toast,
            on_open_dashboard=on_open_dashboard,
            on_quit=on_quit,
        ),
    ]
