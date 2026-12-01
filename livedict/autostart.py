"""开机自启：写入/删除当前用户的注册表启动项（HKCU\\...\\Run），只影响当前用户，可随时关闭。"""
from __future__ import annotations

import os
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "LiveDict"


def launch_command() -> str:
    if getattr(sys, "frozen", False):                       # 打包后的 LiveDict.exe
        return f'"{sys.executable}"'
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw}" "{os.path.join(root, "run.pyw")}"'


def is_enabled(key: str = RUN_KEY, value: str = VALUE) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v, _ = winreg.QueryValueEx(k, value)
            return v == launch_command()
    except OSError:
        return False


def set_enabled(on: bool, key: str = RUN_KEY, value: str = VALUE) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        if on:
            winreg.SetValueEx(k, value, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, value)
            except FileNotFoundError:
                pass
