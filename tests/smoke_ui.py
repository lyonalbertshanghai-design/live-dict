"""界面冒烟测试：查若干词、模拟复制句子，截图并打印查词/渲染耗时。不联网。
运行：python tests/smoke_ui.py <截图目录> [dark|light]
会临时改写剪贴板，结束时恢复文本内容。
"""
import os
import sys
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="livedict-test-")   # 历史和缓存写到临时目录
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from livedict.app import DEFAULT_DB, LiveDict  # noqa: E402
from livedict.theme import SANS_LIST  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "."
theme = sys.argv[2] if len(sys.argv) > 2 else "dark"

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
app.setFont(QFont(SANS_LIST))
cb = app.clipboard()
saved = cb.text()
ld = LiveDict(app, DEFAULT_DB)
ld._set_theme(theme)
ld.listening = True          # 测试复制触发（默认关闭）
ld.dict.wait_ready()

steps = [
    ("q", "paradigms"), ("q", "run"), ("q", "latency"), ("q", "recieve"),
    ("q", "kubernetes"), ("clip", "Claude Code runs commands idempotently and keeps latency low."),
    ("clip", "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ"), ("clip", "https://example.com/a_b"),
]
t = 0
for i, (kind, text) in enumerate(steps):
    if kind == "q":
        QTimer.singleShot(t, lambda text=text: ld.show_query(text))
    else:
        QTimer.singleShot(t, lambda text=text: cb.setText(text))
    name = f"{theme}_{i}_{text[:12].replace(' ', '_').replace('/', '_').replace(':', '')}"
    QTimer.singleShot(t + 900, lambda name=name, text=text: (
        ld.popup.card.grab().save(os.path.join(out, name + ".png")),
        print(f"{text[:40]:40s} visible={ld.popup.isVisible()} footer={ld.popup.footer.text()[-30:]!r}")))
    t += 1200


def finish():
    cb.setText(saved)
    app.quit()


QTimer.singleShot(t, finish)
app.exec()
