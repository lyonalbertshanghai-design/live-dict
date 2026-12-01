"""Windows 全局快捷键：RegisterHotKey + Qt 原生事件过滤器。不安装键盘钩子，不模拟按键。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QWidget

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY = 0x0312
_user32 = ctypes.windll.user32


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner: "GlobalHotkey"):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.owner.hotkey_id:
                self.owner.activated.emit()
                return True, 0
        return False, 0


class GlobalHotkey(QObject):
    activated = Signal()

    def __init__(self, app, key: str = "D", mods: int = MOD_CONTROL | MOD_ALT, hotkey_id: int = 0xD1C7):
        super().__init__()
        self.hotkey_id = hotkey_id
        self._win = QWidget()             # 只用来提供一个窗口句柄接收 WM_HOTKEY
        self._hwnd = int(self._win.winId())
        self._filter = _Filter(self)
        app.installNativeEventFilter(self._filter)
        self.ok = bool(_user32.RegisterHotKey(self._hwnd, hotkey_id, mods | MOD_NOREPEAT, ord(key.upper())))

    def unregister(self):
        if self.ok:
            _user32.UnregisterHotKey(self._hwnd, self.hotkey_id)
            self.ok = False
