"""Turns per-frame detections into per-window summaries.

For each class in a window:
  peak    - most objects seen in a single frame ("how crowded did it get")
  mean    - average objects per frame ("how busy was it")
  entered - new tracker ids first seen in this window ("how many passed by");
            only meaningful when tracking is on, otherwise 0
"""
from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterable

from .detector import Detection


class Aggregator:
    def __init__(self, feed_id: str, worker_id: str, interval_s: float = 5.0,
                 track_ttl_s: float = 30.0, now: float | None = None):
        self.feed_id = feed_id
        self.worker_id = worker_id
        self.interval_s = interval_s
        self.track_ttl_s = track_ttl_s
        self._tracks: dict[tuple[str, int], float] = {}
        self._reset(time.time() if now is None else now)

    def _reset(self, start: float) -> None:
        self._start = start
        self._frames = 0
        self._dropped = 0
        self._latency_sum = 0.0
        self._peak: Counter[str] = Counter()
        self._total: Counter[str] = Counter()
        self._entered: Counter[str] = Counter()

    def add(self, detections: Iterable[Detection], latency_ms: float, dropped: int = 0,
            now: float | None = None) -> dict[str, int]:
        now = time.time() if now is None else now
        counts: Counter[str] = Counter()
        for d in detections:
            counts[d.label] += 1
            if d.track_id is not None:
                key = (d.label, d.track_id)
                if key not in self._tracks:
                    self._entered[d.label] += 1
                self._tracks[key] = now
        for label, n in counts.items():
            self._peak[label] = max(self._peak[label], n)
            self._total[label] += n
        self._frames += 1
        self._dropped += dropped
        self._latency_sum += latency_ms
        return dict(counts)

    def flush(self, now: float | None = None, force: bool = False) -> dict | None:
        """Return the finished window's summary, or None if the window is still
        open (or had no frames)."""
        now = time.time() if now is None else now
        if not force and now - self._start < self.interval_s:
            return None
        payload = None
        if self._frames:
            elapsed = max(now - self._start, 1e-6)
            labels = set(self._peak) | set(self._entered)
            payload = {
                "feed_id": self.feed_id,
                "worker_id": self.worker_id,
                "window_start": self._start,
                "window_end": now,
                "frames": self._frames,
                "dropped": self._dropped,
                "fps": round(self._frames / elapsed, 2),
                "latency_ms": round(self._latency_sum / self._frames, 2),
                "classes": {
                    label: {
                        "peak": self._peak[label],
                        "mean": round(self._total[label] / self._frames, 3),
                        "entered": self._entered[label],
                    }
                    for label in sorted(labels)
                },
            }
        cutoff = now - self.track_ttl_s
        self._tracks = {k: t for k, t in self._tracks.items() if t >= cutoff}
        self._reset(now)
        return payload
