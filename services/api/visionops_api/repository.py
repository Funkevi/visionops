from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from .models import Feed, FeedHealth, FeedIn, SeriesPoint

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
_SCHEMA_LOCK_ID = 0x5649534F  # serialises schema setup across API replicas


class Repository(Protocol):
    async def ping(self) -> None: ...
    async def list_feeds(self) -> list[Feed]: ...
    async def get_feed(self, feed_id: str) -> Feed | None: ...
    async def create_feed(self, data: FeedIn) -> Feed: ...
    async def update_feed(self, feed_id: str, changes: dict) -> Feed | None: ...
    async def delete_feed(self, feed_id: str) -> bool: ...
    async def insert_windows(self, windows: list[dict]) -> None: ...
    async def series(self, feed_id: str, since: datetime, bucket: timedelta) -> list[SeriesPoint]: ...
    async def latest_health(self) -> dict[str, FeedHealth]: ...
    async def purge_before(self, cutoff: datetime) -> int: ...


def new_feed_id() -> str:
    return "feed-" + secrets.token_hex(4)


def _ts(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


_FEED_COLS = "id, name, source_url, classes, target_fps, enabled, created_at, updated_at"
_UPDATABLE = {"name", "source_url", "classes", "target_fps", "enabled"}


class PostgresRepository:
    def __init__(self, pool):
        self.pool = pool

    @classmethod
    async def connect(cls, dsn: str) -> PostgresRepository:
        import asyncpg

        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10)
        repo = cls(pool)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK_ID)
            await conn.execute(SCHEMA)
        return repo

    async def close(self) -> None:
        await self.pool.close()

    async def ping(self) -> None:
        await self.pool.fetchval("SELECT 1")

    async def list_feeds(self) -> list[Feed]:
        rows = await self.pool.fetch(f"SELECT {_FEED_COLS} FROM feeds ORDER BY created_at")
        return [Feed(**dict(r)) for r in rows]

    async def get_feed(self, feed_id: str) -> Feed | None:
        row = await self.pool.fetchrow(f"SELECT {_FEED_COLS} FROM feeds WHERE id = $1", feed_id)
        return Feed(**dict(row)) if row else None

    async def create_feed(self, data: FeedIn) -> Feed:
        row = await self.pool.fetchrow(
            f"""INSERT INTO feeds (id, name, source_url, classes, target_fps, enabled)
                VALUES ($1, $2, $3, $4, $5, $6) RETURNING {_FEED_COLS}""",
            new_feed_id(), data.name, data.source_url, data.classes, data.target_fps, data.enabled)
        return Feed(**dict(row))

    async def update_feed(self, feed_id: str, changes: dict) -> Feed | None:
        changes = {k: v for k, v in changes.items() if k in _UPDATABLE}
        if not changes:
            return await self.get_feed(feed_id)
        sets = ", ".join(f"{col} = ${i}" for i, col in enumerate(changes, start=2))
        row = await self.pool.fetchrow(
            f"UPDATE feeds SET {sets}, updated_at = clock_timestamp() WHERE id = $1 RETURNING {_FEED_COLS}",
            feed_id, *changes.values())
        return Feed(**dict(row)) if row else None

    async def delete_feed(self, feed_id: str) -> bool:
        return (await self.pool.execute("DELETE FROM feeds WHERE id = $1", feed_id)) == "DELETE 1"

    async def insert_windows(self, windows: list[dict]) -> None:
        counts, health = [], []
        for w in windows:
            start, end = _ts(w["window_start"]), _ts(w["window_end"])
            health.append((w["feed_id"], start, end, w["worker_id"], w["frames"], w["dropped"],
                           w["fps"], w["latency_ms"]))
            for label, c in w["classes"].items():
                counts.append((w["feed_id"], start, end, label, c["peak"], c["mean"], c["entered"]))
        # Windows for feeds deleted meanwhile are skipped rather than failing the batch.
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                """INSERT INTO feed_health (feed_id, window_start, window_end, worker_id, frames, dropped, fps, latency_ms)
                   SELECT $1, $2, $3, $4, $5, $6, $7, $8 WHERE EXISTS (SELECT 1 FROM feeds WHERE id = $1)
                   ON CONFLICT DO NOTHING""", health)
            await conn.executemany(
                """INSERT INTO detection_counts (feed_id, window_start, window_end, label, peak, mean, entered)
                   SELECT $1, $2, $3, $4, $5, $6, $7 WHERE EXISTS (SELECT 1 FROM feeds WHERE id = $1)
                   ON CONFLICT DO NOTHING""", counts)

    async def series(self, feed_id: str, since: datetime, bucket: timedelta) -> list[SeriesPoint]:
        rows = await self.pool.fetch(
            """SELECT date_bin($3, window_end, TIMESTAMPTZ 'epoch') AS bucket, label,
                      MAX(peak) AS peak, AVG(mean)::real AS mean, SUM(entered)::int AS entered
               FROM detection_counts
               WHERE feed_id = $1 AND window_end >= $2
               GROUP BY 1, 2 ORDER BY 1, 2""",
            feed_id, since, bucket)
        return [SeriesPoint(**dict(r)) for r in rows]

    async def latest_health(self) -> dict[str, FeedHealth]:
        rows = await self.pool.fetch(
            """SELECT DISTINCT ON (feed_id) feed_id, window_end, worker_id, fps, latency_ms, dropped
               FROM feed_health WHERE window_end > now() - interval '10 minutes'
               ORDER BY feed_id, window_end DESC""")
        return {r["feed_id"]: FeedHealth(**{k: v for k, v in dict(r).items() if k != "feed_id"}) for r in rows}

    async def purge_before(self, cutoff: datetime) -> int:
        a = await self.pool.execute("DELETE FROM detection_counts WHERE window_end < $1", cutoff)
        b = await self.pool.execute("DELETE FROM feed_health WHERE window_end < $1", cutoff)
        return int(a.split()[-1]) + int(b.split()[-1])
