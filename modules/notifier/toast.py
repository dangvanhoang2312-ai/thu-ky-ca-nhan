"""In-process Windows Toast Notification sender using WinRT (`windows-toasts`) with zero browser launch."""

from __future__ import annotations

import logging
import re
import sys
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode
from xml.sax.saxutils import escape as xml_escape

logger = logging.getLogger(__name__)

POWERSHELL_FALLBACK_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_DISALLOWED_URI_RE = re.compile(r"^\s*(?:https?|file|ms-[a-z0-9.-]*|mailto|javascript|ftp):", re.IGNORECASE)
_MAX_ACTIVE_TOASTS = 64

_TOAST_LOCK = threading.Lock()
_TOASTER_CACHE: dict[tuple[str, str], Any] = {}
_ACTIVE_TOASTS: OrderedDict[str, tuple[Any, Any]] = OrderedDict()
_DEFAULT_ACTIVATION_HANDLER: Callable[[str], Any] | None = None


def set_default_toast_activation_handler(handler: Callable[[str], Any] | None) -> None:
    """Register the process-wide in-memory callback for Windows Toast button activations."""
    global _DEFAULT_ACTIVATION_HANDLER
    with _TOAST_LOCK:
        _DEFAULT_ACTIVATION_HANDLER = handler


def get_default_toast_activation_handler() -> Callable[[str], Any] | None:
    """Return the currently registered default Windows Toast activation callback."""
    with _TOAST_LOCK:
        return _DEFAULT_ACTIVATION_HANDLER


def sanitize_toast_arguments(raw: str | None) -> str:
    """Strip unsafe protocol URLs so toast buttons never launch a browser or external URI."""
    text = str(raw or "").strip()
    if not text:
        return ""
    text = "".join(ch for ch in text if ord(ch) >= 32)
    if _DISALLOWED_URI_RE.match(text):
        return ""
    if "http://" in text.lower() or "https://" in text.lower():
        return ""
    return text[:512]


def parse_toast_arguments(arguments: str | None) -> dict[str, str]:
    """Parse internal query-style toast button arguments into a flat dictionary."""
    safe = sanitize_toast_arguments(arguments)
    if not safe:
        return {}
    return {k: v for k, v in parse_qsl(safe, keep_blank_values=False)}


def ensure_windows_aumid_registered(
    app_id: str,
    display_name: str = "Thư ký của Hoàng",
    icon_path: str | Path | None = None,
    register_activator: bool = True,
) -> bool:
    """Register HKCU AppUserModelId (and optional COM activator) so Windows Toasts work under pythonw.exe."""
    if sys.platform != "win32" or not app_id:
        return False
    try:
        import winreg

        resolved_ico: Path | None = None
        if icon_path:
            p = Path(icon_path)
            if p.exists():
                if p.suffix.lower() == ".ico":
                    resolved_ico = p.resolve()
                else:
                    ico_sibling = p.with_suffix(".ico")
                    if ico_sibling.exists():
                        resolved_ico = ico_sibling.resolve()

        key_path = rf"Software\Classes\AppUserModelId\{app_id}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            winreg.SetValueEx(key, "ShowInSettings", 0, winreg.REG_DWORD, 1)
            if resolved_ico is not None:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(resolved_ico))
            elif icon_path and Path(icon_path).exists():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(Path(icon_path).resolve()))

        if register_activator and app_id != POWERSHELL_FALLBACK_APP_ID:
            try:
                from windows_toasts.register_hkey_aumid import register_hkey

                register_hkey(
                    appId=app_id,
                    appName=display_name,
                    iconPath=resolved_ico,
                    activator=True,
                )
            except Exception as exc:
                logger.debug("COM activator AUMID registration skipped: %s", exc)
        return True
    except Exception as exc:
        logger.debug("HKCU AUMID registration failed: %s", exc)
        return False


def build_proactive_toast_payload(
    base_url: str = "",
    title: str = "Thư ký của Hoàng hỏi thăm",
    message: str = "Hiện tại anh đang làm gì? Chọn nhanh bên dưới để cập nhật vào app nhé.",
    token: str | None = None,
    ping_id: int | None = None,
) -> dict[str, Any]:
    """Build a 3-button Windows Toast payload using pure internal non-URL arguments."""
    _ = base_url, token  # Kept for signature compatibility; never emit URLs.
    buttons: list[dict[str, str]] = []
    for cat, label in (
        ("sleep", "Cố định / Ngủ"),
        ("work", "Học tập & Làm việc"),
        ("free", "Sinh hoạt & Rảnh"),
    ):
        params: dict[str, Any] = {"action": "status", "category": cat, "channel": "toast"}
        if ping_id is not None:
            params["ping_id"] = str(ping_id)
        buttons.append(
            {
                "category": cat,
                "label": label,
                "arguments": urlencode(params),
            }
        )
    return {
        "title": title[:120],
        "message": message[:240],
        "buttons": buttons,
    }


def build_confirm_toast_payload(
    action: str,
    title: str,
    message: str,
    ok_label: str = "Ôkê",
    dismiss_label: str = "Vứt",
    ok_decision: str = "accept",
    dismiss_decision: str = "dismiss",
    extra_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a 2-button confirmation/dismissal Windows Toast payload using internal arguments."""
    base_params: dict[str, Any] = {"action": action, "channel": "toast"}
    if extra_params:
        for k, v in extra_params.items():
            if v is not None:
                base_params[str(k)] = str(v)

    ok_params = {**base_params, "decision": ok_decision}
    dismiss_params = {**base_params, "decision": dismiss_decision}
    return {
        "title": title[:120],
        "message": message[:240],
        "buttons": [
            {"decision": ok_decision, "label": ok_label[:48], "arguments": urlencode(ok_params)},
            {"decision": dismiss_decision, "label": dismiss_label[:48], "arguments": urlencode(dismiss_params)},
        ],
    }


def _build_toast_xml(
    title: str,
    message: str,
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
) -> str:
    """Build strictly XML-escaped ToastGeneric payload for diagnostics (never protocol/browser URLs)."""
    _ = on_click_url  # Never emit launch="http://..." or activationType="protocol"
    t_xml = xml_escape((title or "Thư ký của Hoàng")[:120])
    m_xml = xml_escape((message or "")[:240])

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
            raw_args = str(act.get("arguments") or "")
            safe_args = sanitize_toast_arguments(raw_args)
            if lbl and safe_args:
                act_type = "background" if act.get("background") else "foreground"
                act_tags.append(
                    f'<action content="{lbl}" arguments="{xml_escape(safe_args)}" activationType="{act_type}" />'
                )
        if act_tags:
            actions_xml = f"<actions>{''.join(act_tags)}</actions>"

    return (
        '<toast duration="short">'
        '<visual><binding template="ToastGeneric">'
        f"{logo_xml}<text>{t_xml}</text><text>{m_xml}</text>"
        "</binding></visual>"
        f"{actions_xml}"
        "</toast>"
    )


def _get_or_create_toaster(app_id: str, display_name: str) -> Any:
    """Return a cached InteractableWindowsToaster instance for the given AUMID."""
    from windows_toasts import InteractableWindowsToaster

    cache_key = (app_id, display_name)
    with _TOAST_LOCK:
        toaster = _TOASTER_CACHE.get(cache_key)
        if toaster is not None:
            return toaster
        toaster = InteractableWindowsToaster(display_name, notifierAUMID=app_id)
        if toaster._activator_clsid() is not None:
            def _toaster_fallback_activated(event_args: Any) -> None:
                args_str = str(getattr(event_args, "arguments", "") or "")
                cb = get_default_toast_activation_handler()
                if cb is not None:
                    threading.Thread(
                        target=_invoke_activation_safely,
                        args=(cb, args_str),
                        daemon=True,
                        name="ToastFallbackCallback",
                    ).start()

            try:
                toaster.on_activated = _toaster_fallback_activated
            except Exception as exc:
                logger.debug("Could not attach COM toaster listener: %s", exc)
        _TOASTER_CACHE[cache_key] = toaster
        return toaster


def _invoke_activation_safely(cb: Callable[[str], Any], args_str: str) -> None:
    try:
        cb(args_str)
    except Exception as exc:
        logger.warning("In-process Windows Toast activation handler error: %s", exc)


def _store_active_toast(toast_key: str, toaster: Any, toast_obj: Any) -> None:
    with _TOAST_LOCK:
        _ACTIVE_TOASTS[toast_key] = (toaster, toast_obj)
        while len(_ACTIVE_TOASTS) > _MAX_ACTIVE_TOASTS:
            _ACTIVE_TOASTS.popitem(last=False)


def _pop_active_toast(toast_key: str) -> None:
    with _TOAST_LOCK:
        _ACTIVE_TOASTS.pop(toast_key, None)


def _dispatch_inprocess_winrt_toast(
    title: str,
    message: str,
    app_id: str,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
    display_name: str = "Thư ký của Hoàng",
    on_activated: Callable[[str], Any] | None = None,
) -> tuple[bool, str]:
    """Dispatch a native WinRT Toast strictly in-process with RAM `on_activated` callbacks."""
    try:
        from windows_toasts import Toast, ToastButton, ToastDisplayImage, ToastImagePosition
    except Exception as exc:
        return False, f"windows-toasts import failed: {exc}"[:300]

    try:
        toaster = _get_or_create_toaster(app_id, display_name)
        has_activator = False
        try:
            has_activator = toaster._activator_clsid() is not None and toaster.on_activated is not None
        except Exception:
            has_activator = False

        toast_obj = Toast(text_fields=[(title or "Thư ký của Hoàng")[:120], (message or "")[:240]])
        toast_key = uuid.uuid4().hex[:16]
        toast_obj.tag = toast_key
        toast_obj.group = "lpa"
        # Explicitly keep launch_action unset so clicking the toast never opens a browser.
        toast_obj.launch_action = None

        if icon_path:
            p = Path(icon_path)
            if p.exists():
                try:
                    toast_obj.AddImage(ToastDisplayImage.fromPath(p, position=ToastImagePosition.AppLogo))
                except Exception as img_exc:
                    logger.debug("Toast image attach skipped: %s", img_exc)

        for act in (actions or [])[:3]:
            lbl = str(act.get("label") or "").strip()[:48]
            safe_args = sanitize_toast_arguments(str(act.get("arguments") or ""))
            if lbl and safe_args:
                toast_obj.AddAction(ToastButton(content=lbl, arguments=safe_args, background=has_activator))

        def _handle_activated(event_args: Any) -> None:
            _pop_active_toast(toast_key)
            args_str = str(getattr(event_args, "arguments", "") or "")
            cb = on_activated or get_default_toast_activation_handler()
            if cb is not None:
                threading.Thread(
                    target=_invoke_activation_safely,
                    args=(cb, args_str),
                    daemon=True,
                    name="ToastActivationCallback",
                ).start()

        def _handle_closed(_event_args: Any) -> None:
            _pop_active_toast(toast_key)

        toast_obj.on_activated = _handle_activated
        toast_obj.on_dismissed = _handle_closed
        toast_obj.on_failed = _handle_closed

        _store_active_toast(toast_key, toaster, toast_obj)
        toaster.show_toast(toast_obj)
        return True, ""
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
    on_activated: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Display an in-process Windows 10/11 Toast Notification and return diagnostic status."""
    _ = on_click_url  # Deprecated: never launch a URL/browser from Windows Toast.
    resolved_icon = icon_path
    if resolved_icon is None:
        default_icon = Path(__file__).resolve().parent.parent.parent / "assets" / "icon.png"
        if default_icon.exists():
            resolved_icon = default_icon

    resolved_name = display_name or "Thư ký của Hoàng"
    ensure_windows_aumid_registered(
        app_id,
        display_name=resolved_name,
        icon_path=resolved_icon,
    )

    ok, err = _dispatch_inprocess_winrt_toast(
        title=title,
        message=message,
        app_id=app_id,
        actions=actions,
        icon_path=resolved_icon,
        display_name=resolved_name,
        on_activated=on_activated,
    )
    if ok:
        return {"ok": True, "method": "winrt_inprocess", "app_id": app_id, "error": ""}

    if app_id != POWERSHELL_FALLBACK_APP_ID:
        ok2, err2 = _dispatch_inprocess_winrt_toast(
            title=title,
            message=message,
            app_id=POWERSHELL_FALLBACK_APP_ID,
            actions=actions,
            icon_path=resolved_icon,
            display_name=resolved_name,
            on_activated=on_activated,
        )
        if ok2:
            return {
                "ok": True,
                "method": "winrt_inprocess_fallback_aumid",
                "app_id": POWERSHELL_FALLBACK_APP_ID,
                "error": "",
            }
        err = f"{err} | fallback: {err2}".strip(" |")

    logger.warning("Windows Toast failed: %s", err)
    return {
        "ok": False,
        "method": "winrt_inprocess",
        "app_id": app_id,
        "error": err or "Không thể gửi Windows Toast.",
    }


def send_windows_toast(
    title: str,
    message: str,
    app_id: str = "hoang.local.assistant.v2",
    on_click_url: str | None = None,
    actions: list[dict[str, str]] | None = None,
    icon_path: str | Path | None = None,
    display_name: str | None = None,
    on_activated: Callable[[str], Any] | None = None,
) -> bool:
    """Display an in-process Windows 10/11 Toast Notification (zero browser flash)."""
    res = send_windows_toast_detailed(
        title=title,
        message=message,
        app_id=app_id,
        on_click_url=on_click_url,
        actions=actions,
        icon_path=icon_path,
        display_name=display_name,
        on_activated=on_activated,
    )
    return bool(res["ok"])
