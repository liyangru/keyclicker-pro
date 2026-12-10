"""动作模型与宏执行引擎（v3：条件动作 + 多任务组并行）。"""
from __future__ import annotations

import copy
import random
import threading
import time
from dataclasses import dataclass, asdict, field

from PySide6.QtCore import QObject, QThread, Signal

import winapi

BUTTON_LABELS = {"left": "左键", "right": "右键", "middle": "中键",
                 "x1": "侧键1", "x2": "侧键2"}
KEY_MODES = {"press": "按下并松开", "down": "仅按下", "up": "仅松开"}
COND_KINDS = {
    "none": "无条件", "color": "找色（最快）", "image": "找图（最快·固定画面）",
    "ocr": "找文字（慢·任意字体）", "window": "窗口标题",
    "wstate": "窗口状态（正常/最小化/最大化）",
}

KIND_META = {
    "click": {"label": "鼠标点击", "short": "点击", "color": "#6D8BFF"},
    "key": {"label": "键盘按键", "short": "按键", "color": "#A16BFF"},
    "text": {"label": "输入文本", "short": "文本", "color": "#35D07F"},
    "delay": {"label": "等待", "short": "等待", "color": "#FFB020"},
    "move": {"label": "鼠标移动", "short": "移动", "color": "#4FC3F7"},
    "wheel": {"label": "滚轮滚动", "short": "滚轮", "color": "#FF8A65"},
    "drag": {"label": "鼠标拖拽", "short": "拖拽", "color": "#F06292"},
    "loop": {"label": "循环块", "short": "循环", "color": "#4DD0A6"},
    "if": {"label": "条件块", "short": "条件", "color": "#FFA726"},
}


@dataclass
class Action:
    kind: str = "click"
    enabled: bool = True
    delay_after_ms: int = 0
    note: str = ""

    # click / move
    x: int = 0
    y: int = 0
    button: str = "left"
    count: int = 1
    interval_ms: int = 100
    hold_ms: int = 20
    smooth: bool = False

    # key
    keys: str = "enter"
    key_mode: str = "press"
    key_hold_ms: int = 30
    key_repeat: int = 1
    key_interval_ms: int = 120

    # text
    text: str = ""
    text_interval_ms: int = 15

    # delay
    wait_ms: int = 500

    # wheel
    wheel_dir: str = "down"
    wheel_amount: int = 3

    # drag
    x2: int = 0
    y2: int = 0
    drag_ms: int = 300

    # 条件
    cond: str = "none"
    cond_x: int = 0
    cond_y: int = 0
    cond_x2: int = 0
    cond_y2: int = 0
    cond_color: str = "#FFFFFF"
    cond_tol: int = 12
    cond_title: str = ""
    cond_image: str = ""
    cond_threshold: int = 86          # 找图相似度阈值（百分比）
    cond_text: str = ""               # OCR 要找的文字
    cond_match: str = "contains"      # contains / exact / regex
    cond_ocr_conf: int = 60           # OCR 置信度阈值（百分比）
    cond_fail: str = "skip"
    cond_hit_x: int = 0               # 运行时：命中位置（找图/OCR）
    cond_hit_y: int = 0
    cond_hit_valid: bool = False       # 命中 (0,0) 也是有效命中
    use_hit_point: bool = False       # 命中后把动作坐标改为命中点
    hit_offset_x: int = 0
    hit_offset_y: int = 0

    # 容器动作（loop / if）
    children: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "Action":
        if not isinstance(d, dict):
            d = {}
        a = cls()
        int_fields = {
            "delay_after_ms", "x", "y", "count", "interval_ms", "hold_ms",
            "key_hold_ms", "key_repeat", "key_interval_ms", "text_interval_ms",
            "wait_ms", "wheel_amount", "x2", "y2", "drag_ms", "cond_x", "cond_y",
            "cond_x2", "cond_y2", "cond_tol", "cond_threshold", "cond_ocr_conf",
            "cond_hit_x", "cond_hit_y", "hit_offset_x", "hit_offset_y",
        }
        bool_fields = {"enabled", "smooth", "use_hit_point", "cond_hit_valid"}
        str_fields = {
            "kind", "note", "button", "keys", "key_mode", "text", "wheel_dir",
            "cond", "cond_color", "cond_title", "cond_image", "cond_text",
            "cond_match", "cond_fail",
        }
        for k, v in d.items():
            if k == "children" or not hasattr(a, k):
                continue
            try:
                if k in int_fields:
                    v = int(v)
                elif k in bool_fields:
                    v = (v.strip().lower() in ("1", "true", "yes", "on")
                         if isinstance(v, str) else bool(v))
                elif k in str_fields:
                    v = str(v)
            except (TypeError, ValueError):
                continue
            setattr(a, k, v)
        raw_children = d.get("children")
        if not isinstance(raw_children, list):
            raw_children = []
        a.children = [Action.from_dict(x) for x in raw_children if isinstance(x, dict)]
        if a.kind not in KIND_META:
            a.kind = "click"
        if a.button not in BUTTON_LABELS:
            a.button = "left"
        if a.cond == "pixel":
            a.cond = "color"
            a.cond_x2, a.cond_y2 = a.cond_x, a.cond_y
        elif a.cond == "region":
            a.cond = "color"
        if a.cond not in COND_KINDS:
            a.cond = "none"
        a.cond_hit_valid = False
        return a

    def to_dict(self) -> dict:
        d = asdict(self)
        d["children"] = [c.to_dict() for c in self.children]
        return d

    @property
    def is_container(self) -> bool:
        return self.kind in ("loop", "if")

    # ------------------------------------------------------------ 展示
    def title(self) -> str:
        if self.note.strip():
            return self.note.strip()
        if self.kind == "click":
            return f"{BUTTON_LABELS[self.button]}点击"
        if self.kind == "key":
            return self.keys.upper() if len(self.keys) <= 12 else self.keys
        if self.kind == "text":
            t = self.text.strip().replace("\n", " ")
            return f"输入「{t[:10]}{'…' if len(t) > 10 else ''}」" if t else "输入文本"
        if self.kind == "delay":
            return f"等待 {self.wait_ms / 1000:.1f}s"
        if self.kind == "move":
            return "移动鼠标"
        if self.kind == "wheel":
            return f"滚轮{'上' if self.wheel_dir == 'up' else '下'}滚 {self.wheel_amount}"
        if self.kind == "drag":
            return "拖拽"
        if self.kind == "loop":
            return f"循环 {max(1, self.count)} 次（{len(self.children)} 步）"
        if self.kind == "if":
            return f"如果 {COND_KINDS.get(self.cond, '')}（{len(self.children)} 步）"
        return KIND_META.get(self.kind, {}).get("label", "动作")

    def summary(self) -> str:
        if self.kind == "click":
            s = f"{self.x}, {self.y} · {BUTTON_LABELS[self.button]} ×{self.count} · {self.interval_ms}ms"
        elif self.kind == "key":
            s = f"{self.keys} ×{self.key_repeat} · {self.key_interval_ms}ms"
            if self.key_mode != "press":
                s += f" · {KEY_MODES.get(self.key_mode, '')}"
        elif self.kind == "text":
            s = f"{len(self.text)} 个字符"
        elif self.kind == "delay":
            s = f"{self.wait_ms} ms"
        elif self.kind == "move":
            s = f"→ {self.x}, {self.y}" + (" · 平滑" if self.smooth else "")
        elif self.kind == "wheel":
            s = f"{self.x}, {self.y} · {'向上' if self.wheel_dir == 'up' else '向下'} {self.wheel_amount} 格"
        elif self.kind == "drag":
            s = f"{self.x},{self.y} → {self.x2},{self.y2} · {self.drag_ms}ms"
        elif self.kind == "loop":
            s = f"重复 {max(1, self.count)} 次 · 间隔 {self.interval_ms}ms · 内含 {len(self.children)} 步"
        elif self.kind == "if":
            s = f"{COND_KINDS.get(self.cond, '')} 成立才执行 · 内含 {len(self.children)} 步"
        else:
            s = ""
        if self.cond != "none":
            tag = COND_KINDS[self.cond]
            if self.cond == "color" and (self.cond_x2 > self.cond_x or self.cond_y2 > self.cond_y):
                tag = "找色·区域"
            elif self.cond == "image":
                tag = "找图"
            s = f"⟨{tag}⟩ " + s
        if self.delay_after_ms:
            s += f" · 等 {self.delay_after_ms / 1000:.1f}s"
        return s

    def estimate_ms(self) -> int:
        if self.kind == "click":
            return (max(1, self.count) - 1) * max(1, self.interval_ms) + \
                   max(1, self.count) * max(0, self.hold_ms) + self.delay_after_ms
        if self.kind == "key":
            n = max(1, len([c for c in self.keys.split(",") if c.strip()]))
            return max(1, self.key_repeat) * n * (max(0, self.key_hold_ms)
                                                  + max(1, self.key_interval_ms)) + self.delay_after_ms
        if self.kind == "text":
            return len(self.text) * max(0, self.text_interval_ms) + self.delay_after_ms
        if self.kind == "delay":
            return self.wait_ms + self.delay_after_ms
        if self.kind == "move":
            return (300 if self.smooth else 30) + self.delay_after_ms
        if self.kind == "wheel":
            return 30 + self.delay_after_ms
        if self.kind == "drag":
            return self.drag_ms + 60 + self.delay_after_ms
        if self.kind == "loop":
            inner = sum(c.estimate_ms() for c in self.children if c.enabled)
            n = max(1, self.count)
            return n * inner + max(0, n - 1) * max(0, self.interval_ms) + self.delay_after_ms
        if self.kind == "if":
            inner = sum(c.estimate_ms() for c in self.children if c.enabled)
            return inner + self.delay_after_ms
        return self.delay_after_ms


@dataclass
class TaskGroup:
    """一个任务组 = 一个目标窗口 + 一串动作，可与其他组并行。"""

    name: str = "任务组 1"
    enabled: bool = True
    target_hwnd: int = 0
    actions: list[Action] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "TaskGroup":
        if not isinstance(d, dict):
            d = {}
        g = cls()
        g.name = str(d.get("name") or "任务组")
        ev = d.get("enabled", True)
        g.enabled = (ev.strip().lower() in ("1", "true", "yes", "on")
                     if isinstance(ev, str) else bool(ev))
        try:
            g.target_hwnd = int(d.get("target_hwnd") or 0)
        except (TypeError, ValueError):
            g.target_hwnd = 0
        raw_actions = d.get("actions")
        if not isinstance(raw_actions, list):
            raw_actions = []
        g.actions = [Action.from_dict(x) for x in raw_actions if isinstance(x, dict)]
        return g

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "target_hwnd": self.target_hwnd,
            "actions": [a.to_dict() for a in self.actions],
        }


@dataclass
class RunConfig:
    order: str = "sequential"
    loops: int = 1
    loop_interval_ms: int = 0
    start_delay_ms: int = 0
    background: bool = False
    target_hwnd: int = 0
    use_child: bool = True
    coord_space: str = "auto"        # auto / screen / window / scale
    scale_ref_w: int = 0              # scale 模式：录制时窗口客户区尺寸
    scale_ref_h: int = 0
    follow_cursor: bool = False
    jitter: bool = False
    jitter_pct: int = 15
    offset_px: int = 0
    theme: str = "light"
    close_to_tray: bool = True
    mode: str = "macro"
    game: dict = field(default_factory=dict)


# ================================================================ 条件判断

def coord_mode(cfg: RunConfig) -> str:
    """auto = 有绑定窗口就用客户区，有基准尺寸就自动缩放；没窗口退回屏幕坐标。"""
    if cfg.coord_space == "auto":
        if not cfg.target_hwnd:
            return "screen"
        if cfg.scale_ref_w and cfg.scale_ref_h:
            return "scale"
        return "window"
    if cfg.coord_space == "scale" and (not cfg.target_hwnd
                                      or not cfg.scale_ref_w or not cfg.scale_ref_h):
        return "window" if cfg.target_hwnd else "screen"
    return cfg.coord_space


def _cond_coords(a: Action, cfg: RunConfig) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = a.cond_x, a.cond_y, a.cond_x2, a.cond_y2
    mode = coord_mode(cfg)
    if mode == "scale" and cfg.target_hwnd and cfg.scale_ref_w and cfg.scale_ref_h:
        cw, ch = winapi.client_rect_size(cfg.target_hwnd)
        x1 = int(round(x1 * cw / cfg.scale_ref_w)); y1 = int(round(y1 * ch / cfg.scale_ref_h))
        x2 = int(round(x2 * cw / cfg.scale_ref_w)); y2 = int(round(y2 * ch / cfg.scale_ref_h))
        tx1, ty1 = winapi.client_to_screen(cfg.target_hwnd, x1, y1)
        tx2, ty2 = winapi.client_to_screen(cfg.target_hwnd, x2, y2)
        return tx1, ty1, tx2, ty2
    if mode == "window" and cfg.target_hwnd:
        tx1, ty1 = winapi.client_to_screen(cfg.target_hwnd, x1, y1)
        tx2, ty2 = winapi.client_to_screen(cfg.target_hwnd, x2, y2)
        return tx1, ty1, tx2, ty2
    return x1, y1, x2, y2


def check_condition(a: Action, cfg: RunConfig) -> tuple[bool, str]:
    if a.cond == "none":
        return True, ""
    mode = coord_mode(cfg)
    if a.cond == "color":
        if a.cond_x == 0 and a.cond_y == 0 and a.cond_x2 == 0 and a.cond_y2 == 0:
            vx, vy, vw, vh = winapi.virtual_screen()
            x1, y1, x2, y2 = vx, vy, vx + vw - 1, vy + vh - 1
        else:
            x1, y1, x2, y2 = _cond_coords(a, cfg)
        if x2 <= x1 and y2 <= y1:
            ok = winapi.color_match(x1, y1, a.cond_color, a.cond_tol)
            return ok, f"{x1},{y1} 处不是 {a.cond_color}（容差 {a.cond_tol}）"
        hit = winapi.find_color(x1, y1, x2, y2, a.cond_color, a.cond_tol)
        if hit:
            hx, hy = hit
            if mode in ("window", "scale") and cfg.target_hwnd:
                hx, hy = winapi.screen_to_client(cfg.target_hwnd, hx, hy)
                if mode == "scale" and cfg.scale_ref_w and cfg.scale_ref_h:
                    cw, ch = winapi.client_rect_size(cfg.target_hwnd)
                    hx = int(round(hx * cfg.scale_ref_w / cw))
                    hy = int(round(hy * cfg.scale_ref_h / ch))
            a.cond_hit_x, a.cond_hit_y = hx, hy
            a.cond_hit_valid = True
            return True, ""
        return False, f"区域 {x1},{y1}-{x2},{y2} 内没找到 {a.cond_color}（容差 {a.cond_tol}）"
    if a.cond == "image":
        if not a.cond_image:
            return False, "还没选模板图"
        import imgutil
        tpl = imgutil.load_template(a.cond_image)
        if tpl is None:
            return False, f"模板图读取失败：{a.cond_image}"
        x1, y1, x2, y2 = _cond_coords(a, cfg)
        if x2 <= x1 or y2 <= y1:
            vx, vy, vw, vh = winapi.virtual_screen()
            x1, y1, x2, y2 = vx, vy, vx + vw - 1, vy + vh - 1
        hit = winapi.find_image(x1, y1, x2, y2, tpl,
                                max(0.3, a.cond_threshold / 100.0))
        if hit is None:
            return False, f"区域内没找到模板（阈值 {a.cond_threshold}%）"
        hx, hy, _score = hit
        if mode in ("window", "scale") and cfg.target_hwnd:
            hx, hy = winapi.screen_to_client(cfg.target_hwnd, hx, hy)
            if mode == "scale" and cfg.scale_ref_w and cfg.scale_ref_h:
                cw, ch = winapi.client_rect_size(cfg.target_hwnd)
                hx = int(round(hx * cfg.scale_ref_w / cw))
                hy = int(round(hy * cfg.scale_ref_h / ch))
        a.cond_hit_x, a.cond_hit_y = hx, hy
        a.cond_hit_valid = True
        return True, ""
    if a.cond == "ocr":
        import ocrutil
        if not a.cond_text.strip():
            return False, "还没填要找的文字"
        x1, y1, x2, y2 = _cond_coords(a, cfg)
        if x2 <= x1 or y2 <= y1:
            vx, vy, vw, vh = winapi.virtual_screen()
            x1, y1, x2, y2 = vx, vy, vx + vw - 1, vy + vh - 1
        hits = ocrutil.read_region(x1, y1, x2, y2)
        target = a.cond_text.strip()
        min_conf = a.cond_ocr_conf
        import re as _re
        for text, score, cx, cy, bw, bh in hits:
            if score * 100 < min_conf:
                continue
            ok = False
            if a.cond_match == "exact":
                ok = text.strip() == target
            elif a.cond_match == "regex":
                try:
                    ok = bool(_re.search(target, text))
                except Exception:
                    ok = False
            else:
                ok = target in text
            if ok:
                hx, hy = cx, cy
                if mode in ("window", "scale") and cfg.target_hwnd:
                    hx, hy = winapi.screen_to_client(cfg.target_hwnd, hx, hy)
                    if mode == "scale" and cfg.scale_ref_w and cfg.scale_ref_h:
                        cw, ch = winapi.client_rect_size(cfg.target_hwnd)
                        hx = int(round(hx * cfg.scale_ref_w / cw))
                        hy = int(round(hy * cfg.scale_ref_h / ch))
                a.cond_hit_x, a.cond_hit_y = hx, hy
                a.cond_hit_valid = True
                return True, ""
        return False, f"区域内没有识别到「{target}」（共识别 {len(hits)} 处文字）"

    if a.cond == "wstate":
        state = winapi.window_state(cfg.target_hwnd) if cfg.target_hwnd else "不存在"
        want = a.cond_title.strip()
        if not want:
            return state in ("正常", "最大化"), f"窗口状态 {state}"
        ok = want in state
        return ok, f"窗口状态 {state}，期望包含「{want}」"
    if a.cond == "window":
        info = winapi.window_info(cfg.target_hwnd)
        if not info:
            return False, "目标窗口不存在"
        if a.cond_title and a.cond_title.lower() not in info["title"].lower():
            return False, f"窗口标题不含「{a.cond_title}」"
        return True, ""
    return True, ""


class MacroRunner(QThread):
    """按动作序列执行一个任务组。"""

    progress = Signal(int, int, int, int)
    state = Signal(str)
    done = Signal(bool, str)

    def __init__(self, actions: list[Action], cfg: RunConfig, parent=None):
        super().__init__(parent)
        self.actions = [a for a in actions if a.enabled]
        self.cfg = cfg
        self._stop = threading.Event()
        self.steps = 0
        self._last_emit = 0.0
        self._cur_loop = 0
        self._cur_idx = 0
        self.bg_failures = 0
        self.window_lost = False
        self._bounds_warned = False

    def stop(self) -> None:
        self._stop.set()

    def _sleep(self, ms: int) -> bool:
        if ms <= 0:
            return not self._stop.is_set()
        end = time.perf_counter() + ms / 1000.0
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                return True
            if self._stop.is_set():
                return False
            time.sleep(left if left < 0.02 else 0.02)

    def _emit(self, loop: int, idx: int, rep: int, force: bool = False) -> None:
        now = time.perf_counter()
        if force or now - self._last_emit >= 0.03:
            self._last_emit = now
            self.progress.emit(self.steps, loop, idx, rep)

    def _screen_point(self, x: int, y: int) -> tuple[int, int]:
        """把录制坐标统一换算成屏幕坐标，后续前台/后台都只认屏幕坐标。"""
        mode = coord_mode(self.cfg)
        if mode == "scale" and self.cfg.target_hwnd:
            cw, ch = winapi.client_rect_size(self.cfg.target_hwnd)
            if self.cfg.scale_ref_w > 0 and self.cfg.scale_ref_h > 0:
                x = int(round(x * cw / self.cfg.scale_ref_w))
                y = int(round(y * ch / self.cfg.scale_ref_h))
        if mode in ("window", "scale") and self.cfg.target_hwnd:
            x, y = winapi.client_to_screen(self.cfg.target_hwnd, x, y)
        return x, y

    def _point(self, a: Action) -> tuple[int, int]:
        if self.cfg.follow_cursor and a.kind in ("click", "wheel", "drag"):
            return winapi.cursor_pos()
        x, y = a.x, a.y
        # 条件命中点跟随（找图/OCR 命中后点命中位置）
        if (a.use_hit_point and a.cond in ("color", "image", "ocr")
                and a.cond_hit_valid):
            x = a.cond_hit_x + a.hit_offset_x
            y = a.cond_hit_y + a.hit_offset_y
        x, y = self._screen_point(x, y)
        if self.cfg.jitter and self.cfg.offset_px > 0:
            x += random.randint(-self.cfg.offset_px, self.cfg.offset_px)
            y += random.randint(-self.cfg.offset_px, self.cfg.offset_px)
        return x, y

    def _run_list(self, actions: list) -> bool:
        for a in actions:
            if self._stop.is_set():
                return False
            if not a.enabled:
                continue
            if not self._do(a):
                return False
        return True

    def _do(self, a: Action) -> bool:
        cfg = self.cfg
        bg = cfg.background
        target = cfg.target_hwnd
        mode = coord_mode(cfg)

        if a.kind == "loop":
            n = max(1, a.count)
            for i in range(n):
                if not self._run_list(a.children):
                    return False
                if i < n - 1 and not self._sleep(max(0, a.interval_ms)):
                    return False
            if a.delay_after_ms and not self._sleep(a.delay_after_ms):
                return False
            return True

        if a.kind == "if":
            ok, why = check_condition(a, cfg)
            if ok:
                if not self._run_list(a.children):
                    return False
            elif a.cond_fail == "stop":
                self.state.emit(f"条件块不成立，停止任务：{why}")
                return False
            else:
                self.state.emit(f"条件块不成立，跳过：{why}")
            if a.delay_after_ms and not self._sleep(a.delay_after_ms):
                return False
            return True

        if a.cond != "none":
            ok, why = check_condition(a, cfg)
            if not ok:
                if a.cond_fail == "stop":
                    self.state.emit(f"条件不满足，停止任务：{why}")
                    return False
                self.state.emit(f"条件不满足，跳过：{why}")
                return True

        if a.kind == "click":
            x, y = self._point(a)
            for rep in range(max(1, a.count)):
                if self._stop.is_set():
                    return False
                if bg:
                    if mode in ("window", "scale") and target and not self._bounds_warned:
                        cw, ch = winapi.client_rect_size(target)
                        cx, cy = winapi.screen_to_client(target, x, y)
                        if cx < 0 or cy < 0 or cx >= cw or cy >= ch:
                            self._bounds_warned = True
                            self.state.emit(f"坐标 {cx},{cy} 超出目标窗口客户区 {cw}×{ch}，点击可能无效")
                    if cfg.target_hwnd and not winapi.is_window(cfg.target_hwnd):
                        if not self.window_lost:
                            self.window_lost = True
                            self.state.emit("目标窗口已关闭！请重新绑定，任务仍在继续投递")
                    ok_click = winapi.background_click(
                        x, y, a.button, target, cfg.use_child, a.hold_ms)
                    if not ok_click:
                        self.bg_failures += 1
                else:
                    winapi.foreground_click(x, y, a.button, a.hold_ms)
                self.steps += 1
                self._emit(self._cur_loop, self._cur_idx, rep + 1)
                if rep < a.count - 1:
                    iv = a.interval_ms
                    if cfg.jitter and cfg.jitter_pct:
                        k = cfg.jitter_pct / 100.0
                        iv = int(iv * random.uniform(1 - k, 1 + k))
                    if not self._sleep(max(1, iv)):
                        return False

        elif a.kind == "key":
            combos = [c.strip() for c in a.keys.split(",") if c.strip()] or ["enter"]
            for rep in range(max(1, a.key_repeat)):
                for combo in combos:
                    if self._stop.is_set():
                        return False
                    if bg:
                        if not winapi.background_key(combo, a.key_hold_ms, target, a.key_mode):
                            self.bg_failures += 1
                    else:
                        winapi.foreground_key(combo, a.key_hold_ms, a.key_mode)
                    self.steps += 1
                    self._emit(self._cur_loop, self._cur_idx, rep + 1)
                    if combo != combos[-1] and not self._sleep(max(1, a.key_interval_ms)):
                        return False
                if rep < a.key_repeat - 1 and not self._sleep(max(1, a.key_interval_ms)):
                    return False

        elif a.kind == "text":
            if self._stop.is_set():
                return False
            if bg:
                if not winapi.background_text(a.text, target, a.text_interval_ms):
                    self.bg_failures += 1
            else:
                winapi.foreground_text(a.text, a.text_interval_ms)
            self.steps += 1
            self._emit(self._cur_loop, self._cur_idx, 1)

        elif a.kind == "delay":
            if not self._sleep(max(0, a.wait_ms)):
                return False
            self.steps += 1
            self._emit(self._cur_loop, self._cur_idx, 1)

        elif a.kind == "move":
            x, y = self._point(a)
            if bg:
                if target:
                    cx, cy = winapi.screen_to_client(target, x, y)
                    if not winapi.background_client_move(target, cx, cy, cfg.use_child):
                        self.bg_failures += 1
                else:
                    self.bg_failures += 1
            elif a.smooth:
                cx, cy = winapi.cursor_pos()
                steps = 24
                for i in range(1, steps + 1):
                    k = i / steps
                    winapi.move_to(int(cx + (x - cx) * k), int(cy + (y - cy) * k))
                    if not self._sleep(12):
                        return False
            else:
                winapi.move_to(x, y)
            self.steps += 1
            self._emit(self._cur_loop, self._cur_idx, 1)

        elif a.kind == "wheel":
            x, y = self._point(a)
            if bg:
                ok_wheel = winapi.background_wheel(
                    x, y, a.wheel_amount, a.wheel_dir, target, cfg.use_child)
                if not ok_wheel:
                    self.bg_failures += 1
            else:
                winapi.foreground_wheel(x, y, a.wheel_amount, a.wheel_dir)
            self.steps += 1
            self._emit(self._cur_loop, self._cur_idx, 1)

        elif a.kind == "drag":
            x, y = self._point(a)
            x2, y2 = self._screen_point(a.x2, a.y2)
            if bg:
                if target:
                    cx, cy = winapi.screen_to_client(target, x, y)
                    cx2, cy2 = winapi.screen_to_client(target, x2, y2)
                    if not winapi.background_client_drag(target, cx, cy, cx2, cy2, a.drag_ms,
                                                         a.button, cfg.use_child):
                        self.bg_failures += 1
                else:
                    self.bg_failures += 1
            else:
                winapi.foreground_drag(x, y, x2, y2, a.drag_ms, a.button)
            self.steps += 1
            self._emit(self._cur_loop, self._cur_idx, 1)

        if a.delay_after_ms > 0 and not self._sleep(a.delay_after_ms):
            return False
        return True

    def run(self) -> None:
        if not self.actions:
            self.done.emit(False, "没有可执行的动作")
            return
        cfg = self.cfg
        if cfg.start_delay_ms > 0:
            self.state.emit(f"启动延时 {cfg.start_delay_ms / 1000:.1f}s")
            if not self._sleep(cfg.start_delay_ms):
                self.done.emit(False, "已停止")
                return

        loop = 0
        self.steps = 0
        stopped_by_action = False
        try:
            while not self._stop.is_set():
                loop += 1
                order = list(range(len(self.actions)))
                if cfg.order == "random":
                    random.shuffle(order)
                aborted = False
                for idx in order:
                    if self._stop.is_set():
                        break
                    a = self.actions[idx]
                    self._cur_loop, self._cur_idx = loop, idx
                    self._emit(loop, idx, 0, force=True)
                    if not self._do(a):
                        aborted = True
                        break
                if aborted:
                    stopped_by_action = True
                if aborted or self._stop.is_set():
                    break
                if cfg.loops and loop >= cfg.loops:
                    break
                if cfg.loop_interval_ms > 0 and not self._sleep(cfg.loop_interval_ms):
                    break
        except Exception as exc:  # noqa: BLE001
            self.done.emit(False, f"运行出错：{exc}")
            return
        self._emit(loop, 0, 0, force=True)
        if self._stop.is_set():
            self.done.emit(True, "已停止")
        elif stopped_by_action:
            self.done.emit(False, "动作中止（条件不满足或投递失败）")
        else:
            self.done.emit(True, "执行完成")


class ParallelRunner(QObject):
    """把多个任务组各开一个线程并行跑（后台模式）。"""

    tick = Signal(str, int, int)      # 当前描述, 总步数, 轮次
    done = Signal(bool, str)

    def __init__(self, groups: list[TaskGroup], cfg: RunConfig, parent=None):
        super().__init__(parent)
        self.groups = [g for g in groups if g.enabled and any(a.enabled for a in g.actions)]
        self.cfg = cfg
        self.runners: list[MacroRunner] = []
        self._steps: dict[int, int] = {}
        self._finished = 0
        self._stopped = False
        self._user_stopped = False
        self._failures = 0
        self._failed_groups = 0

    @property
    def running(self) -> bool:
        return any(r.isRunning() for r in self.runners)

    def start(self) -> None:
        if not self.groups:
            self.done.emit(False, "没有可执行的任务组")
            return
        parallel = len(self.groups) > 1
        for g in self.groups:
            cfg = copy.copy(self.cfg)
            cfg.target_hwnd = g.target_hwnd
            if parallel:
                cfg.background = True
            self._steps[id(g)] = 0
            r = MacroRunner(g.actions, cfg)
            r.progress.connect(lambda s, loop, idx, rep, g=g: self._on_progress(g, s, loop, idx, rep))
            r.state.connect(lambda t, g=g: self.tick.emit(f"{g.name} · {t}", self.total, 0))
            r.done.connect(lambda ok, msg, g=g: self._on_group_done(g, ok, msg))
            self.runners.append(r)
        for r in self.runners:
            r.start()

    @property
    def total(self) -> int:
        return sum(self._steps.values())

    def _on_progress(self, g: TaskGroup, steps: int, loop: int, idx: int, rep: int) -> None:
        self._steps[id(g)] = steps
        desc = g.name
        if 0 <= idx < len(g.actions):
            a = g.actions[idx]
            desc = f"{g.name} · {a.title()}"
            if a.kind == "click" and rep:
                desc += f" {rep}/{a.count}"
        self.tick.emit(desc, self.total, loop)

    def _on_group_done(self, g: TaskGroup, ok: bool, msg: str) -> None:
        self._finished += 1
        if not ok:
            self._stopped = True
            self._failed_groups += 1
            self.state_message = f"{g.name}：{msg}"
        if self._finished >= len(self.runners):
            total = self.total
            if self._failed_groups:
                self.done.emit(False, f"{self._failed_groups} 个组出错 · 共 {total} 步 · {getattr(self, 'state_message', '')}")
            elif self._stopped or self._user_stopped:
                self.done.emit(True, f"已停止 · 共 {total} 步")
            else:
                self.done.emit(True, f"执行完成 · {len(self.runners)} 个任务组 · 共 {total} 步")

    def stop(self) -> None:
        self._user_stopped = True
        for r in self.runners:
            r.stop()

    @property
    def bg_failures(self) -> int:
        return sum(r.bg_failures for r in self.runners)

    @property
    def window_lost(self) -> bool:
        return any(r.window_lost for r in self.runners)


def run_once(a: Action, cfg: RunConfig, on_state=None) -> None:
    """试运行单步，走和正式执行完全相同的坐标/条件/后台分支。"""
    runner = MacroRunner([a], cfg)
    if on_state is not None:
        runner.state.connect(on_state)
    runner._cur_loop, runner._cur_idx = 1, 0
    try:
        ok = runner._do(a)
    except Exception as exc:  # noqa: BLE001
        ok = False
        if on_state is not None:
            on_state(f"试运行出错：{exc}")
        return
    if on_state is not None:
        on_state("试运行完成" if ok else "试运行中止")
