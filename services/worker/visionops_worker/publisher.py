from __future__ import annotations

import base64
import json
import time

from .detector import Detection
from .keys import DETECTIONS_STREAM, FRAME_PREFIX, LIVE_STREAM, WORKER_PREFIX

LIVE_MAXLEN = 1000  # only the most recent updates matter
MAX_LIVE_OBJECTS = 50


class Publisher:
    def __init__(self, client, worker_id: str, live_hz: float = 5.0, stream_maxlen: int = 200_000):
        self._r = client
        self.worker_id = worker_id
        self._live_interval = 1.0 / live_hz if live_hz > 0 else float("inf")
        self._last_live: dict[str, float] = {}
        self._maxlen = stream_maxlen

    def live(self, feed_id: str, counts: dict[str, int], fps: float, latency_ms: float,
             objects: list[Detection] = (), now: float | None = None) -> bool:
        """Throttled live update for dashboards. Returns True if sent."""
        now = time.time() if now is None else now
        if now - self._last_live.get(feed_id, 0.0) < self._live_interval:
            return False
        self._last_live[feed_id] = now
        top = sorted(objects, key=lambda d: -d.confidence)[:MAX_LIVE_OBJECTS]
        msg = {"type": "live", "feed_id": feed_id, "worker_id": self.worker_id, "ts": now,
               "counts": counts, "fps": round(fps, 2), "latency_ms": round(latency_ms, 1),
               "objects": [{"label": d.label, "confidence": round(d.confidence, 3),
                            "track_id": d.track_id} for d in top]}
        self._r.xadd(LIVE_STREAM, {"data": json.dumps(msg)}, maxlen=LIVE_MAXLEN, approximate=True)
        return True

    def frame(self, feed_id: str, jpeg: bytes, ttl_s: int = 10) -> None:
        """Latest annotated frame, overwritten each time; expires if the feed stops."""
        self._r.set(FRAME_PREFIX + feed_id, base64.b64encode(jpeg).decode("ascii"), ex=ttl_s)

    def aggregate(self, payload: dict) -> None:
        # Durable path: the API consumes this stream with a consumer group and
        # writes to PostgreSQL, so nothing is lost while the API restarts.
        self._r.xadd(DETECTIONS_STREAM, {"data": json.dumps(payload)},
                     maxlen=self._maxlen, approximate=True)

    def heartbeat(self, state: dict, ttl_s: float) -> None:
        body = {"worker_id": self.worker_id, "ts": time.time(), **state}
        self._r.set(WORKER_PREFIX + self.worker_id, json.dumps(body), ex=max(1, int(ttl_s)))

    def clear_heartbeat(self) -> None:
        self._r.delete(WORKER_PREFIX + self.worker_id)
