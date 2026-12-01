"""查词历史：本地 SQLite（%APPDATA%\\LiveDict\\history.db）+ 历史窗口。"""
from __future__ import annotations

import os
import sqlite3
import threading
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .cache import default_dir
from .i18n import tr
from .theme import MONO, SANS


class HistoryStore:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(default_dir(), "history.db")
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS history(
                word TEXT PRIMARY KEY, brief TEXT, sentence TEXT,
                count INTEGER NOT NULL DEFAULT 1, first REAL, last REAL);
            CREATE INDEX IF NOT EXISTS history_last ON history(last DESC);
        """)
        self._db.commit()

    def add(self, word: str, brief: str = "", sentence: str = "") -> None:
        now = time.time()
        with self._lock:
            self._db.execute("""
                INSERT INTO history(word, brief, sentence, count, first, last) VALUES(?,?,?,1,?,?)
                ON CONFLICT(word) DO UPDATE SET count = count + 1, last = excluded.last,
                    brief = CASE WHEN excluded.brief != '' THEN excluded.brief ELSE brief END,
                    sentence = CASE WHEN excluded.sentence != '' THEN excluded.sentence ELSE sentence END
            """, (word, brief, sentence[:200], now, now))
            self._db.commit()

    def recent(self, limit: int = 500, filt: str = "") -> list[tuple]:
        q = "SELECT word, brief, sentence, count, last FROM history"
        args: list = []
        if filt:
            q += " WHERE word LIKE ? OR brief LIKE ?"
            args = [f"%{filt}%", f"%{filt}%"]
        q += " ORDER BY last DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return self._db.execute(q, args).fetchall()

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM history")
            self._db.commit()


def _ago(ts: float) -> str:
    d = time.time() - ts
    if d < 60:
        return tr("刚刚")
    if d < 3600:
        return tr("{n} 分钟前", n=int(d // 60))
    if d < 86400:
        return tr("{n} 小时前", n=int(d // 3600))
    if d < 86400 * 7:
        return tr("{n} 天前", n=int(d // 86400))
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class HistoryWindow(QWidget):
    wordActivated = Signal(str)

    def __init__(self, store: HistoryStore, theme: dict):
        super().__init__(None, Qt.Window)
        self.store = store
        self.setWindowTitle(tr("查词历史 · 实时词典"))
        self.resize(460, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("筛选单词或释义"))
        self.filter.textChanged.connect(self.refresh)
        self.count = QLabel()
        self.count.setObjectName("muted")
        clear_btn = QPushButton(tr("清空历史"))
        clear_btn.clicked.connect(self._clear)
        top.addWidget(self.filter, 1)
        top.addWidget(self.count)
        top.addWidget(clear_btn)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._activate)
        self.list.itemClicked.connect(self._activate)
        lay.addWidget(self.list, 1)
        hint = QLabel(tr("单击一行在词典窗口中查看。历史只保存在本机。"))
        hint.setObjectName("muted")
        lay.addWidget(hint)
        self.apply_theme(theme)

    def apply_theme(self, t: dict):
        self.t = t
        self.setStyleSheet(f"""
            QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: {SANS}; font-size: 13px; }}
            QLabel#muted {{ color: {t['muted']}; font-size: 12px; }}
            QLineEdit {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 6px;
                padding: 4px 8px; font-family: {MONO}; font-size: 12px; }}
            QLineEdit:focus {{ border-color: {t['accent']}; }}
            QPushButton {{ background: transparent; border: 1px solid {t['border']}; border-radius: 6px;
                padding: 4px 10px; color: {t['text2']}; }}
            QPushButton:hover {{ background: {t['hover']}; }}
            QListWidget {{ background: {t['bg']}; border: 1px solid {t['border']}; border-radius: 8px; outline: none; }}
            QListWidget::item {{ border-bottom: 1px solid {t['border']}; padding: 2px; }}
            QListWidget::item:hover {{ background: {t['hover']}; }}
            QListWidget::item:selected {{ background: {t['accent_bg']}; }}
            QScrollBar:vertical {{ background: transparent; width: 6px; }}
            QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 3px; min-height: 30px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)
        self.refresh()

    def refresh(self):
        t = self.t
        self.list.clear()
        rows = self.store.recent(filt=self.filter.text().strip())
        for word, brief, sentence, count, last in rows:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, word)
            w = QWidget()
            w.setStyleSheet("background: transparent;")
            h = QVBoxLayout(w)
            h.setContentsMargins(8, 6, 8, 6)
            h.setSpacing(1)
            line1 = QLabel(f"<span style='font-family:{MONO}; font-size:14px; color:{t['text']}'>{word}</span>"
                           f"&nbsp;&nbsp;<span style='color:{t['muted']}; font-size:11px'>"
                           f"{_ago(last) if count == 1 else tr('{when} · 查过 {n} 次', when=_ago(last), n=count)}</span>")
            h.addWidget(line1)
            if brief:
                b = QLabel(brief)
                b.setStyleSheet(f"color:{t['text2']}; font-size:12px;")
                h.addWidget(b)
            if sentence:
                s = QLabel(sentence if len(sentence) < 90 else sentence[:87] + "…")
                s.setStyleSheet(f"color:{t['muted']}; font-size:11px; font-style:italic;")
                h.addWidget(s)
            item.setSizeHint(w.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, w)
        self.count.setText(tr("{n} 条", n=len(rows)))

    def _activate(self, item):
        self.wordActivated.emit(item.data(Qt.UserRole))

    def _clear(self):
        if QMessageBox.question(self, tr("清空历史"), tr("确定清空全部查词历史吗？此操作不能撤销。")) == QMessageBox.Yes:
            self.store.clear()
            self.refresh()

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)
