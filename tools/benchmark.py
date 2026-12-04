"""Measure how many streams one machine can run, and at what FPS.

Runs N detector processes in parallel over a video file (each like one worker
pod) and reports per-stream FPS and inference latency. Use it to size
worker CPU/GPU requests, and to get real numbers before quoting any.

    python tools/benchmark.py --video samples/street.mp4 --streams 12 --seconds 60
    python tools/benchmark.py --video samples/street.mp4 --streams 4 --device 0   # GPU

Needs the worker requirements (ultralytics, opencv) installed.
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "worker"))


def run_stream(idx: int, args, out: mp.Queue) -> None:
    import cv2

    from visionops_worker.detector import YoloDetector

    if args.threads:
        import torch
        torch.set_num_threads(args.threads)
    det = YoloDetector(args.model, imgsz=args.imgsz, device=args.device,
                       classes=args.classes, track=not args.no_track)
    cap = cv2.VideoCapture(args.video)
    latencies: list[float] = []
    frames = 0
    deadline = None
    while True:
        ok, frame = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            continue
        t0 = time.perf_counter()
        det.detect(frame)
        dt = time.perf_counter() - t0
        if deadline is None:  # first frame includes model warm-up; don't count it
            deadline = time.perf_counter() + args.seconds
            start = time.perf_counter()
            continue
        latencies.append(dt * 1000)
        frames += 1
        if time.perf_counter() >= deadline:
            break
    elapsed = time.perf_counter() - start
    out.put((idx, frames / elapsed, statistics.median(latencies),
             statistics.quantiles(latencies, n=20)[18]))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--video", required=True)
    p.add_argument("--streams", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--model", default="yolov8n.pt")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--device", default="cpu")
    p.add_argument("--classes", nargs="*", default=["person", "car"])
    p.add_argument("--threads", type=int, default=0, help="torch threads per stream (0 = default)")
    p.add_argument("--no-track", action="store_true")
    p.add_argument("--target-fps", type=float, default=25)
    args = p.parse_args()

    if not Path(args.video).is_file():
        p.error(f"no such video: {args.video}")
    out: mp.Queue = mp.Queue()
    procs = [mp.Process(target=run_stream, args=(i, args, out)) for i in range(args.streams)]
    for pr in procs:
        pr.start()
    results = sorted(out.get() for _ in procs)
    for pr in procs:
        pr.join()

    print(f"\n{args.streams} streams, {args.model} @ {args.imgsz}px on {args.device}, {args.seconds:.0f}s each")
    print(f"{'stream':>6} {'fps':>7} {'p50 ms':>8} {'p95 ms':>8}")
    for idx, fps, p50, p95 in results:
        print(f"{idx:>6} {fps:>7.1f} {p50:>8.1f} {p95:>8.1f}")
    fps_all = [r[1] for r in results]
    ok = sum(f >= args.target_fps for f in fps_all)
    print(f"\nmin {min(fps_all):.1f} / mean {statistics.mean(fps_all):.1f} FPS per stream; "
          f"{ok}/{len(fps_all)} streams at or above {args.target_fps:g} FPS; "
          f"{sum(fps_all):.0f} frames/s in total")


if __name__ == "__main__":
    main()
