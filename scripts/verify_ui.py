"""UI / 数据链路验收：滚轮坐标、方案存取、条件停止、曲线拖拽、条件页高度。"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

import engine
import game as gamemod
import main
import theme
import winapi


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

    # 2b. 简单模式拾取必须强制屏幕坐标（即使宏任务组绑了窗口）
    w.groups[0].target_hwnd = int(w.winId())
    w.cfg.scale_ref_w, w.cfg.scale_ref_h = 800, 600
    w._pick_delayed(lambda x, y: (w.sp_x.setValue(x), w.sp_y.setValue(y)),
                    guard_action=False, force_screen=True)
    w.picker.picked.emit(111, 222)
    results.append(("简单模式拾取用屏幕坐标", (w.sp_x.value(), w.sp_y.value()) == (111, 222)))
    w.groups[0].target_hwnd = 0

    # 2c. 游戏热键捕获时，鼠标点击的空组合键不能清空热键
    class _FakeRec:
        def stop(self):
            pass

    w.gm_hk_edit.setText("F9")
    w._capture_game_hotkey = True
    w._hotkey_recorder = _FakeRec()
    w._on_game_key_captured("")
    results.append(("空组合键不清空游戏热键",
                    w.gm_hk_edit.text() == "F9" and w._capture_game_hotkey))
    w._capture_game_hotkey = False
    w._hotkey_recorder = None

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

    # 3b. move 动作必须计入 steps
    mv = engine.Action(kind="move", x=10, y=10)
    mcfg = engine.RunConfig()
    mcfg.loops = 1
    mr = engine.MacroRunner([mv], mcfg)
    mr.run()
    results.append(("move 计入步数", mr.steps == 1))

    # 3c. 颜色条件未选区域时必须扫全屏
    try:
        import winapi
        calls = []
        orig_find_color = winapi.find_color
        winapi.find_color = lambda x1, y1, x2, y2, *a, **k: calls.append(
            (x1, y1, x2, y2)) or (x1, y1)
        color_action = engine.Action(kind="click", cond="color", cond_color="#FFFFFF")
        engine.check_condition(color_action, engine.RunConfig())
        winapi.find_color = orig_find_color
        vx, vy, vw, vh = winapi.virtual_screen()
        results.append(("颜色条件默认全屏", calls and calls[0] == (
            vx, vy, vx + vw - 1, vy + vh - 1)))
    except Exception as exc:  # noqa: BLE001
        results.append((f"颜色全屏异常：{exc}", False))

    # 3d. 找色 / 找图算法（合成屏幕数据，不依赖真实桌面）
    try:
        import numpy as np
        import winapi
        sh, sw = 60, 80
        rgb = np.zeros((sh, sw, 3), np.uint8)
        rgb[:, :] = (20, 30, 40)
        rgb[20:40, 30:50] = (0, 255, 0)
        rgb[24:32, 34:42] = (255, 0, 0)
        bgra = np.dstack([rgb[:, :, 2], rgb[:, :, 1], rgb[:, :, 0],
                          np.full((sh, sw), 255, np.uint8)]).tobytes()
        orig_grab = winapi.grab_region
        winapi.grab_region = lambda x, y, ww, hh: bgra if (ww, hh) == (sw, sh) else None
        hit_color = winapi.find_color(1000, 2000, 1000 + sw - 1, 2000 + sh - 1,
                                      "#00FF00", 0)
        hit_img = winapi.find_image(1000, 2000, 1000 + sw - 1, 2000 + sh - 1,
                                    rgb[20:40, 30:50].copy(), 0.8)
        winapi.grab_region = orig_grab
        results.append(("向量化找色", hit_color == (1030, 2020)))
        results.append(("模板匹配", bool(hit_img) and hit_img[2] > 0.9))
    except Exception as exc:  # noqa: BLE001
        results.append((f"找色/找图异常：{exc}", False))

    # 3e. 命中点 (0,0) 也必须被 use_hit_point 采用
    hit_zero = engine.Action(kind="click", x=100, y=100, cond="color",
                             use_hit_point=True, cond_hit_x=0, cond_hit_y=0,
                             cond_hit_valid=True)
    mr2 = engine.MacroRunner([hit_zero], engine.RunConfig())
    results.append(("命中点 (0,0) 生效", mr2._point(hit_zero) == (0, 0)))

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

    # 4b. 右键删除曲线节点（QContextMenuEvent 没有 position()）
    before = len(w.game_cfg.recoil_curve)
    tx, ty = w.game_cfg.recoil_curve[len(w.game_cfg.recoil_curve) // 2]
    r = w._curve_rect()
    maxv = max(1.5, max((float(v) for _, v in w.game_cfg.recoil_curve), default=1.5))
    pos = QPoint(int(r.left() + r.width() * float(tx)),
                 int(r.bottom() - r.height() * (float(ty) / maxv)))
    w._curve_ctx(QContextMenuEvent(QContextMenuEvent.Mouse, pos))
    results.append(("曲线右键删除节点", len(w.game_cfg.recoil_curve) == before - 1))

    # 5. 条件页高度随类型收缩
    w.cb_cond.set_value("none")
    h_none = w.cond_stack.height()
    w.cb_cond.set_value("color")
    h_color = w.cond_stack.height()
    results.append(("条件页高度自适应", h_color > h_none))

    # 6. 删除当前组前面的任务组，当前组索引必须跟着左移
    saved_groups, saved_gi = w.groups, w.gi
    w.groups = [engine.TaskGroup(name="A"), engine.TaskGroup(name="B"),
                engine.TaskGroup(name="C")]
    w.gi = 1
    w._rebuild_groups()
    old_question = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        w._delete_group(0)
    finally:
        QMessageBox.question = old_question
    results.append(("删除前置任务组保持当前组",
                    w.gi == 0 and [g.name for g in w.groups] == ["B", "C"]))
    w.groups, w.gi = saved_groups, saved_gi
    w._rebuild_groups()
    w._select(0 if w.actions else -1)

    # 7. 切换方案必须同步界面模式
    saved_name, saved_mode = w.profile_name, w.mode
    temp_name = "__verify_mode__"
    w.profile_name = temp_name
    w._switch_mode("simple")
    w.save_profile()
    w._switch_mode("macro")
    w.load_profile(temp_name)
    results.append(("方案切换同步界面模式", w.mode == "simple"))
    try:
        (main.PROFILE_DIR / f"{main._safe_name(temp_name)}.json").unlink(missing_ok=True)
    except OSError:
        pass
    w.profile_name = saved_name
    w._switch_mode(saved_mode)
    w._write_state()

    # 8. 游戏长间隔连发停止时必须尽快抬键
    cfg_game = gamemod.GameConfig(rapid_enabled=True, rapid_interval_ms=1000)
    old_down, old_up = winapi.mouse_down, winapi.mouse_up
    old_move = winapi.move_relative
    ups = []
    winapi.mouse_down = lambda btn: None
    winapi.mouse_up = lambda btn: ups.append(btn)
    winapi.move_relative = lambda dx, dy: None
    ge = gamemod.GameEngine(lambda: cfg_game)
    ge._held = True
    th = threading.Thread(target=ge._loop, daemon=True)
    ge._worker = th
    try:
        th.start()
        time.sleep(0.03)
        ge.stop()
        th.join(0.5)
        results.append(("长间隔停止及时抬键", bool(ups) and not th.is_alive()))
    finally:
        winapi.mouse_down, winapi.mouse_up = old_down, old_up
        winapi.move_relative = old_move

    # 9. 游戏侧键宏里的长延时必须随引擎停止中止
    old_click_at = winapi.mouse_click_at
    clicks = []
    winapi.mouse_click_at = lambda x, y, button, hold: clicks.append((x, y))
    ge2 = gamemod.GameEngine(lambda: gamemod.GameConfig())
    th2 = threading.Thread(target=ge2._run_macro, args=(
        [{"kind": "delay", "wait_ms": 1000}, {"kind": "click", "x": 1, "y": 1}],), daemon=True)
    try:
        th2.start()
        time.sleep(0.03)
        ge2._alive = False
        th2.join(0.5)
        results.append(("游戏宏长延时可中止", not clicks and not th2.is_alive()))
    finally:
        winapi.mouse_click_at = old_click_at

    for name, ok in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    ok_all = all(ok for _, ok in results)
    print("[UI 验收]", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main_check())
