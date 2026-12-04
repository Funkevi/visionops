"""Feed ownership through Redis leases.

Each worker owns at most one feed. A lease is a key with a TTL holding the
worker id; the owner renews it while it processes frames. If a pod dies, the
lease expires and an idle worker picks the feed up. Renew and release are Lua
scripts so a worker can never extend or delete a lease that another worker now
holds.
"""
from __future__ import annotations

import random

from .feeds import Feed
from .keys import LEASE_PREFIX

_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


class FeedLeaser:
    def __init__(self, client, worker_id: str, ttl_s: float):
        self._r = client
        self.worker_id = worker_id
        self._ttl_ms = int(ttl_s * 1000)
        self._renew = client.register_script(_RENEW)
        self._release = client.register_script(_RELEASE)

    def try_claim(self, feeds: list[Feed]) -> Feed | None:
        candidates = [f for f in feeds if f.enabled]
        random.shuffle(candidates)  # spread idle workers over free feeds
        for feed in candidates:
            if self._r.set(LEASE_PREFIX + feed.id, self.worker_id, nx=True, px=self._ttl_ms):
                return feed
        return None

    def renew(self, feed_id: str) -> bool:
        return bool(self._renew(keys=[LEASE_PREFIX + feed_id], args=[self.worker_id, self._ttl_ms]))

    def release(self, feed_id: str) -> bool:
        return bool(self._release(keys=[LEASE_PREFIX + feed_id], args=[self.worker_id]))
