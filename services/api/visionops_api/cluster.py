"""Mirrors the feed registry into Redis and reads worker state from it."""
from __future__ import annotations

import json

from .keys import FEEDS_KEY, LEASE_PREFIX, WORKER_PREFIX
from .models import Feed
from .repository import Repository


def feed_record(feed: Feed) -> str:
    return json.dumps({
        "id": feed.id, "name": feed.name, "source_url": feed.source_url, "classes": feed.classes,
        "target_fps": feed.target_fps, "enabled": feed.enabled, "version": feed.version,
    })


async def sync_feeds(repo: Repository, redis) -> int:
    """Replace the Redis copy of the registry with PostgreSQL's (the source of truth)."""
    feeds = await repo.list_feeds()
    async with redis.pipeline(transaction=True) as pipe:
        pipe.delete(FEEDS_KEY)
        if feeds:
            pipe.hset(FEEDS_KEY, mapping={f.id: feed_record(f) for f in feeds})
        await pipe.execute()
    return len(feeds)


async def workers(redis) -> list[dict]:
    keys = [k async for k in redis.scan_iter(match=WORKER_PREFIX + "*", count=500)]
    if not keys:
        return []
    out = []
    for raw in await redis.mget(keys):
        if raw:
            try:
                out.append(json.loads(raw))
            except ValueError:
                pass
    return sorted(out, key=lambda w: w.get("worker_id", ""))


async def lease_owners(redis, feed_ids: list[str]) -> dict[str, str | None]:
    if not feed_ids:
        return {}
    owners = await redis.mget([LEASE_PREFIX + f for f in feed_ids])
    return dict(zip(feed_ids, owners))
