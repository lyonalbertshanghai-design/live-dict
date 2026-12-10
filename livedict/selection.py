"""双击取词：低级鼠标钩子检测双击 + UI Automation 读取前台程序里选中的文字。

- 不模拟 Ctrl+C，不改动剪贴板，所以终端里正在运行的程序不会被中断
- 鼠标钩子只看左键按下/抬起的时间和位置，不记录、不拦截任何输入（事件原样传下去）
- 读取选区用的是读屏软件使用的 UI Automation 接口；不支持它的程序取不到词
"""
from __future__ import annotations

import ctypes
import os
import queue
import re
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

WH_MOUSE_LL = 14
WM_TIMER = 0x0113
REHOOK_MS = 10 * 60 * 1000     # Windows 会悄悄移除响应太慢的低级钩子（负载高、睡眠唤醒后），定期重装
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
UIA_TextPatternId = 10014

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]


user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_TITLE_TAIL = re.compile(r"\s*[-\u2013\u2014]\s*(Microsoft\u200b?\s*Edge|Google Chrome|Brave|Opera|Vivaldi|Mozilla Firefox|"
                         r"WPS Office|WPS PDF|Adobe Acrobat.*|SumatraPDF|Foxit.*|Zotero)\s*$", re.I)
_TITLE_PROFILE = re.compile(r"\s*-\s*(个人|工作|Personal|Work|Profile \d+)\s*$")
_TITLE_TABS = re.compile(r"\s*(和另外\s*\d+\s*个页面|and \d+ more pages?)\s*$", re.I)


def foreground_title() -> str:
    """前台窗口标题（去掉浏览器名、配置文件名、“和另外 N 个页面”），一般就是论文或网页的标题。"""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 512)
    t = buf.value.strip()
    for rx in (_TITLE_TAIL, _TITLE_PROFILE, _TITLE_TABS):
        t = rx.sub("", t)
    return t[:150]


def foreground_pid() -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]

# 不支持 UI Automation 取词的 PDF 阅读器：只对这些程序退回“模拟复制”。终端程序永远不在此列。
COPY_FALLBACK_APPS = {"wps.exe", "wpspdf.exe", "acrobat.exe", "acrord32.exe", "sumatrapdf.exe",
                      "foxitpdfreader.exe", "foxitreader.exe", "foxitphantom.exe", "pdfxedit.exe",
                      "pdfxcview.exe", "zotero.exe"}
# 浏览器：只有焦点在内置 PDF 阅读器里时才退回模拟复制，普通网页照常用 UIA
BROWSERS = {"msedge.exe", "chrome.exe", "brave.exe", "vivaldi.exe", "opera.exe"}
# 快捷键翻译（Ctrl+Alt+T）读不到选区时，允许模拟复制的程序（白名单）：PDF 阅读器、浏览器、邮件、Office。
# 终端、代码编辑器、Claude 等不在其中——那里的 Ctrl+C 可能中断正在运行的程序。
HOTKEY_COPY_APPS = COPY_FALLBACK_APPS | BROWSERS | {
    "outlook.exe", "olk.exe", "hxoutlook.exe", "thunderbird.exe", "foxmail.exe", "mailbird.exe",
    "em client.exe", "mailclient.exe", "winword.exe", "powerpnt.exe", "onenote.exe", "notepad.exe",
    "et.exe", "wpp.exe"}
VK_CONTROL, VK_MENU, VK_SHIFT = 0x11, 0x12, 0x10
# 划选后不显示“译”按钮的程序：终端里经常拖选命令和日志
NO_BUTTON_APPS = {"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe",
                  "pwsh.exe", "wezterm-gui.exe", "alacritty.exe", "mintty.exe", "tabby.exe", "warp.exe"}
DRAG_MIN_PX = 12


def process_name(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


class SelectionWatcher(QObject):
    """检测全局双击；双击后在后台线程读取选中文字，通过 selected 信号交给界面。
    UI Automation 取不到、且前台是已知 PDF 阅读器时，发出 needCopy，由界面线程模拟一次复制。"""
    selected = Signal(str, str, str)   # 双击取到的文字、它所在的段落（读不到时为空）、窗口标题
    translateText = Signal(str)     # 快捷键翻译取到的文字（空字符串 = 没取到）
    needCopy = Signal(str)          # "dbl" / "tr"：需要界面线程模拟一次复制
    offerTranslate = Signal(str)    # 划选/三击后选中的文字（空字符串 = 读不到，点按钮时再模拟复制）
    mouseDown = Signal()            # 任意左键按下（“译”按钮显示时用来收起它）

    def __init__(self, delay_ms: int = 120):
        super().__init__()
        self.enabled = True                 # 双击取词
        self.sel_button = True              # 划选/三击后显示“译”按钮
        self.button_shown = False           # 由界面设置：按钮可见时才转发 mouseDown
        self._delay = delay_ms / 1000
        self._dbl_time = user32.GetDoubleClickTime()
        self._dbl_dx = max(4, user32.GetSystemMetrics(36))   # SM_CXDOUBLECLK
        self._dbl_dy = max(4, user32.GetSystemMetrics(37))
        self._last_down = (0, 0, 0)     # time, x, y
        self._pending_dbl = False
        self._press = (0, 0, 0)         # 本次按下的 time, x, y（判断拖选）
        self._dbl_end = (0, 0, 0)       # 上次双击完成的 time, x, y（判断三击）
        self._pending_triple = False
        self._jobs: queue.Queue = queue.Queue()
        self._hook_tid = 0
        self.rehooks = 0                    # 钩子重装次数（测试用）
        self.uia_ok: bool | None = None     # None = 还在初始化
        self.copy_fallback = True           # PDF 阅读器里退回模拟复制
        self._proc = HOOKPROC(self._hook)   # 必须保持引用，否则回调会被回收
        threading.Thread(target=self._hook_thread, daemon=True).start()
        threading.Thread(target=self._uia_thread, daemon=True).start()

    # ---------- 鼠标钩子线程 ----------
    def _hook_thread(self):
        self._hook_tid = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc, None, 0)
        if not hook:
            return
        user32.SetTimer(None, 0, REHOOK_MS, None)       # 线程计时器：WM_TIMER 进本线程的消息队列
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_TIMER:
                user32.UnhookWindowsHookEx(hook)
                hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc, None, 0) or hook
                self.rehooks += 1
        user32.UnhookWindowsHookEx(hook)

    def _near(self, t, x, y, ref):
        rt, rx, ry = ref
        return (t - rt) <= self._dbl_time and abs(x - rx) <= self._dbl_dx and abs(y - ry) <= self._dbl_dy

    def _hook(self, n_code, w_param, l_param):
        if n_code == 0 and (self.enabled or self.sel_button) and w_param in (WM_LBUTTONDOWN, WM_LBUTTONUP):
            info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            t, x, y = info.time, info.pt.x, info.pt.y
            if w_param == WM_LBUTTONDOWN:
                if self.button_shown:
                    self.mouseDown.emit()
                self._press = (t, x, y)
                if self._near(t, x, y, self._dbl_end):
                    self._pending_triple = True       # 双击后紧接着再按一次：三击（选中整段）
                    self._dbl_end = (0, 0, 0)
                    self._last_down = (0, 0, 0)
                elif self._near(t, x, y, self._last_down):
                    self._pending_dbl = True
                    self._last_down = (0, 0, 0)       # 三击不再触发第二次双击
                else:
                    self._last_down = (t, x, y)
            elif self._pending_dbl:                   # 第二次抬起：双击完成
                self._pending_dbl = False
                self._dbl_end = (t, x, y)
                if self.enabled:
                    self._jobs.put(("dbl", x, y))
            elif self._pending_triple:
                self._pending_triple = False
                if self.sel_button:
                    self._jobs.put(("sel", x, y))
            elif self.sel_button:
                _, px, py = self._press
                if abs(x - px) + abs(y - py) >= DRAG_MIN_PX:      # 按住拖动后松开：划选
                    self._jobs.put(("sel", x, y))
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def request_translate(self):
        """快捷键：读取前台程序当前选中的文字并翻译。"""
        if self.uia_ok:
            self._jobs.put(("tr", 0, 0))
        else:
            self.translateText.emit("")

    @staticmethod
    def _wait_modifiers_released(timeout=1.5):
        """快捷键还按着时模拟 Ctrl+C 会变成 Ctrl+Alt+C，先等 Ctrl/Alt/Shift 都松开。"""
        import time
        end = time.time() + timeout
        while time.time() < end:
            if not any(user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_MENU, VK_SHIFT)):
                return True
            time.sleep(0.02)
        return False

    # ---------- UI Automation 线程 ----------
    def _uia_thread(self):
        import time
        try:
            import sys
            # comtypes 在导入它的线程里自动初始化 COM；让本线程以多线程模式（MTA）初始化，
            # 跨进程 UIA 调用不依赖消息循环
            sys.coinit_flags = 0
            import comtypes
            import comtypes.client
            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except OSError:
                pass                                  # 已经初始化过
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen.UIAutomationClient import (CUIAutomation, IUIAutomation,
                                                         IUIAutomationTextPattern)
            uia = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
            self.uia_ok = True
        except Exception:  # noqa: BLE001 —— UIA 不可用时双击取词静默失效，不影响其他功能
            self.uia_ok = False
            return
        me = os.getpid()
        while True:
            kind, px, py = self._jobs.get()
            while not self._jobs.empty():             # 合并连续触发，以最后一次为准
                kind, px, py = self._jobs.get_nowait()
            try:
                self._run_job(uia, IUIAutomationTextPattern, me, kind, px, py)
            except Exception:  # noqa: BLE001 —— 任何一次出错都不能让这个线程退出（否则取词全部失效）
                import traceback
                traceback.print_exc()                 # pythonw 下写进 livedict.log

    def _run_job(self, uia, IUIAutomationTextPattern, me, kind, px, py):
        """处理一次触发：tr = 快捷键翻译，sel = 划选/三击后的“译”按钮，dbl = 双击取词。"""
        import time
        if kind == "tr":
            self._translate_job(uia, IUIAutomationTextPattern, me)
            return
        if kind == "sel":
            time.sleep(0.08)
            self._offer_job(uia, IUIAutomationTextPattern, me, (px, py))
            return
        time.sleep(self._delay)                   # 等目标程序完成选中
        pid = foreground_pid()
        if pid == me:
            return                                # 在词典自己的窗口里双击，不处理
        pname = process_name(pid)
        # 浏览器内置 PDF 阅读器：未标记的 PDF（arXiv 论文大多如此）通过 UIA 拿到的文字和选区对不上，
        # 会取到旁边的词，所以直接用模拟复制（浏览器不是终端，Ctrl+C 只是复制）
        if self.copy_fallback and pname in BROWSERS:
            try:
                if self._in_browser_pdf(uia):
                    self.needCopy.emit("dbl")
                    return
            except Exception:  # noqa: BLE001
                pass
        try:
            text, para = self._read_selection(uia, IUIAutomationTextPattern, point=(px, py),
                                              with_context=True)
        except Exception:  # noqa: BLE001
            text, para = "", ""
        if text and text.strip():
            self.selected.emit(text.strip(), para, foreground_title())
        elif self.copy_fallback and pname in COPY_FALLBACK_APPS:
            self.needCopy.emit("dbl")

    def _offer_job(self, uia, IText, me, point):
        """划选/三击结束：读到选中的文字就提供“译”按钮；PDF 阅读器读不到时也提供（点按钮再模拟复制）。"""
        pid = foreground_pid()
        if pid == me:
            return
        pname = process_name(pid)
        if pname in NO_BUTTON_APPS:
            return
        in_pdf = pname in BROWSERS and self._in_browser_pdf(uia)
        text = "" if in_pdf else self._read_selection(uia, IText, limit=4000, point=point)
        if text and text.strip():
            self.offerTranslate.emit(text.strip())
        elif in_pdf or pname in COPY_FALLBACK_APPS:
            self.offerTranslate.emit("")

    def _translate_job(self, uia, IText, me):
        pid = foreground_pid()
        if pid == me:
            self.translateText.emit("")
            return
        pname = process_name(pid)
        in_pdf = False
        if pname in BROWSERS:
            try:
                in_pdf = self._in_browser_pdf(uia)
            except Exception:  # noqa: BLE001
                pass
        text = ""
        if not in_pdf:
            try:
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))     # 焦点不在选区所在处时（如 Claude 桌面版），从鼠标位置再找
                text = self._read_selection(uia, IText, limit=4000, point=(pt.x, pt.y))
            except Exception:  # noqa: BLE001
                text = ""
        if text and text.strip():
            self.translateText.emit(text.strip())
        elif pname in HOTKEY_COPY_APPS and self._wait_modifiers_released():
            self.needCopy.emit("tr")
        else:
            self.translateText.emit("")

    @staticmethod
    def _in_browser_pdf(uia) -> bool:
        """焦点是否在浏览器内置 PDF 阅读器的文档里（祖先中有名为 “PDF Document” 的网页根节点）。"""
        el = uia.GetFocusedElement()
        walker = uia.ControlViewWalker
        for _ in range(8):
            if not el:
                return False
            if el.CurrentAutomationId == "RootWebArea":
                return el.CurrentName == "PDF Document"   # 遇到的第一个网页根节点就决定是不是 PDF
            el = walker.GetParentElement(el)
        return False

    @staticmethod
    def send_ctrl_c():
        """发送一次 Ctrl+C（仅用于 COPY_FALLBACK_APPS 里的 PDF 阅读器）。"""
        KEYUP, VK_CONTROL, VK_C = 0x2, 0x11, 0x43
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_C, 0, 0, 0)
        user32.keybd_event(VK_C, 0, KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYUP, 0)

    @staticmethod
    def clipboard_seq() -> int:
        return user32.GetClipboardSequenceNumber()

    @staticmethod
    def _read_selection(uia, IText, limit: int = 600, point=None, with_context: bool = False):
        """依次从“焦点元素”和“鼠标下的元素”往上找带文本模式的元素，返回第一个非空选区。
        像 Claude 桌面版这类聊天程序，双击消息里的词后焦点仍留在输入框（输入框选区为空），
        选中的文字在网页文档里，所以输入框选区为空时要继续往上找到文档根节点，并从鼠标位置再找一遍。
        with_context=True 时返回 (选中文字, 所在段落)，段落用于让 AI 判断缩写在这篇文章里的意思。"""
        starts = [lambda: uia.GetFocusedElement()]
        if point is not None:
            from comtypes.gen.UIAutomationClient import tagPOINT
            starts.append(lambda: uia.ElementFromPoint(tagPOINT(*point)))
        walker = uia.ControlViewWalker
        for start in starts:
            try:
                el = start()
            except Exception:  # noqa: BLE001
                continue
            for _ in range(10):
                if not el:
                    break
                pat = el.GetCurrentPattern(UIA_TextPatternId)
                if pat:
                    sel = pat.QueryInterface(IText).GetSelection()
                    if sel and sel.Length > 0:
                        rng = sel.GetElement(0)
                        text = rng.GetText(limit)
                        if text and text.strip():
                            if not with_context:
                                return text
                            para = ""
                            try:
                                c = rng.Clone()
                                c.ExpandToEnclosingUnit(4)           # TextUnit_Paragraph
                                para = c.GetText(2000) or ""
                            except Exception:  # noqa: BLE001
                                pass
                            return text, para
                if el.CurrentAutomationId == "RootWebArea" and el.CurrentControlType == 50030:
                    break                             # 已到网页文档根节点
                el = walker.GetParentElement(el)
        return ("", "") if with_context else ""
