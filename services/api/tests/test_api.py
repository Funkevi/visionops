import json

import pytest
from fastapi.testclient import TestClient

from conftest import window
from visionops_api.app import create_app
from visionops_api.keys import FEEDS_KEY, LEASE_PREFIX, WORKER_PREFIX
from visionops_api.settings import Settings


@pytest.fixture
def client(repo, aredis):
    app = create_app(Settings(), repo=repo, redis=aredis, background=False)
    with TestClient(app) as c:
        yield c


def make_feed(client, **kw):
    body = {"name": "Gate", "source_url": "rtsp://cam/1", "classes": ["car", "person"], **kw}
    resp = client.post("/api/feeds", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_feed_is_mirrored_to_redis_for_workers(client, sredis):
    feed = make_feed(client, classes=[" person ", "car", "person"])
    assert feed["classes"] == ["car", "person"]
    record = json.loads(sredis.hget(FEEDS_KEY, feed["id"]))
    assert record["source_url"] == "rtsp://cam/1"
    assert record["enabled"] is True
    assert record["version"]


def test_update_changes_version_so_workers_restart(client, sredis):
    feed = make_feed(client)
    before = json.loads(sredis.hget(FEEDS_KEY, feed["id"]))["version"]
    resp = client.patch(f"/api/feeds/{feed['id']}", json={"target_fps": 25, "enabled": False})
    assert resp.status_code == 200
    after = json.loads(sredis.hget(FEEDS_KEY, feed["id"]))
    assert after["target_fps"] == 25 and after["enabled"] is False
    assert after["version"] != before


def test_delete_removes_feed_everywhere(client, sredis):
    feed = make_feed(client)
    assert client.delete(f"/api/feeds/{feed['id']}").status_code == 204
    assert client.get(f"/api/feeds/{feed['id']}").status_code == 404
    assert sredis.hget(FEEDS_KEY, feed["id"]) is None
    assert client.delete(f"/api/feeds/{feed['id']}").status_code == 404


@pytest.mark.parametrize("body", [
    {"name": "", "source_url": "rtsp://x"},
    {"name": "a", "source_url": "rtsp://x", "target_fps": 0},
    {"name": "a", "source_url": ""},
])
def test_rejects_invalid_feeds(client, body):
    assert client.post("/api/feeds", json=body).status_code == 422


def test_no_classes_means_everything_and_words_are_normalised(client):
    assert make_feed(client, classes=[])["classes"] == []
    assert make_feed(client, classes=["  "])["classes"] == []
    assert make_feed(client, classes=["Hand", " person"])["classes"] == ["hand", "person"]


def test_latest_frame_is_served_as_jpeg(client, sredis):
    import base64

    from visionops_api.keys import FRAME_PREFIX

    feed = make_feed(client)
    assert client.get(f"/api/feeds/{feed['id']}/frame.jpg").status_code == 404
    jpeg = b"\xff\xd8fake-jpeg\xff\xd9"
    sredis.set(FRAME_PREFIX + feed["id"], base64.b64encode(jpeg).decode())
    resp = client.get(f"/api/feeds/{feed['id']}/frame.jpg")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    assert resp.content == jpeg


def test_series_returns_stored_windows(client, repo):
    feed = make_feed(client)
    repo.windows.append(window(feed["id"]))
    points = client.get(f"/api/feeds/{feed['id']}/series?minutes=5").json()
    assert points[0]["label"] == "person" and points[0]["entered"] == 6
    assert client.get("/api/feeds/nope/series").status_code == 404


def test_overview_joins_registry_leases_heartbeats_and_health(client, repo, sredis):
    a, b = make_feed(client, name="A"), make_feed(client, name="B")
    sredis.set(LEASE_PREFIX + a["id"], "w1")
    sredis.set(WORKER_PREFIX + "w1", json.dumps({"worker_id": "w1", "status": "busy", "fps": 24.8}))
    sredis.set(WORKER_PREFIX + "w2", json.dumps({"worker_id": "w2", "status": "idle"}))
    repo.windows.append(window(a["id"]))

    body = client.get("/api/overview").json()
    feeds = {f["id"]: f for f in body["feeds"]}
    assert feeds[a["id"]]["worker"]["fps"] == 24.8
    assert feeds[a["id"]]["health"]["latency_ms"] == 31.5
    assert feeds[b["id"]]["worker_id"] is None
    assert body["workers"] == {"alive": 2, "busy": 1}


def test_metrics_expose_scaling_signal(client, sredis):
    make_feed(client)
    make_feed(client)
    make_feed(client, enabled=False)
    text = client.get("/metrics").text
    assert "visionops_feeds_enabled 2.0" in text
    assert "visionops_feeds_unassigned 2.0" in text


def test_health_and_ready(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}


def test_websocket_sends_last_known_state_then_filters(client, sredis):
    hub = client.app.state.hub
    hub.dispatch(json.dumps({"type": "live", "feed_id": "cam1", "counts": {"person": 2}}))
    hub.dispatch(json.dumps({"type": "live", "feed_id": "cam2", "counts": {"car": 1}}))
    with client.websocket_connect("/ws/live?feed=cam2") as ws:
        first = ws.receive_json()
        assert first["feed_id"] == "cam2"
        client.portal.call(_dispatch, hub, {"type": "live", "feed_id": "cam1", "counts": {}})
        client.portal.call(_dispatch, hub, {"type": "live", "feed_id": "cam2", "counts": {"car": 4}})
        assert ws.receive_json()["counts"] == {"car": 4}


async def _dispatch(hub, msg):
    hub.dispatch(json.dumps(msg))
