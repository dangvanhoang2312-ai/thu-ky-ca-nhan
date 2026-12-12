"""Create silent Windows Desktop & Start Menu shortcuts for 'Thư ký của Hoàng'."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core.andromeda_icon import sync_andromeda_icons
from core.win_icon import APP_USER_MODEL_ID, refresh_shell_icon_cache


VN_SHORTCUT_NAME = "Thư ký của Hoàng.lnk"


def get_shortcut_targets(project_dir: Path | None = None, include_desktop_and_start_menu: bool = True) -> list[Path]:
    proj = (project_dir or Path(__file__).resolve().parent).resolve()
    targets = [
        proj / "ThuKyCuaHoang.lnk",
        proj / VN_SHORTCUT_NAME,
    ]
    if include_desktop_and_start_menu:
        # Resolve standard Desktop & Start Menu Programs directories reliably
        desktop = Path(os.path.expandvars(r"%USERPROFILE%\Desktop"))
        start_programs = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"))
        try:
            if not desktop.exists():
                desktop = Path.home() / "Desktop"
        except OSError:
            pass
        try:
            if not start_programs.exists():
                start_programs = Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        except OSError:
            pass
        targets.extend([desktop / VN_SHORTCUT_NAME, start_programs / VN_SHORTCUT_NAME])
    return targets


def create_windows_shortcuts(project_dir: Path | None = None, include_desktop_and_start_menu: bool = True) -> list[Path]:
    """Generate silent pythonw.exe shortcuts pointing to the current project directory with Andromeda icon."""
    proj = (project_dir or Path(__file__).resolve().parent).resolve()
    try:
        sync_andromeda_icons(proj, only_if_needed=False)
    except Exception:
        pass
    pythonw = proj / ".venv" / "Scripts" / "pythonw.exe"
    vbs = proj / "launch_silent.vbs"
    icon_path = proj / "assets" / "icon.ico"

    if not icon_path.exists():
        raise FileNotFoundError(f"Missing icon at {icon_path}")

    target_exe = str(pythonw if pythonw.exists() else Path(sys.executable).with_name("pythonw.exe"))
    arguments = "main.py"
    if not Path(target_exe).exists():
        target_exe = "wscript.exe"
        arguments = f'"{vbs}"'

    esc = lambda s: s.replace("'", "''")
    # Save via pure-ASCII temp path first (WScript.Shell COM Save() mangles non-CP1252 characters like 'ư'/'ủ'),
    # stamp AppUserModelID onto the .lnk via IPropertyStore so Windows Taskbar binds our custom icon cleanly,
    # then copy via Python wide-Unicode Win32 APIs to exact UTF-16 filenames ("Thư ký của Hoàng.lnk").
    with tempfile.TemporaryDirectory() as tmpdir:
        ascii_tmp_lnk = Path(tmpdir) / "assistant_shortcut.lnk"
        ps_lines = [
            "$ErrorActionPreference = 'Stop'",
            "$ws = New-Object -ComObject WScript.Shell",
            f"$sc = $ws.CreateShortcut('{esc(str(ascii_tmp_lnk))}')",
            f"$sc.TargetPath = '{esc(target_exe)}'",
            f"$sc.Arguments = '{esc(arguments)}'",
            f"$sc.WorkingDirectory = '{esc(str(proj))}'",
            f"$sc.IconLocation = '{esc(str(icon_path))},0'",
            "$sc.Description = 'Thu ky cua Hoang - Local Personal Assistant'",
            "$sc.WindowStyle = 1",
            "$sc.Save()",
            "$cs = @'",
            "using System;",
            "using System.Runtime.InteropServices;",
            "using System.Runtime.InteropServices.ComTypes;",
            "public static class LnkAppId {",
            "  [StructLayout(LayoutKind.Sequential, Pack=4)]",
            "  public struct PROPERTYKEY { public Guid fmtid; public uint pid; }",
            "  [StructLayout(LayoutKind.Explicit)]",
            "  public struct PROPVARIANT { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr ptr; }",
            '  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]',
            "  interface IPropertyStore {",
            "    uint GetCount(out uint cProps);",
            "    uint GetAt(uint iProp, out PROPERTYKEY pkey);",
            "    uint GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);",
            "    uint SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);",
            "    uint Commit();",
            "  }",
            '  [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class ShellLink {}',
            "  public static void Stamp(string lnkPath, string appId) {",
            "    var sl = new ShellLink();",
            "    ((IPersistFile)sl).Load(lnkPath, 2);",
            "    var ps = (IPropertyStore)sl;",
            '    var pk = new PROPERTYKEY { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };',
            "    var pv = new PROPVARIANT { vt = 31, ptr = Marshal.StringToCoTaskMemUni(appId) };",
            "    ps.SetValue(ref pk, ref pv);",
            "    Marshal.FreeCoTaskMem(pv.ptr);",
            "    ps.Commit();",
            "    ((IPersistFile)sl).Save(lnkPath, true);",
            "  }",
            "}",
            "'@",
            "Add-Type -TypeDefinition $cs",
            f"[LnkAppId]::Stamp('{esc(str(ascii_tmp_lnk))}', '{esc(APP_USER_MODEL_ID)}')",
        ]
        encoded = base64.b64encode("\n".join(ps_lines).encode("utf-16le")).decode("ascii")
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0 or not ascii_tmp_lnk.exists():
            raise RuntimeError(f"PowerShell shortcut creation failed: {res.stderr.strip() or res.stdout.strip()}")

        created: list[Path] = []
        for dest in get_shortcut_targets(proj, include_desktop_and_start_menu=include_desktop_and_start_menu):
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ascii_tmp_lnk, dest)
                created.append(dest)
            except OSError:
                continue
        refresh_shell_icon_cache()
        return created


if __name__ == "__main__":
    for p in create_windows_shortcuts():
        print(f"CREATED_SHORTCUT: {p}")
