"""Redis key names shared with the worker.

Keep in sync with services/worker/visionops_worker/keys.py.
"""

FEEDS_KEY = "vo:feeds"
LEASE_PREFIX = "vo:lease:"
WORKER_PREFIX = "vo:worker:"
DETECTIONS_STREAM = "vo:detections"
FRAME_PREFIX = "vo:frame:"
LIVE_STREAM = "vo:live"

INGEST_GROUP = "ingest"
