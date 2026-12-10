"""OCR 工具：RapidOCR（ONNXRuntime），延迟加载 + 单例。

首次加载约 1~2 秒，之后单次识别 0.3~0.8 秒（取决于区域大小）。
"""
from __future__ import annotations

import threading

_ENGINE = None
_LOCK = threading.Lock()
_ERROR = ""


def get_engine():
    global _ENGINE, _ERROR
    if _ENGINE is None:
        with _LOCK:
            if _ENGINE is None:
                try:
                    from rapidocr_onnxruntime import RapidOCR
                    _ENGINE = RapidOCR()
                except Exception as exc:  # noqa: BLE001
                    _ERROR = str(exc)
                    return None
    return _ENGINE


def ready() -> bool:
    return get_engine() is not None


def last_error() -> str:
    get_engine()
    return _ERROR


def warmup() -> None:
    import numpy as np
    e = get_engine()
    if e:
        try:
            e(np.full((32, 64, 3), 255, np.uint8))
        except Exception:
            pass


def read_region(x1: int, y1: int, x2: int, y2: int) -> list[tuple[str, float, int, int, int, int]]:
    """识别屏幕区域内文字。返回 [(文本, 置信度, cx, cy, w, h), ...]"""
    import numpy as np
    import winapi

    left, top = min(x1, x2), min(y1, y2)
    w, h = abs(x2 - x1) + 1, abs(y2 - y1) + 1
    if w < 16 or h < 16 or w > 4096 or h > 2400 or w * h > 12_000_000:
        return []
    raw = winapi.grab_region(left, top, w, h)
    if not raw:
        return []
    img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)[:, :, :3][:, :, ::-1].copy()
    e = get_engine()
    if not e:
        return []
    try:
        result, _ = e(img)
    except Exception:
        return []
    out = []
    for item in result or []:
        try:
            box, text, score = item[0], item[1], float(item[2])
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            cx = int(sum(xs) / len(xs)) + left
            cy = int(sum(ys) / len(ys)) + top
            bw, bh = int(max(xs) - min(xs)), int(max(ys) - min(ys))
            out.append((str(text), score, cx, cy, bw, bh))
        except Exception:
            continue
    return out
