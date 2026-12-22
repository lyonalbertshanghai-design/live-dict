"""置顶、无边框、带阴影和淡入淡出的词典小窗：搜索框 + 词条视图。"""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QStringListModel, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCompleter, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .entryview import EntryView
from .i18n import tr
from .theme import ICON_BACK, ICON_CLOSE, ICON_PIN, ICON_PINNED, stylesheet

AUTO_HIDE_MS = 8000
WIDTH = 440
SHADOW = 14          # 窗口四周为阴影留出的透明边距
MARGIN = 12


class Popup(QWidget):
    searchRequested = Signal(str)     # 用户在搜索框回车、点了补全或词块
    speakRequested = Signal(str, str)
    backRequested = Signal(str)       # 后退到历史中的某个查询（不再压入历史）

    def __init__(self, theme: dict):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        if sys.platform == "darwin":       # macOS 默认在本程序失去焦点时隐藏工具窗口；词典窗口要一直留着
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
            self.setWindowFlag(Qt.NoDropShadowWindowHint)      # 阴影自己画；系统再加一层会多出一圈灰线
        self.setFixedWidth(WIDTH + SHADOW * 2)
        self.t = theme

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW, SHADOW - 4, SHADOW, SHADOW + 4)
        self.card = QFrame()
        self.card.setObjectName("card")
        self._shadow = QGraphicsDropShadowEffect(self.card, blurRadius=28, offset=QPoint(0, 4))
        self.card.setGraphicsEffect(self._shadow)
        outer.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(8)

        # 顶栏：后退、搜索、钉住、关闭
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.back_btn = self._icon_btn(ICON_BACK, tr("后退（Alt+←）"))
        self.back_btn.clicked.connect(self.go_back)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText(tr("查词…"))
        self.search.returnPressed.connect(self._on_return)
        self.search.textEdited.connect(self._on_edit)
        self.pin_btn = self._icon_btn(ICON_PIN, tr("钉住（不自动收起）"))
        self.pin_btn.setCheckable(True)
        self.pin_btn.toggled.connect(self._on_pin)
        close_btn = self._icon_btn(ICON_CLOSE, tr("关闭（Esc）"))
        close_btn.clicked.connect(self.fade_out)
        bar.addWidget(self.back_btn)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.pin_btn)
        bar.addWidget(close_btn)
        lay.addLayout(bar)

        # 补全
        self._comp_model = QStringListModel(self)
        self.completer = QCompleter(self._comp_model, self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self.completer.popup().setObjectName("completer")
        self.completer.activated.connect(lambda s: self.searchRequested.emit(s))
        self.search.setCompleter(self.completer)
        self.complete_fn = None

        # 内容
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.view = EntryView(theme)
        self.view.wordClicked.connect(self.searchRequested)
        self.view.speak.connect(self.speakRequested)
        self.view.contentChanged.connect(self._fit_keep_scroll)
        self.scroll.setWidget(self.view)
        lay.addWidget(self.scroll, 1)

        self.footer = QLabel()
        self.footer.setObjectName("footer")
        lay.addWidget(self.footer)

        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.fade_out)
        QShortcut(QKeySequence("Alt+Left"), self, activated=self.go_back)

        self._history: list[str] = []
        self.auto_hide = False          # 默认一直显示，只有点 ✕ / Esc / 快捷键才收起
        self._hide_timer = QTimer(self, singleShot=True, interval=AUTO_HIDE_MS)
        self._hide_timer.timeout.connect(self._auto_hide)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.finished.connect(self._anim_done)
        self._fading_out = False
        self._drag_offset: QPoint | None = None
        self._user_pos: QPoint | None = None
        self.apply_theme(theme)
        self._update_back()

    def _icon_btn(self, text, tip):
        b = QPushButton(text)
        b.setObjectName("icon")
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        return b

    # ---------- 主题 ----------
    def apply_theme(self, theme: dict):
        self.t = theme
        self.view.t = theme
        self.setStyleSheet(stylesheet(theme))
        self.completer.popup().setStyleSheet(stylesheet(theme))
        self._shadow.setColor(QColor(*theme["shadow"]))

    # ---------- 内容 ----------
    def begin(self, query: str, push_history: bool = True) -> float:
        """开始显示新内容；返回计时起点（用于统计渲染耗时）。"""
        if push_history and query and (not self._history or self._history[-1] != query):
            self._history.append(query)
            self._history = self._history[-50:]
        self._update_back()
        if not (self.search.hasFocus() and self.isActiveWindow()):     # 正在搜索框里输入时不覆盖
            self.search.setText(query)
        self.view.setUpdatesEnabled(False)
        return time.perf_counter()

    def end(self, t0: float, footer: str = ""):
        self.view.setUpdatesEnabled(True)
        self.scroll.verticalScrollBar().setValue(0)
        self.footer.setVisible(bool(footer))
        self._fit()
        self.present()
        self.card.repaint()           # 同步绘制一次，让耗时包含布局和绘制
        ms = (time.perf_counter() - t0) * 1000
        self.footer.setText(footer.replace("{render}", f"{ms:.0f}"))
        return ms

    def go_back(self):
        if len(self._history) >= 2:
            self._history.pop()
            self.backRequested.emit(self._history[-1])

    def _update_back(self):
        self.back_btn.setEnabled(len(self._history) >= 2)

    def _on_return(self):
        text = self.search.text().strip()
        self.completer.popup().hide()
        if text:
            self.searchRequested.emit(text)

    def _on_edit(self, text):
        self._hide_timer.stop()
        if self.complete_fn and len(text.strip()) >= 2:
            self._comp_model.setStringList(self.complete_fn(text))
        else:
            self._comp_model.setStringList([])

    # ---------- 尺寸 / 位置 ----------
    def _fit_keep_scroll(self):
        v = self.scroll.verticalScrollBar().value()
        self._fit()
        self.scroll.verticalScrollBar().setValue(v)

    def _fit(self):
        self.view.realize()
        anchor = self._user_pos + QPoint(self.width() // 2, 20) if self._user_pos is not None else QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        max_h = min(int(screen.availableGeometry().height() * 0.7), 680)
        # 内容含自动换行的文字和词块，高度取决于宽度
        vw = WIDTH - 14 - 10 - 8
        lay = self.view.layout()
        lay.activate()
        content_h = lay.totalHeightForWidth(vw) if lay.hasHeightForWidth() else self.view.sizeHint().height()
        chrome = 10 + 30 + 8 + 10 + (22 if self.footer.isVisible() else 0) + SHADOW * 2
        self.scroll.setFixedHeight(max(60, min(content_h + 4, max_h - chrome)))
        # 内容变少时窗口也要跟着变矮（adjustSize 不会缩小已经变高的窗口）
        # 布局的尺寸缓存要等事件循环才更新；这里同步失效并重算，拿到的才是新高度
        for lay_ in (self.card.layout(), self.layout()):
            lay_.invalidate()
            lay_.activate()
        h = self.layout().totalSizeHint().height()
        self.resize(self.width(), h)
        self._reposition(h)        # 用新高度定位（resize 对可见窗口不一定立即生效）

    def _reposition(self, h: int | None = None):
        h = h or self.height()
        if self._user_pos is not None:
            # 拖动过的位置：保持左上角，但内容变高时整体上移，不让窗口超出屏幕
            screen = QGuiApplication.screenAt(self._user_pos + QPoint(self.width() // 2, 20)) \
                or QGuiApplication.primaryScreen()
            geo = screen.availableGeometry()
            x = min(max(self._user_pos.x(), geo.left() - SHADOW), geo.right() - self.width() + SHADOW)
            y = min(self._user_pos.y(), geo.bottom() - h + SHADOW)
            y = max(y, geo.top() - SHADOW)
            self.setGeometry(x, y, self.width(), h)
            return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.setGeometry(geo.right() - self.width() - MARGIN + SHADOW,
                         geo.bottom() - h - MARGIN + SHADOW, self.width(), h)

    # ---------- 显示 / 收起（淡入淡出）----------
    def present(self, focus_search: bool = False):
        self._fading_out = False
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self._animate(1.0, 140)
        elif self.windowOpacity() < 1.0:
            self._animate(1.0, 100)
        self.raise_()
        if focus_search:
            if sys.platform == "darwin":   # 菜单栏程序要先把自己切到前台，搜索框才能接收键盘输入
                from .mac_util import activate_app
                activate_app()
            self.activateWindow()
            self.search.setFocus()
            self.search.selectAll()
        self._arm_auto_hide()

    def fade_out(self):
        if not self.isVisible():
            return
        self._hide_timer.stop()
        self._fading_out = True
        self._animate(0.0, 180)

    def _animate(self, target, ms):
        self._anim.stop()
        self._anim.setDuration(ms)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(target)
        self._anim.start()

    def _anim_done(self):
        if self._fading_out:
            self._fading_out = False
            self.hide()
            self.setWindowOpacity(1.0)

    def toggle(self):
        if self.isVisible() and not self._fading_out:
            self.fade_out()
        else:
            self._fit()
            self.present(focus_search=True)

    # ---------- 自动收起 ----------
    def _busy(self) -> bool:
        return (self.pin_btn.isChecked() or self.underMouse() or self.search.hasFocus()
                or self.completer.popup().isVisible())

    def set_auto_hide(self, on: bool):
        self.auto_hide = on
        if on:
            self._arm_auto_hide()
        else:
            self._hide_timer.stop()

    def _arm_auto_hide(self):
        if self.auto_hide and not self._busy():
            self._hide_timer.start()

    def _auto_hide(self):
        if not self.auto_hide or self._busy():
            return
        self.fade_out()

    def _on_pin(self, pinned):
        self.pin_btn.setText(ICON_PINNED if pinned else ICON_PIN)
        if pinned:
            self._hide_timer.stop()
        else:
            self._arm_auto_hide()

    def enterEvent(self, e):
        self._hide_timer.stop()
        if self._fading_out:
            self.present()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._arm_auto_hide()
        super().leaveEvent(e)

    def changeEvent(self, e):
        # 窗口失去焦点（用户点回终端）后重新开始计时
        if e.type() == e.Type.ActivationChange and not self.isActiveWindow():
            self._arm_auto_hide()
        super().changeEvent(e)

    # ---------- 拖动 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and e.buttons() & Qt.LeftButton:
            self._user_pos = e.globalPosition().toPoint() - self._drag_offset
            self.move(self._user_pos)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_offset = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self._user_pos = None
        self._reposition()
        super().mouseDoubleClickEvent(e)
