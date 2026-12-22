"""macOS：双击 / 划选取词。

- 鼠标：NSEvent 全局监听（在主线程收到事件，只看左键按下/抬起和点击次数，不拦截、不记录）
- 选中的文字：辅助功能 API（AXUIElement 的 AXSelectedText），在后台线程读取
- 读不到选区的程序（部分 PDF 阅读器、浏览器）：退回模拟一次 ⌘C，读完立即恢复剪贴板。
  Mac 上 ⌘C 只是复制，不会像 Windows 终端里的 Ctrl+C 那样中断程序；终端程序仍然不用这个办法
- 需要在“系统设置 → 隐私与安全性 → 辅助功能”里允许运行 LiveDict 的程序

接口与 selection_win.SelectionWatcher 相同。
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
import traceback

from PySide6.QtCore import QObject, Signal

from . import mac_util

try:
    import objc
    import Quartz
    from AppKit import NSEvent, NSPasteboard, NSScreen
    try:
        from ApplicationServices import (AXUIElementCopyAttributeValue, AXUIElementCopyElementAtPosition,
                                         AXUIElementCreateApplication, AXUIElementSetAttributeValue,
                                         AXUIElementSetMessagingTimeout)
    except ImportError:
        from HIServices import (AXUIElementCopyAttributeValue, AXUIElementCopyElementAtPosition,
                                AXUIElementCreateApplication, AXUIElementSetAttributeValue,
                                AXUIElementSetMessagingTimeout)
    HAVE_OBJC = True
except ImportError:
    HAVE_OBJC = False

NSEventTypeLeftMouseDown, NSEventTypeLeftMouseUp = 1, 2
MASK_LEFT_DOWN, MASK_LEFT_UP = 1 << 1, 1 << 2
KEY_C = 8                                         # kVK_ANSI_C
FLAG_SHIFT, FLAG_CTRL, FLAG_ALT, FLAG_CMD = 1 << 17, 1 << 18, 1 << 19, 1 << 20
DRAG_MIN_PT = 10

# 读不到选区时允许模拟 ⌘C 的程序（bundle id，小写）：PDF 阅读器、浏览器、邮件、Office
COPY_FALLBACK_APPS = {
    "com.apple.preview", "com.adobe.reader", "com.adobe.acrobat.pro", "net.sourceforge.skim-app.skim",
    "com.readdle.pdfexpert-mac", "com.kingsoft.wpsoffice.mac", "org.zotero.zotero", "com.foxit-software.foxit.pdf.reader",
    "com.google.chrome", "com.microsoft.edgemac", "com.apple.safari", "com.brave.browser", "org.mozilla.firefox",
    "company.thebrowser.browser", "com.vivaldi.vivaldi", "com.operasoftware.opera",
}
# Chromium 浏览器：网页内容默认不交给辅助功能，要设 AXEnhancedUserInterface 才打开（Electron 程序用的是
# AXManualAccessibility，浏览器不认）。只对这些程序设，别的程序设了可能影响窗口动画
CHROMIUM_BROWSERS = {"com.google.chrome", "com.microsoft.edgemac", "com.brave.browser", "company.thebrowser.browser",
                     "com.vivaldi.vivaldi", "com.operasoftware.opera", "org.chromium.chromium"}
HOTKEY_COPY_APPS = COPY_FALLBACK_APPS | {
    "com.apple.mail", "com.microsoft.outlook", "com.microsoft.word", "com.microsoft.powerpoint",
    "com.microsoft.onenote.mac", "com.apple.textedit", "com.apple.notes", "com.apple.iwork.pages",
}
# 划选后不显示“译”按钮的程序：终端里经常拖选命令和日志
NO_BUTTON_APPS = {"com.apple.terminal", "com.googlecode.iterm2", "dev.warp.warp-stable", "com.mitchellh.ghostty",
                  "io.alacritty", "net.kovidgoyal.kitty", "com.github.wez.wezterm", "co.zeit.hyper"}

_TITLE_TAIL = re.compile(r"\s*[-\u2013\u2014]\s*(Google Chrome|Microsoft Edge|Brave|Mozilla Firefox|Safari|Arc|"
                         r"Preview|Skim|Adobe Acrobat.*|Zotero)\s*$", re.I)


def _ax(el, attr):
    err, value = AXUIElementCopyAttributeValue(el, attr, None)
    return value if err == 0 else None


def foreground_title() -> str:
    """前台窗口标题（去掉浏览器名），一般就是论文或网页的标题。"""
    if not HAVE_OBJC:
        return ""
    try:
        app = mac_util.frontmost_app()
        if app is None:
            return ""
        win = _ax(AXUIElementCreateApplication(app.pid), "AXFocusedWindow")
        title = str(_ax(win, "AXTitle") or "") if win is not None else ""
        return _TITLE_TAIL.sub("", title.strip())[:150]
    except Exception:  # noqa: BLE001
        return ""


def _top_left_y(y_bottom: float) -> float:
    """NSEvent 坐标原点在主屏左下角；辅助功能 API 用左上角。"""
    screens = NSScreen.screens()
    return (screens[0].frame().size.height if screens else 0) - y_bottom


_ax_enabled: set[int] = set()        # 已经打开过网页辅助功能的程序（pid）


def _enable_web_ax(app_el, pid: int) -> bool:
    """让 Chromium / Electron 程序（Chrome、Edge、VS Code、Claude 桌面版）向辅助功能提供网页内容。
    返回 True 表示刚刚第一次打开：内容要过一会儿才建好，值得等一下再读。"""
    on = AXUIElementSetAttributeValue(app_el, "AXManualAccessibility", True) == 0
    if not on and mac_util.bundle_of(pid) in CHROMIUM_BROWSERS:
        AXUIElementSetAttributeValue(app_el, "AXEnhancedUserInterface", True)   # 返回错误码也会生效
        on = True
    if not on or pid in _ax_enabled:
        return False
    _ax_enabled.add(pid)
    return True


def _texts(el, out: list, budget: list) -> None:
    """按顺序收集元素里的文字（budget 限制访问的元素数，避免在大网页上走太久）。"""
    if el is None or budget[0] <= 0:
        return
    budget[0] -= 1
    value = _ax(el, "AXValue") if _ax(el, "AXRole") == "AXStaticText" else None
    if isinstance(value, str):
        out.append(value)
        return
    for child in _ax(el, "AXChildren") or []:
        _texts(child, out, budget)


def _paragraph_at(el, text: str) -> str:
    """网页：选区所在的元素没有整段文字，从鼠标下的文字往上找，拼出包含这个词的段落。"""
    best = ""
    for _ in range(4):
        if el is None:
            break
        parts: list = []
        _texts(el, parts, [120])
        joined = " ".join("".join(parts).split())
        if text in joined:
            best = joined
            if len(best) >= 80:
                break
        el = _ax(el, "AXParent")
    i = best.find(text)
    return best[max(0, i - 600): i + len(text) + 600] if best else ""


def _read_once(app_el, point, limit: int, with_context: bool):
    starts = []
    focused = _ax(app_el, "AXFocusedUIElement")
    if focused is not None:
        starts.append(focused)
    under = None
    if point is not None:
        err, el = AXUIElementCopyElementAtPosition(app_el, float(point[0]), float(point[1]), None)
        if err == 0 and el is not None:
            under = el
            starts.append(el)
    for el in starts:
        for _ in range(20):
            if el is None:
                break
            text = _ax(el, "AXSelectedText")
            if isinstance(text, str) and text.strip():
                text = text[:limit]
                para = ""
                if with_context:
                    value = _ax(el, "AXValue")
                    if isinstance(value, str) and text in value:
                        i = value.find(text)
                        para = value[max(0, i - 600): i + len(text) + 600]
                    elif under is not None:
                        para = _paragraph_at(under, text.strip())
                return text, para
            el = _ax(el, "AXParent")
    return "", ""


def read_selection(pid: int, point=None, limit: int = 4000, with_context: bool = False):
    """从焦点元素、再从鼠标下的元素往上找 AXSelectedText；返回 (文字, 所在段落)。"""
    app_el = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app_el, 0.8)            # 对方程序卡住时别把我们也卡住
    deadline = time.time() + (1.2 if _enable_web_ax(app_el, pid) else 0)
    while True:
        text, para = _read_once(app_el, point, limit, with_context)
        if text or time.time() >= deadline:
            return text, para
        time.sleep(0.15)


class SelectionWatcher(QObject):
    selected = Signal(str, str, str)   # 双击取到的文字、所在段落（读不到时为空）、窗口标题
    translateText = Signal(str)        # 快捷键翻译取到的文字（空字符串 = 没取到）
    needCopy = Signal(str)             # "dbl" / "tr"：需要界面线程模拟一次复制
    offerTranslate = Signal(str)       # 划选/三击后选中的文字（空字符串 = 读不到，点按钮时再模拟复制）
    mouseDown = Signal()               # 任意左键按下（“译”按钮显示时用来收起它）

    def __init__(self, delay_ms: int = 120):
        super().__init__()
        self.enabled = True
        self.sel_button = True
        self.button_shown = False
        self.copy_fallback = True
        self.rehooks = 0
        self._delay = delay_ms / 1000
        self._jobs: queue.Queue = queue.Queue()
        self._press = None
        self._monitor = None
        self._handler = None
        if not HAVE_OBJC:
            self.uia_ok = False
            return
        # 第一次运行时弹出系统提示，引导用户到“辅助功能”里授权；授权前读不到选区
        self.uia_ok = mac_util.is_trusted(prompt=True)
        self._handler = self._on_mouse                       # 保持引用
        self._monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            MASK_LEFT_DOWN | MASK_LEFT_UP, self._handler)
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------- 主线程：鼠标事件 ----------
    def _on_mouse(self, event):
        try:
            if not (self.enabled or self.sel_button):
                return
            loc = NSEvent.mouseLocation()
            x, y = float(loc.x), _top_left_y(float(loc.y))
            kind = event.type()
            if kind == NSEventTypeLeftMouseDown:
                if self.button_shown:
                    self.mouseDown.emit()
                self._press = (x, y)
            elif kind == NSEventTypeLeftMouseUp:
                clicks = int(event.clickCount())
                if clicks == 2 and self.enabled:
                    self._jobs.put(("dbl", x, y))
                elif clicks >= 3 and self.sel_button:
                    self._jobs.put(("sel", x, y))
                elif clicks <= 1 and self.sel_button and self._press is not None:
                    px, py = self._press
                    if abs(x - px) + abs(y - py) >= DRAG_MIN_PT:      # 按住拖动后松开：划选
                        self._jobs.put(("sel", x, y))
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def request_translate(self):
        self._jobs.put(("tr", 0.0, 0.0))

    # ---------- 后台线程：读选区 ----------
    def _worker(self):
        me = os.getpid()
        while True:
            kind, x, y = self._jobs.get()
            while not self._jobs.empty():
                kind, x, y = self._jobs.get_nowait()
            try:
                with objc.autorelease_pool():
                    self._run_job(me, kind, x, y)
            except Exception:  # noqa: BLE001 —— 任何一次出错都不能让这个线程退出
                traceback.print_exc()

    def _run_job(self, me, kind, x, y):
        if not mac_util.is_trusted():
            self.uia_ok = False
            if kind == "tr":
                self.translateText.emit("")
            return
        self.uia_ok = True
        if kind == "tr":
            self._translate_job(me)
            return
        time.sleep(0.08 if kind == "sel" else self._delay)     # 等目标程序完成选中
        app = mac_util.frontmost_app()
        if app is None or app.pid == me:
            return
        if kind == "sel":
            if app.bundle in NO_BUTTON_APPS:
                return
            text, _ = read_selection(app.pid, (x, y))
            if text.strip():
                self.offerTranslate.emit(text.strip())
            elif app.bundle in COPY_FALLBACK_APPS:
                self.offerTranslate.emit("")
            return
        text, para = read_selection(app.pid, (x, y), limit=600, with_context=True)
        if text.strip():
            self.selected.emit(text.strip(), para, foreground_title())
        elif self.copy_fallback and app.bundle in COPY_FALLBACK_APPS:
            self.needCopy.emit("dbl")

    def _translate_job(self, me):
        app = mac_util.frontmost_app()
        if app is None or app.pid == me:
            self.translateText.emit("")
            return
        loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))      # 左上角原点
        text, _ = read_selection(app.pid, (loc.x, loc.y))
        if text.strip():
            self.translateText.emit(text.strip())
        elif app.bundle in HOTKEY_COPY_APPS and self._wait_modifiers_released():
            self.needCopy.emit("tr")
        else:
            self.translateText.emit("")

    @staticmethod
    def _wait_modifiers_released(timeout=1.5):
        """快捷键还按着时模拟 ⌘C 会变成 ⌃⌥⌘C，先等修饰键都松开。"""
        end = time.time() + timeout
        mask = FLAG_SHIFT | FLAG_CTRL | FLAG_ALT | FLAG_CMD
        while time.time() < end:
            if not Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState) & mask:
                return True
            time.sleep(0.02)
        return False

    # ---------- 模拟复制 ----------
    @staticmethod
    def send_ctrl_c():
        """发送一次 ⌘C（Mac 上的复制）。"""
        if not HAVE_OBJC:
            return
        for down in (True, False):
            ev = Quartz.CGEventCreateKeyboardEvent(None, KEY_C, down)
            Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskCommand)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

    @staticmethod
    def clipboard_seq() -> int:
        return int(NSPasteboard.generalPasteboard().changeCount()) if HAVE_OBJC else 0
