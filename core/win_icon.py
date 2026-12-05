"""Windows native icon, ClassIcon, and Taskbar AppUserModelID helpers (`core/win_icon.py`)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import POINTER, Structure, byref, c_uint, c_void_p, c_wchar_p, sizeof
from pathlib import Path

APP_USER_MODEL_ID = "hoang.local.assistant.v2"

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1
GCLP_HICON = -14
GCLP_HICONSM = -34
VT_LPWSTR = 31


class GUID(Structure):
    _fields_ = [
        ("Data1", c_uint),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "GUID":
        import uuid

        u = uuid.UUID(s)
        d4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
        return cls(u.time_low, u.time_mid, u.time_hi_version, d4)


class PROPERTYKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", ctypes.c_ulong)]


class PROPVARIANT(Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("pwszVal", c_wchar_p),
        ("pad", c_void_p),
    ]


IID_IPropertyStore = GUID.from_str("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
FMTID_APPUSERMODEL = GUID.from_str("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")

PKEY_APP_USER_MODEL_RELAUNCH_COMMAND = PROPERTYKEY(FMTID_APPUSERMODEL, 2)
PKEY_APP_USER_MODEL_RELAUNCH_ICON = PROPERTYKEY(FMTID_APPUSERMODEL, 3)
PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY = PROPERTYKEY(FMTID_APPUSERMODEL, 4)
PKEY_APP_USER_MODEL_ID = PROPERTYKEY(FMTID_APPUSERMODEL, 5)


def set_process_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Bind process AppUserModelID before creating any window/tray handle."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _prop_store_set_str(p_store: c_void_p, pkey: PROPERTYKEY, value: str) -> None:
    """Call IPropertyStore::SetValue (vtable index 6) using raw COM vtable pointer."""
    vtable = ctypes.cast(p_store, POINTER(POINTER(c_void_p))).contents
    set_value_fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, POINTER(PROPERTYKEY), POINTER(PROPVARIANT))(vtable[6])
    pv = PROPVARIANT()
    pv.vt = VT_LPWSTR
    pv.pwszVal = value
    set_value_fn(p_store, byref(pkey), byref(pv))


def _prop_store_commit_release(p_store: c_void_p) -> None:
    vtable = ctypes.cast(p_store, POINTER(POINTER(c_void_p))).contents
    commit_fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p)(vtable[7])
    release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(vtable[2])
    commit_fn(p_store)
    release_fn(p_store)


def apply_window_icon_and_app_id(
    hwnd: int,
    icon_path: Path | str,
    app_name: str,
    relaunch_cmd: str = "",
    app_id: str = APP_USER_MODEL_ID,
) -> bool:
    """Force Win32 HICON/ClassIcon AND Taskbar PropertyStore AppUserModelID on an HWND."""
    if sys.platform != "win32" or not hwnd:
        return False
    ico_str = str(Path(icon_path).resolve())
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32

    try:
        h_small = user32.LoadImageW(None, ico_str, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, ico_str, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        if not h_big:
            h_big = user32.LoadImageW(None, ico_str, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)

        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)

        # Also update the underlying window class icons so WinForms/Taskbar never falls back to pythonw.exe icon
        set_class_fn = getattr(user32, "SetClassLongPtrW", None) or getattr(user32, "SetClassLongW", None)
        if set_class_fn is not None:
            arg_type = ctypes.c_ssize_t if sizeof(c_void_p) == 8 else ctypes.c_long
            set_class_fn.argtypes = [c_void_p, ctypes.c_int, arg_type]
            set_class_fn.restype = arg_type
            if h_big:
                set_class_fn(hwnd, GCLP_HICON, h_big)
            if h_small:
                set_class_fn(hwnd, GCLP_HICONSM, h_small)
    except Exception:
        pass

    try:
        p_store = c_void_p()
        hr = shell32.SHGetPropertyStoreForWindow(
            c_void_p(hwnd),
            byref(IID_IPropertyStore),
            byref(p_store),
        )
        if hr == 0 and p_store:
            _prop_store_set_str(p_store, PKEY_APP_USER_MODEL_ID, app_id)
            _prop_store_set_str(p_store, PKEY_APP_USER_MODEL_RELAUNCH_ICON, f"{ico_str},0")
            _prop_store_set_str(p_store, PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY, app_name)
            if relaunch_cmd:
                _prop_store_set_str(p_store, PKEY_APP_USER_MODEL_RELAUNCH_COMMAND, relaunch_cmd)
            _prop_store_commit_release(p_store)
            return True
    except Exception:
        pass
    return False


def refresh_shell_icon_cache() -> None:
    """Notify Windows Explorer shell that shortcut icons/associations changed."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass
