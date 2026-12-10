"""Win32 底层封装：前台/后台 鼠标与键盘、窗口探测、全局热键、宏录制。

坐标统一使用「物理像素 / 虚拟桌面坐标系」，支持多显示器与负坐标。
后台模式通过向目标窗口投递消息实现，系统光标与键盘焦点都不动。
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# 句柄类返回值必须按 64 位指针声明，否则会被截断成 32 位有符号数
kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wt.DWORD,
                                                wt.LPWSTR, ctypes.POINTER(wt.DWORD)]

# ================================================================ 屏幕

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


def virtual_screen() -> tuple[int, int, int, int]:
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def cursor_pos() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return int(p.x), int(p.y)


# ================================================================ SendInput

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOVE_ABS = 0x0001 | 0x8000 | 0x4000  # MOVE | ABSOLUTE | VIRTUALDESK
WHEEL = 0x0800
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

BUTTON_FLAGS = {
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}
XBUTTONDOWN, XBUTTONUP = 0x0080, 0x0100
XBUTTON = {"x1": 1, "x2": 2}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
        ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


def _to_abs(x: int, y: int) -> tuple[int, int]:
    vx, vy, vw, vh = virtual_screen()
    ax = int(round((x - vx) * 65535 / max(vw - 1, 1)))
    ay = int(round((y - vy) * 65535 / max(vh - 1, 1)))
    return ax, ay


def _send_mouse(events) -> None:
    """events: [(dwFlags, dx, dy, data), ...]"""
    n = len(events)
    arr = (INPUT * n)()
    for i, (flag, dx, dy, data) in enumerate(events):
        arr[i].type = INPUT_MOUSE
        arr[i].u.mi.dx = dx
        arr[i].u.mi.dy = dy
        arr[i].u.mi.dwFlags = flag
        arr[i].u.mi.mouseData = data
    user32.SendInput(n, ctypes.byref(arr), ctypes.sizeof(INPUT))


def _send_keys(events) -> None:
    """events: [(wVk, wScan, dwFlags), ...]"""
    n = len(events)
    arr = (INPUT * n)()
    for i, (vk, scan, flags) in enumerate(events):
        arr[i].type = INPUT_KEYBOARD
        arr[i].u.ki.wVk = vk
        arr[i].u.ki.wScan = scan
        arr[i].u.ki.dwFlags = flags
    user32.SendInput(n, ctypes.byref(arr), ctypes.sizeof(INPUT))


def move_to(x: int, y: int) -> None:
    ax, ay = _to_abs(x, y)
    _send_mouse([(MOVE_ABS, ax, ay, 0)])


# ================================================================ 前台操作

def foreground_click(x: int, y: int, button: str = "left", hold_ms: int = 20) -> None:
    ax, ay = _to_abs(x, y)
    if button in XBUTTON:
        data = XBUTTON[button]
        if hold_ms <= 0:
            _send_mouse([(MOVE_ABS, ax, ay, 0), (XBUTTONDOWN, 0, 0, data),
                         (XBUTTONUP, 0, 0, data)])
        else:
            _send_mouse([(MOVE_ABS, ax, ay, 0), (XBUTTONDOWN, 0, 0, data)])
            time.sleep(hold_ms / 1000.0)
            _send_mouse([(XBUTTONUP, 0, 0, data)])
        return
    down, up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    if hold_ms <= 0:
        _send_mouse([(MOVE_ABS, ax, ay, 0), (down, 0, 0, 0), (up, 0, 0, 0)])
    else:
        _send_mouse([(MOVE_ABS, ax, ay, 0), (down, 0, 0, 0)])
        time.sleep(hold_ms / 1000.0)
        _send_mouse([(up, 0, 0, 0)])


def foreground_wheel(x: int, y: int, notches: int, direction: str = "down") -> None:
    ax, ay = _to_abs(x, y)
    sign = 1 if direction == "up" else -1
    _send_mouse([(MOVE_ABS, ax, ay, 0)])
    for _ in range(max(1, notches)):
        _send_mouse([(WHEEL, 0, 0, 120 * sign)])


def foreground_drag(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300,
                    button: str = "left") -> None:
    down, up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    move_to(x1, y1)
    time.sleep(0.03)
    _send_mouse([(down, 0, 0, 0)])
    steps = max(6, min(60, int(duration_ms / 16)))
    for i in range(1, steps + 1):
        k = i / steps
        move_to(int(x1 + (x2 - x1) * k), int(y1 + (y2 - y1) * k))
        time.sleep(max(0.0, duration_ms / 1000.0 / steps))
    _send_mouse([(up, 0, 0, 0)])


# ================================================================ 按键映射

VK_MAP = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "printscreen": 0x2C, "pause": 0x13, "apps": 0x5D,
    "-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA,
    "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC, "`": 0xC0,
}
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x6F + _i

VK_NAME = {v: k for k, v in VK_MAP.items() if k not in ("control", "return", "escape", "del")}
MOD_VKS = {0x11, 0x10, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x2C, 0x5B, 0x5C, 0x5D}


def key_name_to_vk(name: str) -> int:
    n = name.strip().lower()
    if not n:
        return 0
    if n in VK_MAP:
        return VK_MAP[n]
    if len(n) == 1:
        return ord(n.upper())
    return 0


def parse_combo(combo: str) -> list[int]:
    """'ctrl+shift+a' -> [0x11, 0x10, 0x41]"""
    parts = [p for p in combo.replace(" ", "").split("+") if p]
    vks = []
    for p in parts:
        vk = key_name_to_vk(p)
        if vk:
            vks.append(vk)
    return vks


def vk_to_name(vk: int) -> str:
    if vk in VK_NAME:
        return VK_NAME[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    return f"0x{vk:02X}"


def foreground_key(combo: str, hold_ms: int = 30, mode: str = "press") -> None:
    """mode: press=按下并松开 / down=只按下 / up=只松开"""
    vks = parse_combo(combo)
    if not vks:
        return
    if mode == "up":
        _send_keys([(vk, 0, KEYEVENTF_KEYUP) for vk in reversed(vks)])
        return
    _send_keys([(vk, 0, 0) for vk in vks])
    if mode == "down":
        return
    time.sleep(max(0, hold_ms) / 1000.0)
    _send_keys([(vk, 0, KEYEVENTF_KEYUP) for vk in reversed(vks)])


def foreground_text(text: str, interval_ms: int = 15) -> None:
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    for ch in text:
        code = ord(ch)
        if code <= 0xFFFF:
            units = [code]
        else:
            v = code - 0x10000
            units = [0xD800 + (v >> 10), 0xDC00 + (v & 0x3FF)]
        for u in units:
            _send_keys([(0, u, KEYEVENTF_UNICODE)])
            _send_keys([(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)])
        if interval_ms:
            time.sleep(interval_ms / 1000.0)


# ================================================================ 窗口探测

GA_ROOT = 2
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.IsChild.argtypes = [wt.HWND, wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]


def window_at(x: int, y: int) -> int:
    """坐标处最上层的顶层窗口句柄。"""
    hwnd = user32.WindowFromPoint(wt.POINT(x, y))
    if not hwnd:
        return 0
    return int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(wt.HWND(hwnd)))


def is_iconic(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsIconic(wt.HWND(hwnd)))


def _process_exe(pid: int) -> str:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def window_info(hwnd: int) -> dict:
    if not is_window(hwnd):
        return {}
    tbuf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(wt.HWND(hwnd), tbuf, 512)
    cbuf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wt.HWND(hwnd), cbuf, 256)
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
    exe = _process_exe(pid.value)
    return {
        "hwnd": hwnd,
        "title": tbuf.value or "(无标题)",
        "cls": cbuf.value,
        "pid": pid.value,
        "exe": exe.rsplit("\\", 1)[-1] if exe else "",
    }


# ================================================================ 后台操作

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C
WM_MOUSEWHEEL = 0x020A
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102

_BG_MSG = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, 0x0001),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, 0x0002),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, 0x0010),
}


def resolve_target(x: int, y: int, target: int, use_child: bool) -> int:
    """决定消息投递给谁：优先绑定窗口内的子控件，不依赖窗口是否在屏幕上。"""
    if target and is_window(target):
        if use_child:
            pt = wt.POINT(x, y)
            user32.ScreenToClient(wt.HWND(target), ctypes.byref(pt))
            child = _child_at(target, pt.x, pt.y)
            if child != target:
                return child
        return target
    return window_at(x, y)


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", wt.HWND),
        ("hwndFocus", wt.HWND),
        ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND),
        ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wt.BOOL
user32.ChildWindowFromPointEx.argtypes = [wt.HWND, wt.POINT, wt.UINT]
user32.ChildWindowFromPointEx.restype = wt.HWND
user32.MapWindowPoints.argtypes = [wt.HWND, wt.HWND, ctypes.POINTER(wt.POINT), wt.UINT]
user32.MapWindowPoints.restype = wt.INT


def _focus_target(target: int) -> int:
    """后台键盘要投给目标线程里真正有焦点的子控件，投顶层很多程序收不到。"""
    if not target or not is_window(target):
        return target
    try:
        pid = wt.DWORD(0)
        tid = user32.GetWindowThreadProcessId(wt.HWND(target), ctypes.byref(pid))
        if tid:
            info = GUITHREADINFO()
            info.cbSize = ctypes.sizeof(GUITHREADINFO)
            if user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndFocus:
                focus = int(info.hwndFocus)
                if focus == target or user32.IsChild(wt.HWND(target), wt.HWND(focus)):
                    return focus
    except Exception:
        pass
    return target


def _child_at(hwnd: int, cx: int, cy: int) -> int:
    """按客户区坐标找子控件，不依赖窗口当前是否在屏幕上。"""
    try:
        child = user32.ChildWindowFromPointEx(
            wt.HWND(hwnd), wt.POINT(int(cx), int(cy)), 0x0001 | 0x0002 | 0x0004)
        if child and int(child) not in (0, hwnd):
            return int(child)
    except Exception:
        pass
    return hwnd


def _child_point(hwnd: int, cx: int, cy: int) -> tuple[int, int, int]:
    """返回 (投递目标, 目标内坐标)。子控件的坐标要转换成子控件自己的客户区。"""
    dst = _child_at(hwnd, cx, cy)
    if dst == hwnd:
        return hwnd, cx, cy
    try:
        pt = wt.POINT(int(cx), int(cy))
        user32.MapWindowPoints(wt.HWND(hwnd), wt.HWND(dst), ctypes.byref(pt), 1)
        return dst, int(pt.x), int(pt.y)
    except Exception:
        return dst, cx, cy


def screen_to_client(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = wt.POINT(x, y)
    user32.ScreenToClient(wt.HWND(hwnd), ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def client_to_screen(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = wt.POINT(x, y)
    user32.ClientToScreen(wt.HWND(hwnd), ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    if user32.GetClientRect(wt.HWND(hwnd), ctypes.byref(r)):
        return r.left, r.top, r.right, r.bottom
    return 0, 0, 0, 0


def background_client_click(hwnd: int, cx: int, cy: int, button: str = "left",
                            use_child: bool = True, hold_ms: int = 0) -> bool:
    """直接按客户区坐标投递，不依赖窗口当前在屏幕上的位置。"""
    if not is_window(hwnd):
        return False
    dst, cx, cy = _child_point(hwnd, cx, cy) if use_child else (hwnd, cx, cy)
    lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    if button in XBUTTON:
        data = XBUTTON[button]
        mk = 0x0020 if data == 1 else 0x0040
        user32.PostMessageW(wt.HWND(dst), WM_MOUSEMOVE, 0, lp)
        user32.PostMessageW(wt.HWND(dst), WM_XBUTTONDOWN, mk | (data << 16), lp)
        if hold_ms > 0:
            time.sleep(hold_ms / 1000.0)
        user32.PostMessageW(wt.HWND(dst), WM_XBUTTONUP, mk | (data << 16), lp)
        return True
    md, mu, mk = _BG_MSG.get(button, _BG_MSG["left"])
    user32.PostMessageW(wt.HWND(dst), WM_MOUSEMOVE, 0, lp)
    user32.PostMessageW(wt.HWND(dst), md, mk, lp)
    if hold_ms > 0:
        time.sleep(hold_ms / 1000.0)
    user32.PostMessageW(wt.HWND(dst), mu, 0, lp)
    return True


def background_client_mouse_down(hwnd: int, cx: int, cy: int,
                                 button: str = "left") -> bool:
    """在客户区坐标处投递鼠标按下，不抢前台。用于后台持续射击。"""
    if not is_window(hwnd):
        return False
    lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    md, _, mk = _BG_MSG.get(button, _BG_MSG["left"])
    user32.PostMessageW(wt.HWND(hwnd), WM_MOUSEMOVE, 0, lp)
    user32.PostMessageW(wt.HWND(hwnd), md, mk, lp)
    return True


def background_client_mouse_up(hwnd: int, cx: int, cy: int,
                               button: str = "left") -> bool:
    """在客户区坐标处投递鼠标抬起，与 background_client_mouse_down 配对。"""
    if not is_window(hwnd):
        return False
    lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    _, mu, _ = _BG_MSG.get(button, _BG_MSG["left"])
    user32.PostMessageW(wt.HWND(hwnd), mu, 0, lp)
    return True


def background_client_move(hwnd: int, cx: int, cy: int, use_child: bool = True) -> bool:
    """后台移动：只投递 WM_MOUSEMOVE，不移动系统光标。"""
    if not is_window(hwnd):
        return False
    dst, cx, cy = _child_point(hwnd, cx, cy) if use_child else (hwnd, cx, cy)
    lp = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    user32.PostMessageW(wt.HWND(dst), WM_MOUSEMOVE, 0, lp)
    return True


def background_client_drag(hwnd: int, x1: int, y1: int, x2: int, y2: int,
                           duration_ms: int = 200, button: str = "left",
                           use_child: bool = True) -> bool:
    """后台拖拽：按下 → 分步移动 → 抬起，全部投递到目标客户区。"""
    if not is_window(hwnd):
        return False
    dst, x1, y1 = _child_point(hwnd, x1, y1) if use_child else (hwnd, x1, y1)
    if dst != hwnd:
        try:
            pt = wt.POINT(int(x2), int(y2))
            user32.MapWindowPoints(wt.HWND(hwnd), wt.HWND(dst), ctypes.byref(pt), 1)
            x2, y2 = int(pt.x), int(pt.y)
        except Exception:
            pass
    md, mu, mk = _BG_MSG.get(button, _BG_MSG["left"])

    def lp(cx: int, cy: int) -> int:
        return ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)

    user32.PostMessageW(wt.HWND(dst), WM_MOUSEMOVE, 0, lp(x1, y1))
    user32.PostMessageW(wt.HWND(dst), md, mk, lp(x1, y1))
    total = max(50, int(duration_ms))
    steps = max(1, min(60, total // 16))
    for i in range(1, steps + 1):
        cx = int(round(x1 + (x2 - x1) * i / steps))
        cy = int(round(y1 + (y2 - y1) * i / steps))
        user32.PostMessageW(wt.HWND(dst), WM_MOUSEMOVE, mk, lp(cx, cy))
        time.sleep(total / steps / 1000.0)
    user32.PostMessageW(wt.HWND(dst), mu, 0, lp(x2, y2))
    return True


def background_click(x: int, y: int, button: str = "left", target: int = 0,
                     use_child: bool = True, hold_ms: int = 0) -> bool:
    hwnd = resolve_target(x, y, target, use_child)
    if not hwnd:
        return False
    pt = wt.POINT(x, y)
    user32.ScreenToClient(wt.HWND(hwnd), ctypes.byref(pt))
    lp = ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)
    if button in XBUTTON:
        data = XBUTTON[button]
        mk = 0x0020 if data == 1 else 0x0040
        wparam = mk | (data << 16)
        user32.PostMessageW(wt.HWND(hwnd), WM_MOUSEMOVE, 0, lp)
        user32.PostMessageW(wt.HWND(hwnd), WM_XBUTTONDOWN, wparam, lp)
        if hold_ms > 0:
            time.sleep(hold_ms / 1000.0)
        user32.PostMessageW(wt.HWND(hwnd), WM_XBUTTONUP, wparam, lp)
        return True
    md, mu, mk = _BG_MSG.get(button, _BG_MSG["left"])
    user32.PostMessageW(wt.HWND(hwnd), WM_MOUSEMOVE, 0, lp)
    user32.PostMessageW(wt.HWND(hwnd), md, mk, lp)
    if hold_ms > 0:
        time.sleep(hold_ms / 1000.0)
    user32.PostMessageW(wt.HWND(hwnd), mu, 0, lp)
    return True


def background_client_wheel(hwnd: int, cx: int, cy: int, notches: int,
                            direction: str = "down", use_child: bool = True) -> bool:
    if not is_window(hwnd):
        return False
    # WM_MOUSEWHEEL 的 lParam 是屏幕坐标，必须用原始顶层客户区坐标换算
    sx, sy = client_to_screen(hwnd, cx, cy)
    dst, cx, cy = _child_point(hwnd, cx, cy) if use_child else (hwnd, cx, cy)
    lp = ((sy & 0xFFFF) << 16) | (sx & 0xFFFF)
    delta = 120 if direction == "up" else -120
    wp = (delta & 0xFFFF) << 16
    for _ in range(max(1, notches)):
        user32.PostMessageW(wt.HWND(dst), WM_MOUSEWHEEL, wp, lp)
    return True


def background_wheel(x: int, y: int, notches: int, direction: str = "down",
                     target: int = 0, use_child: bool = True) -> bool:
    hwnd = resolve_target(x, y, target, use_child)
    if not hwnd:
        return False
    # WM_MOUSEWHEEL 的 lParam 是屏幕坐标，不能转成客户区
    lp = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    delta = 120 if direction == "up" else -120
    wparam = (delta & 0xFFFF) << 16
    for _ in range(max(1, notches)):
        user32.PostMessageW(wt.HWND(hwnd), WM_MOUSEWHEEL, wparam, lp)
    return True


def background_key(combo: str, hold_ms: int = 30, target: int = 0,
                   mode: str = "press") -> bool:
    if not target or not is_window(target):
        return False
    vks = parse_combo(combo)
    if not vks:
        return False
    dst = _focus_target(target)
    scan = {vk: user32.MapVirtualKeyW(vk, 0) & 0xFF for vk in vks}
    if mode != "up":
        for vk in vks:
            ext = (1 << 24) if vk in EXTENDED_VKS else 0
            user32.PostMessageW(wt.HWND(dst), WM_KEYDOWN, vk, 1 | (scan[vk] << 16) | ext)
    if mode == "down":
        return True
    if mode == "press":
        time.sleep(max(0, hold_ms) / 1000.0)
    for vk in reversed(vks):
        ext = (1 << 24) if vk in EXTENDED_VKS else 0
        user32.PostMessageW(wt.HWND(dst), WM_KEYUP, vk,
                            1 | (scan[vk] << 16) | ext | (1 << 30) | (1 << 31))
    # 不再额外补 WM_CHAR：Qt/浏览器会同时处理 WM_KEYDOWN 和 WM_CHAR，导致重复字符。
    # 需要输入整段文字时用「文本」动作，那个走 background_text 的 WM_CHAR。
    return True


def background_text(text: str, target: int = 0, interval_ms: int = 10) -> bool:
    if not target or not is_window(target):
        return False
    dst = _focus_target(target)
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    for ch in text:
        code = ord(ch)
        if code <= 0xFFFF:
            units = [code]
        else:
            v = code - 0x10000
            units = [0xD800 + (v >> 10), 0xDC00 + (v & 0x3FF)]
        for u in units:
            user32.PostMessageW(wt.HWND(dst), WM_CHAR, u, 1)
            if interval_ms:
                time.sleep(interval_ms / 1000.0)
    return True


# ================================================================ 全局热键

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
VK_F6, VK_F7, VK_F8 = 0x75, 0x76, 0x77
VK_F9, VK_F10, VK_F11, VK_F12 = 0x78, 0x79, 0x7A, 0x7B


class HotkeyWorker(threading.Thread):
    def __init__(self, bindings: dict[int, int], on_hotkey):
        super().__init__(daemon=True)
        self.bindings = bindings
        self.on_hotkey = on_hotkey
        self._tid = 0
        self._alive = True
        self.failed: list[int] = []

    def run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        probe = wt.MSG()
        user32.PeekMessageW(ctypes.byref(probe), None, 0, 0, 0)
        for hid, (mod, vk) in self.bindings.items():
            if not vk or not user32.RegisterHotKey(None, hid, mod, vk):
                self.failed.append(hid)
        msg = wt.MSG()
        while self._alive:
            if user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                break
            if msg.message == WM_HOTKEY:
                try:
                    self.on_hotkey(int(msg.wParam))
                except Exception:
                    pass
        for hid in self.bindings:
            user32.UnregisterHotKey(None, hid)

    def stop(self) -> None:
        self._alive = False
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)


MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008


def parse_hotkey(name: str) -> tuple[int, int]:
    """'Ctrl+Shift+F9' -> (MOD, VK)；无法解析返回 (0, 0)。"""
    parts = [p.strip().lower() for p in (name or "").split("+") if p.strip()]
    if not parts:
        return 0, 0
    mod = 0
    vk = 0
    for p in parts:
        if p in ("ctrl", "control"):
            mod |= MOD_CONTROL
        elif p == "shift":
            mod |= MOD_SHIFT
        elif p == "alt":
            mod |= MOD_ALT
        elif p in ("win", "super"):
            mod |= MOD_WIN
        else:
            vk = key_name_to_vk(p)
    return mod, vk


def hotkey_name_to_vk(name: str) -> int:
    return parse_hotkey(name)[1]


# ================================================================ 宏录制

WH_MOUSE_LL, WH_KEYBOARD_LL = 14, 13
WM_LBUTTONDOWN_, WM_RBUTTONDOWN_, WM_MBUTTONDOWN_ = 0x0201, 0x0204, 0x0207
WM_XBUTTONDOWN_ = 0x020B
WM_MOUSEWHEEL_ = 0x020A
WM_KEYDOWN_, WM_SYSKEYDOWN_ = 0x0100, 0x0104
WM_KEYUP_, WM_SYSKEYUP_ = 0x0101, 0x0105

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wt.BOOL


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class Recorder(threading.Thread):
    """全局鼠标 + 键盘录制。回调 on_event(kind, payload, timestamp)。

    kind='click' -> payload=(x, y, button)
    kind='wheel' -> payload=(x, y, notches, direction)
    kind='key'   -> payload=(combo,)
    """

    _BTN = {WM_LBUTTONDOWN_: "left", WM_RBUTTONDOWN_: "right", WM_MBUTTONDOWN_: "middle"}
    _XBTN = {1: "x1", 2: "x2"}

    def __init__(self, on_event):
        super().__init__(daemon=True)
        self.on_event = on_event
        self._tid = 0
        self._alive = True
        self._mouse_hook = None
        self._kbd_hook = None
        self._mp = None
        self._kp = None
        self._mods: list[int] = []
        self._down: set[int] = set()
        self.error = ""

    def run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        self._mp = HOOKPROC(self._mouse_cb)
        self._kp = HOOKPROC(self._key_cb)
        try:
            mod = kernel32.GetModuleHandleW(None)
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mp, mod, 0)
            self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kp, mod, 0)
        except Exception as exc:  # noqa: BLE001
            self.error = f"安装钩子失败：{exc}"
            self._alive = False
            return
        if not self._mouse_hook and not self._kbd_hook:
            self.error = f"安装钩子失败（错误码 {ctypes.get_last_error()}）"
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

    def _mouse_cb(self, n_code, w_param, l_param):
        if n_code == 0:
            try:
                if w_param in self._BTN:
                    info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    self.on_event("click", (int(info.pt.x), int(info.pt.y), self._BTN[w_param]),
                                  time.time())
                elif w_param == WM_XBUTTONDOWN_:
                    info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    xb = (info.mouseData >> 16) & 0xFFFF
                    self.on_event("click", (int(info.pt.x), int(info.pt.y),
                                            self._XBTN.get(xb, "x1")), time.time())
                elif w_param == WM_MOUSEWHEEL_:
                    info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                    self.on_event("wheel", (int(info.pt.x), int(info.pt.y),
                                            max(1, abs(delta) // 120),
                                            "up" if delta > 0 else "down"), time.time())
            except Exception:
                pass
        return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)

    def _key_cb(self, n_code, w_param, l_param):
        if n_code == 0:
            try:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                if w_param in (WM_KEYDOWN_, WM_SYSKEYDOWN_):
                    if vk in MOD_VKS:
                        if vk not in self._mods:
                            self._mods.append(vk)
                    elif vk not in self._down:
                        self._down.add(vk)
                        if vk not in (VK_F6, VK_F7, VK_F8):
                            parts = [vk_to_name(m) for m in self._mods]
                            parts.append(vk_to_name(vk))
                            self.on_event("key", ("+".join(parts),), time.time())
                elif w_param in (WM_KEYUP_, WM_SYSKEYUP_):
                    if vk in self._mods:
                        self._mods.remove(vk)
                    self._down.discard(vk)
            except Exception:
                pass
        return user32.CallNextHookEx(self._kbd_hook, n_code, w_param, l_param)

    def stop(self) -> None:
        self._alive = False
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)


# ================================================================ 窗口样式

def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def apply_dark_titlebar(hwnd: int, dark: bool = True) -> None:
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            if dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), attr, ctypes.byref(value),
                                            ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


# ================================================================ 屏幕取色 / 找色

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.GetDC.argtypes = [ctypes.c_void_p]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
                            ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wt.UINT]


def grab_region(x: int, y: int, w: int, h: int) -> bytes | None:
    """抓取屏幕矩形，返回 BGRA 自顶向下的原始像素。"""
    w, h = int(w), int(h)
    if w <= 0 or h <= 0:
        return None
    hdc = user32.GetDC(None)
    if not hdc:
        return None
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    ok = gdi32.BitBlt(mem, 0, 0, w, h, hdc, int(x), int(y), SRCCOPY)
    buf = ctypes.create_string_buffer(w * h * 4)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h          # 负数 = 自顶向下
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    got = gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, hdc)
    if not ok or got != h:
        return None
    return buf.raw


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    h = (color or "").lstrip("#")
    if len(h) < 6:
        return (0, 0, 0)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def pixel_color(x: int, y: int) -> tuple[int, int, int] | None:
    data = grab_region(int(x), int(y), 1, 1)
    if not data or len(data) < 4:
        return None
    b, g, r = data[0], data[1], data[2]
    return r, g, b


def color_hex(x: int, y: int) -> str:
    c = pixel_color(x, y)
    return "#%02X%02X%02X" % c if c else "#000000"


def color_match(x: int, y: int, color: str, tol: int = 12) -> bool:
    c = pixel_color(x, y)
    if not c:
        return False
    r, g, b = hex_to_rgb(color)
    return abs(c[0] - r) <= tol and abs(c[1] - g) <= tol and abs(c[2] - b) <= tol


def find_color(x1: int, y1: int, x2: int, y2: int, color: str, tol: int = 12,
               step: int = 1) -> tuple[int, int] | None:
    """在矩形区域内找颜色，返回命中的屏幕坐标；找不到返回 None。"""
    left, top = min(x1, x2), min(y1, y2)
    w, h = abs(x2 - x1) + 1, abs(y2 - y1) + 1
    if w <= 0 or h <= 0 or w * h > 24_000_000:
        return None
    data = grab_region(left, top, w, h)
    if not data:
        return None
    tr, tg, tb = hex_to_rgb(color)
    st = max(1, int(step))
    try:
        import numpy as np
        arr = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)[:, :, :3]
        arr = arr[::st, ::st].astype(np.int16)
        target = np.array([tb, tg, tr], dtype=np.int16)
        mask = np.all(np.abs(arr - target) <= tol, axis=2)
        found = np.argwhere(mask)
        if len(found):
            yy, xx = found[0]
            return left + int(xx) * st, top + int(yy) * st
        return None
    except Exception:  # noqa: BLE001
        stride = w * 4
        for yy in range(0, h, st):
            base = yy * stride
            for xx in range(0, w, st):
                i = base + xx * 4
                b, g, r = data[i], data[i + 1], data[i + 2]
                if abs(r - tr) <= tol and abs(g - tg) <= tol and abs(b - tb) <= tol:
                    return left + xx, top + yy
        return None


# ================================================================ 找图（模板匹配）

LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010


def find_image(x1: int, y1: int, x2: int, y2: int, template, threshold: float = 0.86):
    """在矩形区域内做归一化互相关匹配。template 为 (H,W,3) uint8 RGB。

    返回 (屏幕x, 屏幕y, 相似度) 或 None。
    """
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    if template is None:
        return None

    left, top = min(x1, x2), min(y1, y2)
    w, h = abs(x2 - x1) + 1, abs(y2 - y1) + 1
    if w < 8 or h < 8 or w > 4096 or h > 2400 or w * h > 12_000_000:
        return None
    th, tw = template.shape[0], template.shape[1]
    if th > h or tw > w or th < 4 or tw < 4:
        return None

    data = grab_region(left, top, w, h)
    if not data:
        return None
    region = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float32)
    tpl = template[:, :, ::-1].astype(np.float32)  # RGB -> BGR

    # 灰度
    gray = region @ np.array([0.114, 0.587, 0.299], dtype=np.float32)
    tg = tpl @ np.array([0.114, 0.587, 0.299], dtype=np.float32)

    oh, ow = h - th + 1, w - tw + 1
    if oh <= 0 or ow <= 0:
        return None

    tpl0 = tg - tg.mean()
    tpl_norm = float(np.sqrt((tpl0 ** 2).sum()))
    if tpl_norm < 1e-6:
        return None

    # 用 FFT 计算互相关（补零到 h+th-1 避免循环卷绕）
    fh, fw = h + th - 1, w + tw - 1
    spec = np.fft.rfft2(gray, s=(fh, fw)) * np.conj(np.fft.rfft2(tpl0, s=(fh, fw)))
    corr = np.fft.irfft2(spec, s=(fh, fw))
    corr = corr[:oh, :ow]

    # 局部能量（积分图）
    g2 = gray ** 2
    integral = np.zeros((h + 1, w + 1), dtype=np.float64)
    integral[1:, 1:] = np.cumsum(np.cumsum(g2, axis=0), axis=1)
    s1 = integral[th:, tw:] - integral[:-th, tw:] - integral[th:, :-tw] + integral[:-th, :-tw]
    # 局部均值
    gsum = np.zeros((h + 1, w + 1), dtype=np.float64)
    gsum[1:, 1:] = np.cumsum(np.cumsum(gray, axis=0), axis=1)
    m1 = gsum[th:, tw:] - gsum[:-th, tw:] - gsum[th:, :-tw] + gsum[:-th, :-tw]
    var = s1 - (m1 ** 2) / (th * tw)
    valid = var > (th * tw * 6.0)          # 纯色区域没有区分度，直接判为不匹配
    score = np.where(valid, corr / (np.sqrt(np.maximum(var, 1e-6)) * tpl_norm + 1e-6), -1.0)

    idx = int(np.argmax(score))
    yy, xx = divmod(idx, score.shape[1])
    best = float(score[yy, xx])
    if best < threshold:
        return None
    return left + xx + tw // 2, top + yy + th // 2, best


def move_relative(dx: int, dy: int) -> None:
    _send_mouse([(0x0001, int(dx), int(dy), 0)])


def mouse_down(button: str = "left") -> None:
    """只发按下，不 sleep。给游戏宏长按/连发用。"""
    if button in XBUTTON:
        _send_mouse([(XBUTTONDOWN, 0, 0, XBUTTON[button])])
        return
    down, _up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    _send_mouse([(down, 0, 0, 0)])


def mouse_up(button: str = "left") -> None:
    if button in XBUTTON:
        _send_mouse([(XBUTTONUP, 0, 0, XBUTTON[button])])
        return
    _down, up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    _send_mouse([(up, 0, 0, 0)])


def mouse_click_at(x: int, y: int, button: str = "left", hold_ms: int = 20) -> None:
    move_to(x, y)
    click_here(button, hold_ms)


def click_here(button: str = "left", hold_ms: int = 0) -> None:
    """在当前位置点击，不移动光标。"""
    if button in XBUTTON:
        data = XBUTTON[button]
        _send_mouse([(XBUTTONDOWN, 0, 0, data), (XBUTTONUP, 0, 0, data)])
        return
    down, up = BUTTON_FLAGS.get(button, BUTTON_FLAGS["left"])
    if hold_ms <= 0:
        _send_mouse([(down, 0, 0, 0), (up, 0, 0, 0)])
    else:
        _send_mouse([(down, 0, 0, 0)])
        time.sleep(hold_ms / 1000.0)
        _send_mouse([(up, 0, 0, 0)])


# ================================================================ 窗口枚举（列表选择器）

ENUMWINDOWS = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [ENUMWINDOWS, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """公开的窗口屏幕矩形：(x, y, w, h)，物理像素。"""
    return _window_rect(hwnd)


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    if user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(r)):
        return r.left, r.top, r.right - r.left, r.bottom - r.top
    return 0, 0, 0, 0


def list_windows(include_hidden: bool = False) -> list[dict]:
    """枚举顶层窗口，返回可直接展示的列表。不要求窗口在前台。"""
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()

    @ENUMWINDOWS
    def cb(hwnd, _lparam):
        h = int(hwnd)
        visible = bool(user32.IsWindowVisible(wt.HWND(h)))
        if not visible and not include_hidden:
            return True
        info = window_info(h)
        title = info.get("title", "")
        if not title or title == "(无标题)":
            return True
        cls = info.get("cls", "")
        # 跳过系统托盘/消息窗口等无意义项
        if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"):
            return True
        key = (title, info.get("pid", 0))
        if key in seen:
            return True
        seen.add(key)
        x, y, w, hgt = _window_rect(h)
        info.update({
            "visible": visible,
            "minimized": bool(user32.IsIconic(wt.HWND(h))),
            "x": x, "y": y, "w": w, "h": hgt,
        })
        out.append(info)
        return True

    user32.EnumWindows(cb, 0)
    out.sort(key=lambda d: (not d["visible"], d["title"].lower()))
    return out


def activate_window(hwnd: int) -> bool:
    """把窗口提到前台（仅用于调试/校验，不影响后台消息投递）。"""
    if not is_window(hwnd):
        return False
    user32.ShowWindow(wt.HWND(hwnd), 9)
    user32.SetForegroundWindow(wt.HWND(hwnd))
    return True


# ================================================================ 虚拟桌面 / 窗口状态

class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD),
                ("Data3", wt.WORD), ("Data4", ctypes.c_byte * 8)]

    def __init__(self, text: str):
        import uuid
        u = uuid.UUID(text)
        self.Data1 = u.time_low
        self.Data2 = u.time_mid
        self.Data3 = u.time_hi_version
        for i, b in enumerate(u.bytes[8:]):
            self.Data4[i] = ctypes.c_byte(b).value


def is_window_on_current_desktop(hwnd: int) -> bool | None:
    """判断窗口是否在当前虚拟桌面。不支持的系统返回 None。"""
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitialize(None)
        clsid = GUID("{AA509086-5CA9-4C25-8F95-589D3C07B48A}")
        iid = GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p,
                                           wt.DWORD, ctypes.POINTER(GUID),
                                           ctypes.POINTER(ctypes.c_void_p)]
        obj = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,
                                    ctypes.byref(iid), ctypes.byref(obj))
        if hr != 0 or not obj:
            return None
        vtable = ctypes.cast(obj.value, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        Fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.HWND,
                                ctypes.POINTER(wt.BOOL))
        fn = Fn(vtable[3])
        result = wt.BOOL()
        hr2 = fn(obj, wt.HWND(hwnd), ctypes.byref(result))
        Release = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        Release(vtable[2])(obj)
        if hr2 != 0:
            return None
        return bool(result.value)
    except Exception as exc:
        return None


def window_state(hwnd: int) -> str:
    if not is_window(hwnd):
        return "不存在"
    if is_iconic(hwnd):
        return "最小化"
    try:
        user32.IsZoomed.argtypes = [ctypes.c_void_p]
        if user32.IsZoomed(wt.HWND(hwnd)):
            return "最大化"
    except Exception:
        pass
    return "正常"


def client_rect_size(hwnd: int) -> tuple[int, int]:
    _l, _t, r, b = client_rect(hwnd)
    return max(1, r), max(1, b)


def background_client_click_scaled(hwnd: int, cx: int, cy: int, ref_w: int, ref_h: int,
                                   button: str = "left", use_child: bool = True) -> bool:
    """按录制时的窗口尺寸比例换算点击位置，窗口缩放后仍能命中同一控件。"""
    if not is_window(hwnd):
        return False
    w, h = client_rect_size(hwnd)
    if ref_w > 0 and ref_h > 0:
        cx = int(round(cx * w / ref_w))
        cy = int(round(cy * h / ref_h))
    cx = max(0, min(w - 1, cx))
    cy = max(0, min(h - 1, cy))
    return background_client_click(hwnd, cx, cy, button, use_child)
