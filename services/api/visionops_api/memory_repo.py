"""In-memory Repository for tests and the no-Docker dev stack (tools/devstack.py).

Behaves like PostgresRepository, but nothing persists across restarts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .models import Feed, FeedHealth, FeedIn, SeriesPoint
from .repository import new_feed_id


def _dt(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, timezone.utc)


class InMemoryRepository:
    def __init__(self):
        self.feeds: dict[str, Feed] = {}
        self.windows: list[dict] = []

    async def close(self) -> None:
        pass

    async def ping(self) -> None:
        pass

    async def list_feeds(self) -> list[Feed]:
        return sorted(self.feeds.values(), key=lambda f: f.created_at)

    async def get_feed(self, feed_id: str) -> Feed | None:
        return self.feeds.get(feed_id)

    async def create_feed(self, data: FeedIn) -> Feed:
        now = datetime.now(timezone.utc)
        feed = Feed(id=new_feed_id(), created_at=now, updated_at=now, **data.model_dump())
        self.feeds[feed.id] = feed
        return feed

    async def update_feed(self, feed_id: str, changes: dict) -> Feed | None:
        feed = self.feeds.get(feed_id)
        if feed is None:
            return None
        feed = feed.model_copy(update={**changes, "updated_at": datetime.now(timezone.utc)})
        self.feeds[feed_id] = feed
        return feed

    async def delete_feed(self, feed_id: str) -> bool:
        self.windows = [w for w in self.windows if w["feed_id"] != feed_id]
        return self.feeds.pop(feed_id, None) is not None

    async def insert_windows(self, windows: list[dict]) -> None:
        seen = {(w["feed_id"], w["window_start"]) for w in self.windows}
        for w in windows:
            key = (w["feed_id"], w["window_start"])
            if w["feed_id"] in self.feeds and key not in seen:
                self.windows.append(w)
                seen.add(key)

    async def series(self, feed_id: str, since: datetime, bucket: timedelta) -> list[SeriesPoint]:
        size = bucket.total_seconds()
        groups: dict[tuple[float, str], list[dict]] = defaultdict(list)
        for w in self.windows:
            if w["feed_id"] == feed_id and _dt(w["window_end"]) >= since:
                b = w["window_end"] - w["window_end"] % size
                for label, c in w["classes"].items():
                    groups[(b, label)].append(c)
        return [
            SeriesPoint(bucket=_dt(b), label=label, peak=max(c["peak"] for c in cs),
                        mean=sum(c["mean"] for c in cs) / len(cs), entered=sum(c["entered"] for c in cs))
            for (b, label), cs in sorted(groups.items())
        ]

    async def latest_health(self) -> dict[str, FeedHealth]:
        out = {}
        for w in sorted(self.windows, key=lambda w: w["window_end"]):
            out[w["feed_id"]] = FeedHealth(window_end=_dt(w["window_end"]), worker_id=w["worker_id"],
                                           fps=w["fps"], latency_ms=w["latency_ms"], dropped=w["dropped"])
        return out

    async def purge_before(self, cutoff: datetime) -> int:
        before = len(self.windows)
        self.windows = [w for w in self.windows if _dt(w["window_end"]) >= cutoff]
        return before - len(self.windows)
