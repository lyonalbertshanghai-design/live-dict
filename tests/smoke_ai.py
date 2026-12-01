"""AI 区块界面测试（模拟 AI，不联网、不花钱）：截图并打印各区块状态。
运行：python tests/smoke_ai.py <截图目录> [dark|light] [ok|error]
会临时改写剪贴板，结束时恢复文本内容。
"""
import os
import sys

import tempfile  # noqa: E402

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="livedict-test-")   # 历史和缓存写到临时目录
mode = sys.argv[3] if len(sys.argv) > 3 else "ok"
os.environ["LIVEDICT_AI_MOCK"] = "1" if mode == "ok" else "error"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from livedict.aiview import ContextSection, ExplainSection  # noqa: E402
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
ld.ai_on = True
ld.ctx_expanded = True
ld.listening = True          # 用剪贴板触发句子（复制查词默认关闭）
ld.dict.wait_ready()

steps = [
    ("q", "kubernetes"),
    ("q", "LoRA"),
    ("clip", "Claude Code runs commands idempotently and keeps latency low."),
    ("clip", "Please make sure you read the whole file before you start."),
    ("clip", "Remember the password=hunter22 when the deployment is ephemeral."),
]


def report(name, text):
    v = ld.popup.view
    secs = [w for w in v.findChildren(ContextSection) + v.findChildren(ExplainSection)]
    info = []
    for s in secs:
        body = s.body.text()
        info.append(f"{type(s).__name__}(body={len(body)}字, status={s.status.text()[:30]!r}"
                    + (f", match={s.match.text()!r}" if isinstance(s, ContextSection) else "") + ")")
    hl = [lb for lb in v.findChildren(QLabel) if "background" in lb.styleSheet() and lb.toolTip() in ("语境中的意思", "Meaning in this context")]
    print(f"{text[:36]:36s} {' '.join(info)} highlighted={len(hl)}")
    ld.popup.card.grab().save(os.path.join(out, name + ".png"))


t = 0
for i, (kind, text) in enumerate(steps):
    if kind == "q":
        QTimer.singleShot(t, lambda text=text: ld._on_search(text))
    else:
        QTimer.singleShot(t, lambda text=text: cb.setText(text))
    name = f"ai_{mode}_{theme}_{i}"
    QTimer.singleShot(t + 1600, lambda name=name, text=text: report(name, text))
    t += 2000


def finish():
    cb.setText(saved)
    app.quit()


QTimer.singleShot(t, finish)
app.exec()
