"""历史记录与全局快捷键测试（模拟 AI，不联网）。历史写到临时目录，不影响真实历史。
运行：python tests/smoke_history.py <截图目录>
"""
import ctypes
import os
import sys
import tempfile

out = sys.argv[1] if len(sys.argv) > 1 else "."
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="livedict-test-")
os.environ["LIVEDICT_AI_MOCK"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from livedict.app import DEFAULT_DB, LiveDict  # noqa: E402
from livedict.hotkey_win import WM_HOTKEY  # noqa: E402
from livedict.theme import SANS_LIST  # noqa: E402

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
app.setFont(QFont(SANS_LIST))
ld = LiveDict(app, DEFAULT_DB)
ld.ai_on = True
ld.dict.wait_ready()
print("快捷键注册：", "成功" if ld.hotkey.ok else "失败（可能被占用）")

state = {}


def step1():
    for w in ["paradigms", "latency", "kubernetes", "latency"]:
        ld._on_search(w)
    ld._sentence, ld._sentence_words = "", []


def step2():
    rows = ld.history.recent()
    for r in rows:
        print("历史：", r[0], "|", r[1], "| 次数", r[3])
    ld._show_history()
    state["vis_before"] = ld.popup.isVisible()


def step3():
    ld.history_win.grab().save(os.path.join(out, "history.png"))
    ld.popup.fade_out()


def step4():
    # 模拟系统发来的 WM_HOTKEY（与真实按下 Ctrl+Alt+D 走同一条处理路径）
    ctypes.windll.user32.PostMessageW(ld.hotkey._hwnd, WM_HOTKEY, ld.hotkey.hotkey_id, 0)


def step5():
    print("快捷键后弹窗可见：", ld.popup.isVisible(), "搜索框内容：", ld.popup.search.text())
    ctypes.windll.user32.PostMessageW(ld.hotkey._hwnd, WM_HOTKEY, ld.hotkey.hotkey_id, 0)


def step6():
    print("再按一次后弹窗可见：", ld.popup.isVisible())
    app.quit()


for i, f in enumerate([step1, step2, step3, step4, step5, step6]):
    QTimer.singleShot(800 + i * 900, f)
app.exec()
