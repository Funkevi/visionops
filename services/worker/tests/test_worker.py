import json
import threading
import time

import numpy as np

from visionops_worker.config import WorkerConfig
from visionops_worker.detector import Detection
from visionops_worker.keys import DETECTIONS_STREAM, FEEDS_KEY, LEASE_PREFIX, WORKER_PREFIX
from visionops_worker.stream import LatestFrameReader
from visionops_worker.worker import Worker


class FakeCapture:
    def __init__(self, n_frames):
        self.n = n_frames
        self.i = 0

    def isOpened(self):
        return True

    def get(self, _prop):
        return 0.0

    def set(self, *_):
        return True

    def read(self):
        if self.i >= self.n:
            time.sleep(0.01)
            return False, None
        self.i += 1
        time.sleep(0.002)
        return True, np.zeros((4, 4, 3), np.uint8)

    def release(self):
        pass


class FakeDetector:
    def __init__(self):
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        return [Detection("person", 0.9, (0, 0, 1, 1), track_id=self.calls % 3)]


def put_feed(r, feed_id="cam1", **kw):
    feed = {"id": feed_id, "name": feed_id, "source_url": "fake://", "classes": ["person"],
            "target_fps": 60, "enabled": True, "version": "v1", **kw}
    r.hset(FEEDS_KEY, feed_id, json.dumps(feed))


def make_worker(r, detector, **cfg):
    cfg = WorkerConfig(worker_id="w1", lease_ttl_s=0.6, aggregate_interval_s=0.2,
                       idle_poll_s=0.05, live_publish_hz=100, **cfg)
    reader = lambda feed: LatestFrameReader(feed.source_url, reconnect_delay_s=0.05,
                                            capture_factory=lambda _s: FakeCapture(10_000),
                                            is_file=False)
    return Worker(cfg, r, lambda feed: detector, reader)


def run_for(worker, seconds):
    stop = threading.Event()
    t = threading.Thread(target=worker.run, args=(stop,))
    t.start()
    time.sleep(seconds)
    stop.set()
    t.join(5)
    assert not t.is_alive()


def test_worker_processes_feed_and_publishes_windows(r):
    put_feed(r)
    det = FakeDetector()
    run_for(make_worker(r, det), 1.0)

    assert det.calls > 5
    entries = r.xrange(DETECTIONS_STREAM)
    assert entries
    window = json.loads(entries[0][1]["data"])
    assert window["feed_id"] == "cam1" and window["worker_id"] == "w1"
    assert window["classes"]["person"]["peak"] == 1
    # clean shutdown releases the lease and the heartbeat
    assert r.get(LEASE_PREFIX + "cam1") is None
    assert r.get(WORKER_PREFIX + "w1") is None


def test_worker_idles_when_feed_is_owned_elsewhere(r):
    put_feed(r)
    r.set(LEASE_PREFIX + "cam1", "someone-else", px=60_000)
    det = FakeDetector()
    run_for(make_worker(r, det), 0.4)
    assert det.calls == 0


def test_worker_drops_feed_when_its_config_changes(r):
    put_feed(r)
    det = FakeDetector()
    worker = make_worker(r, det)
    stop = threading.Event()
    t = threading.Thread(target=worker.run, args=(stop,))
    t.start()
    time.sleep(0.4)
    put_feed(r, enabled=False, version="v2")
    time.sleep(0.6)  # > lease_ttl/3, so the worker re-reads the feed
    calls_after_disable = det.calls
    time.sleep(0.3)
    stop.set()
    t.join(5)
    assert det.calls == calls_after_disable
    assert r.get(LEASE_PREFIX + "cam1") is None


def test_reader_keeps_only_newest_frame():
    frames = iter(range(1, 1000))

    class Cap(FakeCapture):
        def read(self):
            time.sleep(0.001)
            return True, np.full((1, 1), next(frames) % 256, np.uint8)

    reader = LatestFrameReader("x", capture_factory=lambda _s: Cap(0), is_file=False).start()
    try:
        assert reader.read(timeout=1) is not None
        time.sleep(0.1)
        assert reader.read(timeout=1) is not None
        assert reader.pop_dropped() > 10
        assert reader.pop_dropped() == 0
    finally:
        reader.stop()
