# VisionOps

Counts people and vehicles in live camera feeds with YOLOv8. Each feed gets its own worker pod on Kubernetes, and the autoscaler adds or removes workers as cameras are added or removed. Jenkins tests, builds and deploys everything with Helm. Counts go into PostgreSQL and show up live in a Flutter dashboard.

```mermaid
flowchart LR
  cam1[Camera RTSP] --> w1
  cam2[Camera RTSP] --> w2
  subgraph k8s[Kubernetes]
    direction LR
    w1[worker pod] & w2[worker pod] -->|live counts: capped stream| redis[(Redis)]
    w1 & w2 -->|5 s windows: stream| redis
    redis -->|consumer group| api[API x N]
    api --> pg[(PostgreSQL)]
    api -->|feed registry| redis
    api -->|/metrics: feeds_enabled| prom[Prometheus + adapter]
    prom --> hpa[HPA] -->|replicas = enabled feeds| w1
  end
  api -->|REST + WebSocket| dash[Flutter dashboard]
```

## How it works

**One worker per feed, no coordinator.** The API keeps the feed registry in PostgreSQL and copies it to Redis. Each worker pod claims a free feed with a Redis lease (`SET NX PX`) and renews it every few seconds. A Lua check means only the owner can renew or release it. If a pod dies, its lease expires and an idle pod takes the feed over. On scale-down a pod gets SIGTERM, flushes its last window and releases its lease at once, so the handover takes seconds.

**Autoscaling.** The API exports `visionops_feeds_enabled`. Through prometheus-adapter the worker HPA reads it as an external metric with `averageValue: 1`, which means *replicas = number of enabled feeds*. CPU utilisation is a second metric, and the HPA uses whichever asks for more pods. Scale-up is immediate. Scale-down waits 2 minutes and removes one pod per minute.

**Low-latency capture.** OpenCV buffers RTSP frames. If you read frames in the same loop as inference, a slow model ends up describing the past. A reader thread keeps only the newest frame and counts the ones it skipped (`dropped`). The inference loop is capped at each feed's `target_fps`.

**Counting.** With ByteTrack on (`tracking: true`), each 5-second window records three numbers per class:
- `peak`: the most objects in a single frame
- `mean`: the average per frame
- `entered`: new track IDs, i.e. objects that passed by

**No lost data.** Windows go to a Redis Stream. Every API replica reads it through one consumer group and acks only after the PostgreSQL commit. If a replica dies, the others reclaim its pending messages. Inserts are idempotent on `(feed, window_start, label)`, so a redelivered message writes nothing twice.

**Live view.** Workers append throttled counts (5/s) to a short capped stream (`vo:live`, about 1000 entries). Each API replica tails it with a blocking `XREAD` and fans it out over `/ws/live`. A replica that reconnects picks up where it left off, and a slow browser drops old updates instead of slowing the others.

**What it detects.** Each camera has a list of things to find:
- **Empty list ("Everything"):** the fast YOLOv8n model reports every one of the 80 everyday objects it knows, such as people, cars, bikes, dogs, phones, laptops and cups.
- **Words from that set:** the same model, filtered to those words.
- **Any other word** ("hand", "helmet", "face", "forklift"): the worker switches to the open-vocabulary YOLO-World model and searches for exactly those words. It's slower (about 0.4 s per frame on a laptop CPU), so pick a GPU node for it.

Workers also publish the latest frame with boxes, labels and track IDs drawn on it, a few times a second. The dashboard shows this as live video.

**Run without Docker.** `python tools/devstack.py --workers 1` runs an in-process Redis-compatible server, the API on an in-memory store, the built dashboard and real workers on one machine. Add a camera with source `0` to use this computer's webcam. Detections are real; only storage is in memory, since there's no PostgreSQL here.

## Layout

| Path | What |
|---|---|
| `services/worker` | Capture → YOLOv8 + ByteTrack → aggregate → Redis. Prometheus metrics on :9100 |
| `services/api` | FastAPI: feeds CRUD, time series, overview, `/ws/live`, `/metrics`, stream ingest |
| `dashboard` | Flutter (web/desktop/Android). Served by nginx, which proxies `/api` and `/ws` |
| `deploy/helm/visionops` | Chart: api, worker + HPA, dashboard, ingress, dev PostgreSQL/Redis, `helm test` smoke test |
| `deploy/prometheus-adapter-values.yaml` | Exposes the feed count to the HPA |
| `Jenkinsfile` | Parallel tests → images → staging (helm test) → manual approval → production |
| `tools/benchmark.py` | Streams-per-node and FPS measurement |

## Run it

**Tests (no Docker needed)**

```powershell
python -m venv .venv; .venv\Scripts\pip install -r services/api/requirements-dev.txt -r services/worker/requirements-dev.txt
cd services/worker; ..\..\.venv\Scripts\python -m pytest -q; cd ../api; ..\..\.venv\Scripts\python -m pytest -q
cd ../../dashboard; flutter test
```

**Local stack**

Put a video in `samples/` first, then:

```powershell
docker compose up --build --scale worker=2
```

Open http://localhost:8080, click *Add camera* and use `/samples/<file>.mp4` (it loops) or an `rtsp://` URL.

**Kubernetes**

```powershell
helm upgrade --install visionops deploy/helm/visionops -n visionops --create-namespace --set global.imageRegistry=<registry> --set global.imageTag=<tag>
helm test visionops -n visionops
```

For feed-based scaling, also install Prometheus and `prometheus-adapter` with `deploy/prometheus-adapter-values.yaml`. Without them the HPA shows `<unknown>` for that metric and scales on CPU only. Set `worker.autoscaling.feedMetric=false` to drop it. For GPU nodes, build the worker with `--build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu124` and set `worker.gpu.enabled=true`.

Jenkins needs Docker on the agent and three credentials: `registry-creds`, `kubeconfig-staging` and `kubeconfig-prod`.

## Measure before you quote numbers

How many streams a node handles at what FPS depends on the model, the image size, the CPU or GPU, and the scene. Measure it on the hardware you deploy to:

```powershell
python tools/benchmark.py --video samples/street.mp4 --streams 12 --seconds 60 --device 0
```

Use the output to size `worker.resources` and to state throughput. In the cluster, watch `visionops_worker_fps`, `visionops_worker_inference_seconds` and `visionops_worker_dropped_frames_total`.
