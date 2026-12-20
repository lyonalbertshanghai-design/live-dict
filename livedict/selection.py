"""双击 / 划选取词：按操作系统选择实现。

- Windows：低级鼠标钩子 + UI Automation（selection_win.py）
- macOS：NSEvent 全局鼠标监听 + 辅助功能 API AXUIElement（selection_mac.py）
两边提供同样的 SelectionWatcher 接口和 foreground_title()。
"""
import sys

if sys.platform == "darwin":
    from .selection_mac import SelectionWatcher, foreground_title  # noqa: F401
else:
    from .selection_win import SelectionWatcher, foreground_title  # noqa: F401
