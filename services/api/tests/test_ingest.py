import json

import pytest

from conftest import window
from visionops_api.ingest import Ingestor, parse_window
from visionops_api.keys import DETECTIONS_STREAM, INGEST_GROUP
from visionops_api.live import LiveHub
from visionops_api.models import FeedIn


def test_parse_window_rejects_bad_payloads():
    assert parse_window({"data": json.dumps(window("cam1"))})["feed_id"] == "cam1"
    assert parse_window({}) is None
    assert parse_window({"data": "{not json"}) is None
    assert parse_window({"data": json.dumps({"feed_id": "x"})}) is None
    bad = window("cam1", person={"peak": 1})
    assert parse_window({"data": json.dumps(bad)}) is None


@pytest.mark.asyncio
async def test_ingest_writes_and_acks(repo, aredis):
    feed = await repo.create_feed(FeedIn(name="a", source_url="rtsp://a"))
    ing = Ingestor(aredis, repo, "api-1", block_ms=10)
    await ing.ensure_group()
    await ing.ensure_group()  # idempotent across replicas/restarts
    for i in range(3):
        await aredis.xadd(DETECTIONS_STREAM, {"data": json.dumps(window(feed.id, start=1000.0 + i * 5))})
    await aredis.xadd(DETECTIONS_STREAM, {"data": "garbage"})

    resp = await aredis.xreadgroup(INGEST_GROUP, "api-1", {DETECTIONS_STREAM: ">"}, count=10)
    assert await ing.handle(resp[0][1]) == 3
    assert len(repo.windows) == 3
    pending = await aredis.xpending(DETECTIONS_STREAM, INGEST_GROUP)
    assert pending["pending"] == 0


@pytest.mark.asyncio
async def test_failed_write_leaves_messages_pending(repo, aredis):
    class Broken:
        async def insert_windows(self, _):
            raise ConnectionError("db down")

    ing = Ingestor(aredis, Broken(), "api-1")
    await ing.ensure_group()
    await aredis.xadd(DETECTIONS_STREAM, {"data": json.dumps(window("cam1"))})
    resp = await aredis.xreadgroup(INGEST_GROUP, "api-1", {DETECTIONS_STREAM: ">"})
    with pytest.raises(ConnectionError):
        await ing.handle(resp[0][1])
    assert (await aredis.xpending(DETECTIONS_STREAM, INGEST_GROUP))["pending"] == 1


@pytest.mark.asyncio
async def test_hub_tails_live_stream(aredis):
    import asyncio

    from visionops_api.keys import LIVE_STREAM

    await aredis.xadd(LIVE_STREAM, {"data": json.dumps({"feed_id": "old"})})
    hub = LiveHub(aredis)
    q = hub.subscribe()
    task = asyncio.create_task(hub.run(block_ms=50))
    await asyncio.wait_for(hub.ready.wait(), timeout=2)
    await aredis.xadd(LIVE_STREAM, {"data": json.dumps({"feed_id": "cam1", "counts": {"car": 2}})})
    feed_id, raw = await asyncio.wait_for(q.get(), timeout=2)
    task.cancel()
    assert feed_id == "cam1" and json.loads(raw)["counts"] == {"car": 2}
    assert "old" not in hub.latest  # updates from before start are skipped


def test_hub_drops_oldest_for_slow_clients():
    hub = LiveHub(redis=None, queue_size=2)
    q = hub.subscribe()
    for i in range(5):
        hub.dispatch(json.dumps({"feed_id": "cam1", "n": i}))
    hub.dispatch("not json")
    assert q.qsize() == 2
    assert json.loads(q.get_nowait()[1])["n"] == 3
    assert hub.latest["cam1"]["n"] == 4
    hub.unsubscribe(q)
    assert hub.client_count == 0
