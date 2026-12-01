"""AI 相关的两个区块：可折叠的“语境”区（义项匹配 + 整句翻译）和“AI 解释”区（未收录术语）。"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .i18n import tr

# 第一行 “SENSE: n.2” / “SENSE: none”（旧版中文提示词是 “义项：n.2”，也认）
SENSE_LINE = re.compile(r"^\s*(?:SENSE|Sense|义项)\s*[:：]\s*([A-Za-z.一-鿿]+\d*)\s*$")
NO_SENSE = {"none", "None", "无"}
# AI 解释的四行标签 → 界面上显示的名称（NAME 行不显示标签）
EXPLAIN_LINE = re.compile(r"^(NAME|WHAT|FIELD|EXAMPLE|名称|是什么|用在哪|例子)\s*[:：]\s*(.*)$", re.I)
LABELS = {"name": "", "名称": "", "what": "是什么", "是什么": "是什么", "field": "用在哪", "用在哪": "用在哪",
          "example": "例子", "例子": "例子"}


def esc(s):
    return html.escape(s or "", quote=False)


class ContextSection(QWidget):
    """语境区。折叠时不请求 AI；展开状态会被记住。"""
    toggled = Signal(bool)
    senseMatched = Signal(str)     # 如 "n.2"
    resized = Signal()

    def __init__(self, theme: dict, sentence: str, expanded: bool, parent=None, label: str = ""):
        super().__init__(parent)
        self.t = theme
        self._title = label or tr("语境 · AI 翻译")
        self.sentence = sentence
        self._raw = ""
        self._sense_done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.btn = QPushButton()
        self.btn.setObjectName("link")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(self._toggle)
        self.match = QLabel()
        self.match.setObjectName("muted")
        head.addWidget(self.btn)
        head.addStretch(1)
        head.addWidget(self.match)
        lay.addLayout(head)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setObjectName("zh")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        lay.addWidget(self.body)
        lay.addWidget(self.status)
        self.expanded = expanded
        self._sync()

    def _toggle(self):
        self.expanded = not self.expanded
        self._sync()
        self.toggled.emit(self.expanded)

    def _sync(self):
        self.btn.setText(("▾" if self.expanded else "▸") + "  " + self._title)
        self.body.setVisible(self.expanded and bool(self.body.text()))
        self.status.setVisible(self.expanded and bool(self.status.text()))
        self.match.setVisible(bool(self.match.text()))
        self.resized.emit()

    def set_status(self, msg: str, error: bool = False):
        self.status.setObjectName("error" if error else "muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(msg)
        self._sync()

    def reset(self):
        self._raw = ""
        self._sense_done = False
        self.body.setText("")
        self.match.setText("")
        self.set_status(tr("正在翻译…"))

    def append(self, piece: str):
        self._raw += piece
        text = self._raw
        # 第一行是“义项：n.2”，解析出来后从正文里去掉
        if not self._sense_done:
            if "\n" not in text:
                return
            first, text = text.split("\n", 1)
            m = SENSE_LINE.match(first)
            self._sense_done = True
            if m and m.group(1) not in NO_SENSE:
                self.match.setText(tr("匹配义项 {code}", code=m.group(1)))
                self.senseMatched.emit(m.group(1))
            elif not m:
                text = first + "\n" + text      # 格式不符时整段当作译文
            self._raw = text
            self._sense_done = True
        if self.status.text() == tr("正在翻译…"):
            self.status.setText("")
        self.body.setText(self._raw.strip())
        self._sync()

    def finish(self, note: str = ""):
        if not self._sense_done and self._raw:   # 只有一行输出
            self.append("\n")
        self.set_status(note)


class ExplainSection(QWidget):
    """AI 解释区：流式显示，并把“名称：/是什么：”等行排版。"""
    resized = Signal()

    def __init__(self, theme: dict, term: str, parent=None):
        super().__init__(parent)
        self.t = theme
        self.term = term
        self._raw = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        head = QHBoxLayout()
        badge = QLabel(tr("AI 解释"))
        badge.setStyleSheet(f"background:{theme['ai_bg']}; color:{theme['ai_text']}; border-radius:4px;"
                            "padding:1px 6px; font-size:11px;")
        head.addWidget(badge)
        head.addWidget(QLabel(f"<span style='color:{theme['muted']}; font-size:12px'>"
                              f"{tr('{term} · 由 claude-haiku-5-5 生成，可能有误', term=esc(term))}</span>"))
        head.addStretch(1)
        lay.addLayout(head)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.RichText)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status = QLabel(tr("正在请求 AI 解释…"))
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.body.hide()
        lay.addWidget(self.body)
        lay.addWidget(self.status)

    def append(self, piece: str):
        self._raw += piece
        if self.status.text() == tr("正在请求 AI 解释…"):
            self.status.setText("")
            self.status.hide()
        self.body.show()
        self.body.setText(self._render(self._raw))
        self.resized.emit()

    def _render(self, raw: str) -> str:
        t = self.t
        out = []
        for line in raw.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            m = EXPLAIN_LINE.match(line)
            label = LABELS.get(m.group(1).lower()) if m else None
            if label is None:
                out.append(f"<span style='color:{t['text']}'>{esc(line)}</span>")
            elif label == "":
                out.append(f"<span style='color:{t['text']}; font-size:14px'>{esc(m.group(2))}</span>")
            elif label == "例子":
                out.append(f"<span style='color:{t['muted']}; font-size:11px'>{tr('例子')}</span>&nbsp; "
                           f"<span style='color:{t['muted']}'><i>{esc(m.group(2))}</i></span>")
            else:
                out.append(f"<span style='color:{t['muted']}; font-size:11px'>{tr(label)}</span>&nbsp; "
                           f"<span style='color:{t['text']}'>{esc(m.group(2))}</span>")
        return "<br>".join(out)

    def set_status(self, msg: str, error: bool = False):
        self.status.setObjectName("error" if error else "muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(msg)
        self.status.setVisible(bool(msg))
        self.resized.emit()

    def finish(self, note: str = ""):
        self.set_status(note)

    def name_line(self) -> str:
        m = re.search(r"^(?:NAME|名称)\s*[:：]\s*(.+)$", self._raw, re.M | re.I)
        return m.group(1).strip() if m else ""
