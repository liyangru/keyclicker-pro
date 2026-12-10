"""游戏模式：连发 / 压枪 / 侧键映射（全局钩子 + 注入，带窗口过滤）。"""
from __future__ import annotations

import ctypes
import random
import threading
import time
from dataclasses import dataclass, field
from ctypes import wintypes as wt

import winapi

user32 = winapi.user32
kernel32 = winapi.kernel32

WH_MOUSE_LL, WH_KEYBOARD_LL = 14, 13
WM_LBUTTONDOWN_, WM_RBUTTONDOWN_, WM_MBUTTONDOWN_ = 0x0201, 0x0204, 0x0207
WM_LBUTTONUP_, WM_RBUTTONUP_, WM_MBUTTONUP_ = 0x0202, 0x0205, 0x0208
WM_XBUTTONDOWN_, WM_XBUTTONUP_ = 0x020B, 0x020C
WM_QUIT = 0x0012

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]

MOUSE_BTN = {
    "left": WM_LBUTTONDOWN_, "right": WM_RBUTTONDOWN_,
    "middle": WM_MBUTTONDOWN_, "x1": WM_XBUTTONDOWN_, "x2": WM_XBUTTONDOWN_,
}
MOUSE_UP = {
    "left": WM_LBUTTONUP_, "right": WM_RBUTTONUP_,
    "middle": WM_MBUTTONUP_, "x1": WM_XBUTTONUP_, "x2": WM_XBUTTONUP_,
}
BTN_NAMES = {"left": "鼠标左键", "right": "鼠标右键", "middle": "鼠标中键",
             "x1": "鼠标侧键1", "x2": "鼠标侧键2"}


@dataclass
class GameConfig:
    rapid_enabled: bool = False
    rapid_button: str = "left"          # 连发输出键
    rapid_interval_ms: int = 45
    rapid_jitter_pct: int = 0
    rapid_hold_button: str = ""         # 按住哪个键触发；空=按住输出键
    recoil_enabled: bool = False
    recoil_px: int = 3
    recoil_interval_ms: int = 30
    recoil_random: bool = False
    recoil_curve: list = field(default_factory=list)  # [(比例0~1, 倍率)]
    recoil_ramp_ms: int = 0             # 曲线总时长，0=固定倍率
    map_x1: str = ""             # 键盘组合，如 ctrl+r
    map_x2: str = ""
    macro_x1: list = field(default_factory=list)   # 侧键1 绑定的宏动作
    macro_x2: list = field(default_factory=list)   # 侧键2 绑定的宏动作
    rapid_hotkey: str = "F9"            # 键盘热键（由 HotkeyWorker 注册）
    rapid_trigger_mouse: str = ""       # 鼠标键切换连发: left/middle/x1/x2
    target_hwnd: int = 0

    @classmethod
    def from_dict(cls, d) -> "GameConfig":
        g = cls()
        if not isinstance(d, dict):
            return g
        ints = {"rapid_interval_ms", "rapid_jitter_pct", "recoil_px",
                "recoil_interval_ms", "recoil_ramp_ms", "target_hwnd"}
        bools = {"rapid_enabled", "recoil_enabled", "recoil_random"}
        strs = {"rapid_button", "rapid_hold_button", "map_x1", "map_x2",
                "rapid_hotkey", "rapid_trigger_mouse"}
        for k, v in d.items():
            if not hasattr(g, k):
                continue
            try:
                if k in ints:
                    v = int(v)
                elif k in bools:
                    v = (v.strip().lower() in ("1", "true", "yes", "on")
                         if isinstance(v, str) else bool(v))
                elif k in strs:
                    v = str(v)
                elif k == "recoil_curve":
                    v = [[float(a), float(b)] for a, b in v
                         if isinstance(a, (int, float)) and isinstance(b, (int, float))]
                elif k in ("macro_x1", "macro_x2"):
                    v = v if isinstance(v, list) else []
            except (TypeError, ValueError):
                continue
            setattr(g, k, v)
        return g


def curve_value(curve: list, t: float) -> float:
    """按归一化时间 t(0~1) 在关键帧之间插值，返回倍率。"""
    if not curve:
        return 1.0
    pts = sorted((float(a), float(b)) for a, b in curve if 0 <= a <= 1)
    if not pts:
        return 1.0
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        if x1 <= t <= x2:
            k = (t - x1) / max(1e-6, x2 - x1)
            return y1 + (y2 - y1) * k
    return pts[-1][1]


class GameEngine(threading.Thread):
    """常驻钩子：键盘/鼠标切换或按住触发连发，压枪按曲线插值。"""

    def __init__(self, get_cfg, on_event=None, on_toggle=None):
        super().__init__(daemon=True)
        self.get_cfg = get_cfg
        self.on_event = on_event or (lambda msg: None)
        self.on_toggle = on_toggle or (lambda on: None)
        self._tid = 0
        self._alive = True
        self._mouse_hook = None
        self._kbd_hook = None
        self._mp = None
        self._kp = None
        self._held = False
        self._worker = None
        self._lock = threading.Lock()
        self._last_toggle = 0.0
        self._macro_threads: list[threading.Thread] = []
        self.error = ""

    # ------------------------------------------------------------ 生命周期
    def run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        self._mp = HOOKPROC(self._mouse_cb)
        self._kp = HOOKPROC(self._key_cb)
        mod = kernel32.GetModuleHandleW(None)
        try:
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mp, mod, 0)
            self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kp, mod, 0)
        except Exception as exc:  # noqa: BLE001
            self.error = f"安装钩子失败：{exc}"
            self._alive = False
            return
        if not self._mouse_hook:
            self.error = "鼠标钩子安装失败"
            self._alive = False
            return
        msg = wt.MSG()
        while self._alive:
            if user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        for hook in (self._mouse_hook, self._kbd_hook):
            if hook:
                user32.UnhookWindowsHookEx(hook)

    def stop(self) -> None:
        self._alive = False
        self._release()
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    # ------------------------------------------------------------ 工具
    def _in_scope(self, cfg: GameConfig) -> bool:
        if not cfg.target_hwnd:
            return True
        return winapi.window_at(*winapi.cursor_pos()) == cfg.target_hwnd

    def _toggle(self, cfg: GameConfig) -> None:
        cfg.rapid_enabled = not cfg.rapid_enabled
        try:
            self.on_toggle(cfg.rapid_enabled)
        except Exception:
            pass

    def _mouse_id(self, w_param: int, info) -> str:
        if w_param == WM_XBUTTONDOWN_ or w_param == WM_XBUTTONUP_:
            xb = (info.mouseData >> 16) & 0xFFFF
            return "x1" if xb == 1 else ("x2" if xb == 2 else "")
        for key, code in MOUSE_BTN.items():
            if w_param == code:
                return key
        return ""

    # ------------------------------------------------------------ 钩子回调
    def _mouse_cb(self, n_code, w_param, l_param):
        if n_code == 0:
            try:
                cfg = self.get_cfg()
                info = ctypes.cast(l_param, ctypes.POINTER(winapi.MSLLHOOKSTRUCT)).contents
                if not (info.flags & winapi.LLMHF_INJECTED):
                    btn = self._mouse_id(w_param, info)
                    is_down = w_param in (WM_LBUTTONDOWN_, WM_RBUTTONDOWN_,
                                          WM_MBUTTONDOWN_, WM_XBUTTONDOWN_)
                    is_up = w_param in (WM_LBUTTONUP_, WM_RBUTTONUP_,
                                        WM_MBUTTONUP_, WM_XBUTTONUP_)
                    if btn and is_down:
                        # 鼠标键切换连发
                        if cfg.rapid_trigger_mouse == btn and btn != cfg.rapid_button:
                            now = time.perf_counter()
                            if now - self._last_toggle > 0.25:
                                self._last_toggle = now
                                self._toggle(cfg)
                            return 1
                        # 侧键映射
                        combo = cfg.map_x1 if btn == "x1" else (cfg.map_x2 if btn == "x2" else "")
                        macro = cfg.macro_x1 if btn == "x1" else (cfg.macro_x2 if btn == "x2" else [])
                        if self._in_scope(cfg) and btn != cfg.rapid_trigger_mouse:
                            if combo:
                                winapi.foreground_key(combo, 20)
                                return 1
                            if macro:
                                self._macro_threads = [
                                    t for t in self._macro_threads if t.is_alive()]
                                th = threading.Thread(
                                    target=self._run_macro, args=(macro,), daemon=True)
                                self._macro_threads.append(th)
                                th.start()
                                return 1
                        hold = cfg.rapid_hold_button
                        trigger = hold if hold else cfg.rapid_button
                        if btn == trigger and self._in_scope(cfg) and not self._held:
                            self._held = True
                            self._worker = threading.Thread(target=self._loop, daemon=True)
                            self._worker.start()
                            return 1
                    if btn and is_up:
                        hold = cfg.rapid_hold_button
                        release_key = hold if hold else cfg.rapid_button
                        if btn == release_key and self._held:
                            self._release()
                            return 1
            except Exception:
                pass
        return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)

    def _key_cb(self, n_code, w_param, l_param):
        return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

    # ------------------------------------------------------------ 连发/压枪
    def _run_macro(self, actions: list) -> None:
        """侧键触发的宏：直接执行动作字典序列。"""
        for a in actions:
            if not self._alive:
                break
            try:
                kind = a.get("kind", "click")
                if kind == "click":
                    winapi.mouse_click_at(
                        int(a.get("x", 0)), int(a.get("y", 0)),
                        a.get("button", "left"), int(a.get("hold_ms", 20)))
                elif kind == "key":
                    for combo in [c.strip() for c in str(a.get("keys", "")).split(",") if c.strip()]:
                        winapi.foreground_key(combo, int(a.get("key_hold_ms", 30)))
                elif kind == "text":
                    winapi.foreground_text(str(a.get("text", "")), int(a.get("text_interval_ms", 15)))
                elif kind == "delay":
                    if not self._sleep_abortable(max(0, int(a.get("wait_ms", 0))) / 1000.0):
                        break
                elif kind == "wheel":
                    winapi.foreground_wheel(int(a.get("x", 0)), int(a.get("y", 0)),
                                            int(a.get("wheel_amount", 3)),
                                            a.get("wheel_dir", "down"))
            except Exception:
                continue

    def _release(self) -> None:
        with self._lock:
            self._held = False
        if self._worker and self._worker.is_alive():
            self._worker.join(0.4)
        self._worker = None

    def _loop(self) -> None:
        cfg = self.get_cfg()
        btn = cfg.rapid_button
        next_step = time.perf_counter()
        t0 = time.perf_counter()
        rapid_on = cfg.rapid_enabled
        winapi.mouse_down(btn)
        try:
            while True:
                with self._lock:
                    if not self._held or not self._alive:
                        break
                cfg = self.get_cfg()
                now = time.perf_counter()
                if cfg.rapid_button != btn:
                    winapi.mouse_up(btn)
                    btn = cfg.rapid_button
                    winapi.mouse_down(btn)
                    t0 = now

                if cfg.rapid_enabled != rapid_on:
                    if not cfg.rapid_enabled:
                        winapi.mouse_up(btn)
                        winapi.mouse_down(btn)
                    rapid_on = cfg.rapid_enabled
                if rapid_on:
                    winapi.mouse_up(btn)
                    winapi.mouse_down(btn)

                if cfg.recoil_enabled and now >= next_step:
                    px = float(cfg.recoil_px)
                    if cfg.recoil_ramp_ms > 0 and cfg.recoil_curve:
                        t = min(1.0, (now - t0) * 1000.0 / cfg.recoil_ramp_ms)
                        px *= curve_value(cfg.recoil_curve, t)
                    if cfg.recoil_random:
                        px += random.uniform(-1, 1)
                    winapi.move_relative(0, int(round(px)))
                    next_step = now + max(0.008, cfg.recoil_interval_ms / 1000.0)

                iv = cfg.rapid_interval_ms
                if cfg.rapid_jitter_pct > 0:
                    k = cfg.rapid_jitter_pct / 100.0
                    iv = int(iv * random.uniform(1 - k, 1 + k))
                if not self._sleep_loop(max(0.004, iv / 1000.0)):
                    break
        finally:
            winapi.mouse_up(btn)

    def _sleep_loop(self, seconds: float) -> bool:
        """分段等待，保证停止时能尽快抬起鼠标键。"""
        end = time.perf_counter() + seconds
        while True:
            with self._lock:
                if not self._held or not self._alive:
                    return False
            remain = end - time.perf_counter()
            if remain <= 0:
                return True
            time.sleep(min(0.02, remain))

    def _sleep_abortable(self, seconds: float) -> bool:
        """游戏宏里的延时：引擎停止后立即中止，不继续跑后续动作。"""
        end = time.perf_counter() + seconds
        while self._alive:
            remain = end - time.perf_counter()
            if remain <= 0:
                return True
            time.sleep(min(0.02, remain))
        return False
