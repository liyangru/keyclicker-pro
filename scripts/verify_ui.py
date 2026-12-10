"""UI / 数据链路验收：滚轮坐标、方案存取、条件停止、曲线拖拽、条件页高度。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

import engine
import main
import theme


def main_check() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    theme.set_theme("light")
    app.setStyleSheet(theme.qss())
    w = main.MainWindow()
    results: list[tuple[str, bool]] = []

    # 1. 滚轮动作坐标不被其他字段污染
    a = engine.Action(kind="wheel", x=123, y=456, wheel_amount=3)
    w.groups[0].actions = [a]
    w._flat_cache = [(a, 0, w.groups[0].actions)]
    w.current = 0
    w._load_action(a)
    w.w_x.setValue(777)
    w._commit_action()
    results.append(("滚轮坐标编辑", (a.x, a.y) == (777, 456)))

    # 2. 方案往返
    w.profile_name = "_ui_audit"
    w.cfg.use_child = False
    w.cfg.loops = 0
    w.cfg.game = {"recoil_px": 9, "recoil_curve": [[0, 1], [1, 2]]}
    w.save_profile()
    w2 = main.MainWindow()
    w2.load_profile("_ui_audit")
    ok = (w2.cfg.use_child is False and w2.cfg.loops == 0
          and w2.game_cfg.recoil_px == 9
          and w2.game_cfg.recoil_curve == [[0, 1], [1, 2]])
    results.append(("方案保存/加载", ok))
    (main.PROFILE_DIR / "_ui_audit.json").unlink(missing_ok=True)

    # 3. 条件停止必须终止无限循环
    stop_action = engine.Action(kind="delay", wait_ms=10, cond="window",
                                cond_title="___no_such_window___", cond_fail="stop")
    cfg = engine.RunConfig()
    cfg.loops = 0
    runner = engine.MacroRunner([stop_action], cfg)
    done = []
    runner.done.connect(lambda ok_, msg: done.append((ok_, msg)))
    runner.run()
    results.append(("条件停止终止循环", done and done[0][0] is False))

    # 4. 曲线节点拖拽
    w.curve_view.resize(420, 112)
    w._draw_curve()
    e1 = QMouseEvent(QEvent.MouseButtonPress, QPointF(120, 50), QPointF(120, 50),
                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    w._curve_press(e1)
    e2 = QMouseEvent(QEvent.MouseMove, QPointF(180, 30), QPointF(180, 30),
                     Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
    w._curve_move(e2)
    e3 = QMouseEvent(QEvent.MouseButtonRelease, QPointF(180, 30), QPointF(180, 30),
                     Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    w._curve_release(e3)
    results.append(("曲线节点拖拽", len(w.game_cfg.recoil_curve) >= 3))

    # 5. 条件页高度随类型收缩
    w.cb_cond.set_value("none")
    h_none = w.cond_stack.height()
    w.cb_cond.set_value("color")
    h_color = w.cond_stack.height()
    results.append(("条件页高度自适应", h_color > h_none))

    for name, ok in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    ok_all = all(ok for _, ok in results)
    print("[UI 验收]", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main_check())
