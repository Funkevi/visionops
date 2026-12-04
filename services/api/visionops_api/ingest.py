"""Moves per-window detection summaries from the Redis stream into PostgreSQL.

Every API replica joins the same consumer group, so each message is written
once. A message is acknowledged only after its batch is committed; if a
replica dies mid-batch, another one reclaims the pending messages after
RECLAIM_IDLE_MS. Inserts are idempotent, so a redelivery is harmless.
"""
from __future__ import annotations

import asyncio
import json
import logging

from redis.exceptions import ResponseError

from .keys import DETECTIONS_STREAM, INGEST_GROUP
from .repository import Repository

log = logging.getLogger("visionops.ingest")
RECLAIM_IDLE_MS = 60_000
_REQUIRED = {"feed_id", "worker_id", "window_start", "window_end", "frames", "dropped",
             "fps", "latency_ms", "classes"}


def parse_window(fields: dict) -> dict | None:
    try:
        w = json.loads(fields["data"])
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(w, dict) or not _REQUIRED <= w.keys() or not isinstance(w["classes"], dict):
        return None
    for c in w["classes"].values():
        if not isinstance(c, dict) or not {"peak", "mean", "entered"} <= c.keys():
            return None
    return w


class Ingestor:
    def __init__(self, redis, repo: Repository, consumer: str, batch: int = 500, block_ms: int = 2000):
        self.redis = redis
        self.repo = repo
        self.consumer = consumer
        self.batch = batch
        self.block_ms = block_ms
        self.ingested = 0

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(DETECTIONS_STREAM, INGEST_GROUP, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def handle(self, messages: list[tuple[str, dict]]) -> int:
        """Write a batch and ack it. Malformed messages are acked and dropped."""
        if not messages:
            return 0
        windows = [w for _, fields in messages if (w := parse_window(fields)) is not None]
        if len(windows) != len(messages):
            log.warning("dropping %d malformed messages", len(messages) - len(windows))
        if windows:
            await self.repo.insert_windows(windows)
        await self.redis.xack(DETECTIONS_STREAM, INGEST_GROUP, *[mid for mid, _ in messages])
        self.ingested += len(windows)
        return len(windows)

    async def reclaim(self) -> int:
        try:
            _next, messages, *_ = await self.redis.xautoclaim(
                DETECTIONS_STREAM, INGEST_GROUP, self.consumer, RECLAIM_IDLE_MS, "0-0", count=self.batch)
        except ResponseError:
            return 0
        return await self.handle(messages)

    async def run(self) -> None:
        await self.ensure_group()
        loops = 0
        while True:
            try:
                if loops % 30 == 0:
                    await self.reclaim()
                loops += 1
                resp = await self.redis.xreadgroup(INGEST_GROUP, self.consumer, {DETECTIONS_STREAM: ">"},
                                                   count=self.batch, block=self.block_ms)
                for _stream, messages in resp or []:
                    await self.handle(messages)
            except asyncio.CancelledError:
                raise
            except Exception:
                # DB or Redis hiccup: unacked messages stay pending and are retried.
                log.exception("ingest batch failed, retrying")
                await asyncio.sleep(2)
