# VisionOps

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![Kubernetes](https://img.shields.io/badge/Kubernetes-Helm%20%2B%20HPA-326CE5?logo=kubernetes&logoColor=white)
![Jenkins](https://img.shields.io/badge/CI%2FCD-Jenkins-D24939?logo=jenkins&logoColor=white)
![Tests](https://img.shields.io/badge/tests-33%20passed-2e7d32)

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

## Verification

Every guarantee described above is covered by an automated test. The suites need no Docker, GPU or model download: Redis is replaced by `fakeredis` (Lua scripts included) and the detector by a fake that returns known boxes.

```
services/api     18 passed
services/worker  15 passed
```

| Guarantee | Proven by |
|---|---|
| One owner per feed; only the owner can renew or release; an expired lease is taken over | `test_each_feed_has_one_owner`, `test_only_owner_can_renew_or_release`, `test_expired_lease_can_be_taken_over` |
| A worker processes a feed and publishes windows; it stays idle when another pod owns the feed and restarts when the config changes | `test_worker_processes_feed_and_publishes_windows`, `test_worker_idles_when_feed_is_owned_elsewhere`, `test_worker_drops_feed_when_its_config_changes` |
| Low-latency capture keeps only the newest frame | `test_reader_keeps_only_newest_frame` |
| Counting: peak and mean per window, each track counted once as `entered`, stale tracks forgotten | `test_peak_mean_and_latency`, `test_entered_counts_each_track_once_across_windows`, `test_stale_tracks_are_forgotten`, `test_window_stays_open_until_interval`, `test_empty_window_yields_nothing_and_force_flushes` |
| No lost data: a window is acked only after the PostgreSQL write; a failed write stays pending for redelivery | `test_ingest_writes_and_acks`, `test_failed_write_leaves_messages_pending`, `test_parse_window_rejects_bad_payloads` |
| Autoscaling signal is exported for the HPA | `test_metrics_expose_scaling_signal` |
| Feed registry: create, update, delete and validation are mirrored to Redis for the workers | `test_create_feed_is_mirrored_to_redis_for_workers`, `test_update_changes_version_so_workers_restart`, `test_delete_removes_feed_everywhere`, `test_rejects_invalid_feeds` |
| Live view: WebSocket sends the last known state, and slow clients drop old updates instead of slowing others | `test_websocket_sends_last_known_state_then_filters`, `test_hub_tails_live_stream`, `test_hub_drops_oldest_for_slow_clients` |
| Open-vocabulary detection is used only for words outside the 80 COCO classes | `test_open_vocabulary_only_for_unknown_words`, `test_no_classes_means_everything_and_words_are_normalised` |
| Annotated frames: boxes drawn, image downscaled, stable colour per label, served as JPEG | `test_annotate_draws_boxes_and_downscales`, `test_label_colours_are_stable_and_distinct`, `test_latest_frame_is_served_as_jpeg` |
| Overview, time series, health and readiness endpoints | `test_overview_joins_registry_leases_heartbeats_and_health`, `test_series_returns_stored_windows`, `test_health_and_ready` |

The same suites run as the first, parallel stage of the `Jenkinsfile`, so nothing reaches staging or production without passing them.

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
