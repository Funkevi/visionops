"""Draws detections on a frame and encodes it as JPEG for the live preview."""
from __future__ import annotations

import zlib
from collections.abc import Iterable

import cv2
import numpy as np

from .detector import Detection


def label_color(label: str) -> tuple[int, int, int]:
    """Stable, saturated BGR colour per label."""
    hue = zlib.crc32(label.encode()) % 180
    hsv = np.uint8([[[hue, 200, 255]]])
    b, g, r = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0]
    return int(b), int(g), int(r)


def annotate(frame: np.ndarray, detections: Iterable[Detection], max_width: int = 960,
             quality: int = 70) -> bytes:
    scale = min(1.0, max_width / frame.shape[1])
    img = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame.copy()
    thick = max(1, round(img.shape[1] / 480))
    font_scale = 0.4 + img.shape[1] / 2400
    for d in detections:
        x1, y1, x2, y2 = (int(v * scale) for v in d.box)
        color = label_color(d.label)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, thick)
        text = f"{d.label} {d.confidence:.0%}" + (f" #{d.track_id}" if d.track_id is not None else "")
        (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
        ty = max(y1, th + base + 2)
        cv2.rectangle(img, (x1, ty - th - base - 2), (x1 + tw + 4, ty), color, -1)
        cv2.putText(img, text, (x1 + 2, ty - base), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (0, 0, 0), 1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buf.tobytes()
