"""全局快捷键：Windows 用 RegisterHotKey（hotkey_win.py），macOS 用 NSEvent 键盘监听（hotkey_mac.py）。
快捷键是 Ctrl+Alt+D / Ctrl+Alt+T，在 Mac 上对应 ⌃⌥D / ⌃⌥T。"""
import sys

if sys.platform == "darwin":
    from .hotkey_mac import GlobalHotkey  # noqa: F401
else:
    from .hotkey_win import GlobalHotkey  # noqa: F401
