from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


def _clean_classes(v: list[str] | None) -> list[str] | None:
    if v is None:
        return None
    # Empty list = detect everything the standard model knows. Words outside
    # that set ("hand", "helmet") switch the worker to an open-vocabulary model.
    return sorted({c.strip().lower() for c in v if c.strip()})


class FeedIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    source_url: str = Field(min_length=1, max_length=2000,
                            description="rtsp://, http(s)://, a file path inside the worker, or a camera index")
    classes: list[str] = Field(default_factory=list, max_length=80,
                               description="what to detect; empty = everything the standard model knows")
    target_fps: int = Field(default=10, ge=1, le=60)
    enabled: bool = True

    _clean = field_validator("classes")(_clean_classes)


class FeedPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    source_url: str | None = Field(default=None, min_length=1, max_length=2000)
    classes: list[str] | None = Field(default=None, max_length=80)
    target_fps: int | None = Field(default=None, ge=1, le=60)
    enabled: bool | None = None

    _clean = field_validator("classes")(_clean_classes)


class Feed(FeedIn):
    id: str
    created_at: datetime
    updated_at: datetime

    @property
    def version(self) -> str:
        return self.updated_at.isoformat()


class SeriesPoint(BaseModel):
    bucket: datetime
    label: str
    peak: int
    mean: float
    entered: int


class FeedHealth(BaseModel):
    window_end: datetime
    worker_id: str
    fps: float
    latency_ms: float
    dropped: int
