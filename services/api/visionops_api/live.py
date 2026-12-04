"""Fans live worker updates out to WebSocket clients.

Workers append to a short capped stream. Each API replica tails it with a
blocking XREAD (no consumer group: every replica needs every update) and
copies messages into a small queue per connected client. A slow client loses
old updates rather than slowing everyone else down.
"""
from __future__ import annotations

import asyncio
import json
import logging

from .keys import LIVE_STREAM

log = logging.getLogger("visionops.live")


class LiveHub:
    def __init__(self, redis, queue_size: int = 100):
        self.redis = redis
        self.queue_size = queue_size
        self.latest: dict[str, dict] = {}
        self._clients: set[asyncio.Queue] = set()
        self.ready = asyncio.Event()  # set once run() knows where to start reading

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self.queue_size)
        self._clients.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._clients.discard(q)

    def dispatch(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
            feed_id = msg["feed_id"]
        except (ValueError, KeyError, TypeError):
            return
        self.latest[feed_id] = msg
        for q in self._clients:
            if q.full():
                q.get_nowait()  # drop the oldest update for this client
            q.put_nowait((feed_id, raw))

    def forget(self, feed_id: str) -> None:
        self.latest.pop(feed_id, None)

    async def run(self, block_ms: int = 5000) -> None:
        # Start after the newest entry that exists now. Resolving it explicitly
        # (instead of XREAD "$") means nothing added after startup is missed,
        # even if it lands before the first blocking read is issued.
        newest = await self.redis.xrevrange(LIVE_STREAM, count=1)
        last_id = newest[0][0] if newest else "0-0"
        self.ready.set()
        while True:
            try:
                resp = await self.redis.xread({LIVE_STREAM: last_id}, count=500, block=block_ms)
                for _stream, messages in resp or []:
                    for msg_id, fields in messages:
                        last_id = msg_id
                        if "data" in fields:
                            self.dispatch(fields["data"])
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("live stream read failed, retrying")
                await asyncio.sleep(1)
