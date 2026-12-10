"""后台模式 / 无限循环 / 智能坐标 真实验收脚本。

启动一个真实的 Qt 目标窗口（含原生子控件），用 KeyClicker 的后台消息链路
投递点击、按键、文本、滚轮、移动、拖拽，然后检查目标窗口实际收到了什么。

运行：
    python scripts/verify_background.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget

import engine
import widgets
import winapi


class ClickCatcher(QWidget):
    """强制原生窗口，才能验证后台 WM_LBUTTONDOWN 真的投递到了子控件。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setFocusPolicy(Qt.NoFocus)
        self.clicks = 0
        self.moves = 0
        self.wheels = 0
        self.setStyleSheet("background:#dfe8ff;border:1px solid #6d8bff;")

    def nativeEvent(self, event_type, message):
        try:
            import ctypes
            from ctypes import wintypes as wt
            msg = ctypes.cast(int(message), ctypes.POINTER(wt.MSG)).contents
            if msg.message in (winapi.WM_LBUTTONDOWN, winapi.WM_LBUTTONUP):
                if msg.message == winapi.WM_LBUTTONDOWN:
                    self.clicks += 1
            elif msg.message == winapi.WM_MOUSEMOVE:
                self.moves += 1
            elif msg.message == winapi.WM_MOUSEWHEEL:
                self.wheels += 1
        except Exception:
            pass
        return super().nativeEvent(event_type, message)


class Target(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KeyClicker 后台验收目标")
        self.resize(520, 320)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(QLabel("这个窗口不需要在前台；后台消息应该照样生效。"))
        self.catcher = ClickCatcher()
        self.catcher.setFixedHeight(90)
        lay.addWidget(self.catcher)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("后台按键/文本会写到这里")
        lay.addWidget(self.edit)
        self.status = QLabel("等待测试…")
        lay.addWidget(self.status)
        lay.addStretch(1)


def run_actions(actions, cfg, on_done):
    runner = engine.MacroRunner(actions, cfg)
    runner.done.connect(lambda ok, msg: on_done(runner, ok, msg))
    runner.start()
    return runner


def main() -> int:
    app = QApplication(sys.argv)
    target = Target()
    target.show()
    target.raise_()
    target.activateWindow()
    target.edit.setFocus()
    app.processEvents()

    hwnd = int(target.winId())
    print(f"[目标] hwnd={hwnd} 客户区={winapi.client_rect_size(hwnd)}")
    print(f"[目标] 子控件 catcher={int(target.catcher.winId())} edit={int(target.edit.winId())}")
    print(f"[目标] catcher 几何={target.catcher.geometry()} "
          f"全局={target.catcher.mapToGlobal(target.catcher.rect().topLeft())}")
    print(f"[目标] _child_at(60,55)={winapi._child_at(hwnd, 60, 55)} "
          f"_child_at(100,165)={winapi._child_at(hwnd, 100, 165)}")
    print(f"[目标] 当前前台={winapi.window_info(winapi.window_at(*winapi.cursor_pos())).get('title','')!r}")

    cfg = engine.RunConfig()
    cfg.background = True
    cfg.target_hwnd = hwnd
    cfg.coord_space = "auto"
    cfg.scale_ref_w, cfg.scale_ref_h = winapi.client_rect_size(hwnd)
    cfg.loops = 1
    cfg.use_child = True

    print(f"[模式] coord_mode={engine.coord_mode(cfg)} (auto+窗口+基准 -> 应为 scale)")

    actions = [
        engine.Action(kind="click", x=60, y=80, button="left", count=1),
        engine.Action(kind="key", keys="a", key_repeat=1),
        engine.Action(kind="text", text="BC", text_interval_ms=5),
        engine.Action(kind="move", x=100, y=100),
        engine.Action(kind="wheel", x=100, y=100, wheel_amount=1, wheel_dir="down"),
        engine.Action(kind="drag", x=60, y=80, x2=160, y2=100, drag_ms=120),
    ]

    result = {"ok": False}

    def done(runner, ok, msg):
        app.processEvents()
        text = target.edit.text()
        clicks = target.catcher.clicks
        moves = target.catcher.moves
        print(f"[执行] ok={ok} msg={msg} steps={runner.steps} bg_failures={runner.bg_failures}")
        wheels = target.catcher.wheels
        print(f"[目标] 点击={clicks} 移动消息={moves} 滚轮={wheels} 文本={text!r}")
        checks = {
            "点击 + 拖拽按下到达子控件": clicks >= 2,
            "按键/文本写入输入框": "aBC" in text or text.endswith("BC"),
            "移动/拖拽消息到达": moves >= 2,
            "滚轮消息到达": wheels >= 1,
            "无后台投递失败": runner.bg_failures == 0,
        }
        for k, v in checks.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        result["ok"] = all(checks.values())
        test_scale()
        test_picker()

    def test_scale():
        old_w, old_h = cfg.scale_ref_w, cfg.scale_ref_h
        target.resize(780, 480)
        app.processEvents()
        new_w, new_h = winapi.client_rect_size(hwnd)
        runner = engine.MacroRunner([], cfg)
        sx, sy = runner._screen_point(60, 80)
        cx, cy = winapi.screen_to_client(hwnd, sx, sy)
        ex = round(60 * new_w / old_w)
        ey = round(80 * new_h / old_h)
        ok = abs(cx - ex) <= 1 and abs(cy - ey) <= 1
        print(f"[缩放] 旧客户区={old_w}x{old_h} 新客户区={new_w}x{new_h} "
              f"换算={cx},{cy} 期望={ex},{ey}")
        print(f"  {'PASS' if ok else 'FAIL'}  窗口缩放后坐标只换算一次")
        result["ok"] = result["ok"] and ok

    def test_picker():
        rect = winapi.window_rect(hwnd)
        picker = widgets.PointPicker()
        picker.move(rect[0] + rect[2] // 2 - picker.MARKER_X,
                    rect[1] + rect[3] // 2 - picker.height() // 2)
        picker.show()
        app.processEvents()
        mx, my = picker.marker_global()
        ok = (rect[0] <= mx < rect[0] + rect[2]
              and rect[1] <= my < rect[1] + rect[3])
        cx, cy = winapi.screen_to_client(hwnd, mx, my)
        cw, ch = winapi.client_rect_size(hwnd)
        ok_client = 0 <= cx < cw and 0 <= cy < ch
        print(f"[拾取] 目标窗口={rect} 悬浮标志={mx},{my} 客户区坐标={cx},{cy}")
        print(f"  {'PASS' if ok else 'FAIL'}  悬浮标志坐标落在目标窗口内")
        print(f"  {'PASS' if ok_client else 'FAIL'}  屏幕坐标可正确换算为客户区坐标")
        picker.close()
        result["ok"] = result["ok"] and ok and ok_client
        test_infinite()

    def test_infinite():
        print("[循环] 测试 loops=0 无限循环…")
        cfg2 = engine.RunConfig()
        cfg2.background = False
        cfg2.loops = 0
        actions2 = [engine.Action(kind="delay", wait_ms=25)]
        runner = engine.MacroRunner(actions2, cfg2)
        loops = {"max": 0}
        runner.progress.connect(lambda _s, loop, _i, _r: loops.__setitem__(
            "max", max(loops["max"], loop)))

        def stop_it():
            runner.stop()

        def inf_done(ok, msg):
            print(f"[循环] ok={ok} steps={runner.steps} loops={loops['max']} msg={msg}")
            ok_inf = loops["max"] >= 5
            print(f"  {'PASS' if ok_inf else 'FAIL'}  无限循环持续执行（>=5 轮）")
            result["ok"] = result["ok"] and ok_inf
            app.quit()

        runner.done.connect(lambda ok, msg: inf_done(ok, msg))
        runner.start()
        QTimer.singleShot(500, stop_it)

    QTimer.singleShot(200, lambda: run_actions(actions, cfg, done))
    QTimer.singleShot(15000, app.quit)
    app.exec()

    print("\n[验收结果]", "PASS" if result["ok"] else "FAIL")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
