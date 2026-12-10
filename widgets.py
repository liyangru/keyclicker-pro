"""自定义控件：卡片、动作卡片、分段选择器、开关、状态点、窗口拾取器。"""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDrag,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QStackedWidget,
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import theme
import winapi
from engine import KIND_META, Action


class Card(QFrame):
    def __init__(self, parent=None, object_name: str = "Card"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAttribute(Qt.WA_StyledBackground, True)


def tint(hex_color: str, alpha: float = 0.14) -> str:
    """#RRGGBB + 透明度 -> rgba()，Qt 的 8 位十六进制是 #AARRGGBB，不能直接拼 alpha。"""
    h = hex_color.lstrip("#")
    if len(h) < 6:
        return hex_color
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(1)


class Spin(QSpinBox):
    """无按钮数值框；只有获得焦点时滚轮才改值。"""

    def __init__(self, minimum=0, maximum=999999, suffix="", parent=None):
        super().__init__(parent)
        self.setRange(minimum, maximum)
        self.setButtonSymbols(QSpinBox.NoButtons)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setMinimumHeight(34)
        self.setFocusPolicy(Qt.StrongFocus)
        if suffix:
            self.setSuffix(suffix)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Segmented(QWidget):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str = "",
                 parent=None, columns: int = 0):
        super().__init__(parent)
        lay = QGridLayout(self) if columns > 0 else QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._buttons: dict[str, QPushButton] = {}
        for i, (key, label) in enumerate(options):
            btn = QPushButton(label)
            btn.setObjectName("Seg")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(34)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, k=key: self.set_value(k))
            if columns > 0:
                lay.addWidget(btn, i // columns, i % columns)
            else:
                lay.addWidget(btn)
            self._buttons[key] = btn
        self._value = current or options[0][0]
        self._sync()

    def _sync(self):
        for key, btn in self._buttons.items():
            btn.setChecked(key == self._value)

    def set_value(self, key: str, emit: bool = True):
        if key not in self._buttons:
            return
        changed = key != self._value
        self._value = key
        self._sync()
        if emit and changed:
            self.changed.emit(key)

    def value(self) -> str:
        return self._value


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(42, 24)

    def sizeHint(self) -> QSize:
        return QSize(42, 24)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2
        c = theme.CURRENT
        if self.isChecked():
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0, QColor(c["accent"]))
            grad.setColorAt(1, QColor(c["accent2"]))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
        else:
            p.setPen(QPen(QColor(c["stroke2"]), 1))
            p.setBrush(QColor(c["panel2"]))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r, r)
        cx = w - r - 2 if self.isChecked() else r + 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF") if self.isChecked() else QColor(c["faint"]))
        p.drawEllipse(QRectF(cx - r + 3, 3, 2 * r - 6, h - 6))
        p.end()


class DynamicStack(QStackedWidget):
    """高度只按当前页算，避免短页面被最长页面撑出大片空白。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def _fit(self):
        w = self.currentWidget()
        if w is not None:
            self.setFixedHeight(max(1, w.sizeHint().height()))

    def addWidget(self, w):
        idx = super().addWidget(w)
        if self.currentIndex() == idx:
            self._fit()
        return idx

    def setCurrentIndex(self, idx):
        super().setCurrentIndex(idx)
        self._fit()

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w else super().sizeHint()

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w else super().minimumSizeHint()


class StatusDot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(9, 9)
        self._color = QColor(theme.CURRENT["faint"])

    def set_color(self, color: str):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(0, 0, 9, 9)
        p.end()


class StepCard(QFrame):
    """左侧动作列表中的一张卡片，支持拖拽排序。"""

    clicked = Signal(int)
    dropped = Signal(int, int, int)      # 源下标, 目标下标, 模式(0前/1后/2放入)

    def __init__(self, index: int, action: Action, depth: int = 0, parent=None):
        super().__init__(parent)
        self.setObjectName("StepCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptDrops(True)
        self.index = index
        self.depth = depth
        self._press = None
        self._drop_mode = -1

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10 + min(depth, 4) * 14, 8, 12, 8)
        lay.setSpacing(9)

        self.bar = QFrame()
        self.bar.setFixedSize(3, 26)
        self.bar.setAttribute(Qt.WA_StyledBackground, True)

        self.badge = QLabel(str(index + 1))
        self.badge.setObjectName("IndexBadge")
        self.badge.setFixedSize(22, 22)
        self.badge.setAlignment(Qt.AlignCenter)

        mid = QVBoxLayout()
        mid.setSpacing(1)
        self.name_lbl = QLabel(action.title())
        self.name_lbl.setObjectName("StepName")
        self.meta_lbl = QLabel(action.summary())
        self.meta_lbl.setObjectName("StepMeta")
        mid.addWidget(self.name_lbl)
        mid.addWidget(self.meta_lbl)

        meta = KIND_META.get(action.kind, {})
        self.chip = QLabel(meta.get("short", "动作"))
        self.chip.setObjectName("TypeChip")
        color = theme.kind_color(meta.get("color", "#6D8BFF"))
        self.chip.setStyleSheet(f"background: {tint(color, 0.14)}; color: {color};")

        lay.addWidget(self.bar)
        lay.addWidget(self.badge)
        lay.addLayout(mid, 1)
        lay.addWidget(self.chip)

        self.action_is_container = action.is_container
        self.update_from(index, action)
        self.set_selected(False)

    def update_from(self, index: int, action: Action):
        self.index = index
        self.action_is_container = action.is_container
        self.badge.setText(str(index + 1))
        self.name_lbl.setText(action.title())
        self.meta_lbl.setText(action.summary())
        self.setToolTip(f"{action.title()}\n{action.summary()}")
        meta = KIND_META.get(action.kind, {})
        self.chip.setText(meta.get("short", "动作"))
        color = theme.kind_color(meta.get("color", "#6D8BFF"))
        self.chip.setStyleSheet(f"background: {tint(color, 0.14)}; color: {color};")
        self.bar.setStyleSheet(f"background: {color}; border-radius: 2px;")
        self.setProperty("off", "false" if action.enabled else "true")
        self._repolish()

    def set_selected(self, on: bool):
        self.setProperty("selected", "true" if on else "false")
        self._repolish()

    def _repolish(self):
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.position().toPoint()
            self.clicked.emit(self.index)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is None or not (event.buttons() & Qt.LeftButton):
            return
        if (event.position().toPoint() - self._press).manhattanLength() < 12:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("kc/action", str(self.index).encode())
        drag.setMimeData(mime)
        pix = self.grab()
        if not pix.isNull():
            drag.setPixmap(pix)
            drag.setHotSpot(self._press)
        drag.exec(Qt.MoveAction)
        self._press = None
        self._drop_mode = -1
        self.update()

    def _mode_at(self, y: float) -> int:
        h = self.height()
        if self.action_is_container and 0.3 * h < y < 0.7 * h:
            return 2
        return 1 if y > h * 0.5 else 0

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("kc/action"):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("kc/action"):
            self._drop_mode = self._mode_at(event.position().y())
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._drop_mode = -1
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if not event.mimeData().hasFormat("kc/action"):
            return
        try:
            src = int(bytes(event.mimeData().data("kc/action")).decode())
        except Exception:
            return
        mode = self._mode_at(event.position().y())
        self._drop_mode = -1
        self.update()
        self.dropped.emit(src, self.index, mode)
        event.acceptProposedAction()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_mode < 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor(theme.CURRENT["accent"])
        if self._drop_mode == 2:
            p.setPen(QPen(color, 2, Qt.DashLine))
            p.setBrush(QColor(color.red(), color.green(), color.blue(), 28))
            p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 8, 8)
        else:
            y = 1 if self._drop_mode == 0 else self.height() - 2
            p.setPen(QPen(color, 3))
            p.drawLine(8, y, self.width() - 8, y)
            p.setBrush(color)
            p.drawEllipse(QRectF(3, y - 3, 7, 7))
        p.end()


class WindowPicker(QWidget):
    """全屏拾取目标窗口：点击任意窗口返回其句柄。"""

    picked = Signal(int)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._info: dict = {}
        self._pos = (0, 0)
        rect = QApplication.primaryScreen().virtualGeometry()
        self.setGeometry(rect)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.setFocus()

    def mouseMoveEvent(self, event):
        self._pos = winapi.cursor_pos()
        self._info = winapi.window_info(winapi.window_at(*self._pos))
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            hwnd = winapi.window_at(*winapi.cursor_pos())
            if hwnd:
                self.picked.emit(hwnd)
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(8, 10, 14, 120))

        dpr = self.devicePixelRatioF() or 1.0
        gx, gy = self.geometry().x(), self.geometry().y()
        cx = (self._pos[0] - gx) / dpr
        cy = (self._pos[1] - gy) / dpr

        pen = QPen(QColor(109, 139, 255, 190), 1)
        p.setPen(pen)
        p.drawLine(0, cy, self.width(), cy)
        p.drawLine(cx, 0, cx, self.height())
        p.setPen(QPen(QColor(255, 255, 255, 230), 1))
        p.drawEllipse(QRectF(cx - 9, cy - 9, 18, 18))

        title = self._info.get("title", "")
        sub = f"{self._info.get('cls', '')}  ·  {self._info.get('exe', '')}".strip(" ·")
        text = title or "把鼠标移到目标窗口上，单击选中（Esc 取消）"
        f = QFont()
        f.setPointSize(9)
        f.setBold(True)
        p.setFont(f)
        box_w = min(560, max(240, p.fontMetrics().horizontalAdvance(text) + 28))
        bx = min(max(10, cx + 18), self.width() - box_w - 10)
        by = min(max(10, cy + 18), self.height() - 74)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(22, 25, 34, 240))
        p.drawRoundedRect(QRectF(bx, by, box_w, 58), 10, 10)
        p.setPen(QColor(233, 236, 244))
        p.drawText(QRectF(bx + 14, by + 10, box_w - 28, 20), Qt.AlignLeft | Qt.AlignVCenter, text)
        f2 = QFont()
        f2.setPointSize(8)
        p.setFont(f2)
        p.setPen(QColor(120, 130, 154))
        p.drawText(QRectF(bx + 14, by + 32, box_w - 28, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   sub or "单击选中该窗口")
        p.end()


def make_field(label_text: str, widget: QWidget, hint: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    lab = QLabel(label_text)
    lab.setObjectName("FieldLabel")
    lay.addWidget(lab)
    lay.addWidget(widget)
    if hint:
        h = QLabel(hint)
        h.setObjectName("Hint")
        lay.addWidget(h)
    return box


def make_stat(caption: str) -> tuple[QWidget, QLabel]:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(1)
    value = QLabel("0")
    value.setObjectName("StatValue")
    cap = QLabel(caption)
    cap.setObjectName("StatCap")
    lay.addWidget(value)
    lay.addWidget(cap)
    return box, value


def build_app_icon(size: int = 128) -> QIcon:
    """运行时绘制图标（矢量缩放，任意尺寸清晰）。"""
    base = 128
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / base, size / base)

    path = QPainterPath()
    path.addRoundedRect(QRectF(6, 6, base - 12, base - 12), 30, 30)
    grad = QLinearGradient(0, 0, base, base)
    grad.setColorAt(0, QColor("#6D8BFF"))
    grad.setColorAt(1, QColor("#A16BFF"))
    p.fillPath(path, grad)

    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    cursor = QPainterPath()
    cursor.moveTo(44, 30)
    cursor.lineTo(44, 92)
    cursor.lineTo(60, 78)
    cursor.lineTo(71, 100)
    cursor.lineTo(82, 94)
    cursor.lineTo(71, 72)
    cursor.lineTo(92, 72)
    cursor.closeSubpath()
    p.drawPath(cursor)

    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 110), 5))
    p.drawEllipse(QRectF(58, 62, 56, 56))
    p.end()
    return QIcon(pm)


class RegionPicker(QWidget):
    """全屏框选区域：拖拽出矩形，返回屏幕物理坐标。"""

    picked = Signal(int, int, int, int)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._start = None
        self._cur = None
        self._dragging = False
        rect = QApplication.primaryScreen().virtualGeometry()
        self.setGeometry(rect)
        self._origin = (rect.x(), rect.y())
        self._dpr = self.devicePixelRatioF() or 1.0

    def _local(self, pt):
        return ((pt[0] - self._origin[0]) / self._dpr, (pt[1] - self._origin[1]) / self._dpr)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start = winapi.cursor_pos()
            self._cur = self._start
            self._dragging = True
            self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._cur = winapi.cursor_pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self._cur = winapi.cursor_pos()
            x1, y1 = self._start
            x2, y2 = self._cur
            if abs(x2 - x1) >= 2 and abs(y2 - y1) >= 2:
                self.picked.emit(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(8, 10, 14, 110))
        if self._start and self._cur:
            a = self._local(self._start)
            b = self._local(self._cur)
            rect = QRectF(min(a[0], b[0]), min(a[1], b[1]),
                          abs(b[0] - a[0]), abs(b[1] - a[1]))
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(rect, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(109, 139, 255), 1.5))
            p.setBrush(QColor(109, 139, 255, 26))
            p.drawRect(rect)
            w = abs(self._cur[0] - self._start[0])
            h = abs(self._cur[1] - self._start[1])
            txt = f"{w} × {h}   ({min(self._start[0], self._cur[0])}, {min(self._start[1], self._cur[1])})"
            f = QFont()
            f.setPointSize(9)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt) + 20
            tx = min(max(10, rect.x()), self.width() - tw - 10)
            ty = max(10, rect.y() - 30)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(22, 25, 34, 240))
            p.drawRoundedRect(QRectF(tx, ty, tw, 24), 7, 7)
            p.setPen(QColor(233, 236, 244))
            p.drawText(QRectF(tx + 10, ty, tw - 20, 24), Qt.AlignLeft | Qt.AlignVCenter, txt)
        p.end()


class PointPicker(QWidget):
    """悬浮坐标标志：拖动十字到目标位置，点确定取坐标。不遮挡全屏。"""

    picked = Signal(int, int)
    closed = Signal()

    MARKER_X = 34

    def __init__(self, hint: str = "拖动十字到目标位置", parent=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._drag = None
        self._hint = hint
        self.setFixedSize(330, 66)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(64, 8, 10, 8)
        lay.setSpacing(7)
        self.lbl = QLabel("0, 0")
        self.lbl.setObjectName("Badge")
        self.lbl.setMinimumWidth(104)
        btn_ok = QPushButton("确定")
        btn_ok.setObjectName("Primary")
        btn_ok.setFixedHeight(30)
        btn_ok.setCursor(Qt.PointingHandCursor)
        btn_ok.clicked.connect(self._confirm)
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("Mini")
        btn_cancel.setFixedHeight(30)
        btn_cancel.setCursor(Qt.PointingHandCursor)
        btn_cancel.clicked.connect(self.close)
        lay.addWidget(self.lbl, 1)
        lay.addWidget(btn_ok)
        lay.addWidget(btn_cancel)

        self._place_near_cursor()

    # ------------------------------------------------------------ 坐标
    def marker_global(self) -> tuple[int, int]:
        x, y, w, h = winapi.window_rect(int(self.winId()))
        dpr = self.devicePixelRatioF() or 1.0
        return x + int(round(self.MARKER_X * dpr)), y + h // 2

    def _update_label(self) -> None:
        x, y = self.marker_global()
        self.lbl.setText(f"{x}, {y}")
        self.setToolTip(f"{self._hint} · 当前 {x}, {y}")

    def _place_near_cursor(self) -> None:
        cur = QCursor.pos()
        scr = QApplication.screenAt(cur) or QApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else self.rect()
        x = min(max(geo.left(), cur.x() - self.MARKER_X),
                geo.right() - self.width())
        y = min(max(geo.top(), cur.y() - self.height() // 2),
                geo.bottom() - self.height())
        self.move(x, y)

    # ------------------------------------------------------------ 事件
    def showEvent(self, event):
        super().showEvent(event)
        self._update_label()
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._update_label()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._confirm()
        elif event.key() == Qt.Key_Escape:
            self.close()

    def _confirm(self) -> None:
        x, y = self.marker_global()
        self.picked.emit(x, y)
        self.close()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # 只有右侧控制条有底色，十字周围保持透明，能看清目标
        panel = QRectF(56, 4, self.width() - 62, self.height() - 8)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(22, 25, 34, 238))
        p.drawRoundedRect(panel, 10, 10)

        x, y = self.MARKER_X, self.height() / 2
        p.setPen(QPen(QColor(0, 0, 0, 180), 4))
        p.drawLine(0, y, x + 18, y)
        p.drawLine(x, 4, x, self.height() - 4)
        p.setPen(QPen(QColor(109, 139, 255), 1.6))
        p.drawLine(0, y, x + 18, y)
        p.drawLine(x, 4, x, self.height() - 4)
        p.setBrush(QColor(109, 139, 255, 55))
        p.drawEllipse(QRectF(x - 9, y - 9, 18, 18))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(x - 3, y - 3, 6, 6))

        p.end()
