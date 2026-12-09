"""Roblox 波次防守挂机脚本：Shift 节奏跑位 + Q/E/G 技能，可选持续开火。

行为：
- 全程按住 Shift（后台消息或前台 SendInput），不抢前台焦点
- 按节奏切换 W/A/S/D 方向，形成左右横移 + 前后推进的跑位
- 定时轮换释放 Q、E、G 技能
- 开火默认关闭；加 --fire 后按住左键持续射击，并用 OCR 监控弹药自动按 R
- 加 --fast 可点击右上角"快速前进"

用法：
    python scripts/roblox_idle.py                       # 只跑位 + 技能
    python scripts/roblox_idle.py --fire               # 额外持续开火 + 自动换弹
    python scripts/roblox_idle.py --hwnd 526010        # 指定窗口
    python scripts/roblox_idle.py --duration 60        # 跑 60 秒自动停
    Ctrl+C 停止
"""
from __future__ import annotations

import argparse
import ctypes
import random
import re
import sys
import threading
import time
from pathlib import Path

# 必须先开 DPI 感知，否则 client_to_screen 和屏幕截图坐标系不一致
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import winapi
import ocrutil

REF_W, REF_H = 1000, 750

SKILL_Q = (0.380, 0.887)
SKILL_E = (0.510, 0.867)
SKILL_G = (0.640, 0.887)
FAST_FWD = (0.825, 0.055)
CROSSHAIR = (0.500, 0.500)
AMMO_REGION = (0.86, 0.84, 1.00, 0.99)

# 跑位节奏：方向 + 持续秒数。以向前为主，左右横移闪避，偶尔后退。
RUN_PATTERN = [
    ("w", 1.10), ("a", 0.45), ("w", 0.85), ("d", 0.50),
    ("s", 0.35), ("w", 0.95), ("d", 0.55), ("w", 0.80), ("a", 0.55),
]


class IdleBot:
    def __init__(self, hwnd: int, use_bg: bool = True, fast: bool = False,
                 fire: bool = False, use_ocr: bool = True,
                 reload_ratio: float = 0.20, skill_interval: float = 2.5) -> None:
        self.hwnd = hwnd
        self.use_bg = use_bg
        self.fast = fast
        self.use_fire = fire
        self.use_ocr = fire and use_ocr and ocrutil.ready()
        self.reload_ratio = max(0.05, min(0.50, reload_ratio))
        self.skill_interval = max(0.8, skill_interval)

        self.running = True
        self.deadline = 0.0
        self._hold = True
        self._lock = threading.Lock()

        self._move_index = 0
        self._move_key = ""
        self._t_move = 0.0
        self._skill_index = 0
        self._t_skill = 0.0
        self.skill_count = 0
        self.move_steps = 0

        self.max_ammo = 0
        self.last_ammo: int | None = None
        self._last_ammo_ok = 0.0
        self._reload_until = 0.0
        self.reload_count = 0

    # ---------------------------------------------------------------- 坐标
    def pt(self, rx: float, ry: float) -> tuple[int, int]:
        cw, ch = winapi.client_rect_size(self.hwnd)
        return int(round(rx * cw)), int(round(ry * ch))

    # ---------------------------------------------------------------- 按键
    def _key(self, combo: str, mode: str = "press", hold_ms: int = 30) -> None:
        if self.use_bg:
            winapi.background_key(combo, hold_ms, self.hwnd, mode=mode)
        else:
            winapi.foreground_key(combo, hold_ms, mode=mode)

    def key_down(self, combo: str) -> None:
        self._key(combo, mode="down")

    def key_up(self, combo: str) -> None:
        self._key(combo, mode="up")

    def key(self, combo: str, hold_ms: int = 30) -> None:
        self._key(combo, mode="press", hold_ms=hold_ms)

    def click(self, x: int, y: int, button: str = "left", hold_ms: int = 20) -> None:
        if self.use_bg:
            winapi.background_client_click(self.hwnd, x, y, button)
            if hold_ms:
                time.sleep(hold_ms / 1000.0)
        else:
            winapi.mouse_click_at(*winapi.client_to_screen(self.hwnd, x, y), button, hold_ms)

    # ---------------------------------------------------------------- 弹药
    def _ocr_visible(self) -> bool:
        if not winapi.is_window(self.hwnd) or winapi.is_iconic(self.hwnd):
            return False
        if winapi.window_state(self.hwnd) != "正常":
            return False
        cw, ch = winapi.client_rect_size(self.hwnd)
        sx, sy = winapi.client_to_screen(self.hwnd, cw // 2, ch // 2)
        return winapi.window_at(sx, sy) == self.hwnd

    def read_ammo(self) -> int | None:
        if not self.use_ocr or not self._ocr_visible():
            return None
        cw, ch = winapi.client_rect_size(self.hwnd)
        lx, ly, rx, ry = AMMO_REGION
        x1, y1 = winapi.client_to_screen(self.hwnd, int(lx * cw), int(ly * ch))
        x2, y2 = winapi.client_to_screen(self.hwnd, int(rx * cw), int(ry * ch))
        items = ocrutil.read_region(x1, y1, x2, y2)
        nums: list[tuple[int, int]] = []
        for text, score, cx, _cy, _bw, _bh in items:
            if score < 0.35:
                continue
            for m in re.finditer(r"\d{1,4}", text.replace(",", "")):
                v = int(m.group())
                if 0 <= v <= 9999:
                    nums.append((cx, v))
        if not nums:
            return None
        nums.sort(key=lambda p: p[0])
        ammo = nums[0][1]
        self.max_ammo = max(self.max_ammo, ammo)
        self.last_ammo = ammo
        return ammo

    def maybe_reload(self, ammo: int | None, now: float) -> None:
        if not self.use_fire or now < self._reload_until:
            return
        need = ammo is not None and (
            ammo == 0 or
            (self.max_ammo >= 10 and ammo <= max(3, int(self.max_ammo * self.reload_ratio)))
        )
        # OCR 连续 12 秒读不到时退回定时换弹
        if ammo is None and now - self._last_ammo_ok > 12:
            need = True
        if need:
            self.key("r")
            self.reload_count += 1
            self._reload_until = now + 1.6
            self._last_ammo_ok = now
            print(f"[换弹] R 累计 {self.reload_count}")

    # ---------------------------------------------------------------- 开火
    def _shooter(self) -> None:
        cx, cy = self.pt(*CROSSHAIR)
        try:
            if self.use_bg:
                winapi.background_client_mouse_down(self.hwnd, cx, cy, "left")
            else:
                winapi.move_to(*winapi.client_to_screen(self.hwnd, cx, cy))
                winapi.mouse_down("left")
            while self._hold and self.running:
                if self.deadline and time.perf_counter() >= self.deadline:
                    break
                time.sleep(0.05)
        finally:
            if self.use_bg:
                winapi.background_client_mouse_up(self.hwnd, cx, cy, "left")
            else:
                winapi.mouse_up("left")

    # ---------------------------------------------------------------- 主循环
    def run(self, duration: float = 0) -> None:
        if duration > 0:
            self.deadline = time.perf_counter() + duration
        mode = "后台消息" if self.use_bg else "前台输入"
        print(f"[启动] hwnd={self.hwnd} 模式={mode} Shift奔跑=开 "
              f"开火={'开' if self.use_fire else '关'} OCR={'开' if self.use_ocr else '关'}")

        self.key_down("shift")
        if self.use_fire:
            threading.Thread(target=self._shooter, daemon=True).start()
        if self.fast:
            fx, fy = self.pt(*FAST_FWD)
            self.click(fx, fy)
            print("[快速前进] 已开启")

        t_report = time.perf_counter()
        started = t_report
        try:
            while self.running:
                now = time.perf_counter()
                if self.deadline and now >= self.deadline:
                    break

                # 方向节奏：松开上一个方向，按下下一个方向
                if now >= self._t_move:
                    if self._move_key:
                        self.key_up(self._move_key)
                    direction, base_dur = RUN_PATTERN[self._move_index % len(RUN_PATTERN)]
                    self.key_down(direction)
                    self._move_key = direction
                    self._move_index += 1
                    self.move_steps += 1
                    self._t_move = now + base_dur * random.uniform(0.85, 1.20)

                # Q / E / G 技能轮换
                if now >= self._t_skill:
                    skill = ("q", "e", "g")[self._skill_index % 3]
                    self.key(skill)
                    self.skill_count += 1
                    self._skill_index += 1
                    print(f"[技能] {skill.upper()} 累计 {self.skill_count}")
                    self._t_skill = now + self.skill_interval * random.uniform(0.9, 1.15)

                if self.use_fire:
                    ammo = self.read_ammo()
                    if ammo is not None:
                        self._last_ammo_ok = now
                        if self.reload_count == 0 or ammo == 0:
                            print(f"[弹药] {ammo} / {self.max_ammo or '?'}")
                    self.maybe_reload(ammo, now)

                if now >= t_report:
                    state = winapi.window_state(self.hwnd)
                    on_desktop = winapi.is_window_on_current_desktop(self.hwnd)
                    print(f"[状态] {state} | 当前桌面={on_desktop} | 运行 {int(now - started)}s "
                          f"| 方向={self._move_key} 步数={self.move_steps} 技能={self.skill_count} 换弹={self.reload_count}")
                    if not winapi.is_window(self.hwnd):
                        print("[错误] 目标窗口已关闭，停止")
                        self.running = False
                    t_report = now + 15

                time.sleep(0.05)
        finally:
            if self._move_key:
                self.key_up(self._move_key)
            self.key_up("shift")
            self._hold = False
            print("[停止] 已松开 Shift / 方向键 / 开火键")


def find_roblox() -> int:
    for w in winapi.list_windows(include_hidden=True):
        if "roblox" in w["exe"].lower() and w["w"] > 300 and w["h"] > 200:
            return w["hwnd"]
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="Roblox 节奏跑位 + 技能挂机")
    ap.add_argument("--hwnd", type=int, default=0, help="目标窗口句柄")
    ap.add_argument("--foreground", action="store_true", help="前台模式（默认后台消息）")
    ap.add_argument("--fast", action="store_true", help="开启右上角快速前进")
    ap.add_argument("--fire", action="store_true", help="持续开火并按弹药自动换弹（默认关闭）")
    ap.add_argument("--no-ocr", action="store_true", help="开火时禁用弹药 OCR，只定时换弹")
    ap.add_argument("--reload-ratio", type=float, default=0.20, help="弹药阈值比例，默认 0.20")
    ap.add_argument("--skill-interval", type=float, default=2.5, help="技能间隔秒数，默认 2.5")
    ap.add_argument("--duration", type=float, default=0, help="运行秒数后自动停止，0 表示一直运行")
    args = ap.parse_args()

    hwnd = args.hwnd or find_roblox()
    if not hwnd or not winapi.is_window(hwnd):
        print("找不到 Roblox 窗口。先启动游戏，或用 --hwnd 指定句柄。")
        sys.exit(1)

    print("=" * 60)
    print("Roblox 节奏跑位挂机")
    print("=" * 60)
    print("默认：按住 Shift + W/A/S/D 节奏跑位，每轮释放 Q / E / G。")
    print("要开火加 --fire；Ctrl+C 停止。带反作弊的游戏风险自负。")
    print("=" * 60)
    time.sleep(1.5)

    bot = IdleBot(hwnd, use_bg=not args.foreground, fast=args.fast, fire=args.fire,
                  use_ocr=not args.no_ocr, reload_ratio=args.reload_ratio,
                  skill_interval=args.skill_interval)
    try:
        bot.run(args.duration)
    except KeyboardInterrupt:
        bot.running = False
        print("\n[停止] 用户中断")


if __name__ == "__main__":
    main()
