"""KeyClicker Pro 3.0 — 鼠标键盘宏自动化。

多方案 · 多任务组并行 · 条件动作 · 前台/后台双模式 · 录制编排。
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import game as gamemod
import theme
import winapi
from windialog import WindowDialog
from engine import (
    BUTTON_LABELS,
    COND_KINDS,
    KIND_META,
    KEY_MODES,
    Action,
    ParallelRunner,
    RunConfig,
    TaskGroup,
    check_condition,
    run_once,
)
from widgets import (
    Card,
    Divider,
    DynamicStack,
    PointPicker,
    RegionPicker,
    Segmented,
    Spin,
    StatusDot,
    StepCard,
    ToggleSwitch,
    WindowPicker,
    build_app_icon,
    make_field,
    make_stat,
    tint,
)

APP_NAME = "KeyClicker Pro"
APP_VER = "7.5"
HK_START, HK_PICK, HK_STOP = 1, 2, 3
PAGE_INDEX = {"click": 0, "key": 1, "text": 2, "delay": 3, "move": 4, "wheel": 5,
              "drag": 6, "loop": 7, "if": 8}
PAGE_EMPTY = 9
COND_INDEX = {"none": 0, "color": 1, "image": 2, "ocr": 3, "window": 4, "wstate": 5}


def _app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / "KeyClickerPro"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        d = Path.home()
    return d


APP_DIR = _app_dir()
PROFILE_DIR = APP_DIR / "profiles"
STATE_PATH = APP_DIR / "state.json"
LEGACY_CONFIG = APP_DIR / "config.json"


def _safe_name(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "方案"
    return s[:60]


class Bridge(QObject):
    recorded = Signal(str, object, float)
    key_captured = Signal(str)
    hotkey = Signal(int)
    game_hotkey = Signal(str)
    game_key_captured = Signal(str)
    game_toggled = Signal(bool)
    ocr_done = Signal(bool, str)


# ================================================================ 执行设置

class SettingsDialog(QDialog):
    def __init__(self, cfg: RunConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("执行设置")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.cfg = cfg

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(14)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.seg_order = Segmented([("sequential", "顺序执行"), ("random", "随机乱序")], cfg.order)
        self.s_loops = Spin(0, 999999)
        self.s_loops.setToolTip("整体循环次数，0 = 一直循环到手动停止")
        self.s_loops.setValue(cfg.loops)
        self.s_loop_interval = Spin(0, 3600000, " ms")
        self.s_loop_interval.setValue(cfg.loop_interval_ms)
        self.s_start_delay = Spin(0, 60000, " ms")
        self.s_start_delay.setValue(cfg.start_delay_ms)
        grid.addWidget(make_field("执行顺序", self.seg_order), 0, 0)
        grid.addWidget(make_field("整体循环（0=无限）", self.s_loops), 0, 1)
        grid.addWidget(make_field("每轮间隔", self.s_loop_interval), 0, 2)
        grid.addWidget(make_field("启动延时", self.s_start_delay), 0, 3)
        lay.addLayout(grid)

        lay.addWidget(Divider())

        row = QHBoxLayout()
        row.setSpacing(18)
        self.tg_follow = ToggleSwitch(cfg.follow_cursor)
        self.tg_jitter = ToggleSwitch(cfg.jitter)
        self.s_jitter_pct = Spin(0, 90, " %")
        self.s_jitter_pct.setValue(cfg.jitter_pct)
        self.s_jitter_pct.setFixedWidth(78)
        self.s_offset = Spin(0, 200, " px")
        self.s_offset.setValue(cfg.offset_px)
        self.s_offset.setFixedWidth(84)
        self.tg_child = ToggleSwitch(cfg.use_child)
        self.seg_coord = Segmented(
            [("auto", "智能"), ("screen", "屏幕"), ("window", "窗口"),
             ("scale", "缩放")], cfg.coord_space, columns=2)
        self.seg_coord.setMinimumWidth(200)
        self.seg_coord.setMaximumWidth(320)
        self.tg_tray = ToggleSwitch(cfg.close_to_tray)

        def opt(widget: ToggleSwitch, text: str, tip: str = "") -> QWidget:
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(7)
            h.addWidget(widget)
            lab = QLabel(text)
            lab.setObjectName("Muted")
            h.addWidget(lab)
            if tip:
                box.setToolTip(tip)
            return box

        def lab(text: str) -> QLabel:
            w = QLabel(text)
            w.setObjectName("Muted")
            return w

        row.addWidget(opt(self.tg_follow, "跟随光标", "忽略动作坐标，每次操作当前鼠标位置"))
        row.addWidget(opt(self.tg_jitter, "随机抖动"))
        row.addWidget(lab("间隔"))
        row.addWidget(self.s_jitter_pct)
        row.addWidget(lab("坐标"))
        row.addWidget(self.s_offset)
        row.addStretch(1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(18)
        row2.addWidget(opt(self.tg_child, "发给子控件", "部分程序只认子控件，部分只认顶层，两种都试一下"))
        row2.addWidget(make_field("坐标基准", self.seg_coord))
        row2.addWidget(opt(self.tg_tray, "关闭到托盘", "关闭窗口时隐藏到托盘，热键继续生效"))
        row2.addStretch(1)
        lay.addLayout(row2)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("保存")
        ok.setObjectName("Primary")
        ok.setMinimumWidth(110)
        ok.clicked.connect(self._accept)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _accept(self):
        c = self.cfg
        c.order = self.seg_order.value()
        c.loops = max(0, self.s_loops.value())
        c.loop_interval_ms = max(0, self.s_loop_interval.value())
        c.start_delay_ms = max(0, self.s_start_delay.value())
        c.follow_cursor = self.tg_follow.isChecked()
        c.jitter = self.tg_jitter.isChecked()
        c.jitter_pct = max(0, self.s_jitter_pct.value())
        c.offset_px = max(0, self.s_offset.value())
        c.use_child = self.tg_child.isChecked()
        c.coord_space = self.seg_coord.value()
        group = getattr(self.parent(), "group", None)
        if c.coord_space in ("auto", "scale") and group and group.target_hwnd:
            c.scale_ref_w, c.scale_ref_h = winapi.client_rect_size(group.target_hwnd)
        c.close_to_tray = self.tg_tray.isChecked()
        self.accept()


# ================================================================ 主窗口

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}  ·  鼠标键盘宏自动化")
        self.setWindowIcon(build_app_icon())
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1240, avail.width() - 40), min(820, avail.height() - 56))
        self.setMinimumSize(960, 600)

        self.groups: list[TaskGroup] = []
        self.gi = 0
        self.current = -1
        self.cfg = RunConfig()
        self.profile_name = "默认方案"
        self.runner: ParallelRunner | None = None
        self.recorder: winapi.Recorder | None = None
        self._capture_recorder: winapi.Recorder | None = None
        self._key_capture = False
        self.picker = None
        self.region_picker = None
        self._rec_events: list[tuple[str, tuple, float]] = []
        self._syncing = False
        self._loading = False
        self._cards: list[StepCard] = []
        self._chips: list[QPushButton] = []
        self._titlebar_done = False
        self._log_key = None
        self._really_quit = False
        self.tray: QSystemTrayIcon | None = None
        self.mode = self.cfg.mode if self.cfg.mode in ("simple", "macro", "game") else "macro"
        self.simple_runner = None
        self.game_engine: gamemod.GameEngine | None = None
        self._game_gen = 0
        self.game_hotkeys: winapi.HotkeyWorker | None = None
        self._game_hotkey_vk = 0
        self.game_cfg = gamemod.GameConfig()

        self.bridge = Bridge()
        self.bridge.recorded.connect(self._on_recorded)
        self.bridge.key_captured.connect(self._on_key_captured)
        self.bridge.hotkey.connect(self._on_hotkey)
        self.bridge.game_hotkey.connect(self._on_game_hotkey)
        self.bridge.game_key_captured.connect(self._on_game_key_captured)
        self.bridge.game_toggled.connect(self._on_game_toggled)
        self.bridge.ocr_done.connect(self._on_ocr_done)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save_profile)

        self._build_ui()
        self._bootstrap_data()
        self._rebuild_groups()
        self._select(0 if self.actions else -1)
        self._update_target_card()
        self._update_coord_button()
        self.tg_child.setChecked(self.cfg.use_child)
        self.tg_infinite.setChecked(self.cfg.loops == 0)
        self._apply_theme(self.cfg.theme)

        self.hotkeys = winapi.HotkeyWorker(
            {HK_START: (0, winapi.VK_F6), HK_PICK: (0, winapi.VK_F7),
             HK_STOP: (0, winapi.VK_F8)},
            lambda hid: self.bridge.hotkey.emit(hid),
        )
        self.hotkeys.start()
        self._init_tray()
        QShortcut(QKeySequence("Ctrl+D"), self, activated=self._duplicate_shortcut)

        self._log(f"{APP_NAME} {APP_VER} 就绪 · 方案「{self.profile_name}」", theme.COLORS["accent"])
        if self.hotkeys.failed:
            self._log("部分全局热键被其他程序占用", theme.COLORS["warn"])

    # ------------------------------------------------------------ 数据
    @property
    def actions(self) -> list[Action]:
        if 0 <= self.gi < len(self.groups):
            return self.groups[self.gi].actions
        return []

    @property
    def group(self) -> TaskGroup | None:
        return self.groups[self.gi] if 0 <= self.gi < len(self.groups) else None

    def _bootstrap_data(self) -> None:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        name = "默认方案"
        if STATE_PATH.exists():
            try:
                name = json.loads(STATE_PATH.read_text(encoding="utf-8")).get("profile") or name
            except Exception:
                pass
        path = PROFILE_DIR / f"{_safe_name(name)}.json"
        if not path.exists() and LEGACY_CONFIG.exists():
            try:
                data = json.loads(LEGACY_CONFIG.read_text(encoding="utf-8"))
                raw_acts = data.get("actions")
                if not isinstance(raw_acts, list):
                    raw_acts = []
                acts = [Action.from_dict(d) for d in raw_acts if isinstance(d, dict)]
                cfg = RunConfig()
                raw_cfg = data.get("config")
                if not isinstance(raw_cfg, dict):
                    raw_cfg = {}
                for k, v in raw_cfg.items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, v)
                if cfg.coord_space == "screen":
                    cfg.coord_space = "auto"
                self.cfg = cfg
                self.groups = [TaskGroup(name="任务组 1", actions=acts,
                                         target_hwnd=int(getattr(cfg, "target_hwnd", 0) or 0))]
                self.profile_name = name
                if hasattr(self, "gm_btn"):
                    self._game_load()
                self.save_profile()
                self._log("已把旧版配置迁移为新方案", theme.COLORS["accent"])
                return
            except Exception:
                pass
        if path.exists():
            self.load_profile(name)
        else:
            self.groups = [TaskGroup(name="任务组 1", actions=[])]
            self.profile_name = name
        if not self.groups:
            self.groups = [TaskGroup(name="任务组 1", actions=[])]

    def list_profiles(self) -> list[str]:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        return sorted(p.stem for p in PROFILE_DIR.glob("*.json"))

    def load_profile(self, name: str) -> None:
        path = PROFILE_DIR / f"{_safe_name(name)}.json"
        if not path.exists():
            return
        load_error = None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("方案根节点不是对象")
        except Exception as exc:  # noqa: BLE001
            load_error = exc
            data = {"name": name, "groups": [], "config": {}}
        self._loading = True
        self.profile_name = str(data.get("name") or name)
        raw_groups = data.get("groups")
        if not isinstance(raw_groups, list):
            raw_groups = []
        self.groups = [TaskGroup.from_dict(g) for g in raw_groups if isinstance(g, dict)] or \
                      [TaskGroup(name="任务组 1", actions=[])]
        cfg = RunConfig()
        raw_cfg = data.get("config")
        if not isinstance(raw_cfg, dict):
            raw_cfg = {}
        cfg_ints = {"loops", "loop_interval_ms", "start_delay_ms", "target_hwnd",
                    "scale_ref_w", "scale_ref_h", "jitter_pct", "offset_px"}
        cfg_bools = {"background", "use_child", "follow_cursor", "jitter", "close_to_tray"}
        cfg_strs = {"order", "coord_space", "theme", "mode"}
        for k, v in raw_cfg.items():
            if not hasattr(cfg, k):
                continue
            try:
                if k in cfg_ints:
                    v = int(v)
                elif k in cfg_bools:
                    v = (v.strip().lower() in ("1", "true", "yes", "on")
                         if isinstance(v, str) else bool(v))
                elif k in cfg_strs:
                    v = str(v)
                elif k == "game":
                    v = v if isinstance(v, dict) else {}
            except (TypeError, ValueError):
                continue
            setattr(cfg, k, v)
        cfg.loops = max(0, cfg.loops)
        cfg.loop_interval_ms = max(0, cfg.loop_interval_ms)
        cfg.start_delay_ms = max(0, cfg.start_delay_ms)
        cfg.scale_ref_w = max(0, cfg.scale_ref_w)
        cfg.scale_ref_h = max(0, cfg.scale_ref_h)
        cfg.jitter_pct = max(0, min(100, cfg.jitter_pct))
        cfg.offset_px = max(0, cfg.offset_px)
        # 旧配置的 screen 迁移到万能模式；有绑定窗口时自动记录缩放基准
        if cfg.coord_space == "screen":
            cfg.coord_space = "auto"
        if cfg.coord_space not in ("auto", "screen", "window", "scale"):
            cfg.coord_space = "auto"
        if cfg.coord_space in ("auto", "scale") and self.groups and self.groups[0].target_hwnd:
            cfg.scale_ref_w, cfg.scale_ref_h = winapi.client_rect_size(
                self.groups[0].target_hwnd)
        self.cfg = cfg
        self.gi = 0
        self._loading = False
        self._refresh_profile_combo()
        self._rebuild_groups()
        self._select(0 if self.actions else -1)
        self._update_target_card()
        self.tg_bg.setChecked(self.cfg.background)
        self.tg_child.setChecked(self.cfg.use_child)
        self.tg_infinite.setChecked(self.cfg.loops == 0)
        self._update_coord_button()
        if hasattr(self, "gm_btn"):
            self._game_load()
        self._switch_mode(self.cfg.mode)
        self._apply_theme(self.cfg.theme)
        self._write_state()
        if load_error is not None:
            self._log(f"方案读取失败，已用空方案兜底：{load_error}", theme.COLORS["danger"])
        else:
            self._log(f"已切换到方案「{self.profile_name}」", theme.COLORS["accent"])

    def save_profile(self) -> None:
        self.cfg.mode = self.mode
        try:
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            data = {
                "version": APP_VER,
                "name": self.profile_name,
                "groups": [g.to_dict() for g in self.groups],
                "config": self.cfg.__dict__,
            }
            (PROFILE_DIR / f"{_safe_name(self.profile_name)}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self._write_state()
        except Exception as exc:  # noqa: BLE001
            if hasattr(self, "_log"):
                self._log(f"保存方案失败：{exc}", theme.COLORS["danger"])

    def _write_state(self) -> None:
        try:
            STATE_PATH.write_text(json.dumps({"profile": self.profile_name}, ensure_ascii=False),
                                  encoding="utf-8")
        except Exception:
            pass

    # ================================================================ 布局
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 10, 16, 10)
        outer.setSpacing(9)
        outer.addWidget(self._build_globalbar())

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_macro_page())
        self.stack.addWidget(self._build_simple_page())
        self.stack.addWidget(self._build_game_page())
        outer.addWidget(self.stack, 1)
        self._switch_mode(self.mode, init=True)

    def _build_globalbar(self) -> QWidget:
        card = Card()
        card.setFixedHeight(50)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 6, 12, 6)
        lay.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(build_app_icon().pixmap(28, 28))
        logo.setFixedSize(28, 28)
        lay.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel(f"{APP_NAME} {APP_VER}")
        t.setObjectName("AppTitle")
        titles.addWidget(t)
        s = QLabel("简单连点 · 宏编排 · 游戏鼠标宏")
        s.setObjectName("AppSub")
        titles.addWidget(s)
        lay.addLayout(titles)
        lay.addStretch(1)

        self.seg_mode = Segmented(
            [("simple", "简单模式"), ("macro", "宏模式"), ("game", "游戏模式")], self.mode)
        self.seg_mode.setMinimumWidth(210)
        self.seg_mode.setMaximumWidth(320)
        self.seg_mode.changed.connect(self._switch_mode)
        lay.addWidget(self.seg_mode)
        lay.addSpacing(8)

        self.btn_check = QPushButton("自检")
        self.btn_check.setObjectName("Ghost")
        self.btn_check.setCursor(Qt.PointingHandCursor)
        self.btn_check.setToolTip("检查热键、输入模拟、后台窗口、权限")
        self.btn_check.clicked.connect(self._self_check)
        self.btn_theme = QPushButton("浅色")
        self.btn_theme.setObjectName("Ghost")
        self.btn_theme.setCursor(Qt.PointingHandCursor)
        self.btn_theme.setToolTip("切换深色 / 浅色主题")
        self.btn_theme.clicked.connect(self._toggle_theme)
        self.btn_pin = QPushButton("置顶")
        self.btn_pin.setObjectName("Ghost")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setCursor(Qt.PointingHandCursor)
        self.btn_pin.clicked.connect(self._toggle_pin)
        self.btn_settings_global = QPushButton("设置")
        self.btn_settings_global.setObjectName("Ghost")
        self.btn_settings_global.setCursor(Qt.PointingHandCursor)
        self.btn_settings_global.setToolTip("执行设置：循环、延时、坐标基准、后台子控件")
        self.btn_settings_global.clicked.connect(self._open_settings)
        for b in (self.btn_check, self.btn_theme, self.btn_pin, self.btn_settings_global):
            lay.addWidget(b)
        return card

    def _build_macro_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(9)
        v.addWidget(self._build_topbar())
        body = QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self._build_left(), 0)
        body.addLayout(self._build_right(), 1)
        v.addLayout(body, 1)
        v.addWidget(self._build_footer())
        return page

    def _build_topbar(self) -> QWidget:
        card = Card()
        card.setFixedHeight(56)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 6, 12, 6)
        lay.setSpacing(9)

        self.cb_profile = QComboBox()
        self.cb_profile.setMinimumWidth(150)
        self.cb_profile.setMaximumWidth(200)
        self.cb_profile.setMinimumHeight(34)
        self.cb_profile.currentTextChanged.connect(self._on_profile_changed)
        self.btn_profile = QPushButton("⋯")
        self.btn_profile.setObjectName("Mini")
        self.btn_profile.setFixedWidth(30)
        self.btn_profile.setCursor(Qt.PointingHandCursor)
        self.btn_profile.clicked.connect(self._profile_menu)
        lay.addWidget(self.cb_profile)
        lay.addWidget(self.btn_profile)

        self.target_card = Card(object_name="Inner")
        self.target_card.setFixedHeight(44)
        self.target_card.setMinimumWidth(250)
        tc = QHBoxLayout(self.target_card)
        tc.setContentsMargins(12, 4, 6, 4)
        tc.setSpacing(8)
        win_box = QVBoxLayout()
        win_box.setSpacing(0)
        self.lbl_win_title = QLabel("未选择目标窗口")
        self.lbl_win_title.setObjectName("WinTitle")
        self.lbl_win_sub = QLabel("当前任务组未绑定窗口")
        self.lbl_win_sub.setObjectName("WinSub")
        win_box.addWidget(self.lbl_win_title)
        win_box.addWidget(self.lbl_win_sub)
        self.btn_pick_win = QPushButton("选择窗口")
        self.btn_pick_win.setObjectName("Mini")
        self.btn_pick_win.setCursor(Qt.PointingHandCursor)
        self.btn_pick_win.clicked.connect(self._start_pick_window)
        self.btn_coord = QPushButton("屏幕坐标")
        self.btn_coord.setObjectName("Mini")
        self.btn_coord.setCursor(Qt.PointingHandCursor)
        self.btn_coord.setToolTip("切换坐标基准：屏幕绝对 / 窗口客户区（窗口移动、遮挡、屏幕外都能点）")
        self.btn_coord.clicked.connect(self._toggle_coord_space)
        tc.addLayout(win_box, 1)
        tc.addWidget(self.btn_coord)
        tc.addWidget(self.btn_pick_win)
        lay.addWidget(self.target_card, 1)

        self.tg_bg = ToggleSwitch(False)
        self.tg_bg.toggled.connect(self._on_bg_toggled)
        bg_box = QHBoxLayout()
        bg_box.setSpacing(7)
        bg_box.addWidget(self.tg_bg)
        bg_lab = QLabel("后台")
        bg_lab.setObjectName("Muted")
        bg_box.addWidget(bg_lab)
        lay.addLayout(bg_box)

        self.tg_child = ToggleSwitch(self.cfg.use_child)
        self.tg_child.setToolTip("后台点击是否投给子控件。标准输入框开；游戏/自绘界面点击无效时关掉试")
        self.tg_child.toggled.connect(self._on_child_toggled)
        child_box = QHBoxLayout()
        child_box.setSpacing(6)
        child_box.addWidget(self.tg_child)
        child_lab = QLabel("子控件")
        child_lab.setObjectName("Muted")
        child_box.addWidget(child_lab)
        lay.addLayout(child_box)

        b = QPushButton("设置")
        b.setObjectName("Ghost")
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip("执行顺序、循环、抖动等")
        b.clicked.connect(self._open_settings)
        lay.addWidget(b)
        return card

    def _build_left(self) -> QWidget:
        card = Card()
        card.setMinimumWidth(272)
        card.setMaximumWidth(352)
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(13, 11, 13, 13)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.group_scroll = QScrollArea()
        self.group_scroll.setWidgetResizable(True)
        self.group_scroll.setFixedHeight(38)
        self.group_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.group_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.group_scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        self.chips_box = QHBoxLayout(holder)
        self.chips_box.setContentsMargins(0, 0, 0, 0)
        self.chips_box.setSpacing(4)
        self.chips_box.addStretch(1)
        self.group_scroll.setWidget(holder)
        bar.addWidget(self.group_scroll, 1)
        self.btn_add_group = QPushButton("＋")
        self.btn_add_group.setObjectName("Mini")
        self.btn_add_group.setFixedWidth(30)
        self.btn_add_group.setToolTip("新建任务组（可与其他组并行）")
        self.btn_add_group.setCursor(Qt.PointingHandCursor)
        self.btn_add_group.clicked.connect(self._add_group)
        bar.addWidget(self.btn_add_group)
        lay.addLayout(bar)

        head = QHBoxLayout()
        title = QLabel("动作序列")
        title.setObjectName("SectionTitle")
        self.badge_count = QLabel("0 步")
        self.badge_count.setObjectName("Badge")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.badge_count)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        holder2 = QWidget()
        self.cards_box = QVBoxLayout(holder2)
        self.cards_box.setContentsMargins(0, 0, 4, 0)
        self.cards_box.setSpacing(6)
        self.cards_box.addStretch(1)
        self.scroll.setWidget(holder2)
        lay.addWidget(self.scroll, 1)

        self.empty_hint = QLabel("还没有动作\n点「添加动作」或按 F7 在鼠标位置加点")
        self.empty_hint.setObjectName("Hint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)

        r1 = QHBoxLayout()
        r1.setSpacing(7)
        self.btn_add = QPushButton("＋ 添加动作")
        self.btn_add.setMinimumHeight(34)
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self._show_add_menu)
        self.btn_rec = QPushButton("● 录制")
        self.btn_rec.setMinimumHeight(34)
        self.btn_rec.setCursor(Qt.PointingHandCursor)
        self.btn_rec.setCheckable(True)
        self.btn_rec.clicked.connect(self._toggle_record)
        r1.addWidget(self.btn_add, 1)
        r1.addWidget(self.btn_rec)

        r2 = QHBoxLayout()
        r2.setSpacing(7)
        self.btn_up = QPushButton("↑")
        self.btn_down = QPushButton("↓")
        self.btn_clear = QPushButton("清空")
        for b in (self.btn_up, self.btn_down, self.btn_clear):
            b.setObjectName("Ghost")
            b.setMinimumHeight(28)
            b.setCursor(Qt.PointingHandCursor)
        self.btn_up.setToolTip("上移选中动作")
        self.btn_down.setToolTip("下移选中动作")
        self.btn_up.clicked.connect(lambda: self._move_current(-1))
        self.btn_down.clicked.connect(lambda: self._move_current(1))
        self.btn_clear.clicked.connect(self._clear_actions)
        r2.addWidget(self.btn_up)
        r2.addWidget(self.btn_down)
        r2.addWidget(self.btn_clear, 1)

        lay.addLayout(r1)
        lay.addLayout(r2)
        return card

    def _build_right(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        inspector = self._build_inspector()
        insp_scroll = QScrollArea()
        insp_scroll.setWidgetResizable(True)
        insp_scroll.setFrameShape(QFrame.NoFrame)
        insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        insp_scroll.setWidget(inspector)
        self.insp_scroll = insp_scroll
        col.addWidget(insp_scroll, 3)
        col.addWidget(self._build_log(), 1)
        return col

    def _build_inspector(self) -> QWidget:
        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 11, 16, 11)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(9)
        self.lbl_type = QLabel("动作属性")
        self.lbl_type.setObjectName("TypeChip")
        self.lbl_step = QLabel("")
        self.lbl_step.setObjectName("Muted")
        head.addWidget(self.lbl_type)
        head.addWidget(self.lbl_step)
        head.addStretch(1)
        self.btn_cond_jump = QPushButton("条件")
        self.btn_cond_jump.setObjectName("Mini")
        self.btn_cond_jump.setCursor(Qt.PointingHandCursor)
        self.btn_cond_jump.setToolTip("跳到条件设置")
        self.btn_cond_jump.clicked.connect(self._jump_to_condition)
        self.btn_test = QPushButton("试一次")
        self.btn_test.setObjectName("Mini")
        self.btn_test.setCursor(Qt.PointingHandCursor)
        self.btn_test.clicked.connect(self._test_action)
        self.btn_del = QPushButton("删除")
        self.btn_del.setObjectName("Mini")
        self.btn_del.setCursor(Qt.PointingHandCursor)
        self.btn_del.clicked.connect(self._delete_current)
        head.addWidget(self.btn_cond_jump)
        head.addWidget(self.btn_test)
        head.addWidget(self.btn_del)
        lay.addLayout(head)

        self.pages = DynamicStack()
        self.pages.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.pages.addWidget(self._page_click())
        self.pages.addWidget(self._page_key())
        self.pages.addWidget(self._page_text())
        self.pages.addWidget(self._page_delay())
        self.pages.addWidget(self._page_move())
        self.pages.addWidget(self._page_wheel())
        self.pages.addWidget(self._page_drag())
        self.pages.addWidget(self._page_loop())
        self.pages.addWidget(self._page_if())
        self.pages.addWidget(self._page_empty())
        lay.addWidget(self.pages)

        lay.addWidget(Divider())
        lay.addWidget(self._build_condition_panel())
        lay.addWidget(Divider())

        common = QHBoxLayout()
        common.setSpacing(10)
        self.ed_after = Spin(0, 3600000, " ms")
        self.ed_after.setToolTip("这一步全部做完后，等多久再执行下一步")
        self.ed_note = QLineEdit()
        self.ed_note.setPlaceholderText("备注名（显示在左侧列表）")
        self.ed_note.setMinimumHeight(34)
        self.tg_enabled = ToggleSwitch(True)
        common.addWidget(make_field("完成后等待", self.ed_after), 0)
        common.addWidget(make_field("备注", self.ed_note), 1)
        en_box = QVBoxLayout()
        en_box.setSpacing(5)
        en_lab = QLabel("参与执行")
        en_lab.setObjectName("FieldLabel")
        en_box.addWidget(en_lab)
        en_box.addWidget(self.tg_enabled)
        common.addLayout(en_box)
        lay.addLayout(common)

        self.ed_after.valueChanged.connect(self._commit_action)
        self.ed_note.textEdited.connect(self._commit_action)
        self.tg_enabled.toggled.connect(self._commit_action)
        return card

    def _build_condition_panel(self) -> QWidget:
        """条件面板：按「检测方式 → 内容 → 区域 → 命中后」四步纵向排列。"""
        box = Card()
        self.cond_box = box
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("条件触发")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.lbl_cond_result = QLabel("尚未测试")
        self.lbl_cond_result.setObjectName("Hint")
        self.lbl_cond_result.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.btn_cond_test = QPushButton("测试条件")
        self.btn_cond_test.setObjectName("Mini")
        self.btn_cond_test.setCursor(Qt.PointingHandCursor)
        self.btn_cond_test.setToolTip("按当前设置立即判断一次")
        self.btn_cond_test.clicked.connect(self._test_condition)
        self.btn_cond_clear = QPushButton("清除")
        self.btn_cond_clear.setObjectName("Mini")
        self.btn_cond_clear.setCursor(Qt.PointingHandCursor)
        self.btn_cond_clear.setToolTip("恢复为无条件")
        self.btn_cond_clear.clicked.connect(self._clear_condition)
        head.addWidget(self.lbl_cond_result)
        head.addWidget(self.btn_cond_test)
        head.addWidget(self.btn_cond_clear)
        lay.addLayout(head)

        self.lbl_cond_summary = QLabel("每次都执行，不做判断")
        self.lbl_cond_summary.setObjectName("Hint")
        self.lbl_cond_summary.setWordWrap(True)
        lay.addWidget(self.lbl_cond_summary)

        kind_row = QHBoxLayout()
        kind_lab = QLabel("① 检测方式")
        kind_lab.setObjectName("FieldLabel")
        kind_row.addWidget(kind_lab)
        self.cb_cond = Segmented([
            ("none", "无条件"), ("color", "找色"), ("image", "找图"),
            ("ocr", "找字"), ("window", "窗口"), ("wstate", "状态"),
        ], "none", columns=3)
        tips = [
            "直接执行，不判断",
            "最快。在区域内找指定颜色，适合固定图标/血条/按钮",
            "最快。用截图模板匹配，固定画面最准",
            "最慢。识别任意文字，适合动态数字/中文提示",
            "判断绑定窗口的标题是否包含指定文字",
            "判断窗口是正常、最大化还是最小化",
        ]
        for btn, tip in zip(self.cb_cond.findChildren(QPushButton), tips):
            btn.setToolTip(tip)
        kind_row.addWidget(self.cb_cond, 1)
        lay.addLayout(kind_row)

        self.cond_stack = DynamicStack()
        lay.addWidget(self.cond_stack)

        def new_page(hint_text: str) -> QVBoxLayout:
            w = QWidget()
            l = QVBoxLayout(w)
            l.setContentsMargins(0, 0, 0, 0)
            l.setSpacing(6)
            hint = QLabel(hint_text)
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            l.addWidget(hint)
            self.cond_stack.addWidget(w)
            return l

        # 0 无条件
        new_page("不检查任何条件，每次都会执行本动作。")

        # 1 找色
        l1 = new_page("先框选判定区域，再用「取色」吸取目标颜色。容差越大越容易命中，0 最严格。")
        row = QHBoxLayout()
        b2 = QPushButton("取色")
        b2.setObjectName("Mini")
        b2.setCursor(Qt.PointingHandCursor)
        b2.setToolTip("2.5 秒后读取鼠标位置的颜色，并把判定区域设为该点")
        b2.clicked.connect(self._pick_cond_color)
        self.sw_color = QLabel()
        self.sw_color.setFixedSize(30, 30)
        self.sw_color.setCursor(Qt.PointingHandCursor)
        self.sw_color.setToolTip("点击直接选颜色")
        self.sw_color.mousePressEvent = lambda e: self._pick_swatch(self.sw_color)
        self.cd_tol = Spin(0, 120)
        self.cd_tol.setMinimumWidth(64)
        self.cd_tol.setMaximumWidth(110)
        self.cd_tol.setToolTip("0 最严格；颜色受光照/抗锯齿影响时调大")
        row.addWidget(b2)
        row.addWidget(self.sw_color)
        row.addWidget(make_field("容差", self.cd_tol))
        row.addStretch(1)
        l1.addLayout(row)

        # 2 找图
        l2 = QVBoxLayout()
        w2 = QWidget()
        w2.setLayout(l2)
        h2 = QLabel("截图一小块固定图标作为模板，再框选搜索范围。范围越小越快。")
        h2.setObjectName("Hint")
        h2.setWordWrap(True)
        l2.addWidget(h2)
        r21 = QHBoxLayout()
        b_tpl = QPushButton("截图模板")
        b_tpl.setObjectName("Mini")
        b_tpl.setCursor(Qt.PointingHandCursor)
        b_tpl.clicked.connect(lambda: self._start_region_pick("template"))
        b_file = QPushButton("选图片")
        b_file.setObjectName("Mini")
        b_file.setCursor(Qt.PointingHandCursor)
        b_file.clicked.connect(self._pick_template_file)
        self.lbl_tpl = QLabel("未选模板")
        self.lbl_tpl.setObjectName("Hint")
        r21.addWidget(b_tpl)
        r21.addWidget(b_file)
        r21.addWidget(self.lbl_tpl, 1)
        l2.addLayout(r21)
        r22 = QHBoxLayout()
        self.cd_thresh = Spin(50, 99, " %")
        self.cd_thresh.setMinimumWidth(74)
        self.cd_thresh.setMaximumWidth(120)
        self.cd_thresh.setToolTip("相似度阈值，越高越严格")
        r22.addWidget(make_field("匹配阈值", self.cd_thresh, "固定图标建议 80~90%"))
        r22.addStretch(1)
        l2.addLayout(r22)
        self.cond_stack.addWidget(w2)

        # 3 OCR 找字
        w3 = QWidget()
        l3 = QVBoxLayout(w3)
        h3 = QLabel("识别屏幕上任意字体。比找图慢，但不用提前截图模板。")
        h3.setObjectName("Hint")
        h3.setWordWrap(True)
        l3.addWidget(h3)
        r31 = QHBoxLayout()
        self.cd_text = QLineEdit()
        self.cd_text.setPlaceholderText("要找的文字，例如：开始")
        self.cd_text.setMinimumHeight(32)
        self.cd_match = QComboBox()
        for label, key in (("包含", "contains"), ("等于", "exact"), ("正则", "regex")):
            self.cd_match.addItem(label, key)
        self.cd_match.setMinimumWidth(64)
        self.cd_match.setMaximumWidth(86)
        self.cd_match.setMinimumHeight(32)
        r31.addWidget(make_field("目标文字", self.cd_text), 1)
        r31.addWidget(make_field("匹配", self.cd_match))
        l3.addLayout(r31)
        r32 = QHBoxLayout()
        self.cd_ocr_conf = Spin(30, 99, " %")
        self.cd_ocr_conf.setValue(60)
        self.cd_ocr_conf.setMinimumWidth(74)
        self.cd_ocr_conf.setMaximumWidth(120)
        b_warm = QPushButton("预热 OCR")
        b_warm.setObjectName("Mini")
        b_warm.setCursor(Qt.PointingHandCursor)
        b_warm.setToolTip("首次加载模型约 1~2 秒，点这里提前加载")
        b_warm.clicked.connect(self._ocr_prewarm)
        r32.addWidget(make_field("置信度", self.cd_ocr_conf, "识别不清时调低"))
        r32.addWidget(b_warm)
        r32.addStretch(1)
        l3.addLayout(r32)
        self.cond_stack.addWidget(w3)

        # 4 窗口标题
        w4 = QWidget()
        l4 = QVBoxLayout(w4)
        h4 = QLabel("检查已绑定窗口的标题是否包含指定文字。")
        h4.setObjectName("Hint")
        h4.setWordWrap(True)
        l4.addWidget(h4)
        self.cd_title = QLineEdit()
        self.cd_title.setPlaceholderText("例如：Roblox")
        self.cd_title.setMinimumHeight(32)
        l4.addWidget(make_field("标题包含", self.cd_title))
        self.cond_stack.addWidget(w4)

        # 5 窗口状态
        w5 = QWidget()
        l5 = QVBoxLayout(w5)
        h5 = QLabel("检查窗口是正常 / 最大化 / 最小化。留空表示正常或最大化都算成立。")
        h5.setObjectName("Hint")
        h5.setWordWrap(True)
        l5.addWidget(h5)
        self.cd_state = QLineEdit()
        self.cd_state.setPlaceholderText("正常 / 最大化 / 最小化（可留空）")
        self.cd_state.setMinimumHeight(32)
        l5.addWidget(make_field("状态包含", self.cd_state))
        self.cond_stack.addWidget(w5)

        self.cond_stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        for i in range(self.cond_stack.count()):
            self.cond_stack.widget(i).setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        # 判定区域：颜色 / 图片 / 文字共用
        area = QHBoxLayout()
        area.setSpacing(8)
        al = QLabel("② 判定区域")
        al.setObjectName("FieldLabel")
        self.btn_cond_area = QPushButton("框选区域")
        self.btn_cond_area.setObjectName("Mini")
        self.btn_cond_area.setCursor(Qt.PointingHandCursor)
        self.btn_cond_area.clicked.connect(self._pick_condition_area)
        self.btn_cond_area_full = QPushButton("全屏")
        self.btn_cond_area_full.setObjectName("Mini")
        self.btn_cond_area_full.setCursor(Qt.PointingHandCursor)
        self.btn_cond_area_full.clicked.connect(self._clear_condition_area)
        self.lbl_cond_area = QLabel("全屏")
        self.lbl_cond_area.setObjectName("Badge")
        self.lbl_cond_area.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        area.addWidget(al)
        area.addWidget(self.btn_cond_area)
        area.addWidget(self.btn_cond_area_full)
        area.addWidget(self.lbl_cond_area, 1)
        lay.addLayout(area)

        # 命中点与失败处理
        self.cond_fail = Segmented([("skip", "跳过"), ("stop", "停止")], "skip")
        self.cond_fail.setMinimumWidth(112)
        self.cond_fail.setMaximumWidth(160)
        self.tg_hit = ToggleSwitch(False)
        self.tg_hit.setToolTip("找色/找图/OCR 命中后，动作点击命中位置而不是固定坐标")
        self.hit_dx = Spin(-500, 500)
        self.hit_dx.setMinimumWidth(56)
        self.hit_dx.setMaximumWidth(88)
        self.hit_dx.setToolTip("命中点 X 偏移")
        self.hit_dy = Spin(-500, 500)
        self.hit_dy.setMinimumWidth(56)
        self.hit_dy.setMaximumWidth(88)
        self.hit_dy.setToolTip("命中点 Y 偏移")
        bottom1 = QHBoxLayout()
        bottom1.setSpacing(8)
        bl = QLabel("③ 命中之后")
        bl.setObjectName("FieldLabel")
        bottom1.addWidget(bl)
        bottom1.addWidget(QLabel("点命中处"))
        bottom1.addWidget(self.tg_hit)
        bottom1.addWidget(self.hit_dx)
        bottom1.addWidget(self.hit_dy)
        bottom1.addStretch(1)
        lay.addLayout(bottom1)

        bottom2 = QHBoxLayout()
        bottom2.setSpacing(8)
        fail_lab = QLabel("不满足时")
        fail_lab.setObjectName("FieldLabel")
        bottom2.addWidget(fail_lab)
        bottom2.addWidget(self.cond_fail)
        fail_hint = QLabel("跳过 = 继续下一步；停止 = 结束整条任务")
        fail_hint.setObjectName("Hint")
        bottom2.addWidget(fail_hint, 1)
        lay.addLayout(bottom2)

        self.cb_cond.changed.connect(self._on_cond_kind)
        for w in (self.cd_tol, self.cd_thresh, self.cd_ocr_conf):
            w.valueChanged.connect(self._commit_action)
        for w in (self.cd_text, self.cd_title, self.cd_state):
            w.textEdited.connect(self._commit_action)
        self.cd_match.currentIndexChanged.connect(lambda _: self._commit_action())
        self.cond_fail.changed.connect(lambda _: self._commit_action())
        self.tg_hit.toggled.connect(lambda _: self._commit_action())
        for w in (self.hit_dx, self.hit_dy):
            w.valueChanged.connect(lambda _: self._commit_action())
        return box

    def _page_empty(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignCenter)
        icon = QLabel("◎")
        icon.setAlignment(Qt.AlignCenter)
        f = QFont()
        f.setPointSize(30)
        icon.setFont(f)
        icon.setStyleSheet(f"color:{theme.CURRENT['stroke2']};")
        text = QLabel("在左侧选择一个动作，或添加新动作")
        text.setObjectName("Muted")
        text.setAlignment(Qt.AlignCenter)
        lay.addWidget(icon)
        lay.addWidget(text)
        return page

    def _page_click(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.c_x = Spin(-32768, 32768)
        self.c_y = Spin(-32768, 32768)
        coord = QHBoxLayout()
        coord.setContentsMargins(0, 0, 0, 0)
        coord.setSpacing(8)
        coord.addWidget(self.c_x, 1)
        coord.addWidget(self.c_y, 1)
        coord_box = QWidget()
        coord_box.setLayout(coord)
        btn_pick = QPushButton("点屏拾取")
        btn_pick.setMinimumHeight(34)
        btn_pick.setCursor(Qt.PointingHandCursor)
        btn_pick.setToolTip("打开全屏点选，点一下立即取坐标（也可按 F7）")
        btn_pick.clicked.connect(lambda: self._pick_delayed(self._set_click_xy))
        coord.addWidget(btn_pick)
        row1.addWidget(make_field("点击坐标  X / Y", coord_box), 1)
        lay.addLayout(row1)

        self.c_btn = Segmented(
            [("left", "左键"), ("right", "右键"), ("middle", "中键"),
             ("x1", "侧键 1"), ("x2", "侧键 2")], "left")
        self.c_btn.changed.connect(lambda _: self._commit_action())
        lay.addWidget(make_field("鼠标按键", self.c_btn))

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.c_count = Spin(1, 999999)
        self.c_interval = Spin(1, 600000, " ms")
        self.c_hold = Spin(0, 10000, " ms")
        row2.addWidget(make_field("连点次数", self.c_count), 1)
        row2.addWidget(make_field("点击间隔", self.c_interval), 1)
        row2.addWidget(make_field("按下时长", self.c_hold), 1)
        lay.addLayout(row2)
        lay.addStretch(1)

        for w in (self.c_x, self.c_y, self.c_count, self.c_interval, self.c_hold):
            w.valueChanged.connect(self._commit_action)
        return page

    def _page_key(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.k_keys = QLineEdit()
        self.k_keys.setMinimumHeight(34)
        self.k_keys.setPlaceholderText("例如：ctrl+shift+a、f5、enter；多段用逗号隔开：ctrl+a, ctrl+c")
        self.k_keys.setToolTip(
            "支持的写法：\n"
            "· 单键：a、5、f5、enter、tab、esc、space、方向键、delete、home、end 等\n"
            "· 组合：ctrl+shift+a、win+r、alt+f4\n"
            "· 多段：用英文逗号分隔，会依次执行，如 ctrl+a, ctrl+c, enter")
        self.k_keys.textEdited.connect(self._commit_action)
        btn_rec = QPushButton("录制按键")
        btn_rec.setMinimumHeight(34)
        btn_rec.setCursor(Qt.PointingHandCursor)
        btn_rec.clicked.connect(self._toggle_key_capture)
        row1.addWidget(make_field("按键组合（+ 连接）", self.k_keys), 1)
        row1.addWidget(btn_rec, 0)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.k_repeat = Spin(1, 99999)
        self.k_hold = Spin(0, 10000, " ms")
        self.k_interval = Spin(1, 600000, " ms")
        row2.addWidget(make_field("重复次数", self.k_repeat), 1)
        row2.addWidget(make_field("按住时长", self.k_hold), 1)
        row2.addWidget(make_field("间隔", self.k_interval), 1)
        lay.addLayout(row2)

        self.k_mode = Segmented(
            [("press", "按下并松开"), ("down", "仅按下"), ("up", "仅松开")], "press")
        self.k_mode.changed.connect(lambda _: self._commit_action())
        lay.addWidget(make_field("按键模式（仅按下 / 仅松开可做长按）", self.k_mode))
        lay.addStretch(1)

        for w in (self.k_repeat, self.k_hold, self.k_interval):
            w.valueChanged.connect(self._commit_action)
        return page

    def _page_text(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        self.t_text = QPlainTextEdit()
        self.t_text.setPlaceholderText("要输入的文本，支持中文与换行")
        self.t_text.setMinimumHeight(84)
        self.t_text.textChanged.connect(self._commit_action)
        self.t_interval = Spin(0, 5000, " ms")
        self.t_interval.setMaximumWidth(160)
        self.t_interval.valueChanged.connect(self._commit_action)
        lay.addWidget(make_field("文本内容", self.t_text), 1)
        lay.addWidget(make_field("每个字符间隔", self.t_interval), 0)
        return page

    def _page_delay(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        self.d_wait = Spin(0, 3600000, " ms")
        self.d_wait.setMaximumWidth(200)
        self.d_wait.valueChanged.connect(self._commit_action)
        lay.addWidget(make_field("等待时长", self.d_wait), 0)
        quick = QHBoxLayout()
        quick.setSpacing(8)
        for ms, text in ((500, "0.5 秒"), (1000, "1 秒"), (2000, "2 秒"), (5000, "5 秒"), (10000, "10 秒")):
            b = QPushButton(text)
            b.setObjectName("Mini")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=ms: self.d_wait.setValue(v))
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)
        lay.addStretch(1)
        return page

    def _page_move(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.m_x = Spin(-32768, 32768)
        self.m_y = Spin(-32768, 32768)
        coord = QHBoxLayout()
        coord.setContentsMargins(0, 0, 0, 0)
        coord.setSpacing(8)
        coord.addWidget(self.m_x, 1)
        coord.addWidget(self.m_y, 1)
        coord_box = QWidget()
        coord_box.setLayout(coord)
        btn_pick = QPushButton("点屏拾取")
        btn_pick.setMinimumHeight(34)
        btn_pick.setCursor(Qt.PointingHandCursor)
        btn_pick.setToolTip("打开全屏点选，点一下立即取坐标（也可按 F7）")
        btn_pick.clicked.connect(lambda: self._pick_delayed(self._set_move_xy))
        coord.addWidget(btn_pick)
        row.addWidget(make_field("移动到  X / Y", coord_box), 3)
        smooth_box = QHBoxLayout()
        smooth_box.setContentsMargins(0, 0, 0, 0)
        smooth_box.setSpacing(7)
        self.m_smooth = ToggleSwitch(False)
        smooth_box.addWidget(self.m_smooth)
        smooth_lab = QLabel("平滑移动")
        smooth_lab.setObjectName("Muted")
        smooth_box.addWidget(smooth_lab)
        wrap = QWidget()
        wrap.setLayout(smooth_box)
        row.addWidget(make_field("移动方式", wrap), 2)
        lay.addLayout(row)
        lay.addStretch(1)
        for w in (self.m_x, self.m_y):
            w.valueChanged.connect(self._commit_action)
        self.m_smooth.toggled.connect(self._commit_action)
        return page

    def _page_wheel(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        self.w_x = Spin(-32768, 32768)
        self.w_y = Spin(-32768, 32768)
        self.w_x.valueChanged.connect(self._commit_action)
        self.w_y.valueChanged.connect(self._commit_action)
        crow = QHBoxLayout()
        crow.setSpacing(8)
        crow.addWidget(make_field("坐标 X", self.w_x), 1)
        crow.addWidget(make_field("坐标 Y", self.w_y), 1)
        wb = QPushButton("点屏拾取")
        wb.setMinimumHeight(34)
        wb.setCursor(Qt.PointingHandCursor)
        wb.clicked.connect(lambda: self._pick_delayed(self._set_wheel_xy))
        crow.addWidget(wb)
        lay.addLayout(crow)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.w_dir = Segmented([("down", "向下滚"), ("up", "向上滚")], "down")
        self.w_dir.changed.connect(lambda _: self._commit_action())
        self.w_amount = Spin(1, 100)
        self.w_amount.valueChanged.connect(self._commit_action)
        row.addWidget(make_field("滚动方向", self.w_dir), 2)
        row.addWidget(make_field("滚动格数", self.w_amount), 1)
        lay.addLayout(row)
        lay.addStretch(1)
        return page

    def _page_drag(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.g_x = Spin(-32768, 32768)
        self.g_y = Spin(-32768, 32768)
        c1 = QHBoxLayout()
        c1.setContentsMargins(0, 0, 0, 0)
        c1.setSpacing(8)
        c1.addWidget(self.g_x, 1)
        c1.addWidget(self.g_y, 1)
        b1 = QWidget()
        b1.setLayout(c1)
        p1 = QPushButton("点屏拾取")
        p1.setMinimumHeight(34)
        p1.setCursor(Qt.PointingHandCursor)
        p1.setToolTip("点一下屏幕取起点坐标")
        p1.clicked.connect(lambda: self._pick_delayed(self._set_drag_start))
        c1.addWidget(p1)
        row1.addWidget(make_field("起点  X / Y", b1), 1)
        lay.addLayout(row1)

        row_end = QHBoxLayout()
        row_end.setSpacing(10)
        self.g_x2 = Spin(-32768, 32768)
        self.g_y2 = Spin(-32768, 32768)
        c2 = QHBoxLayout()
        c2.setContentsMargins(0, 0, 0, 0)
        c2.setSpacing(8)
        c2.addWidget(self.g_x2, 1)
        c2.addWidget(self.g_y2, 1)
        b2 = QWidget()
        b2.setLayout(c2)
        p2 = QPushButton("点屏拾取")
        p2.setMinimumHeight(34)
        p2.setCursor(Qt.PointingHandCursor)
        p2.setToolTip("点一下屏幕取终点坐标")
        p2.clicked.connect(lambda: self._pick_delayed(self._set_drag_end))
        c2.addWidget(p2)
        row_end.addWidget(make_field("终点  X / Y", b2), 1)
        lay.addLayout(row_end)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.g_ms = Spin(0, 60000, " ms")
        self.g_btn = Segmented([("left", "左键"), ("right", "右键")], "left")
        self.g_btn.changed.connect(lambda _: self._commit_action())
        row2.addWidget(make_field("拖拽时长", self.g_ms), 1)
        row2.addWidget(make_field("按键", self.g_btn), 1)
        lay.addLayout(row2)
        lay.addStretch(1)
        for w in (self.g_x, self.g_y, self.g_x2, self.g_y2, self.g_ms):
            w.valueChanged.connect(self._commit_action)
        return page

    def _page_loop(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.l_count = Spin(1, 999999)
        self.l_count.setValue(3)
        self.l_interval = Spin(0, 600000, " ms")
        row.addWidget(make_field("重复次数", self.l_count), 1)
        row.addWidget(make_field("每轮间隔", self.l_interval), 1)
        row.addStretch(1)
        lay.addLayout(row)
        tip = QLabel("把要重复的动作拖到这张卡片上（拖到卡片中间），就会放进这个循环块里。")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        self.l_count.valueChanged.connect(self._commit_action)
        self.l_interval.valueChanged.connect(self._commit_action)
        return page

    def _page_if(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(9)
        self.if_info = QLabel("")
        self.if_info.setObjectName("Hint")
        self.if_info.setWordWrap(True)
        lay.addWidget(self.if_info)
        tip = QLabel("条件在下方「条件」里设置；成立时执行块内动作，不成立按「不满足时」处理。"
                     "把动作拖到这张卡片中间即可放进块里。")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        return page

    def _build_log(self) -> QWidget:
        card = Card()
        card.setMinimumHeight(92)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 9, 14, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("运行日志")
        title.setObjectName("SectionTitle")
        btn_clear = QPushButton("清空")
        btn_clear.setObjectName("Mini")
        btn_clear.setCursor(Qt.PointingHandCursor)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(btn_clear)
        lay.addLayout(head)
        self.log_view = QTextEdit()
        self.log_view.setObjectName("Log")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(50)
        self.log_view.document().setMaximumBlockCount(500)
        self.log_view.setFont(QFont("Microsoft YaHei UI", 9))
        btn_clear.clicked.connect(self.log_view.clear)
        lay.addWidget(self.log_view, 1)
        return card

    def _log(self, text: str, color: str = "#8B94A8") -> None:
        import time as _t
        ts = _t.strftime("%H:%M:%S")
        self.log_view.append(
            f'<span style="color:#4E5768">{ts}</span>&nbsp;&nbsp;'
            f'<span style="color:{color}">{html.escape(text)}</span>')

    def _build_footer(self) -> QWidget:
        card = Card()
        card.setFixedHeight(72)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(18, 8, 14, 8)
        lay.setSpacing(12)

        self.dot = StatusDot()
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("Muted")
        lay.addWidget(self.dot)
        lay.addWidget(self.lbl_status)
        lay.addSpacing(6)

        for caption in ("已执行", "轮次", "当前"):
            box, value = make_stat(caption)
            lay.addWidget(box)
            lay.addSpacing(14)
            if caption == "已执行":
                self.lbl_steps = value
            elif caption == "轮次":
                self.lbl_loop = value
            else:
                self.lbl_now = value
                value.setText("—")
        self.lbl_now.setMinimumWidth(150)
        self.lbl_now.setMaximumWidth(360)
        self.lbl_est = QLabel("")
        self.lbl_est.setObjectName("Hint")
        self.lbl_est.setMinimumWidth(130)
        lay.addWidget(self.lbl_est)

        lay.addStretch(1)
        self.tg_infinite = ToggleSwitch(self.cfg.loops == 0)
        self.tg_infinite.setToolTip("开启后整体无限循环，直到按 F6/F8 停止")
        self.tg_infinite.toggled.connect(self._on_infinite_toggled)
        inf_lab = QLabel("无限循环")
        inf_lab.setObjectName("Muted")
        lay.addWidget(inf_lab)
        lay.addWidget(self.tg_infinite)
        lay.addSpacing(10)
        self.btn_start = QPushButton("▶  开始 (F6)")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.setMinimumWidth(190)
        self.btn_start.clicked.connect(self._toggle_run)
        lay.addWidget(self.btn_start)
        return card

    # ================================================================ 任务组
    def _rebuild_groups(self) -> None:
        for c in self._chips:
            c.setParent(None)
            c.deleteLater()
        self._chips.clear()
        while self.chips_box.count():
            item = self.chips_box.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
                item.widget().deleteLater()
        if self.groups:
            self.gi = min(max(0, self.gi), len(self.groups) - 1)
        else:
            self.gi = 0
        for i, g in enumerate(self.groups):
            label = g.name[:9] + ("（停）" if not g.enabled else "")
            b = QPushButton(label)
            b.setObjectName("GroupChip")
            b.setCheckable(True)
            b.setChecked(i == self.gi)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{g.name} · {len(g.actions)} 个动作")
            b.clicked.connect(lambda _=False, idx=i: self._select_group(idx))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(
                lambda pos, idx=i, w=b: self._group_menu(idx, w.mapToGlobal(pos)))
            self.chips_box.addWidget(b)
            self._chips.append(b)
        self.chips_box.addStretch(1)
        self._rebuild_cards()

    def _select_group(self, idx: int) -> None:
        if not (0 <= idx < len(self.groups)) or idx == self.gi:
            return
        self.gi = idx
        for i, c in enumerate(self._chips):
            c.setChecked(i == idx)
        self._rebuild_cards()
        self._select(0 if self.actions else -1)
        self._update_target_card()
        if self.cfg.coord_space in ("auto", "scale") and self.groups[idx].target_hwnd:
            self.cfg.scale_ref_w, self.cfg.scale_ref_h = winapi.client_rect_size(
                self.groups[idx].target_hwnd)
        self._log(f"切换到「{self.groups[idx].name}」", theme.COLORS["muted"])

    def _group_menu(self, idx: int, pos) -> None:
        if not (0 <= idx < len(self.groups)):
            return
        g = self.groups[idx]
        menu = QMenu(self)
        menu.addAction("重命名", lambda: self._rename_group(idx))
        menu.addAction("复制任务组", lambda: self._duplicate_group(idx))
        menu.addAction("绑定窗口…", lambda: self._bind_group_window(idx))
        menu.addAction("取消绑定", lambda: self._unbind_group(idx))
        menu.addAction("禁用" if g.enabled else "启用",
                       lambda: self._toggle_group_enabled(idx))
        menu.addSeparator()
        menu.addAction("删除任务组", lambda: self._delete_group(idx))
        menu.exec(pos)

    def _add_group(self) -> None:
        g = TaskGroup(name=f"任务组 {len(self.groups) + 1}")
        self.groups.append(g)
        self._rebuild_groups()
        self._select_group(len(self.groups) - 1)
        self._save_timer.start()

    def _rename_group(self, idx: int) -> None:
        name, ok = QInputDialog.getText(self, "重命名任务组", "名称：", text=self.groups[idx].name)
        if ok and name.strip():
            self.groups[idx].name = name.strip()
            self._rebuild_groups()
            self._select(self.current if 0 <= self.current < len(self._flat) else -1)
            self._save_timer.start()

    def _duplicate_group(self, idx: int) -> None:
        import copy as _copy
        g = _copy.deepcopy(self.groups[idx])
        g.name = f"{g.name} 副本"
        self.groups.insert(idx + 1, g)
        self._rebuild_groups()
        self._select_group(idx + 1)
        self._save_timer.start()

    def _delete_group(self, idx: int) -> None:
        if len(self.groups) <= 1:
            QMessageBox.information(self, "无法删除", "至少要保留一个任务组。")
            return
        if QMessageBox.question(self, "删除任务组",
                                f"确定删除「{self.groups[idx].name}」及其全部动作吗？") != QMessageBox.Yes:
            return
        del self.groups[idx]
        if idx < self.gi:
            self.gi -= 1
        else:
            self.gi = min(self.gi, len(self.groups) - 1)
        self._rebuild_groups()
        self._select(0 if self.actions else -1)
        self._update_target_card()
        self._save_timer.start()

    def _toggle_group_enabled(self, idx: int) -> None:
        self.groups[idx].enabled = not self.groups[idx].enabled
        if 0 <= idx < len(self._chips):
            self._chips[idx].setText(
                self.groups[idx].name[:9] + ("（停）" if not self.groups[idx].enabled else ""))
        self._update_start_state()
        self._save_timer.start()

    def _bind_group_window(self, idx: int) -> None:
        self.gi = idx
        self._rebuild_groups()
        self._select(0 if self.actions else -1)
        self._update_target_card()
        self._start_pick_window()

    def _unbind_group(self, idx: int) -> None:
        self.groups[idx].target_hwnd = 0
        self._update_target_card()
        self._save_timer.start()

    # ================================================================ 动作列表
    def _flat_list(self) -> list:
        out: list = []

        def walk(lst, depth):
            for a in lst:
                out.append((a, depth, lst))
                if a.is_container:
                    walk(a.children, depth + 1)

        walk(self.actions, 0)
        return out

    @property
    def _flat(self) -> list:
        return getattr(self, "_flat_cache", [])

    def _rebuild_cards(self) -> None:
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            w = item.widget()
            if w is not None and w is not self.empty_hint:
                w.setParent(None)
                w.deleteLater()
        self._cards.clear()

        self._flat_cache = self._flat_list()
        for i, (a, depth, _parent) in enumerate(self._flat_cache):
            c = StepCard(i, a, depth)
            c.clicked.connect(self._select)
            c.dropped.connect(self._on_drop)
            c.setContextMenuPolicy(Qt.CustomContextMenu)
            c.customContextMenuRequested.connect(lambda pos, idx=i: self._card_menu(idx, pos))
            self.cards_box.addWidget(c)
            self._cards.append(c)
        if not self.actions:
            self.cards_box.addWidget(self.empty_hint)
        self.cards_box.addStretch(1)
        self.badge_count.setText(f"{len(self.actions)} 步")
        self._update_start_state()
        self._update_summary()

    def _update_card(self, i: int) -> None:
        if 0 <= i < len(self._cards) and i < len(self._flat):
            self._cards[i].update_from(i, self._flat[i][0])

    def _select(self, index: int) -> None:
        self.current = index if 0 <= index < len(self._flat) else -1
        for i, c in enumerate(self._cards):
            c.set_selected(i == self.current)
        if not (0 <= self.current < len(self._flat)):
            self.pages.setCurrentIndex(PAGE_EMPTY)
            self.lbl_type.setText("动作属性")
            self.lbl_type.setStyleSheet("")
            self.lbl_step.setText("")
            self._set_editor_enabled(False)
            return
        self._set_editor_enabled(True)
        self._load_action(self._flat[self.current][0])

    def _set_editor_enabled(self, on: bool) -> None:
        for w in (self.btn_test, self.btn_del, self.ed_after, self.ed_note, self.tg_enabled,
                  self.cb_cond, self.cond_stack, self.cond_fail, self.btn_cond_test,
                  self.btn_cond_clear, self.btn_cond_area, self.btn_cond_area_full,
                  self.btn_cond_jump, self.tg_hit, self.hit_dx, self.hit_dy):
            w.setEnabled(on)
        if hasattr(self, "cond_box"):
            self.cond_box.setEnabled(on)

    def _jump_to_condition(self) -> None:
        box = getattr(self, "cond_box", None)
        scroll = getattr(self, "insp_scroll", None)
        if box is not None and scroll is not None:
            scroll.ensureWidgetVisible(box, 0, 12)

    def _load_action(self, a: Action) -> None:
        self._syncing = True
        meta = KIND_META.get(a.kind, {})
        color = theme.kind_color(meta.get("color", "#6D8BFF"))
        self.lbl_type.setText(meta.get("label", "动作"))
        self.lbl_type.setStyleSheet(f"background:{tint(color, 0.16)}; color:{color};")
        self.lbl_step.setText(f"第 {self.current + 1} 步 · {self.groups[self.gi].name}")

        self.c_x.setValue(a.x)
        self.c_y.setValue(a.y)
        self.c_btn.set_value(a.button, emit=False)
        self.c_count.setValue(max(1, a.count))
        self.c_interval.setValue(max(1, a.interval_ms))
        self.c_hold.setValue(max(0, a.hold_ms))
        self.w_x.setValue(a.x)
        self.w_y.setValue(a.y)

        self.k_keys.setText(a.keys)
        self.k_mode.set_value(a.key_mode if a.key_mode in KEY_MODES else "press", emit=False)
        self.k_repeat.setValue(max(1, a.key_repeat))
        self.k_hold.setValue(max(0, a.key_hold_ms))
        self.k_interval.setValue(max(1, a.key_interval_ms))

        self.t_text.setPlainText(a.text)
        self.t_interval.setValue(max(0, a.text_interval_ms))

        self.d_wait.setValue(max(0, a.wait_ms))

        self.m_x.setValue(a.x)
        self.m_y.setValue(a.y)
        self.m_smooth.setChecked(a.smooth)

        self.w_dir.set_value(a.wheel_dir, emit=False)
        self.w_amount.setValue(max(1, a.wheel_amount))

        self.g_x.setValue(a.x)
        self.g_y.setValue(a.y)
        self.g_x2.setValue(a.x2)
        self.g_y2.setValue(a.y2)
        self.g_ms.setValue(max(0, a.drag_ms))
        self.g_btn.set_value(a.button if a.button in ("left", "right") else "left", emit=False)

        cond = a.cond if a.cond in COND_KINDS else "none"
        self.cb_cond.set_value(cond, emit=False)
        self.cond_stack.setCurrentIndex(COND_INDEX.get(cond, 0))
        self.cd_tol.setValue(max(0, a.cond_tol))
        self.cd_thresh.setValue(max(50, min(99, a.cond_threshold)))
        self.cd_text.setText(a.cond_text)
        mi = self.cd_match.findData(a.cond_match)
        self.cd_match.setCurrentIndex(max(0, mi))
        self.cd_ocr_conf.setValue(max(30, min(99, a.cond_ocr_conf)))
        self.cd_title.setText(a.cond_title if cond == "window" else "")
        self.cd_state.setText(a.cond_title if cond == "wstate" else "")
        self.cond_fail.set_value(a.cond_fail if a.cond_fail in ("skip", "stop") else "skip",
                                 emit=False)
        self.tg_hit.setChecked(a.use_hit_point)
        self.hit_dx.setValue(a.hit_offset_x)
        self.hit_dy.setValue(a.hit_offset_y)
        self._paint_swatch(self.sw_color, a.cond_color)
        self._update_area_labels(a)
        self._update_cond_summary(a)
        self.lbl_cond_result.setText("尚未测试")
        self.lbl_cond_result.setStyleSheet("")
        self.lbl_tpl.setText(os.path.basename(a.cond_image) if a.cond_image else "未选模板")
        self.l_count.setValue(max(1, a.count))
        self.l_interval.setValue(max(0, a.interval_ms))
        if a.kind == "if":
            self.if_info.setText(f"当前条件：{COND_KINDS.get(a.cond, '无条件')}"
                                 f" · 块内 {len(a.children)} 步")

        self.ed_after.setValue(max(0, a.delay_after_ms))
        self.ed_note.setText(a.note)
        self.tg_enabled.setChecked(a.enabled)

        self.pages.setCurrentIndex(PAGE_INDEX.get(a.kind, PAGE_EMPTY))
        for w in (self.cb_cond, self.cond_stack, self.cond_fail):
            w.setEnabled(a.kind != "loop")
        self._syncing = False

    def _commit_action(self, *_args) -> None:
        if self._syncing or self.current < 0 or self.current >= len(self._flat):
            return
        a = self._flat[self.current][0]
        if a.kind == "click":
            a.x, a.y = self.c_x.value(), self.c_y.value()
        elif a.kind == "move":
            a.x, a.y = self.m_x.value(), self.m_y.value()
        elif a.kind == "drag":
            a.x, a.y = self.g_x.value(), self.g_y.value()
        elif a.kind == "wheel":
            a.x, a.y = self.w_x.value(), self.w_y.value()
        if a.kind == "click":
            a.button = self.c_btn.value()
        elif a.kind == "drag":
            a.button = self.g_btn.value()
        if a.kind == "loop":
            a.count = max(1, self.l_count.value())
            a.interval_ms = max(0, self.l_interval.value())
        elif a.kind == "click":
            a.count = max(1, self.c_count.value())
            a.interval_ms = max(1, self.c_interval.value())
        a.hold_ms = max(0, self.c_hold.value())

        a.keys = self.k_keys.text().strip() or "enter"
        a.key_mode = self.k_mode.value()
        a.key_repeat = max(1, self.k_repeat.value())
        a.key_hold_ms = max(0, self.k_hold.value())
        a.key_interval_ms = max(1, self.k_interval.value())

        a.text = self.t_text.toPlainText()
        a.text_interval_ms = max(0, self.t_interval.value())

        a.wait_ms = max(0, self.d_wait.value())
        a.smooth = self.m_smooth.isChecked()
        a.wheel_dir = self.w_dir.value()
        a.wheel_amount = max(1, self.w_amount.value())
        a.x2 = self.g_x2.value()
        a.y2 = self.g_y2.value()
        a.drag_ms = max(0, self.g_ms.value())

        a.cond = self.cb_cond.value() or "none"
        if a.cond == "color":
            a.cond_tol = max(0, self.cd_tol.value())
        elif a.cond == "image":
            a.cond_threshold = max(50, min(99, self.cd_thresh.value()))
        elif a.cond == "ocr":
            a.cond_text = self.cd_text.text().strip()
            a.cond_match = self.cd_match.currentData() or "contains"
            a.cond_ocr_conf = max(30, min(99, self.cd_ocr_conf.value()))
        elif a.cond == "window":
            a.cond_title = self.cd_title.text().strip()
        elif a.cond == "wstate":
            a.cond_title = self.cd_state.text().strip()
        a.cond_fail = self.cond_fail.value()
        a.use_hit_point = self.tg_hit.isChecked()
        a.hit_offset_x = self.hit_dx.value()
        a.hit_offset_y = self.hit_dy.value()

        a.delay_after_ms = max(0, self.ed_after.value())
        a.note = self.ed_note.text().strip()
        a.enabled = self.tg_enabled.isChecked()

        self._update_cond_summary(a)
        self._update_card(self.current)
        self._update_summary()
        self._save_timer.start()

    def _on_cond_kind(self, key: str) -> None:
        if self._syncing:
            return
        self.cond_stack.setCurrentIndex(COND_INDEX.get(key, 0))
        self.lbl_cond_result.setText("尚未测试")
        self.lbl_cond_result.setStyleSheet("")
        if 0 <= self.current < len(self._flat):
            self._flat[self.current][0].cond_hit_x = 0
            self._flat[self.current][0].cond_hit_y = 0
            self._flat[self.current][0].cond_hit_valid = False
        self._commit_action()

    def _cond_area_text(self, a: Action) -> str:
        if a.cond_x2 > a.cond_x or a.cond_y2 > a.cond_y:
            return f"{a.cond_x},{a.cond_y} → {a.cond_x2},{a.cond_y2}"
        if a.cond_x or a.cond_y:
            return f"{a.cond_x},{a.cond_y}（单点）"
        return "全屏"

    def _update_area_labels(self, a: Action) -> None:
        text = self._cond_area_text(a)
        self.lbl_cond_area.setText(text)
        self.lbl_cond_area.setToolTip(text)

    def _update_cond_summary(self, a: Action) -> None:
        """把条件翻译成一句人话，避免用户猜字段含义。"""
        fail = "停止整条任务" if a.cond_fail == "stop" else "跳过本步"
        area = self._cond_area_text(a)
        if a.cond == "none":
            text = "每一步都直接执行，不判断。"
        elif a.cond == "color":
            text = (f"当 {area} 内出现颜色 {a.cond_color}（容差 {a.cond_tol}）"
                    f"→ 执行本步；否则{fail}。")
        elif a.cond == "image":
            tpl = os.path.basename(a.cond_image) if a.cond_image else "未选模板"
            text = (f"当 {area} 内匹配到模板「{tpl}」（≥{a.cond_threshold}%）"
                    f"→ 执行本步；否则{fail}。")
        elif a.cond == "ocr":
            mode = {"contains": "包含", "exact": "等于", "regex": "正则"}.get(
                a.cond_match, "包含")
            text = (f"当 {area} 内识别文字{mode}「{a.cond_text or '…'}」"
                    f"（≥{a.cond_ocr_conf}%）→ 执行本步；否则{fail}。")
        elif a.cond == "window":
            text = (f"当绑定窗口标题包含「{a.cond_title or '…'}」"
                    f"→ 执行本步；否则{fail}。")
        else:
            want = a.cond_title or "正常或最大化"
            text = f"当绑定窗口状态包含「{want}」→ 执行本步；否则{fail}。"
        self.lbl_cond_summary.setText(text)
        self.lbl_cond_summary.setToolTip(text)
        use_area = (a.cond in ("color", "image", "ocr")
                    and 0 <= self.current < len(self._flat))
        self.btn_cond_area.setEnabled(use_area)
        self.btn_cond_area_full.setEnabled(use_area)
        self.tg_hit.setEnabled(a.cond in ("color", "image", "ocr"))

    def _clear_condition(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        self.cb_cond.set_value("none")
        self.lbl_cond_result.setText("尚未测试")
        self.lbl_cond_result.setStyleSheet("")
        if 0 <= self.current < len(self._flat):
            self._flat[self.current][0].cond_hit_x = 0
            self._flat[self.current][0].cond_hit_y = 0
            self._flat[self.current][0].cond_hit_valid = False

    def _pick_condition_area(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        a = self._flat[self.current][0]
        kind = {"color": "color", "image": "image", "ocr": "ocr"}.get(a.cond)
        if kind:
            self._start_region_pick(kind)

    def _clear_condition_area(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        a = self._flat[self.current][0]
        a.cond_x = a.cond_y = a.cond_x2 = a.cond_y2 = 0
        a.cond_hit_valid = False
        self._update_area_labels(a)
        self._update_cond_summary(a)
        self._commit_action()

    def _test_condition(self) -> None:
        """立即跑一次条件判断，把结果直接写在面板上。"""
        if not (0 <= self.current < len(self._flat)):
            return
        self._commit_action()
        a = self._flat[self.current][0]
        cfg = RunConfig()
        for key in ("background", "coord_space", "scale_ref_w", "scale_ref_h",
                    "use_child", "target_hwnd"):
            setattr(cfg, key, getattr(self.cfg, key, 0))
        if 0 <= self.gi < len(self.groups):
            cfg.target_hwnd = self.groups[self.gi].target_hwnd
        try:
            ok, detail = check_condition(a, cfg)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"检测出错：{exc}"
        if a.cond == "none":
            text = "无条件 · 永远成立"
            color = theme.COLORS["ok"]
        elif ok:
            hit = ""
            if a.cond in ("color", "image", "ocr") and a.cond_hit_valid:
                hit = f" · 命中 {a.cond_hit_x},{a.cond_hit_y}"
            text = f"成立{hit}"
            color = theme.COLORS["ok"]
        else:
            text = f"不成立：{detail or '未命中'}"
            color = theme.COLORS["danger"]
        self.lbl_cond_result.setText(text)
        self.lbl_cond_result.setToolTip(text)
        self.lbl_cond_result.setStyleSheet(f"color:{color};")
        self._log(f"条件测试：{text}", color)

    def _paint_swatch(self, label: QLabel, color: str) -> None:
        label.setStyleSheet(
            f"background:{color}; border:1px solid {theme.CURRENT['stroke2']}; border-radius:6px;")

    def _pick_swatch(self, label: QLabel) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        a = self._flat[self.current][0]
        c = QColorDialog.getColor(QColor(a.cond_color), self, "选择颜色")
        if c.isValid():
            a.cond_color = c.name().upper()
            self._paint_swatch(self.sw_color, a.cond_color)
            self._commit_action()

    def _pick_cond_color(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        self._set_status("2.5 秒后取色…", theme.COLORS["warn"])
        target_action = self._flat[self.current][0]

        def do():
            if (not (0 <= self.current < len(self._flat))
                    or self._flat[self.current][0] is not target_action):
                self._toast("动作已切换，本次取色已取消", theme.COLORS["warn"])
                return
            x, y = winapi.cursor_pos()
            color = winapi.color_hex(x, y)
            cx, cy = self._recorded_point(x, y)
            a = target_action
            a.cond_x, a.cond_y, a.cond_x2, a.cond_y2 = cx, cy, cx, cy
            a.cond_color = color
            self._paint_swatch(self.sw_color, color)
            self._update_area_labels(a)
            self._commit_action()
            self._set_status(f"已取色 {color} @ {cx},{cy}", theme.COLORS["ok"])

        QTimer.singleShot(2500, do)

    def _on_ocr_done(self, ok: bool, msg: str) -> None:
        color = theme.COLORS["ok"] if ok else theme.COLORS["danger"]
        self._toast(msg, color)
        self._log(msg, color)

    def _ocr_prewarm(self) -> None:
        def work():
            import ocrutil
            ok = ocrutil.ready()
            msg = "OCR 模型已就绪" if ok else f"OCR 加载失败：{ocrutil.last_error()[:60]}"
            self.bridge.ocr_done.emit(ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _pick_template_file(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择模板图片", "",
                                              "图片 (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        a = self._flat[self.current][0]
        a.cond_image = path
        self.lbl_tpl.setText(os.path.basename(path))
        self._commit_action()
        self._log(f"模板已设为 {os.path.basename(path)}", theme.COLORS["accent"])

    def _start_region_pick(self, target: str = "color") -> None:
        if not (0 <= self.current < len(self._flat)) or self.region_picker is not None:
            return
        self._region_target = target
        self._region_mode = self.mode
        self._region_action = self._flat[self.current][0]
        self.hide()
        QTimer.singleShot(180, self._show_region_picker)

    def _show_region_picker(self) -> None:
        if (self.mode != getattr(self, "_region_mode", self.mode)
                or not (0 <= self.current < len(self._flat))
                or self._flat[self.current][0] is not getattr(self, "_region_action", None)):
            self._region_action = None
            self.show()
            return
        self.region_picker = RegionPicker()
        self.region_picker.picked.connect(self._on_region_picked)
        self.region_picker.closed.connect(self._on_region_closed)
        self.region_picker.show()

    def _on_region_picked(self, x1: int, y1: int, x2: int, y2: int) -> None:
        target_action = getattr(self, "_region_action", None)
        if (not (0 <= self.current < len(self._flat))
                or (target_action is not None
                    and self._flat[self.current][0] is not target_action)):
            self._region_action = None
            self.show()
            return
        a = self._flat[self.current][0]
        a.cond_hit_valid = False
        self._region_action = None
        target = getattr(self, "_region_target", "color")
        w, h = max(2, x2 - x1 + 1), max(2, y2 - y1 + 1)
        rx1, ry1 = self._recorded_point(x1, y1)
        rx2, ry2 = self._recorded_point(x2, y2)
        if target == "template":
            import imgutil
            tpl_dir = APP_DIR / "templates"
            path = tpl_dir / f"tpl_{int(time.time() * 1000)}.png"
            if imgutil.save_crop(x1, y1, w, h, str(path)):
                a.cond_image = str(path)
                self.lbl_tpl.setText(path.name)
                if not (a.cond_x2 > a.cond_x or a.cond_y2 > a.cond_y):
                    a.cond_x, a.cond_y = max(0, rx1 - 200), max(0, ry1 - 150)
                    a.cond_x2, a.cond_y2 = rx2 + 200, ry2 + 150
                self._log(f"已截取模板 {w}×{h}", theme.COLORS["ok"])
            else:
                self._log("模板截图失败", theme.COLORS["danger"])
        else:
            a.cond_x, a.cond_y, a.cond_x2, a.cond_y2 = rx1, ry1, rx2, ry2
            if target == "color" and not a.cond_color:
                a.cond_color = winapi.color_hex((x1 + x2) // 2, (y1 + y2) // 2)
                self._paint_swatch(self.sw_color, a.cond_color)
            self._log(f"判定区域 {rx1},{ry1} → {rx2},{ry2}", theme.COLORS["accent"])
        self._update_area_labels(a)
        self._commit_action()

    def _on_region_closed(self) -> None:
        if self.region_picker is not None:
            self.region_picker.deleteLater()
            self.region_picker = None
        self._region_action = None
        self.show()
        self.raise_()
        self.activateWindow()

    # ================================================================ 动作操作
    def _show_add_menu(self) -> None:
        menu = QMenu(self)
        for kind, meta in KIND_META.items():
            act = menu.addAction(meta["label"])
            act.triggered.connect(lambda _=False, k=kind: self.add_action(k))
        menu.exec(self.btn_add.mapToGlobal(QPoint(0, self.btn_add.height() + 4)))

    def add_action(self, kind: str = "click") -> None:
        if not self.groups:
            self.groups.append(TaskGroup(name="任务组 1"))
            self.gi = 0
        sx, sy = winapi.cursor_pos()
        x, y = self._recorded_point(sx, sy)
        a = Action(kind=kind, x=x, y=y)
        if kind == "delay":
            a.wait_ms = 1000
        elif kind == "drag":
            a.x2, a.y2 = x + 120, y
        elif kind == "loop":
            a.count = 3
            a.interval_ms = 100
        elif kind == "if":
            a.cond = "color"
            a.cond_x, a.cond_y = x, y
            a.cond_x2, a.cond_y2 = x, y
            a.cond_color = winapi.color_hex(sx, sy)

        target_list = self.actions
        if 0 <= self.current < len(self._flat):
            cur, _depth, parent = self._flat[self.current]
            if cur.is_container:
                target_list = cur.children
            else:
                target_list = parent
                target_list.insert(parent.index(cur) + 1, a)
                target_list = None
        if target_list is not None:
            target_list.append(a)

        self._rebuild_cards()
        idx = next((i for i, (act, _d, _p) in enumerate(self._flat) if act is a), -1)
        self._select(idx)
        self._save_timer.start()

    def _is_descendant(self, container: Action, target: Action) -> bool:
        for c in container.children:
            if c is target or self._is_descendant(c, target):
                return True
        return False

    def _on_drop(self, src: int, dst: int, mode: int) -> None:
        if src == dst or not (0 <= src < len(self._flat) and 0 <= dst < len(self._flat)):
            return
        src_a, _sd, src_parent = self._flat[src]
        dst_a, _dd, _dp = self._flat[dst]
        if src_a is dst_a or self._is_descendant(src_a, dst_a):
            return
        src_parent.remove(src_a)
        flat2 = self._flat_list()
        entry = next((x for x in flat2 if x[0] is dst_a), None)
        if entry is None:
            src_parent.insert(0, src_a)
            self._rebuild_cards()
            return
        _, _, dp = entry
        if mode == 2 and dst_a.is_container:
            dst_a.children.insert(0, src_a)
        else:
            dp.insert(dp.index(dst_a) + (1 if mode == 1 else 0), src_a)
        self._rebuild_cards()
        idx = next((i for i, (act, _d, _p) in enumerate(self._flat) if act is src_a), -1)
        self._select(idx)
        self._save_timer.start()

    def _card_menu(self, index: int, pos) -> None:
        if not (0 <= index < len(self._flat)):
            return
        a = self._flat[index][0]
        menu = QMenu(self)
        menu.addAction("复制此动作", lambda: self._duplicate(index))
        menu.addAction("上移", lambda: self._move_index(index, -1))
        menu.addAction("下移", lambda: self._move_index(index, 1))
        menu.addAction("禁用" if a.enabled else "启用", lambda: self._toggle_enabled(index))
        if a.is_container:
            menu.addSeparator()
            menu.addAction("往块里加一个点击", lambda: self._add_into(index))
        menu.addSeparator()
        menu.addAction("删除", lambda: self._delete_index(index))
        menu.exec(self._cards[index].mapToGlobal(pos))

    def _add_into(self, index: int) -> None:
        if not (0 <= index < len(self._flat)):
            return
        box = self._flat[index][0]
        if not box.is_container:
            return
        x, y = self._recorded_point(*winapi.cursor_pos())
        box.children.append(Action(kind="click", x=x, y=y))
        self._rebuild_cards()
        idx = next((i for i, (act, _d, _p) in enumerate(self._flat)
                    if act is box.children[-1]), -1)
        self._select(idx)
        self._save_timer.start()

    def _duplicate(self, index: int) -> None:
        if not (0 <= index < len(self._flat)):
            return
        import copy
        src, _d, parent = self._flat[index]
        new = copy.deepcopy(src)
        new.note = (new.note + " 副本").strip() if new.note else ""
        parent.insert(parent.index(src) + 1, new)
        self._rebuild_cards()
        idx = next((i for i, (act, _d2, _p) in enumerate(self._flat) if act is new), -1)
        self._select(idx)
        self._save_timer.start()

    def _duplicate_current(self) -> None:
        if self.current >= 0:
            self._duplicate(self.current)

    def _duplicate_shortcut(self) -> None:
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit)):
            return
        self._duplicate_current()

    def _move_index(self, index: int, delta: int) -> None:
        if not (0 <= index < len(self._flat)):
            return
        a, _d, parent = self._flat[index]
        i = parent.index(a)
        j = i + delta
        if not (0 <= j < len(parent)):
            return
        parent[i], parent[j] = parent[j], parent[i]
        self._rebuild_cards()
        idx = next((k for k, (act, _d2, _p) in enumerate(self._flat) if act is a), -1)
        self._select(idx)
        self._save_timer.start()

    def _move_current(self, delta: int) -> None:
        if self.current >= 0:
            self._move_index(self.current, delta)

    def _toggle_enabled(self, index: int) -> None:
        if 0 <= index < len(self._flat):
            a = self._flat[index][0]
            a.enabled = not a.enabled
            self._update_card(index)
            if index == self.current:
                self._load_action(a)
            self._update_summary()
            self._update_start_state()
            self._save_timer.start()

    def _delete_index(self, index: int) -> None:
        if not (0 <= index < len(self._flat)):
            return
        a, _d, parent = self._flat[index]
        parent.remove(a)
        self._rebuild_cards()
        self._select(min(index, len(self._flat) - 1))
        self._save_timer.start()

    def _delete_current(self) -> None:
        if self.current >= 0:
            self._delete_index(self.current)

    def _clear_actions(self) -> None:
        if not self.actions:
            return
        if QMessageBox.question(self, "清空动作",
                                f"确定清空「{self.groups[self.gi].name}」的全部动作吗？") != QMessageBox.Yes:
            return
        self.actions.clear()
        self._rebuild_cards()
        self._select(-1)
        self._save_timer.start()

    # ================================================================ 摘要
    def _update_summary(self) -> None:
        active = [a for a in self.actions if a.enabled]
        if not active:
            self.lbl_steps.setToolTip("")
            self.lbl_est.setText("")
            return
        total_ms = sum(a.estimate_ms() for a in active) + self.cfg.loop_interval_ms
        sec = total_ms / 1000
        est = f"{sec / 60:.1f} 分钟" if sec >= 600 else f"{sec:.1f} 秒"
        loops = f"×{self.cfg.loops} 轮" if self.cfg.loops else "无限循环"
        self.lbl_est.setText(f"单轮约 {est} · {loops}")

    def _update_start_state(self) -> None:
        running = bool(self.runner and self.runner.running)
        has = any(g.enabled and any(a.enabled for a in g.actions) for g in self.groups)
        self.btn_start.setEnabled(running or has)
        self.btn_up.setEnabled(self.current > 0)
        self.btn_down.setEnabled(0 <= self.current < len(self._flat) - 1)
        self.btn_del.setEnabled(self.current >= 0)

    # ================================================================ 坐标拾取
    def _pick_delayed(self, setter, guard_action: bool = True,
                      force_screen: bool = False) -> None:
        """悬浮标志拾取：拖动十字到目标位置，确定后按当前任务组坐标模式换算。"""
        if self.picker is not None:
            self.picker.close()
            self.picker = None
            return
        picker = PointPicker()
        self.picker = picker
        target_action = (self._flat[self.current][0]
                         if guard_action and 0 <= self.current < len(self._flat) else None)

        def done(x: int, y: int) -> None:
            if guard_action and (
                    not (0 <= self.current < len(self._flat))
                    or self._flat[self.current][0] is not target_action):
                self._toast("动作已切换，本次拾取已取消", theme.COLORS["warn"])
                self.picker = None
                return
            mode = "屏幕"
            target = 0
            cm = "screen"
            if not force_screen:
                target = self.group.target_hwnd if self.group else 0
                cm = self.cfg.coord_space
                if cm == "auto":
                    cm = "scale" if target and self.cfg.scale_ref_w and self.cfg.scale_ref_h else (
                        "window" if target else "screen")
            if cm in ("window", "scale") and target:
                x, y = winapi.screen_to_client(target, x, y)
                mode = "窗口"
                if cm == "scale" and self.cfg.scale_ref_w and self.cfg.scale_ref_h:
                    cw, ch = winapi.client_rect_size(target)
                    x = int(round(x * self.cfg.scale_ref_w / max(1, cw)))
                    y = int(round(y * self.cfg.scale_ref_h / max(1, ch)))
                    mode = "智能"
            setter(x, y)
            self._set_status(f"已拾取 {mode}坐标 {x}, {y}", theme.COLORS["ok"])
            self._toast(f"已拾取 {x}, {y}")
            self.picker = None

        picker.picked.connect(done)
        picker.closed.connect(lambda: setattr(self, "picker", None))
        picker.show()

    def _set_click_xy(self, x, y):
        self.c_x.setValue(x)
        self.c_y.setValue(y)

    def _set_move_xy(self, x, y):
        self.m_x.setValue(x)
        self.m_y.setValue(y)

    def _set_wheel_xy(self, x, y):
        self.w_x.setValue(x)
        self.w_y.setValue(y)

    def _set_drag_start(self, x, y):
        self.g_x.setValue(x)
        self.g_y.setValue(y)

    def _set_drag_end(self, x, y):
        self.g_x2.setValue(x)
        self.g_y2.setValue(y)

    def _pick_for_current(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            self.add_action("click")
            return
        kind = self._flat[self.current][0].kind
        if kind == "click":
            self._pick_delayed(self._set_click_xy)
        elif kind == "move":
            self._pick_delayed(self._set_move_xy)
        elif kind == "drag":
            self._pick_delayed(self._set_drag_end)
        elif kind == "wheel":
            self._pick_delayed(self._set_wheel_xy)
        else:
            self.add_action("click")

    def _test_action(self) -> None:
        if not (0 <= self.current < len(self._flat)):
            return
        a = self._flat[self.current][0]
        if not a.enabled:
            self._set_status("这一步已禁用，先启用再试运行", theme.COLORS["warn"])
            return
        cfg = self.cfg
        cfg.target_hwnd = self.groups[self.gi].target_hwnd
        self._set_status("1 秒后试运行这一步…", theme.COLORS["warn"])

        def do():
            if (not (0 <= self.current < len(self._flat))
                    or self._flat[self.current][0] is not a):
                self._set_status("动作已切换或删除，试运行取消", theme.COLORS["warn"])
                return
            run_once(a, cfg, lambda s: self._set_status(s, theme.COLORS["warn"]))

        QTimer.singleShot(1000, do)

    # ================================================================ 目标窗口
    def _start_pick_window(self) -> None:
        """打开窗口列表选择对话框（无需把窗口切到前台）。"""
        current = 0
        if getattr(self, "_game_pick", False):
            current = self.game_cfg.target_hwnd if self.game_cfg else 0
        elif self.group:
            current = self.group.target_hwnd
        dlg = WindowDialog(current, self)
        dlg.picked.connect(self._on_window_picked)
        if dlg.exec() != QDialog.Accepted:
            self._game_pick = False

    def _on_window_picked(self, hwnd: int) -> None:
        info = winapi.window_info(hwnd)
        title = info.get("title", "")
        if getattr(self, "_game_pick", False):
            self._game_pick = False
            if not self.game_cfg:
                self._game_load()
            if self.game_cfg:
                self.game_cfg.target_hwnd = hwnd
                self.cfg.game = self.game_cfg.__dict__.copy()
            self._game_update_scope()
            self._log(f"游戏宏限定窗口：{title}", theme.COLORS["accent"])
            self._toast(f"已绑定：{title[:24]}")
        else:
            if 0 <= self.gi < len(self.groups):
                self.groups[self.gi].target_hwnd = hwnd
            if self.cfg.coord_space in ("auto", "scale"):
                self.cfg.scale_ref_w, self.cfg.scale_ref_h = winapi.client_rect_size(hwnd)
            self._update_target_card()
            self._log(f"「{self.groups[self.gi].name}」绑定窗口：{title}", theme.COLORS["accent"])
            self._toast(f"已绑定：{title[:24]}")
        self._save_timer.start()

    def _update_target_card(self) -> None:
        g = self.group
        hwnd = g.target_hwnd if g else 0
        info = winapi.window_info(hwnd) if hwnd else {}
        if info:
            fm = QFontMetrics(self.lbl_win_title.font())
            self.lbl_win_title.setText(fm.elidedText(info["title"], Qt.ElideRight, 210))
            self.lbl_win_title.setToolTip(info["title"])
            sub = f"{info['cls']} · {info['exe']}"
            fm2 = QFontMetrics(self.lbl_win_sub.font())
            self.lbl_win_sub.setText(fm2.elidedText(sub, Qt.ElideRight, 250))
            self.lbl_win_sub.setToolTip(sub)
            self.btn_pick_win.setText("重新选择")
        else:
            self.lbl_win_title.setText("未选择目标窗口")
            self.lbl_win_title.setToolTip("")
            self.lbl_win_sub.setText("当前任务组未绑定窗口")
            self.lbl_win_sub.setToolTip("")
            self.btn_pick_win.setText("选择窗口")
            if g and hwnd:
                g.target_hwnd = 0

    def _on_bg_toggled(self, on: bool) -> None:
        self.cfg.background = on
        self._save_timer.start()

    def _on_child_toggled(self, on: bool) -> None:
        self.cfg.use_child = on
        self._log(f"后台点击目标：{'子控件优先' if on else '顶层窗口'}", theme.COLORS["muted"])
        self._save_timer.start()

    def _on_infinite_toggled(self, on: bool) -> None:
        if on:
            self.cfg.loops = 0
            self._log("整体循环：无限，按 F6/F8 停止", theme.COLORS["accent"])
        else:
            self.cfg.loops = max(1, self.cfg.loops or 1)
            self._log(f"整体循环：{self.cfg.loops} 轮", theme.COLORS["muted"])
        self._save_timer.start()

    def _toggle_coord_space(self) -> None:
        # 万能模式：有窗口就客户区 + 自动缩放，没窗口退回屏幕坐标
        nxt = "screen" if self.cfg.coord_space != "screen" else "auto"
        self.cfg.coord_space = nxt
        if nxt == "auto":
            if self.group and self.group.target_hwnd:
                self.cfg.scale_ref_w, self.cfg.scale_ref_h = winapi.client_rect_size(
                    self.group.target_hwnd)
                self._toast(f"智能坐标：客户区 + 自动缩放（基准 {self.cfg.scale_ref_w}×{self.cfg.scale_ref_h}）",
                            theme.COLORS["ok"])
            else:
                self._toast("智能坐标：未绑定窗口，先用屏幕坐标；绑定后自动切客户区", theme.COLORS["warn"])
        else:
            self._toast("已切换：屏幕绝对坐标（特殊场景用）")
        self._update_coord_button()
        self._save_timer.start()

    def _update_coord_button(self) -> None:
        if hasattr(self, "btn_coord"):
            labels = {"auto": "智能坐标", "screen": "屏幕坐标",
                      "window": "窗口坐标", "scale": "自适应缩放"}
            enabled = self.cfg.coord_space != "screen"
            self.btn_coord.setText(labels.get(self.cfg.coord_space, "屏幕坐标"))
            bg = theme.CURRENT["sel"] if enabled else "transparent"
            fg = theme.COLORS["accent"] if enabled else theme.CURRENT["muted"]
            self.btn_coord.setStyleSheet(
                f"QPushButton{{background:{bg};color:{fg};border-radius:8px;padding:4px 8px;}}")

    # ================================================================ 方案
    def _refresh_profile_combo(self) -> None:
        self._loading = True
        names = self.list_profiles()
        if self.profile_name not in names:
            names.append(self.profile_name)
        self.cb_profile.clear()
        self.cb_profile.addItems(sorted(set(names)))
        self.cb_profile.setCurrentText(self.profile_name)
        self._loading = False

    def _stop_all_runs(self) -> None:
        if self.runner and self.runner.running:
            self.runner.stop()
        if self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
        if self.game_engine and self.game_engine.is_alive():
            self._game_stop()

    def _on_profile_changed(self, name: str) -> None:
        if self._loading or not name or name == self.profile_name:
            return
        self._stop_all_runs()
        self.save_profile()
        self.load_profile(name)

    def _profile_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("新建方案…", self._new_profile)
        menu.addAction("复制当前方案…", self._dup_profile)
        menu.addAction("重命名当前方案…", self._rename_profile)
        menu.addSeparator()
        menu.addAction("导出方案…", self._export_profile)
        menu.addAction("导入方案…", self._import_profile)
        menu.addSeparator()
        menu.addAction("删除当前方案", self._delete_profile)
        menu.exec(self.btn_profile.mapToGlobal(QPoint(0, self.btn_profile.height() + 4)))

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "新建方案", "方案名称：")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self.list_profiles():
            QMessageBox.warning(self, "名称已存在", f"方案「{name}」已存在，换一个名字。")
            return
        self._stop_all_runs()
        self.save_profile()
        self.groups = [TaskGroup(name="任务组 1")]
        self.gi = 0
        keep_theme, keep_tray = self.cfg.theme, self.cfg.close_to_tray
        self.cfg = RunConfig()
        self.cfg.theme = keep_theme
        self.cfg.close_to_tray = keep_tray
        self.cfg.mode = self.mode
        self.profile_name = name
        self.save_profile()
        self._refresh_profile_combo()
        self._rebuild_groups()
        self._select(-1)
        self._update_target_card()
        self.tg_bg.setChecked(False)
        self.tg_child.setChecked(self.cfg.use_child)
        self.tg_infinite.setChecked(self.cfg.loops == 0)
        self._update_coord_button()
        if hasattr(self, "gm_btn"):
            self._game_load()
        self._log(f"已新建方案「{name}」", theme.COLORS["accent"])

    def _dup_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "复制方案", "新方案名称：",
                                        text=f"{self.profile_name} 副本")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self.list_profiles():
            QMessageBox.warning(self, "名称已存在", f"方案「{name}」已存在，换一个名字。")
            return
        self._stop_all_runs()
        self.save_profile()
        data = {
            "version": APP_VER,
            "name": name,
            "groups": [g.to_dict() for g in self.groups],
            "config": self.cfg.__dict__,
        }
        try:
            (PROFILE_DIR / f"{_safe_name(name)}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "复制失败", str(exc))
            return
        self.load_profile(name)

    def _rename_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "重命名方案", "新名称：", text=self.profile_name)
        if not ok or not name.strip() or name.strip() == self.profile_name:
            return
        name = name.strip()
        if name in self.list_profiles():
            QMessageBox.warning(self, "名称已存在", f"方案「{name}」已存在，换一个名字。")
            return
        old = PROFILE_DIR / f"{_safe_name(self.profile_name)}.json"
        self.profile_name = name
        self.save_profile()
        new_path = PROFILE_DIR / f"{_safe_name(self.profile_name)}.json"
        try:
            if old.exists() and new_path.exists() and old != new_path:
                old.unlink()
        except Exception:
            pass
        self._refresh_profile_combo()
        self._log(f"方案已重命名为「{self.profile_name}」", theme.COLORS["accent"])

    def _delete_profile(self) -> None:
        if len(self.list_profiles()) <= 1:
            QMessageBox.information(self, "无法删除", "至少要保留一个方案。")
            return
        if QMessageBox.question(self, "删除方案",
                                f"确定删除方案「{self.profile_name}」吗？") != QMessageBox.Yes:
            return
        self._stop_all_runs()
        path = PROFILE_DIR / f"{_safe_name(self.profile_name)}.json"
        try:
            if path.exists():
                path.unlink()
        except Exception:
            pass
        names = self.list_profiles()
        if names:
            self.load_profile(names[0])

    def _export_profile(self) -> None:
        self.save_profile()
        path, _ = QFileDialog.getSaveFileName(
            self, "导出方案", f"{self.profile_name}.kcprofile.json",
            "KeyClicker 方案 (*.json)")
        if not path:
            return
        try:
            src = PROFILE_DIR / f"{_safe_name(self.profile_name)}.json"
            Path(path).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            self._log(f"已导出到 {path}", theme.COLORS["ok"])
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def _import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入方案", "", "KeyClicker 方案 (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data.get("groups"), list):
                raise ValueError("不是有效的 KeyClicker 方案文件（缺少 groups）")
            name = str(data.get("name") or Path(path).stem)
            base, n = name, 1
            while (PROFILE_DIR / f"{_safe_name(name)}.json").exists():
                n += 1
                name = f"{base} ({n})"
            data["name"] = name
            self._stop_all_runs()
            (PROFILE_DIR / f"{_safe_name(name)}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self.load_profile(name)
            self._log(f"已导入方案「{name}」", theme.COLORS["ok"])
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))

    # ================================================================ 运行
    def _toggle_run(self) -> None:
        if self.runner and self.runner.running:
            self.runner.stop()
            self.btn_start.setEnabled(False)
            self._set_status("正在停止…", theme.COLORS["warn"])
            return
        groups = [g for g in self.groups if g.enabled and any(a.enabled for a in g.actions)]
        if not groups:
            QMessageBox.information(self, "没有动作", "至少需要一个启用的任务组和动作。")
            return
        if len(groups) > 1 and not self.cfg.background:
            if QMessageBox.question(
                    self, "并行执行",
                    f"当前有 {len(groups)} 个任务组。并行执行需要后台模式，是否自动开启？"
            ) != QMessageBox.Yes:
                return
            self.cfg.background = True
            self.tg_bg.setChecked(True)
        no_win = [g.name for g in groups if not g.target_hwnd]
        if self.cfg.background and no_win:
            QMessageBox.warning(
                self, "缺少目标窗口",
                "以下任务组没有绑定窗口，后台模式下无法投递：\n· " + "\n· ".join(no_win))
            return
        self._start_run()

    def _start_run(self) -> None:
        if self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
        if self.game_engine and self.game_engine.is_alive():
            self._game_stop()
        self.runner = ParallelRunner(self.groups, self.cfg, self)
        self.runner.tick.connect(self._on_tick)
        self.runner.done.connect(self._on_done)
        self.runner.start()

        self.btn_start.setText("■  停止 (F6)")
        self.btn_start.setProperty("running", "true")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)
        self.btn_start.setEnabled(True)
        mode = "后台模式" if self.cfg.background else "前台模式"
        self._log(f"开始执行 · {mode} · {len(self.runner.groups)} 个任务组", theme.COLORS["ok"])
        self._set_status(f"运行中 · {mode}", theme.COLORS["ok"])
        self.lbl_steps.setText("0")
        self.lbl_loop.setText("0")
        self._log_key = None

    def _on_tick(self, desc: str, steps: int, loop: int) -> None:
        if self.sender() is not self.runner:
            return
        self.lbl_steps.setText(str(steps))
        self.lbl_loop.setText(str(loop))
        fm = QFontMetrics(self.lbl_now.font())
        self.lbl_now.setText(fm.elidedText(desc, Qt.ElideRight, 340))
        self.lbl_now.setToolTip(desc)
        key = (desc, loop)
        if key != self._log_key:
            self._log_key = key
            self._log(f"{desc}")

    def _on_done(self, ok: bool, msg: str) -> None:
        if self.sender() is not self.runner:
            return
        self.btn_start.setText("▶  开始 (F6)")
        self.btn_start.setProperty("running", "false")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)
        self.lbl_now.setText("—")
        self.lbl_now.setToolTip("")
        color = theme.COLORS["ok"] if ok else theme.COLORS["warn"]
        self._log(msg, color)
        if self.runner and self.runner.bg_failures:
            self._log(f"后台消息有 {self.runner.bg_failures} 次未投递成功；"
                      f"可试关掉顶部「子控件」或切前台模式", theme.COLORS["danger"])
        if self.runner and self.runner.window_lost:
            self._log("警告：运行期间目标窗口消失，点击可能全部无效", theme.COLORS["danger"])
            self._toast("目标窗口已关闭，请重新绑定", theme.COLORS["danger"])
        self._set_status(msg, color)
        self._update_start_state()

    def _set_status(self, text: str, color: str) -> None:
        self.lbl_status.setText(text)
        self.dot.set_color(color)

    # ================================================================ 录制
    def _toggle_record(self) -> None:
        if self.recorder and self.recorder.is_alive():
            self.recorder.stop()
            self.recorder.join(0.5)
            self.recorder = None
            self.btn_rec.setChecked(False)
            self.btn_rec.setText("● 录制")
            self._apply_recording()
            return
        self._rec_events.clear()
        self.btn_rec.setChecked(True)
        self.btn_rec.setText("■ 结束录制")
        self.recorder = winapi.Recorder(
            lambda kind, payload, ts: self.bridge.recorded.emit(kind, payload, ts))
        self.recorder.start()
        QTimer.singleShot(400, self._check_recorder)
        self._log("开始录制（点击 / 侧键 / 按键 / 滚轮）", theme.COLORS["danger"])
        self._set_status("录制中：在屏幕上操作，再点一次「结束录制」", theme.COLORS["danger"])

    def _check_recorder(self) -> None:
        if self.recorder and self.recorder.error:
            self._log(f"录制启动失败：{self.recorder.error}", theme.COLORS["danger"])
            self._set_status("录制启动失败", theme.COLORS["danger"])
            self.recorder.stop()
            self.recorder = None
            self.btn_rec.setChecked(False)
            self.btn_rec.setText("● 录制")

    def _on_recorded(self, kind: str, payload, ts: float) -> None:
        if kind == "click" and winapi.window_at(payload[0], payload[1]) == int(self.winId()):
            return
        self._rec_events.append((kind, payload, ts))
        self._set_status(f"录制中… 已记录 {len(self._rec_events)} 个事件", theme.COLORS["danger"])

    def _recorded_point(self, x: int, y: int) -> tuple[int, int]:
        """录制得到的是屏幕坐标，按当前任务组坐标模式存回动作。"""
        target = (self.group.target_hwnd if self.group else 0) or self.cfg.target_hwnd
        cm = self.cfg.coord_space
        if cm == "auto":
            cm = "scale" if target and self.cfg.scale_ref_w and self.cfg.scale_ref_h else (
                "window" if target else "screen")
        if cm in ("window", "scale") and target:
            x, y = winapi.screen_to_client(target, x, y)
            if cm == "scale" and self.cfg.scale_ref_w and self.cfg.scale_ref_h:
                cw, ch = winapi.client_rect_size(target)
                x = int(round(x * self.cfg.scale_ref_w / max(1, cw)))
                y = int(round(y * self.cfg.scale_ref_h / max(1, ch)))
        return x, y

    def _apply_recording(self) -> None:
        events = list(self._rec_events)
        if not events:
            self._set_status("录制结束：没有记录到事件", theme.COLORS["warn"])
            return
        for i, (kind, payload, ts) in enumerate(events):
            delay = 0
            if i + 1 < len(events):
                delay = int(max(0.0, events[i + 1][2] - ts) * 1000)
                delay = min(delay, 60000)
            if kind == "click":
                x, y, btn = payload
                x, y = self._recorded_point(x, y)
                a = Action(kind="click", x=x, y=y, button=btn, count=1, interval_ms=100,
                           hold_ms=20, delay_after_ms=delay)
            elif kind == "key":
                a = Action(kind="key", keys=payload[0], key_repeat=1, delay_after_ms=delay)
            elif kind == "wheel":
                if len(payload) >= 4:
                    x, y, notches, direction = payload[:4]
                else:
                    x, y = winapi.cursor_pos()
                    notches, direction = payload
                x, y = self._recorded_point(x, y)
                a = Action(kind="wheel", x=x, y=y, wheel_amount=notches,
                           wheel_dir=direction, delay_after_ms=delay)
            else:
                continue
            self.actions.append(a)
        self._rebuild_cards()
        self._select(len(self.actions) - 1)
        self._log(f"录制完成：新增 {len(events)} 个动作", theme.COLORS["ok"])
        self._set_status(f"录制完成：新增 {len(events)} 个动作", theme.COLORS["ok"])
        self._save_timer.start()

    def _toggle_key_capture(self) -> None:
        if self._key_capture:
            self._stop_key_capture()
            return
        if (not (0 <= self.current < len(self._flat))
                or self._flat[self.current][0].kind != "key"):
            return
        self._key_capture = True
        self._set_status("按下你要的组合键…（Esc 取消）", theme.COLORS["warn"])
        self._capture_recorder = winapi.Recorder(
            lambda k, p, t: self.bridge.key_captured.emit(p[0] if k == "key" else ""))
        self._capture_recorder.start()

    def _stop_key_capture(self) -> None:
        self._key_capture = False
        if self._capture_recorder:
            self._capture_recorder.stop()
            self._capture_recorder = None

    def _on_key_captured(self, combo: str) -> None:
        if not self._key_capture or not combo:
            return
        if combo.lower() in ("esc", "escape"):
            self._stop_key_capture()
            self._set_status("已取消按键录制", theme.COLORS["muted"])
            return
        self._stop_key_capture()
        self.k_keys.setText(combo)
        self._commit_action()
        self._set_status(f"已捕获：{combo}", theme.COLORS["ok"])

    # ================================================================ 热键 / 主题 / 其它
    def _on_hotkey(self, hid: int) -> None:
        if hid == HK_START:
            if self.mode == "simple":
                self._simple_toggle()
            elif self.mode == "game":
                self._game_toggle()
            else:
                self._toggle_run()
            return
        elif hid == HK_PICK:
            if self.mode == "macro":
                self._pick_for_current()
            elif self.mode == "simple":
                self._pick_delayed(lambda x, y: (
                    self.sp_mode.set_value("fixed"),
                    self.sp_x.setValue(x), self.sp_y.setValue(y)),
                    guard_action=False, force_screen=True)
        elif hid == HK_STOP:
            # F8 是急停：不管当前在哪个页面，所有正在跑的都停
            if self.simple_runner and self.simple_runner.isRunning():
                self.simple_runner.stop()
            if self.game_engine and self.game_engine.is_alive():
                self._game_stop()
            if self.runner and self.runner.running:
                self.runner.stop()

    def _toggle_theme(self) -> None:
        self._apply_theme("light" if theme.THEME_NAME == "dark" else "dark")

    def _apply_theme(self, name: str) -> None:
        theme.set_theme(name)
        app = QApplication.instance()
        if app:
            app.setStyleSheet(theme.qss())
        self.cfg.theme = theme.THEME_NAME
        self.btn_theme.setText("深色" if theme.THEME_NAME == "light" else "浅色")
        winapi.apply_dark_titlebar(int(self.winId()), theme.THEME_NAME == "dark")
        for i in range(len(self._flat)):
            self._update_card(i)
        if 0 <= self.current < len(self._flat):
            self._load_action(self._flat[self.current][0])
        if not (self.runner and self.runner.running):
            self.dot.set_color(theme.CURRENT["faint"])
        for w in QApplication.allWidgets():
            w.update()
        if hasattr(self, "curve_view"):
            self._draw_curve()
        if hasattr(self, "gm_hk_state"):
            self._game_update_hotkey_state()
        if hasattr(self, "btn_coord"):
            self._update_coord_button()
        self._save_timer.start()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == QDialog.Accepted:
            self.tg_bg.setChecked(self.cfg.background)
            self.tg_child.setChecked(self.cfg.use_child)
            self.tg_infinite.setChecked(self.cfg.loops == 0)
            self._update_coord_button()
            self._log("执行设置已更新", theme.COLORS["accent"])
            self._save_timer.start()

    def _self_check(self) -> None:
        import time as _t
        rows = []
        if self.hotkeys.failed:
            rows.append(("热键", False, f"{len(self.hotkeys.failed)} 个热键被其他程序占用"))
        else:
            rows.append(("热键", True, "F6 / F7 / F8 注册正常"))
        if self.game_hotkeys and self.game_hotkeys.failed:
            rows.append(("游戏热键", False, "一键连发热键被占用，换一个组合键"))
        elif self.game_hotkeys:
            rows.append(("游戏热键", True, "一键连发热键注册正常"))

        x, y = winapi.cursor_pos()
        vx, _vy, vw, _vh = winapi.virtual_screen()
        dx = 1 if x + 1 < vx + vw else -1
        winapi.move_to(x + dx, y)
        _t.sleep(0.03)
        nx, ny = winapi.cursor_pos()
        winapi.move_to(x, y)
        ok_input = abs(nx - (x + dx)) <= 2 and abs(ny - y) <= 2
        rows.append(("输入模拟", ok_input,
                     "SendInput 正常" if ok_input else "光标没有移动，可能被安全软件拦截"))

        color = winapi.pixel_color(x, y)
        rows.append(("屏幕取色", color is not None,
                     f"当前像素 {winapi.color_hex(x, y)}" if color else "抓屏失败"))

        target_hwnd = (self.group.target_hwnd if self.group else 0) or self.cfg.target_hwnd
        if target_hwnd:
            info = winapi.window_info(target_hwnd)
            mode = "子控件优先" if self.cfg.use_child else "顶层窗口"
            rows.append(("后台目标", bool(info),
                         f"{info['title']} [{info['cls']}] · {mode}" if info else "窗口已关闭"))
        else:
            rows.append(("后台目标", None, "当前任务组未绑定窗口"))

        admin = winapi.is_admin()
        rows.append(("运行权限", True,
                     "管理员" if admin else "普通权限（目标以管理员运行时需提权）"))

        for name, ok, msg in rows:
            c = theme.COLORS["ok"] if ok else (
                theme.COLORS["warn"] if ok is None else theme.COLORS["danger"])
            self._log(f"[自检] {name}：{msg}", c)
        lines = [f"{'✓' if ok else ('–' if ok is None else '✗')} <b>{name}</b>　{html.escape(msg)}"
                 for name, ok, msg in rows]
        QMessageBox.information(self, "自检结果", "<br>".join(lines))

    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(build_app_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} {APP_VER}")
        menu = QMenu()
        menu.addAction("显示主界面", self._show_from_tray)
        menu.addAction("开始 / 停止 (F6)", lambda *_: self._on_hotkey(HK_START))
        menu.addSeparator()
        menu.addAction("退出", self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._really_quit = True
        self.close()
        QApplication.quit()

    def _toggle_pin(self) -> None:
        on = self.btn_pin.isChecked()
        flags = self.windowFlags()
        self.setWindowFlags(flags | Qt.WindowStaysOnTopHint if on
                            else flags & ~Qt.WindowStaysOnTopHint)
        self.show()

    # ================================================================ 模式切换
    def _switch_mode(self, mode: str, init: bool = False) -> None:
        if mode not in ("simple", "macro", "game"):
            mode = "macro"
        if self.picker is not None:
            self.picker.close()
            self.picker = None
        self.mode = mode
        self.cfg.mode = mode
        if hasattr(self, "seg_mode"):
            self.seg_mode.set_value(mode, emit=False)
        if hasattr(self, "stack"):
            self.stack.setCurrentIndex({"macro": 0, "simple": 1, "game": 2}[mode])
        if not init:
            self._save_timer.start()
            self._log(f"切换到{'简单' if mode == 'simple' else ('宏' if mode == 'macro' else '游戏')}模式",
                      theme.COLORS["muted"])
        if mode != "macro" and self.runner and self.runner.running:
            self.runner.stop()
        if mode != "simple" and self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
        if mode != "game":
            if self.game_engine:
                self._game_stop()
            if self.game_hotkeys:
                self.game_hotkeys.stop()
                self.game_hotkeys = None
                self._game_hotkey_vk = 0
        else:
            self._game_ensure_hotkey()
            QTimer.singleShot(60, self._draw_curve)

    # ================================================================ 简单模式
    def _build_simple_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(9)

        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(14)

        title = QLabel("快速连点")
        title.setObjectName("SectionTitle")
        sub = QLabel("选好位置和节奏，按 F6 开始。需要多步骤、条件判断请切到宏模式。")
        sub.setObjectName("Hint")
        lay.addWidget(title)
        lay.addWidget(sub)

        self.sp_mode = Segmented([("follow", "跟随光标"), ("fixed", "固定坐标")], "follow")
        self.sp_mode.changed.connect(lambda _: self._simple_sync())
        lay.addWidget(make_field("点击位置", self.sp_mode))

        row = QHBoxLayout()
        row.setSpacing(10)
        self.sp_x = Spin(-32768, 32768)
        self.sp_y = Spin(-32768, 32768)
        box = QHBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        box.addWidget(self.sp_x, 1)
        box.addWidget(self.sp_y, 1)
        bw = QWidget()
        bw.setLayout(box)
        btn = QPushButton("点屏拾取")
        btn.setMinimumHeight(34)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self._pick_delayed(
            lambda x, y: (self.sp_x.setValue(x), self.sp_y.setValue(y)),
            guard_action=False, force_screen=True))
        box.addWidget(btn)
        row.addWidget(make_field("坐标  X / Y", bw), 1)
        lay.addLayout(row)

        self.sp_btn = Segmented(
            [("left", "左键"), ("right", "右键"), ("middle", "中键"),
             ("x1", "侧键 1"), ("x2", "侧键 2")], "left")
        lay.addWidget(make_field("鼠标按键", self.sp_btn))

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.sp_interval = Spin(1, 600000, " ms")
        self.sp_interval.setValue(100)
        self.sp_count = Spin(0, 99999999)
        self.sp_count.setValue(0)
        self.sp_hold = Spin(0, 10000, " ms")
        self.sp_delay = Spin(0, 60000, " ms")
        row2.addWidget(make_field("点击间隔", self.sp_interval), 1)
        row2.addWidget(make_field("点击次数（0=无限）", self.sp_count), 1)
        row2.addWidget(make_field("按下时长", self.sp_hold), 1)
        row2.addWidget(make_field("启动延时", self.sp_delay), 1)
        lay.addLayout(row2)

        foot = QHBoxLayout()
        self.sp_dot = StatusDot()
        self.sp_status = QLabel("就绪")
        self.sp_status.setObjectName("Muted")
        self.sp_clicks = QLabel("0")
        self.sp_clicks.setObjectName("StatValue")
        cap = QLabel("已点击")
        cap.setObjectName("StatCap")
        cbox = QVBoxLayout()
        cbox.setSpacing(0)
        cbox.addWidget(self.sp_clicks)
        cbox.addWidget(cap)
        foot.addWidget(self.sp_dot)
        foot.addWidget(self.sp_status)
        foot.addSpacing(14)
        foot.addLayout(cbox)
        foot.addStretch(1)
        self.sp_start = QPushButton("▶  开始 (F6)")
        self.sp_start.setObjectName("Primary")
        self.sp_start.setMinimumWidth(190)
        self.sp_start.setCursor(Qt.PointingHandCursor)
        self.sp_start.clicked.connect(self._simple_toggle)
        foot.addWidget(self.sp_start)
        lay.addLayout(foot)

        card.setMinimumWidth(780)
        card.setMaximumWidth(980)
        v.addStretch(1)
        rowc = QHBoxLayout()
        rowc.addStretch(1)
        rowc.addWidget(card)
        rowc.addStretch(1)
        v.addLayout(rowc)
        v.addStretch(2)
        self._simple_sync()
        return page

    def _simple_sync(self) -> None:
        fixed = self.sp_mode.value() == "fixed"
        self.sp_x.setEnabled(fixed)
        self.sp_y.setEnabled(fixed)

    def _simple_toggle(self) -> None:
        if self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
            self.sp_start.setEnabled(False)
            self.sp_start.setText("正在停止…")
            return
        if self.runner and self.runner.running:
            self.runner.stop()
        if self.game_engine and self.game_engine.is_alive():
            self._game_stop()
        a = Action(
            kind="click",
            x=self.sp_x.value(),
            y=self.sp_y.value(),
            button=self.sp_btn.value(),
            count=max(1, self.sp_count.value()),
            interval_ms=max(1, self.sp_interval.value()),
            hold_ms=max(0, self.sp_hold.value()),
        )
        cfg = RunConfig(
            loops=1 if self.sp_count.value() > 0 else 0,
            loop_interval_ms=max(1, self.sp_interval.value()),
            start_delay_ms=max(0, self.sp_delay.value()),
            follow_cursor=self.sp_mode.value() == "follow",
        )
        self.simple_runner = MacroRunner([a], cfg, self)
        self.simple_runner.progress.connect(self._on_simple_progress)
        self.simple_runner.done.connect(self._simple_done)
        self.simple_runner.start()
        self.sp_start.setText("■  停止 (F6)")
        self.sp_start.setEnabled(True)
        self.sp_start.setProperty("running", "true")
        self.sp_start.style().unpolish(self.sp_start)
        self.sp_start.style().polish(self.sp_start)
        self.sp_status.setText("运行中")
        self.sp_dot.set_color(theme.COLORS["ok"])
        self.sp_clicks.setText("0")

    def _on_simple_progress(self, steps: int, loop: int, idx: int, rep: int) -> None:
        if self.sender() is not self.simple_runner:
            return
        self.sp_clicks.setText(str(steps))

    def _simple_done(self, ok: bool, msg: str) -> None:
        if self.sender() is not self.simple_runner:
            return
        self.sp_start.setText("▶  开始 (F6)")
        self.sp_start.setEnabled(True)
        self.sp_start.setProperty("running", "false")
        self.sp_start.style().unpolish(self.sp_start)
        self.sp_start.style().polish(self.sp_start)
        self.sp_status.setText(msg)
        self.sp_dot.set_color(theme.COLORS["ok"] if ok else theme.COLORS["warn"])

    # ================================================================ 游戏模式
    def _build_game_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(9)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 6, 0)
        hv.setSpacing(9)

        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(11)

        head = QHBoxLayout()
        title = QLabel("游戏鼠标宏")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.gm_status = QLabel("未启动")
        self.gm_status.setObjectName("Muted")
        self.gm_status.setMaximumWidth(180)
        self.gm_fire = QPushButton("连发：关")
        self.gm_fire.setObjectName("Mini")
        self.gm_fire.setMinimumWidth(88)
        self.gm_fire.setMinimumHeight(30)
        self.gm_fire.setCursor(Qt.PointingHandCursor)
        self.gm_fire.setToolTip("手动切换连发，不用记热键")
        self.gm_fire.clicked.connect(self._game_toggle_rapid)
        self.gm_start = QPushButton("▶  启动")
        self.gm_start.setObjectName("Primary")
        self.gm_start.setMinimumWidth(130)
        self.gm_start.setCursor(Qt.PointingHandCursor)
        self.gm_start.clicked.connect(self._game_toggle)
        head.addWidget(self.gm_status)
        head.addWidget(self.gm_fire)
        head.addWidget(self.gm_start)
        lay.addLayout(head)
        lay.addWidget(Divider())

        r1 = QHBoxLayout()
        r1.setSpacing(10)
        self.gm_hk_edit = QLineEdit()
        self.gm_hk_edit.setPlaceholderText("F9")
        self.gm_hk_edit.setMinimumHeight(34)
        self.gm_hk_edit.setFixedWidth(150)
        self.gm_hk_edit.textEdited.connect(self._game_on_hotkey_changed)
        self.gm_hk_edit.setToolTip("键盘热键，支持组合：Ctrl+F9、Ctrl+Shift+F10。点「录制」直接按键")
        btn_hk = QPushButton("录制")
        btn_hk.setObjectName("Mini")
        btn_hk.setMinimumHeight(34)
        btn_hk.setCursor(Qt.PointingHandCursor)
        btn_hk.clicked.connect(self._game_capture_hotkey)
        self.gm_mouse_trigger = Segmented(
            [("", "不用鼠标键"), ("middle", "中键"), ("x1", "侧键1"), ("x2", "侧键2"),
             ("left", "左键")], "")
        self.gm_mouse_trigger.changed.connect(lambda _: self._game_on_hotkey_changed())
        self.gm_hk_state = QLabel("关")
        self.gm_hk_state.setAlignment(Qt.AlignCenter)
        self.gm_hk_state.setMinimumWidth(96)
        self.gm_hk_state.setMaximumWidth(130)
        self.gm_hk_state.setObjectName("Badge")
        r1.addWidget(make_field("连发键盘热键", self.gm_hk_edit), 0)
        r1.addWidget(btn_hk, 0)
        r1.addWidget(make_field("或鼠标键切换", self.gm_mouse_trigger), 1)
        r1.addWidget(self.gm_hk_state, 0)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(10)
        self.gm_btn = Segmented(
            [("left", "左键"), ("right", "右键"), ("middle", "中键"),
             ("x1", "侧键1"), ("x2", "侧键2")], "left")
        self.gm_btn.changed.connect(lambda _: self._game_sync())
        self.gm_hold = Segmented(
            [("", "输出键"), ("left", "左键"), ("right", "右键"),
             ("middle", "中键"), ("x1", "侧键1"), ("x2", "侧键2")], "")
        self.gm_hold.changed.connect(lambda _: self._game_sync())
        self.gm_interval = Spin(5, 2000, " ms")
        self.gm_interval.setValue(45)
        self.gm_interval.valueChanged.connect(lambda _: self._game_sync())
        self.gm_jitter = Spin(0, 60, " %")
        self.gm_jitter.valueChanged.connect(lambda _: self._game_sync())
        r2.addWidget(make_field("连发输出键", self.gm_btn), 2)
        r2.addWidget(make_field("按住触发键", self.gm_hold), 2)
        r2.addWidget(make_field("间隔", self.gm_interval), 1)
        r2.addWidget(make_field("抖动", self.gm_jitter), 1)
        lay.addLayout(r2)

        lay.addWidget(Divider())

        r3 = QHBoxLayout()
        r3.setSpacing(10)
        self.gm_recoil = ToggleSwitch(False)
        self.gm_recoil.toggled.connect(lambda _: self._game_sync())
        box2 = QWidget()
        bh2 = QHBoxLayout(box2)
        bh2.setContentsMargins(0, 0, 0, 0)
        bh2.setSpacing(8)
        bh2.addWidget(self.gm_recoil)
        lab2 = QLabel("压枪")
        lab2.setObjectName("Muted")
        bh2.addWidget(lab2)
        bh2.addStretch(1)
        self.gm_px = Spin(1, 60, " px")
        self.gm_px.setValue(3)
        self.gm_px.valueChanged.connect(lambda _: self._game_sync())
        self.gm_recoil_ms = Spin(5, 500, " ms")
        self.gm_recoil_ms.setValue(30)
        self.gm_recoil_ms.valueChanged.connect(lambda _: self._game_sync())
        self.gm_ramp = Spin(0, 10000, " ms")
        self.gm_ramp.setToolTip("曲线从开始到结束的总时长；0=固定偏移")
        self.gm_ramp.valueChanged.connect(lambda _: (self._game_sync(), self._draw_curve()))
        self.gm_rand = ToggleSwitch(False)
        self.gm_rand.toggled.connect(lambda _: self._game_sync())
        r3.addWidget(box2, 0)
        r3.addWidget(make_field("每步偏移", self.gm_px), 1)
        r3.addWidget(make_field("间隔", self.gm_recoil_ms), 1)
        r3.addWidget(make_field("曲线时长", self.gm_ramp), 1)
        r3.addWidget(make_field("随机±1", self.gm_rand), 1)
        lay.addLayout(r3)

        # 曲线编辑器
        curve_head = QHBoxLayout()
        cl = QLabel("压枪曲线")
        cl.setObjectName("FieldLabel")
        curve_head.addWidget(cl)
        curve_head.addSpacing(8)
        for label, points in (
            ("直线", [(0, 1), (1, 1)]),
            ("缓起", [(0, 0.2), (0.5, 0.7), (1, 1.2)]),
            ("缓停", [(0, 1.3), (0.6, 0.8), (1, 0.1)]),
            ("先强后稳", [(0, 1.6), (0.25, 1.0), (1, 0.8)]),
            ("S 形", [(0, 0.3), (0.35, 1.2), (0.7, 0.6), (1, 1.0)]),
        ):
            b = QPushButton(label)
            b.setObjectName("Mini")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, p=points: (self._game_set_curve(p), self._draw_curve()))
            curve_head.addWidget(b)
        reset = QPushButton("重置")
        reset.setObjectName("Mini")
        reset.setCursor(Qt.PointingHandCursor)
        reset.setToolTip("恢复直线曲线并清零曲线时长")
        reset.clicked.connect(self._game_reset_curve)
        curve_head.addWidget(reset)
        self.curve_toggle = QPushButton("收起")
        self.curve_toggle.setObjectName("Mini")
        self.curve_toggle.setCursor(Qt.PointingHandCursor)
        self.curve_toggle.clicked.connect(self._game_toggle_curve)
        curve_head.addWidget(self.curve_toggle)
        curve_head.addStretch(1)
        lay.addLayout(curve_head)

        self.curve_view = QLabel()
        self.curve_view.setObjectName("Inner")
        self.curve_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.curve_view.setFixedHeight(112)
        self.curve_view.setCursor(Qt.PointingHandCursor)
        self.curve_view.setMouseTracking(True)
        self.curve_view.setToolTip("拖动节点调整曲线；空白处点击添加节点；右键删除最近节点")
        self._curve_drag_idx = -1
        self.curve_view.mousePressEvent = self._curve_press
        self.curve_view.mouseMoveEvent = self._curve_move
        self.curve_view.mouseReleaseEvent = self._curve_release
        self.curve_view.contextMenuEvent = self._curve_ctx
        lay.addWidget(self.curve_view)

        lay.addWidget(Divider())

        side_head = QHBoxLayout()
        sl = QLabel("侧键映射")
        sl.setObjectName("FieldLabel")
        side_head.addWidget(sl)
        side_head.addStretch(1)
        lay.addLayout(side_head)

        r4 = QHBoxLayout()
        r4.setSpacing(10)
        self.gm_x1 = QLineEdit()
        self.gm_x1.setPlaceholderText("按键组合，如 ctrl+r；或录制一段宏")
        self.gm_x1.setMinimumHeight(34)
        self.gm_x1.textEdited.connect(lambda _: self._game_sync())
        self.gm_macro_btn1 = QPushButton("录制宏")
        self.gm_macro_btn1.setObjectName("Mini")
        self.gm_macro_btn1.setMinimumHeight(34)
        self.gm_macro_btn1.setCursor(Qt.PointingHandCursor)
        self.gm_macro_btn1.clicked.connect(lambda: self._game_record_macro("x1"))
        self.gm_macro1_lbl = QLabel("无宏")
        self.gm_macro1_lbl.setObjectName("Hint")
        box1 = QWidget()
        h1 = QHBoxLayout(box1)
        h1.setContentsMargins(0, 0, 0, 0)
        h1.setSpacing(6)
        h1.addWidget(self.gm_x1, 1)
        h1.addWidget(self.gm_macro_btn1)
        r4.addWidget(make_field("侧键 1", box1), 1)

        self.gm_x2 = QLineEdit()
        self.gm_x2.setPlaceholderText("按键组合，如 e、f、alt")
        self.gm_x2.setMinimumHeight(34)
        self.gm_x2.textEdited.connect(lambda _: self._game_sync())
        self.gm_macro_btn2 = QPushButton("录制宏")
        self.gm_macro_btn2.setObjectName("Mini")
        self.gm_macro_btn2.setMinimumHeight(34)
        self.gm_macro_btn2.setCursor(Qt.PointingHandCursor)
        self.gm_macro_btn2.clicked.connect(lambda: self._game_record_macro("x2"))
        self.gm_macro2_lbl = QLabel("无宏")
        self.gm_macro2_lbl.setObjectName("Hint")
        box2 = QWidget()
        h2 = QHBoxLayout(box2)
        h2.setContentsMargins(0, 0, 0, 0)
        h2.setSpacing(6)
        h2.addWidget(self.gm_x2, 1)
        h2.addWidget(self.gm_macro_btn2)
        r4.addWidget(make_field("侧键 2", box2), 1)
        lay.addLayout(r4)

        ml = QHBoxLayout()
        ml.setSpacing(10)
        ml.addWidget(self.gm_macro1_lbl, 1)
        ml.addWidget(self.gm_macro2_lbl, 1)
        lay.addLayout(ml)

        r5 = QHBoxLayout()
        r5.setSpacing(10)
        self.gm_win = QLabel("生效范围：全局")
        self.gm_win.setObjectName("Muted")
        self.gm_win.setMaximumWidth(460)
        btn_pick = QPushButton("限定窗口")
        btn_pick.setObjectName("Mini")
        btn_pick.setCursor(Qt.PointingHandCursor)
        btn_pick.clicked.connect(self._game_pick_window)
        btn_all = QPushButton("改为全局")
        btn_all.setObjectName("Mini")
        btn_all.setCursor(Qt.PointingHandCursor)
        btn_all.clicked.connect(self._game_clear_window)
        r5.addWidget(self.gm_win)
        r5.addWidget(btn_pick)
        r5.addWidget(btn_all)
        r5.addStretch(1)
        lay.addLayout(r5)

        warn = QLabel(
            "一键连发：键盘热键切换，或选鼠标键单击切换。按住触发键时按连发+压枪工作。\n"
            "连发会拦掉原始鼠标事件并由程序重发。带反作弊的游戏会检测注入，风险自负。")
        warn.setObjectName("Hint")
        warn.setWordWrap(True)
        lay.addWidget(warn)

        hv.addWidget(card)
        hv.addStretch(1)
        scroll.setWidget(holder)
        v.addWidget(scroll)
        self._game_load()
        QTimer.singleShot(120, self._draw_curve)
        return page

    def _game_load(self) -> None:
        allowed = set(gamemod.GameConfig().__dict__.keys())
        game_raw = self.cfg.game if isinstance(self.cfg.game, dict) else {}
        raw = {k: v for k, v in game_raw.items() if k in allowed}
        g = gamemod.GameConfig.from_dict(raw)
        g.rapid_enabled = False
        self.game_cfg = g
        self.gm_btn.set_value(g.rapid_button, emit=False)
        self.gm_hold.set_value(g.rapid_hold_button, emit=False)
        self.gm_interval.setValue(max(5, g.rapid_interval_ms))
        self.gm_jitter.setValue(max(0, g.rapid_jitter_pct))
        self.gm_recoil.setChecked(g.recoil_enabled)
        self.gm_px.setValue(max(1, g.recoil_px))
        self.gm_recoil_ms.setValue(max(5, g.recoil_interval_ms))
        self.gm_ramp.setValue(max(0, g.recoil_ramp_ms))
        self.gm_rand.setChecked(g.recoil_random)
        self.gm_x1.setText(g.map_x1)
        self.gm_x2.setText(g.map_x2)
        self.gm_macro1_lbl.setText(self._macro_summary(g.macro_x1))
        self.gm_macro2_lbl.setText(self._macro_summary(g.macro_x2))
        self.gm_hk_edit.setText(g.rapid_hotkey)
        self.gm_mouse_trigger.set_value(g.rapid_trigger_mouse, emit=False)
        self._game_sync()
        self._game_update_scope()
        self._game_update_hotkey_state()
        if hasattr(self, "gm_status") and not (self.game_engine and self.game_engine.is_alive()):
            self.gm_status.setText("未启动")
            self.gm_status.setToolTip("")
            self.gm_status.setStyleSheet("")
            if hasattr(self, "gm_start"):
                self.gm_start.setText("▶  启动")
        if getattr(self, "mode", "") == "game":
            self._game_ensure_hotkey()
        if hasattr(self, "curve_view"):
            self._draw_curve()

    def _game_sync(self) -> None:
        if not hasattr(self, "gm_btn"):
            return
        self.game_cfg = gamemod.GameConfig(
            rapid_enabled=self.game_cfg.rapid_enabled if self.game_cfg else False,
            rapid_button=self.gm_btn.value(),
            rapid_interval_ms=max(5, self.gm_interval.value()),
            rapid_jitter_pct=max(0, self.gm_jitter.value()),
            rapid_hold_button=self.gm_hold.value(),
            recoil_enabled=self.gm_recoil.isChecked(),
            recoil_px=max(1, self.gm_px.value()),
            recoil_interval_ms=max(5, self.gm_recoil_ms.value()),
            recoil_random=self.gm_rand.isChecked(),
            recoil_curve=list(self.game_cfg.recoil_curve or []) if self.game_cfg else [],
            recoil_ramp_ms=max(0, self.gm_ramp.value()),
            map_x1=self.gm_x1.text().strip(),
            map_x2=self.gm_x2.text().strip(),
            macro_x1=list(self.game_cfg.macro_x1 or []) if self.game_cfg else [],
            macro_x2=list(self.game_cfg.macro_x2 or []) if self.game_cfg else [],
            rapid_hotkey=self.gm_hk_edit.text().strip(),
            rapid_trigger_mouse=self.gm_mouse_trigger.value(),
            target_hwnd=self.game_cfg.target_hwnd if self.game_cfg else 0,
        )
        self.cfg.game = self.game_cfg.__dict__.copy()
        self._save_timer.start()

    def _macro_summary(self, actions: list) -> str:
        if not actions:
            return "无宏 · 点「录制宏」可绑定一段操作"
        names = {"click": "点击", "key": "按键", "text": "文本", "delay": "等待",
                 "wheel": "滚轮", "drag": "拖拽"}
        parts = [names.get(a.get("kind"), "动作") if isinstance(a, dict) else "动作"
                 for a in actions[:6]]
        return f"宏 · {len(actions)} 步：{' → '.join(parts)}"

    def _game_record_macro(self, side: str) -> None:
        """录制侧键宏：用独立录制器，点同一个按钮结束。"""
        if getattr(self, "_macro_side", None):
            self._finish_macro_recording()
            return
        self._macro_side = side
        self._macro_events: list = []
        self.gm_macro_btn1.setText("■ 停止录制") if side == "x1" else self.gm_macro_btn2.setText("■ 停止录制")
        self._toast("开始录制侧键宏：屏幕点击 / 按键 / 滚轮，再点按钮结束", theme.COLORS["warn"])
        self._macro_recorder = winapi.Recorder(
            lambda k, p, t: self._macro_events.append((k, p, t)))
        self._macro_recorder.start()

    def _finish_macro_recording(self) -> None:
        side = getattr(self, "_macro_side", "")
        rec = getattr(self, "_macro_recorder", None)
        if rec:
            rec.stop()
            rec.join(0.5)
            self._macro_recorder = None
        events = list(getattr(self, "_macro_events", []))
        acts = []
        for i, (kind, payload, ts) in enumerate(events):
            delay = 0
            if i + 1 < len(events):
                delay = min(60000, int(max(0.0, events[i + 1][2] - ts) * 1000))
            if kind == "click":
                x, y, btn = payload
                acts.append({"kind": "click", "x": x, "y": y, "button": btn,
                             "count": 1, "interval_ms": 100, "hold_ms": 20,
                             "delay_after_ms": delay})
            elif kind == "key":
                acts.append({"kind": "key", "keys": payload[0], "key_hold_ms": 30,
                             "delay_after_ms": delay})
            elif kind == "wheel":
                if len(payload) >= 4:
                    x, y, n, d = payload[:4]
                else:
                    x, y = winapi.cursor_pos()
                    n, d = payload
                acts.append({"kind": "wheel", "x": x, "y": y, "wheel_amount": n,
                             "wheel_dir": d, "delay_after_ms": delay})
        if not self.game_cfg:
            self._game_load()
        if side == "x1":
            self.game_cfg.macro_x1 = acts
            self.gm_macro1_lbl.setText(self._macro_summary(acts))
            self.gm_macro_btn1.setText("录制宏")
        else:
            self.game_cfg.macro_x2 = acts
            self.gm_macro2_lbl.setText(self._macro_summary(acts))
            self.gm_macro_btn2.setText("录制宏")
        self._game_sync()
        self._toast(f"侧键 {side.upper()} 已绑定 {len(acts)} 步宏" if acts else "未录到操作",
                    theme.COLORS["ok"] if acts else theme.COLORS["warn"])
        self._macro_side = ""

    def _game_pick_window(self) -> None:
        self._game_pick = True
        self._start_pick_window()

    def _game_clear_window(self) -> None:
        if self.game_cfg:
            self.game_cfg.target_hwnd = 0
            self.cfg.game = self.game_cfg.__dict__.copy()
        self._game_update_scope()
        self._save_timer.start()

    def _game_update_scope(self) -> None:
        hwnd = self.game_cfg.target_hwnd if self.game_cfg else 0
        info = winapi.window_info(hwnd) if hwnd else {}
        full = f"生效范围：{info['title']}" if info else "生效范围：全局"
        fm = QFontMetrics(self.gm_win.font())
        self.gm_win.setText(fm.elidedText(full, Qt.ElideRight, 440))
        self.gm_win.setToolTip(full)

    def _game_update_hotkey_state(self) -> None:
        if not hasattr(self, "gm_hk_state"):
            return
        on = bool(self.game_cfg and self.game_cfg.rapid_enabled)
        key = self.gm_hk_edit.text().strip() if hasattr(self, "gm_hk_edit") else ""
        mouse = self.gm_mouse_trigger.value() if hasattr(self, "gm_mouse_trigger") else ""
        label = f"{gamemod.BTN_NAMES.get(mouse, '鼠标键')}" if mouse else (key or "未设置热键")
        full = f"{label} · {'开' if on else '关'}"
        fm = QFontMetrics(self.gm_hk_state.font())
        self.gm_hk_state.setText(fm.elidedText(full, Qt.ElideMiddle, 118))
        self.gm_hk_state.setToolTip(full)
        self.gm_hk_state.setStyleSheet(
            f"background:{'rgba(53,208,127,0.16)' if on else theme.CURRENT['badge']};"
            f"color:{theme.COLORS['ok'] if on else theme.CURRENT['badge_text']};"
            f"border-radius:9px;padding:3px 8px;font-weight:700;font-size:11px;")
        if hasattr(self, "gm_fire"):
            self.gm_fire.setText(f"连发：{'开' if on else '关'}")
            self.gm_fire.setStyleSheet(
                f"color:{theme.COLORS['ok'] if on else theme.CURRENT['badge_text']};"
                f"font-weight:700;")

    def _game_on_rapid_toggled(self, _on=False) -> None:
        """旧的 toggle 回调保留兼容，实际开关在 GameEngine.on_toggle。"""
        self._game_sync()
        self._game_update_hotkey_state()

    def _game_on_hotkey_changed(self, _arg=None) -> None:
        self._game_sync()
        self._game_update_hotkey_state()
        self._game_ensure_hotkey()

    def _game_capture_hotkey(self) -> None:
        if getattr(self, "_capture_game_hotkey", False):
            rec = getattr(self, "_hotkey_recorder", None)
            if rec:
                rec.stop()
                self._hotkey_recorder = None
            self._capture_game_hotkey = False
            self._toast("已取消热键捕获")
            return
        self._toast("请按下组合键（Esc 取消）", theme.COLORS["warn"])
        self._capture_game_hotkey = True
        self._hotkey_recorder = winapi.Recorder(
            lambda k, p, t: self.bridge.game_key_captured.emit(p[0] if k == "key" else ""))
        self._hotkey_recorder.start()

    def _on_game_key_captured(self, combo: str) -> None:
        if not getattr(self, "_capture_game_hotkey", False) or not combo:
            return
        rec = getattr(self, "_hotkey_recorder", None)
        if rec:
            rec.stop()
            self._hotkey_recorder = None
        self._capture_game_hotkey = False
        if combo.lower() in ("esc", "escape"):
            self._toast("已取消")
            return
        self.gm_hk_edit.setText(combo)
        self._game_on_hotkey_changed()
        self._toast(f"热键已设为 {combo}")

    def _game_ensure_hotkey(self) -> None:
        key = self.gm_hk_edit.text().strip() if hasattr(self, "gm_hk_edit") else "F9"
        mod, vk = winapi.parse_hotkey(key)
        if not vk or vk in (winapi.VK_F6, winapi.VK_F7, winapi.VK_F8):
            if self.game_hotkeys:
                self.game_hotkeys.stop()
                self.game_hotkeys = None
                self._game_hotkey_vk = 0
            return
        signature = (mod, vk)
        if self.game_hotkeys and self._game_hotkey_vk == signature:
            return
        if self.game_hotkeys:
            self.game_hotkeys.stop()
            self.game_hotkeys = None
        self._game_hotkey_vk = signature
        self.game_hotkeys = winapi.HotkeyWorker(
            {99: (mod, vk)}, lambda _hid: self.bridge.game_hotkey.emit(key))
        self.game_hotkeys.start()
        QTimer.singleShot(300, self._check_game_hotkey)

    def _check_game_hotkey(self) -> None:
        if self.game_hotkeys and self.game_hotkeys.failed:
            self._toast(f"{self.gm_hk_edit.text()} 被其他程序占用，换一个键",
                        theme.COLORS["danger"])

    def _on_game_toggled(self, on: bool) -> None:
        if self.game_cfg:
            self.game_cfg.rapid_enabled = bool(on)
            self.cfg.game = self.game_cfg.__dict__.copy()
        self._game_update_hotkey_state()
        self._toast(f"一键连发：{'开' if on else '关'}")

    def _on_game_hotkey(self, _key: str = "") -> None:
        if self.mode != "game":
            return
        if not (self.game_engine and self.game_engine.is_alive()):
            self._game_start_engine()
        else:
            self.game_cfg.rapid_enabled = not self.game_cfg.rapid_enabled
            self.cfg.game = self.game_cfg.__dict__.copy()
        self._game_update_hotkey_state()
        state = "开" if self.game_cfg.rapid_enabled else "关"
        self._toast(f"一键连发：{state}",
                    theme.COLORS["ok"] if self.game_cfg.rapid_enabled else theme.COLORS["warn"])

    def _game_start_engine(self) -> None:
        if self.runner and self.runner.running:
            self.runner.stop()
        if self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
        if not self.game_cfg:
            self._game_load()
        self._game_sync()
        self.game_cfg.rapid_enabled = True
        self.cfg.game = self.game_cfg.__dict__.copy()
        self._game_gen += 1
        gen = self._game_gen
        self.game_engine = gamemod.GameEngine(
            lambda: self.game_cfg,
            on_toggle=lambda on, gen=gen: (
                self.bridge.game_toggled.emit(bool(on))
                if gen == self._game_gen else None),
        )
        self.game_engine.start()
        QTimer.singleShot(300, self._game_check)
        self.gm_start.setText("■  停止")
        self.gm_status.setText("运行中")
        self.gm_status.setToolTip("")
        self.gm_status.setStyleSheet(f"color:{theme.COLORS['ok']};")
        self._game_update_hotkey_state()

    # ---------- 压枪曲线 ----------
    def _game_set_curve(self, points: list) -> None:
        if self.game_cfg:
            self.game_cfg.recoil_curve = [[float(a), float(b)] for a, b in points]
            self.cfg.game = self.game_cfg.__dict__.copy()
            self._save_timer.start()

    def _game_reset_curve(self) -> None:
        self.gm_ramp.setValue(0)
        self._game_set_curve([[0, 1], [1, 1]])
        self._draw_curve()
        self._toast("压枪曲线已重置")

    def _game_toggle_curve(self) -> None:
        show = self.curve_view.isHidden()
        self.curve_view.setVisible(show)
        self.curve_toggle.setText("收起" if show else "展开")
        if show:
            QTimer.singleShot(0, self._draw_curve)

    def _draw_curve(self) -> None:
        if not hasattr(self, "curve_view"):
            return
        from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath, QPixmap
        from PySide6.QtCore import QPointF, QRectF
        w, h = self.curve_view.width(), self.curve_view.height()
        pm = QPixmap(max(100, w), max(52, h))
        pm.fill(QColor(theme.CURRENT["inner"]))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(8, 8, pm.width() - 16, pm.height() - 28)
        p.setPen(QPen(QColor(theme.CURRENT["stroke2"]), 1))
        p.drawRect(rect)
        for i in range(1, 4):
            y = rect.top() + rect.height() * i / 4
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

        pts = (self.game_cfg.recoil_curve if self.game_cfg else []) or [[0, 1], [1, 1]]
        maxv = max(1.5, max(float(v) for _, v in pts))
        path = QPainterPath()
        for i, (tx, ty) in enumerate(pts):
            x = rect.left() + rect.width() * float(tx)
            y = rect.bottom() - rect.height() * (float(ty) / maxv)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        p.setPen(QPen(QColor(theme.CURRENT["accent"]), 2.5))
        p.drawPath(path)
        for tx, ty in pts:
            x = rect.left() + rect.width() * float(tx)
            y = rect.bottom() - rect.height() * (float(ty) / maxv)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.CURRENT["accent"]))
            p.drawEllipse(QRectF(x - 4, y - 4, 8, 8))
        p.setPen(QPen(QColor(theme.CURRENT["faint"]), 1))
        p.drawText(QRectF(rect.left(), rect.bottom() + 1, rect.width(), 14),
                   Qt.AlignLeft, f"0ms · 倍率 {maxv:.1f}x")
        p.drawText(QRectF(rect.left(), rect.bottom() + 1, rect.width(), 14),
                   Qt.AlignRight, f"{self.gm_ramp.value()}ms")
        p.end()
        self.curve_view.setPixmap(pm)

    def _curve_rect(self):
        from PySide6.QtCore import QRectF
        return QRectF(8, 8, max(20, self.curve_view.width() - 16),
                      max(20, self.curve_view.height() - 28))

    def _curve_pos(self, event) -> tuple[float, float]:
        rect = self._curve_rect()
        pts = (self.game_cfg.recoil_curve if self.game_cfg else []) or []
        maxv = max(1.5, max((float(v) for _, v in pts), default=1.5))
        x = min(1.0, max(0.0, (event.position().x() - rect.left()) / rect.width()))
        y = max(0.0, min(maxv, (rect.bottom() - event.position().y()) / rect.height() * maxv))
        return round(float(x), 3), round(float(y), 3)

    def _curve_hit(self, event) -> int:
        rect = self._curve_rect()
        pts = (self.game_cfg.recoil_curve if self.game_cfg else []) or []
        maxv = max(1.5, max((float(v) for _, v in pts), default=1.5))
        best, best_d = -1, 14.0 ** 2
        pos = event.position() if hasattr(event, "position") else event.pos()
        for i, (tx, ty) in enumerate(pts):
            x = rect.left() + rect.width() * float(tx)
            y = rect.bottom() - rect.height() * (float(ty) / maxv)
            d = (pos.x() - x) ** 2 + (pos.y() - y) ** 2
            if d < best_d:
                best, best_d = i, d
        return best

    def _curve_press(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        pts = [list(p) for p in ((self.game_cfg.recoil_curve if self.game_cfg else []) or [])]
        if not pts:
            pts = [[0.0, 1.0], [1.0, 1.0]]
        idx = self._curve_hit(event)
        if idx < 0:
            x, y = self._curve_pos(event)
            pts.append([x, y])
            pts.sort(key=lambda p: p[0])
            idx = next(i for i, p in enumerate(pts) if p[0] == x and p[1] == y)
        self._curve_drag_idx = idx
        self._game_set_curve(pts)
        self._draw_curve()

    def _curve_move(self, event) -> None:
        if self._curve_drag_idx < 0 or not (event.buttons() & Qt.LeftButton):
            return
        pts = [list(p) for p in ((self.game_cfg.recoil_curve if self.game_cfg else []) or [])]
        if not (0 <= self._curve_drag_idx < len(pts)):
            return
        x, y = self._curve_pos(event)
        i = self._curve_drag_idx
        lo = pts[i - 1][0] + 0.005 if i > 0 else 0.0
        hi = pts[i + 1][0] - 0.005 if i < len(pts) - 1 else 1.0
        pts[i] = [round(min(hi, max(lo, x)), 3), y]
        self._game_set_curve(pts)
        self._draw_curve()
        self.curve_view.setToolTip(f"节点 {i + 1}: {pts[i][0]:.2f} · {pts[i][1]:.2f}x")

    def _curve_release(self, event) -> None:
        if self._curve_drag_idx >= 0:
            self._curve_drag_idx = -1
            self._save_timer.start()

    def _curve_ctx(self, event) -> None:
        pts = [list(p) for p in ((self.game_cfg.recoil_curve if self.game_cfg else []) or [])]
        if len(pts) <= 2:
            self._toast("至少保留两个节点", theme.COLORS["warn"])
            return
        idx = self._curve_hit(event)
        if idx < 0:
            return
        pts.pop(idx)
        self._curve_drag_idx = -1
        self._game_set_curve(pts)
        self._draw_curve()

    def _toast(self, text: str, color: str = "") -> None:
        if not hasattr(self, "_toast_lbl"):
            lbl = QLabel(self)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setObjectName("Toast")
            self._toast_lbl = lbl
        lbl = self._toast_lbl
        fg = color or theme.COLORS["accent"]
        lbl.setText(text)
        lbl.setStyleSheet(
            f"background:{theme.CURRENT['panel']};color:{fg};"
            f"border:1px solid {theme.CURRENT['stroke2']};border-radius:10px;"
            f"padding:8px 18px;font-size:13px;font-weight:700;")
        lbl.adjustSize()
        w = max(240, lbl.width() + 36)
        lbl.setGeometry((self.width() - w) // 2, 66, w, 38)
        lbl.show()
        lbl.raise_()
        QTimer.singleShot(1900, lbl.hide)

    def _game_toggle(self) -> None:
        if self.game_engine and self.game_engine.is_alive():
            self._game_stop()
            return
        self._game_start_engine()

    def _game_toggle_rapid(self) -> None:
        if not self.game_cfg:
            return
        if not (self.game_engine and self.game_engine.is_alive()):
            self._toast("先点「启动」开启游戏引擎", theme.COLORS["warn"])
            return
        self.game_cfg.rapid_enabled = not self.game_cfg.rapid_enabled
        self.cfg.game = self.game_cfg.__dict__.copy()
        self._game_sync()
        self._game_update_hotkey_state()
        self._toast(f"连发：{'开' if self.game_cfg.rapid_enabled else '关'}")

    def _game_check(self) -> None:
        if self.game_engine and self.game_engine.error:
            err = self.game_engine.error
            self._game_stop()
            self.gm_status.setText(f"启动失败：{err}")
            self.gm_status.setToolTip(err)
            self.gm_status.setStyleSheet(f"color:{theme.COLORS['danger']};")
            self._log(f"游戏引擎启动失败：{err}", theme.COLORS["danger"])
            self._toast("游戏引擎启动失败，详见日志", theme.COLORS["danger"])

    def _game_stop(self) -> None:
        self._game_gen += 1
        if self.game_engine:
            self.game_engine.stop()
            self.game_engine = None
        if self.game_cfg and self.game_cfg.rapid_enabled:
            self.game_cfg.rapid_enabled = False
            self._game_sync()
        if hasattr(self, "gm_start"):
            self.gm_start.setText("▶  启动")
            self.gm_status.setText("未启动")
            self.gm_status.setToolTip("")
            self.gm_status.setStyleSheet("")
            self._game_update_hotkey_state()
        if hasattr(self, "curve_view"):
            self._draw_curve()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "curve_view") and self.curve_view.isVisible():
            QTimer.singleShot(0, self._draw_curve)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._titlebar_done:
            winapi.apply_dark_titlebar(int(self.winId()), theme.THEME_NAME == "dark")
            self._titlebar_done = True
            self._refresh_profile_combo()

    def closeEvent(self, event):
        if self.picker is not None:
            self.picker.close()
            self.picker = None
        if self.region_picker is not None:
            rp = self.region_picker
            self.region_picker = None
            rp.blockSignals(True)
            rp.close()
        if self.cfg.close_to_tray and self.tray is not None and not self._really_quit:
            if self.game_engine:
                self._game_stop()
            event.ignore()
            self.hide()
            self.tray.showMessage(
                APP_NAME,
                "已最小化到托盘 · F6 开始/停止 · "
                f"{self.gm_hk_edit.text().strip() if hasattr(self, 'gm_hk_edit') else 'F9'} 一键连发",
                QSystemTrayIcon.Information, 2500)
            return
        if self.tray is not None:
            self.tray.hide()
        if self.runner and self.runner.running:
            self.runner.stop()
            for r in self.runner.runners:
                r.wait(1200)
        if self.recorder and self.recorder.is_alive():
            self.recorder.stop()
        for rec_name in ("_capture_recorder", "_macro_recorder", "_hotkey_recorder"):
            rec = getattr(self, rec_name, None)
            if rec and rec.is_alive():
                rec.stop()
        if self.simple_runner and self.simple_runner.isRunning():
            self.simple_runner.stop()
            self.simple_runner.wait(1200)
        self._game_stop()
        try:
            self.hotkeys.stop()
        except Exception:
            pass
        try:
            if getattr(self, "game_hotkeys", None):
                self.game_hotkeys.stop()
        except Exception:
            pass
        self.save_profile()
        super().closeEvent(event)


def _peek_theme() -> str:
    try:
        if STATE_PATH.exists():
            name = json.loads(STATE_PATH.read_text(encoding="utf-8")).get("profile")
            if name:
                p = PROFILE_DIR / f"{_safe_name(name)}.json"
                if p.exists():
                    return (json.loads(p.read_text(encoding="utf-8")).get("config") or {}).get(
                        "theme", "light")
    except Exception:
        pass
    return "light"


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    theme.set_theme(_peek_theme())
    app.setStyleSheet(theme.qss())
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
