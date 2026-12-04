from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest

from .cluster import lease_owners, sync_feeds, workers
from .ingest import Ingestor
from .keys import FRAME_PREFIX
from .live import LiveHub
from .models import Feed, FeedIn, FeedPatch, SeriesPoint
from .repository import PostgresRepository, Repository
from .settings import Settings

log = logging.getLogger("visionops.api")

# The worker HPA scales on visionops_feeds_enabled (through prometheus-adapter):
# one worker per enabled feed.
FEEDS_ENABLED = Gauge("visionops_feeds_enabled", "Feeds that should have a worker")
FEEDS_UNASSIGNED = Gauge("visionops_feeds_unassigned", "Enabled feeds with no worker holding a lease")
WORKERS_ALIVE = Gauge("visionops_workers_alive", "Workers with a fresh heartbeat")
WORKERS_BUSY = Gauge("visionops_workers_busy", "Workers currently processing a feed")
WS_CLIENTS = Gauge("visionops_ws_clients", "Connected live WebSocket clients on this replica")


async def _every(seconds: float, fn, name: str):
    while True:
        try:
            await fn()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s failed", name)
        await asyncio.sleep(seconds)


def create_app(settings: Settings | None = None, repo: Repository | None = None,
               redis=None, background: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        owned_repo = repo is None
        app.state.repo = repo or await PostgresRepository.connect(settings.database_url)
        app.state.redis = redis or aioredis.from_url(settings.redis_url, decode_responses=True)
        app.state.hub = LiveHub(app.state.redis)
        app.state.ingestor = Ingestor(app.state.redis, app.state.repo, settings.consumer_name,
                                      batch=settings.ingest_batch)
        await sync_feeds(app.state.repo, app.state.redis)

        tasks = []
        if background:
            async def purge():
                cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
                await app.state.repo.purge_before(cutoff)

            tasks = [
                asyncio.create_task(app.state.ingestor.run(), name="ingest"),
                asyncio.create_task(app.state.hub.run(), name="live"),
                asyncio.create_task(_every(5, lambda: refresh_gauges(app), "gauges")),
                # Redis may restart and lose the registry; PostgreSQL is the source of truth.
                asyncio.create_task(_every(30, lambda: sync_feeds(app.state.repo, app.state.redis), "sync")),
                asyncio.create_task(_every(3600, purge, "retention")),
            ]
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if owned_repo:
                await app.state.repo.close()
            if redis is None:
                await app.state.redis.aclose()

    app = FastAPI(title="VisionOps API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["*"], allow_headers=["*"])

    async def refresh_gauges(app: FastAPI) -> None:
        feeds = [f for f in await app.state.repo.list_feeds() if f.enabled]
        owners = await lease_owners(app.state.redis, [f.id for f in feeds])
        ws = await workers(app.state.redis)
        FEEDS_ENABLED.set(len(feeds))
        FEEDS_UNASSIGNED.set(sum(1 for o in owners.values() if o is None))
        WORKERS_ALIVE.set(len(ws))
        WORKERS_BUSY.set(sum(1 for w in ws if w.get("status") == "busy"))
        WS_CLIENTS.set(app.state.hub.client_count)

    def repo_of(request: Request) -> Repository:
        return request.app.state.repo

    async def resync(request: Request) -> None:
        await sync_feeds(request.app.state.repo, request.app.state.redis)

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request):
        try:
            await request.app.state.redis.ping()
            await repo_of(request).ping()
        except Exception as e:
            raise HTTPException(503, f"not ready: {e}") from e
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    async def metrics(request: Request):
        await refresh_gauges(request.app)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/feeds", response_model=list[Feed])
    async def list_feeds(request: Request):
        return await repo_of(request).list_feeds()

    @app.post("/api/feeds", response_model=Feed, status_code=201)
    async def create_feed(body: FeedIn, request: Request):
        feed = await repo_of(request).create_feed(body)
        await resync(request)
        return feed

    @app.get("/api/feeds/{feed_id}", response_model=Feed)
    async def get_feed(feed_id: str, request: Request):
        feed = await repo_of(request).get_feed(feed_id)
        if feed is None:
            raise HTTPException(404, "feed not found")
        return feed

    @app.patch("/api/feeds/{feed_id}", response_model=Feed)
    async def update_feed(feed_id: str, body: FeedPatch, request: Request):
        feed = await repo_of(request).update_feed(feed_id, body.model_dump(exclude_unset=True))
        if feed is None:
            raise HTTPException(404, "feed not found")
        await resync(request)
        return feed

    @app.delete("/api/feeds/{feed_id}", status_code=204)
    async def delete_feed(feed_id: str, request: Request):
        if not await repo_of(request).delete_feed(feed_id):
            raise HTTPException(404, "feed not found")
        request.app.state.hub.forget(feed_id)
        await resync(request)
        return Response(status_code=204)

    @app.get("/api/feeds/{feed_id}/series", response_model=list[SeriesPoint])
    async def series(feed_id: str, request: Request,
                     minutes: int = Query(60, ge=1, le=60 * 24 * 7),
                     bucket_s: int = Query(60, ge=5, le=86400)):
        if await repo_of(request).get_feed(feed_id) is None:
            raise HTTPException(404, "feed not found")
        since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        return await repo_of(request).series(feed_id, since, timedelta(seconds=bucket_s))

    @app.get("/api/feeds/{feed_id}/frame.jpg", response_class=Response,
             responses={200: {"content": {"image/jpeg": {}}}, 404: {}})
    async def latest_frame(feed_id: str, request: Request):
        """Most recent frame with detections drawn on it (a few per second)."""
        raw = await request.app.state.redis.get(FRAME_PREFIX + feed_id)
        if raw is None:
            raise HTTPException(404, "no frame yet")
        return Response(base64.b64decode(raw), media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})

    @app.get("/api/workers")
    async def list_workers(request: Request):
        return await workers(request.app.state.redis)

    @app.get("/api/overview")
    async def overview(request: Request):
        """Everything the dashboard's main screen needs in one call."""
        repo = repo_of(request)
        feeds = await repo.list_feeds()
        owners = await lease_owners(request.app.state.redis, [f.id for f in feeds])
        by_worker = {w["worker_id"]: w for w in await workers(request.app.state.redis)}
        health = await repo.latest_health()
        hub: LiveHub = request.app.state.hub
        items = []
        for f in feeds:
            owner = owners.get(f.id)
            items.append({
                **f.model_dump(mode="json"),
                "worker_id": owner,
                "worker": by_worker.get(owner) if owner else None,
                "live": hub.latest.get(f.id),
                "health": health[f.id].model_dump(mode="json") if f.id in health else None,
            })
        return {
            "feeds": items,
            "workers": {"alive": len(by_worker),
                        "busy": sum(1 for w in by_worker.values() if w.get("status") == "busy")},
            "server_time": datetime.now(timezone.utc).isoformat(),
        }

    @app.websocket("/ws/live")
    async def live(ws: WebSocket, feed: str | None = None):
        await ws.accept()
        hub: LiveHub = ws.app.state.hub
        q = hub.subscribe()
        try:
            # Send the last known state first so a new client isn't blank.
            for feed_id, msg in list(hub.latest.items()):
                if feed is None or feed_id == feed:
                    await ws.send_json(msg)
            while True:
                try:
                    feed_id, raw = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    await ws.send_json({"type": "ping"})  # also detects dead clients
                    continue
                if feed is None or feed_id == feed:
                    await ws.send_text(raw)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unsubscribe(q)

    return app
