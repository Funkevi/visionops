from prometheus_client import Counter, Gauge, Histogram

FRAMES = Counter("visionops_worker_frames_total", "Frames run through the detector", ["feed"])
DROPPED = Counter("visionops_worker_dropped_frames_total",
                  "Frames replaced by a newer one before inference reached them", ["feed"])
INFERENCE = Histogram("visionops_worker_inference_seconds", "Detector time per frame",
                      buckets=(0.005, 0.01, 0.02, 0.035, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5, 1.0))
FPS = Gauge("visionops_worker_fps", "Processed frames per second (EMA)", ["feed"])
BUSY = Gauge("visionops_worker_busy", "1 while this worker owns a feed")
