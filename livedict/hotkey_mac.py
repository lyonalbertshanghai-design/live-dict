"""macOS 全局快捷键：⌃⌥ + 字母（对应 Windows 上的 Ctrl+Alt + 字母）。

用 NSEvent 监听键盘：别的程序在前台时用全局监听（需要“辅助功能”权限），词典自己在前台时用本地监听。
只看按键，不记录、不拦截别的输入。接口与 hotkey_win.GlobalHotkey 相同。
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from . import mac_util

try:
    from AppKit import NSEvent
    HAVE_OBJC = True
except ImportError:
    HAVE_OBJC = False

MASK_KEY_DOWN = 1 << 10
FLAG_SHIFT, FLAG_CTRL, FLAG_ALT, FLAG_CMD = 1 << 17, 1 << 18, 1 << 19, 1 << 20
# kVK_ANSI_* 虚拟键码（与键盘布局无关的物理键位）
KEYCODES = {"A": 0, "S": 1, "D": 2, "F": 3, "H": 4, "G": 5, "Z": 6, "X": 7, "C": 8, "V": 9, "B": 11, "Q": 12,
            "W": 13, "E": 14, "R": 15, "Y": 16, "T": 17, "O": 31, "U": 32, "I": 34, "P": 35, "L": 37, "J": 38,
            "K": 40, "N": 45, "M": 46}


class GlobalHotkey(QObject):
    activated = Signal()

    def __init__(self, app=None, key: str = "D", mods=None, hotkey_id=None):
        super().__init__()
        self._code = KEYCODES[key.upper()]
        self._monitors = []
        self._handlers = []
        if not HAVE_OBJC:
            self.ok = False
            return

        def on_global(event):
            if self._matches(event):
                self.activated.emit()

        def on_local(event):
            if self._matches(event):
                self.activated.emit()
                return None                      # 吞掉这次按键
            return event

        self._handlers = [on_global, on_local]   # 保持引用
        self.register()

    def register(self):
        """注册监听；拿到“辅助功能”权限后要再调用一次（授权之前注册的全局监听收不到按键）。"""
        if not HAVE_OBJC:
            return
        self.unregister()
        on_global, on_local = self._handlers
        self._monitors = [NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(MASK_KEY_DOWN, on_global),
                          NSEvent.addLocalMonitorForEventsMatchingMask_handler_(MASK_KEY_DOWN, on_local)]
        # 没有“辅助功能”权限时，全局键盘监听收不到事件
        self.ok = mac_util.is_trusted()

    def _matches(self, event) -> bool:
        try:
            flags = int(event.modifierFlags()) & (FLAG_SHIFT | FLAG_CTRL | FLAG_ALT | FLAG_CMD)
            return int(event.keyCode()) == self._code and flags == (FLAG_CTRL | FLAG_ALT) and not event.isARepeat()
        except Exception:  # noqa: BLE001
            return False

    def unregister(self):
        if HAVE_OBJC:
            for m in self._monitors:
                if m is not None:
                    NSEvent.removeMonitor_(m)
        self._monitors = []
        self.ok = False
