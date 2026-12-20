"""开机自启（只影响当前用户，可随时关闭）。

- Windows：注册表 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\LiveDict
- macOS：~/Library/LaunchAgents/com.github.livedict.plist（登录时运行）。装了 ~/Applications/LiveDict.app
  （tools/make_shortcuts.py 生成）时通过它启动，这样“辅助功能”权限只需要给 LiveDict 一个程序
"""
from __future__ import annotations

import os
import sys

IS_MAC = sys.platform == "darwin"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "LiveDict"
MAC_LABEL = "com.github.livedict"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def mac_app_path() -> str:
    return os.path.expanduser("~/Applications/LiveDict.app")


def mac_plist_path() -> str:
    return os.path.expanduser(f"~/Library/LaunchAgents/{MAC_LABEL}.plist")


def launch_args() -> list[str]:
    """登录时运行的命令（不带 --show：安静地在托盘 / 菜单栏里运行）。"""
    if IS_MAC:
        if os.path.isdir(mac_app_path()):
            return ["/usr/bin/open", "-g", "-a", mac_app_path(), "--args", "--background"]
        return [sys.executable, os.path.join(ROOT, "run.pyw")]
    if getattr(sys, "frozen", False):                       # 打包后的 LiveDict.exe
        return [sys.executable]
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [pyw, os.path.join(ROOT, "run.pyw")]


def launch_command() -> str:
    return " ".join(f'"{a}"' for a in launch_args())


# ---------------- macOS ----------------
def _mac_is_enabled(path: str | None = None) -> bool:
    import plistlib
    try:
        with open(path or mac_plist_path(), "rb") as f:
            return plistlib.load(f).get("ProgramArguments") == launch_args()
    except (OSError, ValueError):
        return False


def _mac_set_enabled(on: bool, path: str | None = None) -> None:
    import plistlib
    path = path or mac_plist_path()
    if not on:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump({"Label": MAC_LABEL, "ProgramArguments": launch_args(), "RunAtLoad": True,
                       "ProcessType": "Interactive"}, f)


# ---------------- 对外接口 ----------------
def is_enabled(key: str = RUN_KEY, value: str = VALUE) -> bool:
    if IS_MAC:
        return _mac_is_enabled()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v, _ = winreg.QueryValueEx(k, value)
            return v == launch_command()
    except OSError:
        return False


def set_enabled(on: bool, key: str = RUN_KEY, value: str = VALUE) -> None:
    if IS_MAC:
        _mac_set_enabled(on)
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        if on:
            winreg.SetValueEx(k, value, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, value)
            except FileNotFoundError:
                pass
