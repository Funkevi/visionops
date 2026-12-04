from __future__ import annotations

import os
import socket
import uuid
from collections.abc import Mapping
from dataclasses import dataclass


def _bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class WorkerConfig:
    redis_url: str = "redis://localhost:6379/0"
    model_path: str = "yolov8n.pt"
    open_vocab_model_path: str = "yolov8s-worldv2.pt"
    worker_id: str = "worker"
    lease_ttl_s: float = 15.0
    confidence: float = 0.35
    open_vocab_confidence: float = 0.2
    frame_hz: float = 4.0          # annotated preview frames per second (0 = off)
    frame_max_width: int = 960
    imgsz: int = 640
    device: str = "cpu"
    tracking: bool = True
    live_publish_hz: float = 5.0
    aggregate_interval_s: float = 5.0
    metrics_port: int = 9100
    idle_poll_s: float = 3.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> WorkerConfig:
        env = os.environ if env is None else env

        def get(name, default, cast=str):
            raw = env.get(f"VISIONOPS_{name}")
            return default if raw in (None, "") else cast(raw)

        return cls(
            redis_url=get("REDIS_URL", cls.redis_url),
            model_path=get("MODEL_PATH", cls.model_path),
            open_vocab_model_path=get("OPEN_VOCAB_MODEL_PATH", cls.open_vocab_model_path),
            worker_id=get("WORKER_ID", f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"),
            lease_ttl_s=get("LEASE_TTL_S", cls.lease_ttl_s, float),
            confidence=get("CONFIDENCE", cls.confidence, float),
            open_vocab_confidence=get("OPEN_VOCAB_CONFIDENCE", cls.open_vocab_confidence, float),
            frame_hz=get("FRAME_HZ", cls.frame_hz, float),
            frame_max_width=get("FRAME_MAX_WIDTH", cls.frame_max_width, int),
            imgsz=get("IMGSZ", cls.imgsz, int),
            device=get("DEVICE", cls.device),
            tracking=get("TRACKING", cls.tracking, _bool),
            live_publish_hz=get("LIVE_PUBLISH_HZ", cls.live_publish_hz, float),
            aggregate_interval_s=get("AGGREGATE_INTERVAL_S", cls.aggregate_interval_s, float),
            metrics_port=get("METRICS_PORT", cls.metrics_port, int),
            idle_poll_s=get("IDLE_POLL_S", cls.idle_poll_s, float),
        )
