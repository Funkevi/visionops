import sys
from datetime import datetime, timezone
from pathlib import Path

import fakeredis
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from visionops_api.memory_repo import InMemoryRepository  # noqa: E402


@pytest.fixture
def repo():
    return InMemoryRepository()


@pytest.fixture
def server():
    return fakeredis.FakeServer()


@pytest.fixture
def aredis(server):
    return fakeredis.FakeAsyncRedis(server=server, decode_responses=True)


@pytest.fixture
def sredis(server):
    """Sync client on the same fake server, for test setup and assertions."""
    return fakeredis.FakeRedis(server=server, decode_responses=True)


def window(feed_id, start=None, **classes):
    start = start if start is not None else datetime.now(timezone.utc).timestamp() - 10
    return {"feed_id": feed_id, "worker_id": "w1", "window_start": start, "window_end": start + 5,
            "frames": 50, "dropped": 1, "fps": 10.0, "latency_ms": 31.5,
            "classes": classes or {"person": {"peak": 3, "mean": 1.4, "entered": 6}}}
