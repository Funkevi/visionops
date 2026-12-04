from __future__ import annotations

import logging
import signal
import threading

import redis
from prometheus_client import start_http_server

from .config import WorkerConfig
from .detector import YoloDetector
from .feeds import Feed
from .stream import LatestFrameReader
from .worker import Worker


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = WorkerConfig.from_env()
    start_http_server(cfg.metrics_port)

    stop = threading.Event()
    # Kubernetes sends SIGTERM on scale-down; stop cleanly so the lease is
    # released at once instead of waiting for it to expire.
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    def make_detector(feed: Feed):
        return YoloDetector(cfg.model_path, open_vocab_model_path=cfg.open_vocab_model_path,
                            confidence=cfg.confidence, open_vocab_confidence=cfg.open_vocab_confidence,
                            imgsz=cfg.imgsz, device=cfg.device, classes=feed.classes, track=cfg.tracking)

    def make_reader(feed: Feed):
        return LatestFrameReader(feed.source_url)

    client = redis.Redis.from_url(cfg.redis_url, decode_responses=True,
                                  socket_timeout=10, health_check_interval=30)
    Worker(cfg, client, make_detector, make_reader).run(stop)


if __name__ == "__main__":
    main()
