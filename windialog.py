"""窗口选择对话框：枚举所有窗口，支持搜索、进程过滤、后台窗口选择。"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import theme
import winapi

COLS = ("窗口标题", "进程", "类名", "句柄", "状态")


class WindowDialog(QDialog):
    picked = Signal(int)

    def __init__(self, current_hwnd: int = 0, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择目标窗口")
        self.setModal(True)
        self.resize(760, 520)
        self._current = current_hwnd
        self._rows: list[dict] = []
        self._build()
        self._apply_style()
        self.btn_test.setEnabled(False)
        self.refresh()
        self.edit.setFocus()

    def _apply_style(self) -> None:
        c = theme.CURRENT
        self.setStyleSheet(f"""
            QDialog {{ background: {c['bg']}; color: {c['text']}; }}
            QLabel#Hint {{ color: {c['muted']}; font-size: 12px; }}
            QTableWidget {{
                background: {c['panel']};
                alternate-background-color: {c['panel2']};
                color: {c['text']};
                border: 1px solid {c['stroke']};
                border-radius: 8px;
                gridline-color: {c['stroke']};
                font-size: 12px;
                padding: 2px;
            }}
            QTableWidget::item {{ padding: 7px 8px; border-bottom: 1px solid {c['divider']}; }}
            QTableWidget::item:selected {{
                background: {c['sel']};
                color: {c['accent']};
            }}
            QHeaderView::section {{
                background: {c['panel2']};
                color: {c['dim']};
                border: none;
                border-bottom: 1px solid {c['stroke']};
                padding: 8px;
                font-weight: 600;
                font-size: 12px;
            }}
            QCheckBox {{ color: {c['muted']}; font-size: 12px; }}
            QPushButton#Primary {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 {c['accent']}, stop:1 {c['accent2']});
                color: #FFFFFF; border: none; border-radius: 9px;
                padding: 9px 18px; font-weight: 700; font-size: 13px;
            }}
        """)

    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        hint = QLabel("直接选中任意窗口即可，不需要切到前台。双击或点「确定」绑定。")
        hint.setObjectName("Hint")
        v.addWidget(hint)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("搜索窗口标题、进程名、类名…")
        self.edit.setMinimumHeight(34)
        self.edit.textChanged.connect(self._filter)
        self.chk_hidden = QCheckBox("显示隐藏窗口")
        self.chk_hidden.setCursor(Qt.PointingHandCursor)
        self.chk_hidden.toggled.connect(self.refresh)
        btn_top = QPushButton("置顶显示")
        btn_top.setCheckable(True)
        btn_top.setCursor(Qt.PointingHandCursor)
        btn_top.toggled.connect(self._always_on_top)
        btn_refresh = QPushButton("刷新")
        btn_refresh.setCursor(Qt.PointingHandCursor)
        btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.edit, 1)
        top.addWidget(self.chk_hidden)
        top.addWidget(btn_top)
        top.addWidget(btn_refresh)
        v.addLayout(top)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(False)
        self.table.doubleClicked.connect(self._accept)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        v.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.lbl_sel = QLabel("未选择")
        self.lbl_sel.setObjectName("Hint")
        self.btn_test = QPushButton("测试点击")
        self.btn_test.setCursor(Qt.PointingHandCursor)
        self.btn_test.setToolTip("向选中的窗口发一次后台点击，验证是否响应")
        self.btn_test.clicked.connect(self._test_click)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("确定")
        ok.setObjectName("Primary")
        ok.setMinimumWidth(100)
        ok.clicked.connect(self._accept)
        bottom.addWidget(self.lbl_sel)
        bottom.addWidget(self.btn_test)
        bottom.addWidget(cancel)
        bottom.addWidget(ok)
        v.addLayout(bottom)

    def _always_on_top(self, on: bool) -> None:
        flags = self.windowFlags()
        self.setWindowFlags(flags | Qt.WindowStaysOnTopHint if on
                            else flags & ~Qt.WindowStaysOnTopHint)
        self.show()

    def _context_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        menu = QMenu(self)
        menu.addAction("选择此窗口", self._accept)
        menu.addSeparator()
        menu.addAction("刷新", self.refresh)
        menu.exec(self.table.mapToGlobal(pos))

    def refresh(self) -> None:
        self._rows = winapi.list_windows(include_hidden=self.chk_hidden.isChecked())
        self._filter()

    def _filter(self) -> None:
        kw = self.edit.text().strip().lower()
        rows = self._rows
        if kw:
            rows = [r for r in rows if any(
                kw in str(r.get(k, "")).lower() for k in ("title", "exe", "cls", "hwnd")
            )]
        self.table.setRowCount(0)
        current_row = -1
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            status = "最小化" if r["minimized"] else ("可见" if r["visible"] else "隐藏")
            vals = (r["title"], r["exe"], r["cls"], str(r["hwnd"]), status)
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setData(Qt.UserRole, r["hwnd"])
                if c == 0:
                    item.setToolTip(r["title"])
                if c == 4 and not r["visible"]:
                    item.setText("隐藏 · 仍可选")
                self.table.setItem(i, c, item)
            if r["hwnd"] == self._current:
                current_row = i
        if current_row >= 0:
            self.table.selectRow(current_row)

    def _selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        self.btn_test.setEnabled(bool(rows))
        if not rows:
            self.lbl_sel.setText("未选择")
            return
        r = rows[0].row()
        hwnd = int(self.table.item(r, 0).data(Qt.UserRole))
        info = next((x for x in self._rows if x["hwnd"] == hwnd), {})
        self.lbl_sel.setText(f"已选：{info.get('title', '')} [{hwnd}]")

    def _selected_hwnd(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return 0
        return int(self.table.item(rows[0].row(), 0).data(Qt.UserRole))

    def _test_click(self) -> None:
        hwnd = self._selected_hwnd()
        if not hwnd:
            self.lbl_sel.setText("请先选择一个窗口")
            return
        info = winapi.window_info(hwnd)
        state = "最小化" if winapi.is_iconic(hwnd) else ("隐藏" if not info.get("visible") else "正常")
        # 用客户区 (10,10) 发一次点击，位置无关紧要，只为验证消息能否投递
        ok = winapi.background_client_click(hwnd, 10, 10, "left")
        self.lbl_sel.setText(
            f"测试已发出 · {state} · {'投递成功' if ok else '投递失败'}"
            f"（目标程序是否有反应取决于它是否处理该消息）")

    def _accept(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        hwnd = int(self.table.item(rows[0].row(), 0).data(Qt.UserRole))
        if hwnd:
            self.picked.emit(hwnd)
            self.accept()
