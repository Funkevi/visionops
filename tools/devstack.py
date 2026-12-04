"""Run the whole system on one machine without Docker, PostgreSQL or Redis.

Starts an in-process Redis-compatible server (fakeredis), the real API on an
in-memory store, the built Flutter dashboard on the same port, and N real
worker processes. Good for development and demos; nothing is persisted.

    cd dashboard && flutter build web && cd ..
    python tools/devstack.py --workers 2
    # open http://localhost:8000 and add a camera: "0" for this computer's
    # webcam, an rtsp:// URL, or a video file path

Needs the API and worker requirements (ultralytics included) installed.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))



def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--redis-port", type=int, default=6390)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--model", default="yolov8n.pt", help="standard model (80 everyday objects)")
    p.add_argument("--open-vocab-model", default="yolov8s-worldv2.pt",
                   help="model for any other words, e.g. 'hand'")
    args = p.parse_args()

    from fakeredis import TcpFakeServer

    redis_server = TcpFakeServer(("127.0.0.1", args.redis_port), server_type="redis")
    threading.Thread(target=redis_server.serve_forever, daemon=True).start()
    redis_url = f"redis://127.0.0.1:{args.redis_port}/0"

    env = {**os.environ, "PYTHONPATH": str(ROOT / "services" / "worker"),
           "VISIONOPS_REDIS_URL": redis_url, "VISIONOPS_MODEL_PATH": args.model,
           "VISIONOPS_OPEN_VOCAB_MODEL_PATH": args.open_vocab_model}
    workers = [
        subprocess.Popen([sys.executable, "-m", "visionops_worker"],
                         env={**env, "VISIONOPS_WORKER_ID": f"dev-worker-{i}",
                              "VISIONOPS_METRICS_PORT": str(9100 + i)})
        for i in range(args.workers)
    ]

    import redis.asyncio as aioredis
    import uvicorn
    from fastapi.staticfiles import StaticFiles

    from visionops_api.app import create_app
    from visionops_api.memory_repo import InMemoryRepository
    from visionops_api.settings import Settings

    app = create_app(Settings(consumer_name="devstack"), repo=InMemoryRepository(),
                     redis=aioredis.from_url(redis_url, decode_responses=True))
    web = ROOT / "dashboard" / "build" / "web"
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="dashboard")
    else:
        print("dashboard not built (cd dashboard && flutter build web); serving the API only")

    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port)
    finally:
        for w in workers:
            w.terminate()
        for w in workers:
            w.wait(10)


if __name__ == "__main__":
    main()
