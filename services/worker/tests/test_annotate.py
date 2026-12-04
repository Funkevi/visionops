import cv2
import numpy as np

from visionops_worker.annotate import annotate, label_color
from visionops_worker.detector import COCO_CLASSES, Detection, needs_open_vocabulary


def test_annotate_draws_boxes_and_downscales():
    frame = np.zeros((720, 1280, 3), np.uint8)
    jpeg = annotate(frame, [Detection("hand", 0.8, (100, 100, 400, 400), 3)], max_width=640)
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (360, 640)
    assert img[50:200, 50:200].max() > 100  # the box and label were drawn, scaled by 0.5


def test_label_colours_are_stable_and_distinct():
    assert label_color("person") == label_color("person")
    assert label_color("person") != label_color("car")


def test_open_vocabulary_only_for_unknown_words():
    assert len(COCO_CLASSES) == 80
    assert not needs_open_vocabulary([])
    assert not needs_open_vocabulary(["person", "cell phone", "car"])
    assert needs_open_vocabulary(["person", "hand"])
