"""模板图加载与缓存（用 Qt 解码 PNG，numpy 存数组）。"""
from __future__ import annotations

import os
from pathlib import Path

_CACHE: dict[str, tuple[float, object]] = {}

try:
    import numpy as np
except Exception:  # noqa: BLE001
    np = None


def numpy_ready() -> bool:
    return np is not None


def load_template(path: str):
    """返回 (H, W, 3) 的 uint8 RGB 数组，失败返回 None。"""
    if np is None or not path or not os.path.exists(path):
        return None
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _CACHE.get(path)
    if hit and abs(hit[0] - mtime) < 1e-6:
        return hit[1]

    from PySide6.QtGui import QImage

    img = QImage(path)
    if img.isNull():
        return None
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    if w <= 0 or h <= 0:
        return None
    ptr = img.constBits()
    try:
        buf = bytes(ptr[: img.sizeInBytes()])
    except Exception:
        buf = bytes(ptr)
    arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, img.bytesPerLine())[:, : w * 3]
    arr = arr.reshape(h, w, 3).copy()
    _CACHE[path] = (mtime, arr)
    return arr


def save_crop(x: int, y: int, w: int, h: int, path: str) -> bool:
    """把屏幕一块区域存成 PNG（做模板用）。"""
    from PySide6.QtGui import QImage

    import winapi

    data = winapi.grab_region(x, y, w, h)
    if not data:
        return False
    img = QImage(w, h, QImage.Format_ARGB32)
    # grab_region 是 BGRA，正好对应 ARGB32 小端内存布局
    img = img.copy()
    img = QImage(data, w, h, w * 4, QImage.Format_ARGB32).copy()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return bool(img.save(path, "PNG"))
