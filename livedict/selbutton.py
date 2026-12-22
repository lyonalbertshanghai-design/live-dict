"""划选/三击英文后，在鼠标旁边出现的小“译”按钮。

- 不抢焦点（WindowDoesNotAcceptFocus + WA_ShowWithoutActivating），点它时原程序仍在前台、选区还在
- 几秒内不点就自动消失；在别处按下鼠标也会收起
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QHBoxLayout, QPushButton, QWidget

from .i18n import tr, ui
from .theme import ICON_TRANSLATE, ICONS, SANS

HIDE_MS = 4000


class SelButton(QWidget):
    clicked = Signal()
    hidden = Signal()

    def hideEvent(self, e):
        self.hidden.emit()
        super().hideEvent(e)

    def __init__(self, theme: dict):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if sys.platform == "darwin":       # macOS 默认在本程序失去焦点时隐藏工具窗口，这里要一直显示
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
            self.setWindowFlag(Qt.NoDropShadowWindowHint)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        # 中文界面显示“译”，英文界面显示翻译图标（Segoe Fluent Icons 的 Translate）
        self._icon = ui() != "zh"
        self.btn = QPushButton(ICON_TRANSLATE if self._icon else "译")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setFocusPolicy(Qt.NoFocus)
        self.btn.setFixedSize(34, 26)
        self.btn.setToolTip(tr("用实时词典翻译选中的文字"))
        self.btn.clicked.connect(self._click)
        lay.addWidget(self.btn)
        sh = QGraphicsDropShadowEffect(self.btn)
        sh.setBlurRadius(10)
        sh.setOffset(0, 2)
        sh.setColor(QColor(0, 0, 0, 90))
        self.btn.setGraphicsEffect(sh)
        self._timer = QTimer(self, singleShot=True, interval=HIDE_MS)
        self._timer.timeout.connect(self.hide)
        self.apply_theme(theme)

    def apply_theme(self, t: dict):
        self.btn.setStyleSheet(
            f"QPushButton {{ background:{t['accent']}; color:white; border:none; border-radius:13px;"
            f" font-family:{ICONS if self._icon else SANS}; font-size:13px; font-weight:600; }}"
            f"QPushButton:hover {{ background:{QColor(t['accent']).darker(115).name()}; }}")

    def offer(self):
        pos = QCursor.pos() + QPoint(8, 10)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.adjustSize()
        x = min(pos.x(), geo.right() - self.width())
        y = pos.y() if pos.y() + self.height() <= geo.bottom() else QCursor.pos().y() - self.height() - 6
        self.move(x, y)
        self.show()
        self.raise_()
        self._timer.start()

    def maybe_hide(self):
        """别处按下鼠标时收起（按在按钮上不收）。"""
        if self.isVisible() and not self.geometry().contains(QCursor.pos()):
            self.hide()

    def enterEvent(self, e):
        self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._timer.start()
        super().leaveEvent(e)

    def _click(self):
        self.hide()
        self.clicked.emit()
