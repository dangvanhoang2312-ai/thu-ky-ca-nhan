"""Windows Toast Notification sender (winotify primary + PowerShell fallback)."""

from __future__ import annotations

import logging
import subprocess
from typing import Callable

logger = logging.getLogger(__name__)


def send_windows_toast(
    title: str,
    message: str,
    app_id: str = "LocalPersonalAssistant.Windows",
    on_click_url: str | None = None,
) -> bool:
    """Display a native Windows 10/11 Toast Notification without external network calls."""
    try:
        from winotify import Notification, audio

        toast = Notification(
            app_id=app_id,
            title=title[:120],
            msg=message[:240],
            duration="short",
        )
        toast.set_audio(audio.Default, loop=False)
        if on_click_url:
            toast.add_actions(label="Mở Dashboard", launch=on_click_url)
        toast.show()
        return True
    except Exception as exc:
        logger.debug("winotify failed (%s); trying PowerShell toast fallback.", exc)

    # Fallback via Windows Runtime Toast XML in PowerShell
    safe_title = title.replace("'", "''")[:100]
    safe_msg = message.replace("'", "''")[:200]
    ps_cmd = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
        "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$texts = $xml.GetElementsByTagName('text');"
        f"$texts.Item(0).AppendChild($xml.CreateTextNode('{safe_title}')) | Out-Null;"
        f"$texts.Item(1).AppendChild($xml.CreateTextNode('{safe_msg}')) | Out-Null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{app_id}').Show($toast);"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            timeout=8,
        )
        return proc.returncode == 0
    except Exception:
        return False
