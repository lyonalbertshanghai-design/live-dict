"""自动换行的布局，用于标签和词块。"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QSizePolicy, QWidget


class FlowBox(QWidget):
    """装 FlowLayout 的容器：高度随宽度变化，让外层布局给够空间。"""

    def __init__(self, hspace=5, vspace=5, parent=None):
        super().__init__(parent)
        self.flow = FlowLayout(self, hspace, vspace)
        sp = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self.flow.heightForWidth(w)

    def sizeHint(self):
        w = self.width() if self.width() > 50 else 400
        return QSize(w, self.flow.heightForWidth(w))

    def minimumSizeHint(self):
        return QSize(0, self.flow.heightForWidth(self.width() if self.width() > 50 else 400))


class FlowLayout(QLayout):
    def __init__(self, parent=None, hspace: int = 5, vspace: int = 5):
        super().__init__(parent)
        self._items = []
        self._h, self._v = hspace, vspace
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do_layout(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do_layout(self, rect, test):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            nx = x + hint.width() + self._h
            if nx - self._h > rect.right() + 1 and line_h > 0:
                x, y = rect.x(), y + line_h + self._v
                nx = x + hint.width() + self._h
                line_h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x, line_h = nx, max(line_h, hint.height())
        return y + line_h - rect.y()
