from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

# The 80 classes the standard YOLOv8 weights were trained on (COCO).
COCO_CLASSES = frozenset(
    w.replace("_", " ") for w in """
person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign
parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella
handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard
surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange
broccoli carrot hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop
mouse remote keyboard cell_phone microwave oven toaster sink refrigerator book clock vase scissors
teddy_bear hair_drier toothbrush""".split())


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels
    track_id: int | None = None


class Detector(Protocol):
    def detect(self, frame: np.ndarray) -> list[Detection]: ...


def needs_open_vocabulary(classes: Sequence[str]) -> bool:
    """True if any requested class is outside what the standard model knows."""
    return any(c not in COCO_CLASSES for c in classes)


class YoloDetector:
    """YOLOv8 via ultralytics, optionally with ByteTrack so objects keep an id
    across frames (needed to count *unique* objects, not just those in view).

    - classes empty: detect everything the model knows (80 COCO classes).
    - classes within COCO: standard model, filtered to those classes.
    - any other word ("hand", "helmet", "forklift"): an open-vocabulary
      YOLO-World model is told the words to look for. Slower, but it can find
      things the standard model was never trained on.

    Create one instance per feed: the tracker state belongs to one stream.
    """

    def __init__(
        self,
        model_path: str,
        *,
        open_vocab_model_path: str = "yolov8s-worldv2.pt",
        confidence: float = 0.35,
        open_vocab_confidence: float = 0.2,
        imgsz: int = 640,
        device: str = "cpu",
        classes: Sequence[str] | None = None,
        track: bool = True,
    ):
        from ultralytics import YOLO  # heavy import, kept out of module import time

        wanted = sorted({c.strip().lower() for c in classes or () if c.strip()})
        self.open_vocabulary = needs_open_vocabulary(wanted)
        if self.open_vocabulary:
            self.model_path = open_vocab_model_path
            self._model = YOLO(open_vocab_model_path)
            self._model.set_classes(wanted)
            class_ids = None  # the model now only knows the wanted words
            confidence = open_vocab_confidence
        else:
            self.model_path = model_path
            self._model = YOLO(model_path)
            names: dict[int, str] = self._model.names
            class_ids = [i for i, n in names.items() if n in wanted] or None
        self._kwargs = dict(conf=confidence, imgsz=imgsz, device=device, classes=class_ids, verbose=False)
        self._track = track

    def detect(self, frame: np.ndarray) -> list[Detection]:
        if self._track:
            results = self._model.track(frame, persist=True, tracker="bytetrack.yaml", **self._kwargs)
        else:
            results = self._model.predict(frame, **self._kwargs)
        r = results[0]
        boxes = r.boxes
        if boxes is None or len(boxes) == 0:
            return []
        xyxy = boxes.xyxy.cpu().numpy()
        conf = boxes.conf.cpu().numpy()
        cls = boxes.cls.cpu().numpy().astype(int)
        ids = boxes.id.cpu().numpy().astype(int).tolist() if boxes.id is not None else [None] * len(cls)
        return [
            Detection(r.names[int(c)], float(p), tuple(float(v) for v in b), None if t is None else int(t))
            for b, p, c, t in zip(xyxy, conf, cls, ids)
        ]
