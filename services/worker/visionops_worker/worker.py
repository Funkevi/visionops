from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from . import metrics
from .aggregator import Aggregator
from .annotate import annotate
from .config import WorkerConfig
from .detector import Detector
from .feeds import Feed, load_feed, load_feeds
from .lease import FeedLeaser
from .publisher import Publisher

log = logging.getLogger("visionops.worker")


class Worker:
    """Claims one feed, runs detection on it until the lease is lost, the feed
    changes or the process is told to stop, then goes back to claiming."""

    def __init__(self, cfg: WorkerConfig, client,
                 detector_factory: Callable[[Feed], Detector],
                 reader_factory: Callable[[Feed], object]):
        self.cfg = cfg
        self.r = client
        self.leaser = FeedLeaser(client, cfg.worker_id, cfg.lease_ttl_s)
        self.publisher = Publisher(client, cfg.worker_id, cfg.live_publish_hz)
        self.detector_factory = detector_factory
        self.reader_factory = reader_factory

    def run(self, stop: threading.Event) -> None:
        log.info("worker %s started", self.cfg.worker_id)
        try:
            while not stop.is_set():
                feed = self.leaser.try_claim(load_feeds(self.r))
                if feed is None:
                    self.publisher.heartbeat({"status": "idle"}, self.cfg.lease_ttl_s * 2)
                    stop.wait(self.cfg.idle_poll_s)
                    continue
                log.info("claimed feed %s (%s)", feed.id, feed.source_url)
                metrics.BUSY.set(1)
                try:
                    self.process(feed, stop)
                except Exception:
                    log.exception("feed %s failed", feed.id)
                    stop.wait(2.0)  # back off so a broken feed doesn't spin
                finally:
                    self.leaser.release(feed.id)
                    metrics.BUSY.set(0)
                    log.info("released feed %s", feed.id)
        finally:
            self.publisher.clear_heartbeat()

    def process(self, feed: Feed, stop: threading.Event) -> None:
        cfg = self.cfg
        detector = self.detector_factory(feed)
        reader = self.reader_factory(feed)
        reader.start()
        agg = Aggregator(feed.id, cfg.worker_id, cfg.aggregate_interval_s)
        min_frame_s = 1.0 / max(feed.target_fps, 1)
        renew_every = cfg.lease_ttl_s / 3
        next_check = 0.0
        fps = 0.0
        last_frame_at: float | None = None
        last_preview_at = 0.0
        latency_ms = 0.0
        try:
            while not stop.is_set():
                loop_start = time.monotonic()
                if loop_start >= next_check:
                    if not self.leaser.renew(feed.id):
                        log.warning("lost lease on %s", feed.id)
                        return
                    current = load_feed(self.r, feed.id)
                    if current is None or not current.enabled or current.version != feed.version:
                        log.info("feed %s removed, disabled or changed", feed.id)
                        return
                    self.publisher.heartbeat(
                        {"status": "busy", "feed_id": feed.id, "fps": round(fps, 2),
                         "latency_ms": round(latency_ms, 1), "connected": bool(reader.connected),
                         "model": getattr(detector, "model_path", None)},
                        cfg.lease_ttl_s * 2)
                    next_check = loop_start + renew_every

                got = reader.read(timeout=1.0)
                if got is not None:
                    frame, _captured_at = got
                    t0 = time.perf_counter()
                    detections = detector.detect(frame)
                    infer_s = time.perf_counter() - t0
                    latency_ms = infer_s * 1000
                    dropped = reader.pop_dropped()
                    counts = agg.add(detections, latency_ms, dropped)

                    now = time.monotonic()
                    if last_frame_at is not None:
                        inst = 1.0 / max(now - last_frame_at, 1e-6)
                        fps = inst if fps == 0 else 0.9 * fps + 0.1 * inst
                    last_frame_at = now

                    metrics.FRAMES.labels(feed.id).inc()
                    metrics.DROPPED.labels(feed.id).inc(dropped)
                    metrics.INFERENCE.observe(infer_s)
                    metrics.FPS.labels(feed.id).set(fps)
                    self.publisher.live(feed.id, counts, fps, latency_ms, detections)
                    if cfg.frame_hz > 0 and now - last_preview_at >= 1.0 / cfg.frame_hz:
                        last_preview_at = now
                        self.publisher.frame(feed.id, annotate(frame, detections, cfg.frame_max_width))

                summary = agg.flush()
                if summary:
                    self.publisher.aggregate(summary)

                spare = min_frame_s - (time.monotonic() - loop_start)
                if got is not None and spare > 0:
                    stop.wait(spare)  # honour the feed's target FPS
        finally:
            reader.stop()
            summary = agg.flush(force=True)
            if summary:
                self.publisher.aggregate(summary)
            try:
                metrics.FPS.remove(feed.id)
            except KeyError:
                pass  # no frame was ever processed for this feed
