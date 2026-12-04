"""Low-latency frame capture.

OpenCV buffers RTSP frames. If inference is slower than the camera and we read
in the same loop, every result describes an older frame. A background thread
reads continuously and keeps only the newest frame; frames that were replaced
before inference got to them are counted as dropped.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)


def _default_capture(source: str):
    if source.isdigit():  # local camera; DirectShow opens far faster than MSMF on Windows
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        cap = cv2.VideoCapture(int(source), backend)
    else:
        cap = cv2.VideoCapture(source)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def is_file_source(source: str) -> bool:
    return "://" not in source and not source.isdigit() and Path(source).is_file()


class LatestFrameReader:
    def __init__(self, source: str, *, reconnect_delay_s: float = 2.0, loop_files: bool = True,
                 capture_factory=_default_capture, is_file: bool | None = None):
        self.source = source
        self._reconnect_delay_s = reconnect_delay_s
        self._loop_files = loop_files
        self._capture_factory = capture_factory
        self._is_file = is_file_source(source) if is_file is None else is_file
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._frame: np.ndarray | None = None
        self._captured_at = 0.0
        self._fresh = False
        self._dropped = 0
        self._connected = False
        self._thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    def start(self) -> LatestFrameReader:
        self._thread = threading.Thread(target=self._run, name=f"reader:{self.source}", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout)

    def read(self, timeout: float = 1.0) -> tuple[np.ndarray, float] | None:
        """Newest frame not returned before, or None on timeout."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._fresh or self._stop.is_set(), timeout):
                return None
            if not self._fresh:
                return None
            self._fresh = False
            return self._frame, self._captured_at

    def pop_dropped(self) -> int:
        with self._cond:
            n, self._dropped = self._dropped, 0
            return n

    def _publish(self, frame: np.ndarray) -> None:
        with self._cond:
            if self._fresh:
                self._dropped += 1
            self._frame, self._captured_at, self._fresh = frame, time.time(), True
            self._cond.notify_all()

    def _run(self) -> None:
        while not self._stop.is_set():
            cap = self._capture_factory(self.source)
            if cap is None or not cap.isOpened():
                log.warning("cannot open %s, retrying in %.1fs", self.source, self._reconnect_delay_s)
                self._stop.wait(self._reconnect_delay_s)
                continue
            self._connected = True
            try:
                self._pump(cap)
            finally:
                cap.release()
                self._connected = False
            if not self._stop.is_set():
                log.warning("stream %s ended, reconnecting", self.source)
                self._stop.wait(self._reconnect_delay_s)

    def _pump(self, cap) -> None:
        src_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        pace = self._is_file and 0 < src_fps <= 240  # play files back in real time
        interval = 1.0 / src_fps if pace else 0.0
        next_t = time.monotonic()
        rewound = False
        while not self._stop.is_set():
            ok, frame = cap.read()
            if not ok:
                if self._is_file and self._loop_files and not rewound:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    rewound = True  # a second failure right after rewinding means an unreadable file
                    continue
                return
            rewound = False
            self._publish(frame)
            if pace:
                next_t += interval
                delay = next_t - time.monotonic()
                if delay > 0:
                    self._stop.wait(delay)
                elif delay < -1.0:
                    next_t = time.monotonic()  # fell far behind; don't try to catch up
