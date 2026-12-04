from __future__ import annotations

import json
from dataclasses import dataclass, field

from .keys import FEEDS_KEY


@dataclass(frozen=True)
class Feed:
    id: str
    name: str
    source_url: str
    classes: tuple[str, ...] = field(default_factory=lambda: ("person",))
    target_fps: int = 10
    enabled: bool = True
    version: str = ""

    @classmethod
    def from_json(cls, raw: str | bytes) -> Feed:
        d = json.loads(raw)
        return cls(
            id=d["id"],
            name=d.get("name", d["id"]),
            source_url=d["source_url"],
            classes=tuple(d.get("classes") or ()),
            target_fps=int(d.get("target_fps", 10)),
            enabled=bool(d.get("enabled", True)),
            version=str(d.get("version", "")),
        )


def load_feeds(client) -> list[Feed]:
    feeds = []
    for raw in client.hgetall(FEEDS_KEY).values():
        try:
            feeds.append(Feed.from_json(raw))
        except (KeyError, ValueError, TypeError):
            continue  # a malformed entry must not take every worker down
    return feeds


def load_feed(client, feed_id: str) -> Feed | None:
    raw = client.hget(FEEDS_KEY, feed_id)
    return None if raw is None else Feed.from_json(raw)
