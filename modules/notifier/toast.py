"""Windows Toast Notification sender (WinRT ToastGeneric XML via EncodedCommand + HKCU AUMID registration)."""

from __future__ import annotations

import base64
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from xml.sax.saxutils import escape as xml_escape

logger = logging.getLogger(__name__)

POWERSHELL_FALLBACK_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def ensure_windows_aumid_registered(
    app_id: str,
    display_name: str = "Thư ký của Hoàng",
    icon_path: str | Path | None = None,
) -> bool:
    """Register HKCU AppUserModelId so Windows 10/11 displays Toasts even under pythonw.exe."""
    if sys.platform != "win32" or not app_id:
        return False
    try:
        import winreg

        key_path = rf"Software\Classes\AppUserModelId\{app_id}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            winreg.SetValueEx(key, "ShowInSettings", 0, winreg.REG_DWORD, 1)
            if icon_path and Path(icon_path).exists():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(Path(icon_path).resolve()))
        return True
    except Exception as exc:
        logger.debug("HKCU AUMID registration failed: %s", exc)
        return False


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


def _build_toast_xml(
    title: str,
    message: str,
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
) -> str:
    """Build strictly XML-escaped Windows ToastGeneric payload (supports 3 buttons + app icon)."""
    t_xml = xml_escape((title or "Thư ký của Hoàng")[:120])
    m_xml = xml_escape((message or "")[:240])
    launch_attr = ""
    if on_click_url:
        launch_attr = f' activationType="protocol" launch="{xml_escape(on_click_url)}"'

    logo_xml = ""
    if icon_path:
        p = Path(icon_path)
        if p.exists():
            uri = xml_escape(p.resolve().as_uri())
            logo_xml = f'<image placement="appLogoOverride" src="{uri}" />'

    actions_xml = ""
    if actions:
        act_tags: list[str] = []
        for act in actions[:3]:
            lbl = xml_escape(str(act.get("label") or "").strip()[:48])
            url = xml_escape(str(act.get("callback_url") or act.get("launch") or "").strip())
            if lbl and url:
                act_tags.append(f'<action content="{lbl}" arguments="{url}" activationType="protocol" />')
        if act_tags:
            actions_xml = f"<actions>{''.join(act_tags)}</actions>"
    elif on_click_url:
        actions_xml = (
            f'<actions><action content="Mở Dashboard" '
            f'arguments="{xml_escape(on_click_url)}" activationType="protocol" /></actions>'
        )

    return (
        f'<toast{launch_attr} duration="short">'
        f'<visual><binding template="ToastGeneric">'
        f"{logo_xml}<text>{t_xml}</text><text>{m_xml}</text>"
        f"</binding></visual>"
        f"{actions_xml}"
        f"</toast>"
    )


def _dispatch_winrt_ps_toast(toast_xml: str, app_id: str) -> tuple[bool, str]:
    """Invoke Windows Runtime ToastNotificationManager via PowerShell -EncodedCommand (0 CMD windows)."""
    xml_b64 = base64.b64encode(toast_xml.encode("utf-8")).decode("ascii")
    safe_app_id = app_id.replace("'", "''")
    ps_script = (
        "$ErrorActionPreference = 'Stop';\n"
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;\n"
        f"$xmlText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{xml_b64}'));\n"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;\n"
        "$xml.LoadXml($xmlText);\n"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);\n"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{safe_app_id}').Show($toast);\n"
    )
    encoded_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded_cmd,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=creation_flags,
        )
        if proc.returncode == 0:
            return True, ""
        err_msg = (proc.stderr or proc.stdout or f"PowerShell exit {proc.returncode}").strip()
        return False, err_msg[:300]
    except Exception as exc:
        return False, str(exc)[:300]


def send_windows_toast_detailed(
    title: str,
    message: str,
    app_id: str = "hoang.local.assistant.v2",
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
    display_name: str | None = None,
) -> dict[str, Any]:
    """Display a native Windows 10/11 Toast Notification and return diagnostic status."""
    resolved_icon = icon_path
    if resolved_icon is None:
        default_icon = Path(__file__).resolve().parent.parent.parent / "assets" / "icon.png"
        if default_icon.exists():
            resolved_icon = default_icon

    ensure_windows_aumid_registered(
        app_id,
        display_name=(display_name or "Thư ký của Hoàng"),
        icon_path=resolved_icon,
    )
    toast_xml = _build_toast_xml(
        title=title,
        message=message,
        on_click_url=on_click_url,
        actions=actions,
        icon_path=resolved_icon,
    )

    ok, err = _dispatch_winrt_ps_toast(toast_xml, app_id)
    if ok:
        return {"ok": True, "method": "winrt_encoded_ps", "app_id": app_id, "error": ""}

    # Fallback to Windows's built-in registered PowerShell AUMID if custom AUMID is blocked
    if app_id != POWERSHELL_FALLBACK_APP_ID:
        ok2, err2 = _dispatch_winrt_ps_toast(toast_xml, POWERSHELL_FALLBACK_APP_ID)
        if ok2:
            return {"ok": True, "method": "winrt_ps_fallback_aumid", "app_id": POWERSHELL_FALLBACK_APP_ID, "error": ""}
        err = f"{err} | fallback: {err2}".strip(" |")

    logger.warning("Windows Toast failed: %s", err)
    return {"ok": False, "method": "winrt_encoded_ps", "app_id": app_id, "error": err or "Không thể gửi Windows Toast."}


def send_windows_toast(
    title: str,
    message: str,
    app_id: str = "hoang.local.assistant.v2",
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
    display_name: str | None = None,
) -> bool:
    """Display a native Windows 10/11 Toast Notification (with optional 3 interactive action buttons)."""
    res = send_windows_toast_detailed(
        title=title,
        message=message,
        app_id=app_id,
        on_click_url=on_click_url,
        actions=actions,
        icon_path=icon_path,
        display_name=display_name,
    )
    return bool(res["ok"])
