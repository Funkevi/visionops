from __future__ import annotations

import os
import socket
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = "postgresql://visionops:visionops@localhost:5432/visionops"
    redis_url: str = "redis://localhost:6379/0"
    consumer_name: str = "api"
    ingest_batch: int = 500
    retention_days: int = 7
    cors_origins: tuple[str, ...] = ("*",)

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        return cls(
            database_url=env("VISIONOPS_DATABASE_URL", cls.database_url),
            redis_url=env("VISIONOPS_REDIS_URL", cls.redis_url),
            consumer_name=env("VISIONOPS_CONSUMER_NAME", socket.gethostname()),
            ingest_batch=int(env("VISIONOPS_INGEST_BATCH", cls.ingest_batch)),
            retention_days=int(env("VISIONOPS_RETENTION_DAYS", cls.retention_days)),
            cors_origins=tuple(o.strip() for o in env("VISIONOPS_CORS_ORIGINS", "*").split(",") if o.strip()),
        )
