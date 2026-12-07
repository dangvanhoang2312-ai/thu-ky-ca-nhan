"""Windows Toast Notification sender (winotify primary + PowerShell WinRT interactive 3-button fallback)."""

from __future__ import annotations

import logging
import subprocess
from typing import Any
from urllib.parse import urlencode
from xml.sax.saxutils import escape as xml_escape

logger = logging.getLogger(__name__)


def build_proactive_toast_payload(
    base_url: str,
    title: str = "Thư ký của Hoàng hỏi thăm",
    message: str = "Hiện tại anh đang làm gì? Chọn nhanh bên dưới để cập nhật vào app nhé.",
    token: str | None = None,
    ping_id: int | None = None,
) -> dict[str, Any]:
    """Build a structured 3-action Windows Toast payload for silent loopback callbacks."""
    root = base_url.rstrip("/")
    buttons: list[dict[str, str]] = []
    for cat, label in (
        ("sleep", "Cố định / Ngủ"),
        ("work", "Học tập & Làm việc"),
        ("free", "Sinh hoạt & Rảnh"),
    ):
        params: dict[str, Any] = {"category": cat, "channel": "toast", "silent": "1"}
        if ping_id is not None:
            params["ping_id"] = str(ping_id)
        if token:
            params["token"] = token
        buttons.append(
            {
                "category": cat,
                "label": label,
                "callback_url": f"{root}/api/proactive/toast-action?{urlencode(params)}",
            }
        )
    return {
        "title": title[:120],
        "message": message[:240],
        "buttons": buttons,
    }


def send_windows_toast(
    title: str,
    message: str,
    app_id: str = "LocalPersonalAssistant.Windows",
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
) -> bool:
    """Display a native Windows 10/11 Toast Notification (with optional 3 interactive action buttons)."""
    try:
        from winotify import Notification, audio

        toast = Notification(
            app_id=app_id,
            title=title[:120],
            msg=message[:240],
            duration="short",
        )
        toast.set_audio(audio.Default, loop=False)
        if actions:
            for act in actions[:3]:
                lbl = str(act.get("label") or "").strip()
                url = str(act.get("callback_url") or act.get("launch") or "").strip()
                if lbl and url:
                    toast.add_actions(label=lbl[:48], launch=url)
        elif on_click_url:
            toast.add_actions(label="Mở Dashboard", launch=on_click_url)
        toast.show()
        return True
    except Exception as exc:
        logger.debug("winotify failed (%s); trying PowerShell WinRT toast fallback.", exc)

    # Fallback via Windows Runtime Toast Generic XML in PowerShell (supports up to 3 action buttons)
    t_xml = xml_escape(title[:100])
    m_xml = xml_escape(message[:200])
    actions_xml = ""
    if actions:
        act_tags = []
        for act in actions[:3]:
            lbl = xml_escape(str(act.get("label") or "")[:48])
            url = xml_escape(str(act.get("callback_url") or act.get("launch") or ""))
            if lbl and url:
                act_tags.append(
                    f'<action content="{lbl}" arguments="{url}" activationType="protocol" />'
                )
        if act_tags:
            actions_xml = f"<actions>{''.join(act_tags)}</actions>"

    toast_xml = (
        f'<toast><visual><binding template="ToastGeneric">'
        f"<text>{t_xml}</text><text>{m_xml}</text>"
        f"</binding></visual>{actions_xml}</toast>"
    ).replace("'", "''")
    safe_app_id = app_id.replace("'", "''")
    ps_cmd = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$xml.LoadXml('{toast_xml}');"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{safe_app_id}').Show($toast);"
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
