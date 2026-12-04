"""Redis key names shared with the API service.

Keep in sync with services/api/visionops_api/keys.py: the two services talk
only through these keys.
"""

FEEDS_KEY = "vo:feeds"              # hash: feed_id -> feed JSON (written by the API)
LEASE_PREFIX = "vo:lease:"          # string with TTL: which worker owns a feed
WORKER_PREFIX = "vo:worker:"        # string with TTL: worker heartbeat JSON
DETECTIONS_STREAM = "vo:detections" # stream: per-window aggregates (worker -> API ingest)
FRAME_PREFIX = "vo:frame:"          # string with TTL: latest annotated JPEG (base64) per feed
LIVE_STREAM = "vo:live"            # capped stream: throttled live counts (worker -> dashboards)
