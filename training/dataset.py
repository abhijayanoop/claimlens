"""Data preparation and scoring for the detectors. No torch here, so tests can import it."""

import contextlib
import io
import random
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval

SPLITS = {"train": 0.70, "val": 0.15, "test": 0.15}


class Box(NamedTuple):
    """A labelled box in pixels: left, top, width, height."""

    name: str
    x: float
    y: float
    width: float
    height: float


def to_boxes(objects: list[Any], width: int, height: int) -> tuple[list[Box], int]:
    """The box around each polygon, clipped to the photo. Returns how many had no area."""
    boxes: list[Box] = []
    for o in objects:
        points = o["points"]["exterior"]
        xs = [min(max(x, 0), width) for x, _ in points]
        ys = [min(max(y, 0), height) for _, y in points]
        if points and max(xs) - min(xs) >= 1 and max(ys) - min(ys) >= 1:
            left, top = min(xs), min(ys)
            boxes.append(Box(o["classTitle"], left, top, max(xs) - left, max(ys) - top))
    return boxes, len(objects) - len(boxes)


def label_set(class_names: set[str]) -> str:
    """Which detector a folder's labels are for. The dataset's folder names are swapped."""
    if "Dent" in class_names:
        return "damage"
    if "Front-bumper" in class_names:
        return "parts"
    raise ValueError(f"neither damage nor part labels: {sorted(class_names)}")


def group_near_duplicates(
    keys: list[str], embeddings: NDArray[Any], threshold: float
) -> list[list[str]]:
    """Groups keys whose unit embeddings have cosine similarity of at least threshold, chained."""
    parent = list(range(len(keys)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = i = parent[parent[i]]
        return i

    for i, j in np.argwhere(np.triu(embeddings @ embeddings.T >= threshold, k=1)):
        parent[root(int(j))] = root(int(i))
    groups: dict[int, list[str]] = {}
    for i, key in enumerate(keys):
        groups.setdefault(root(i), []).append(key)
    return list(groups.values())


def split_groups(groups: list[list[str]], seed: int) -> dict[str, list[str]]:
    """Deals whole groups, shuffled, to whichever split is furthest below its share."""
    total = sum(len(group) for group in groups)
    order = random.Random(seed).sample(groups, len(groups))
    splits: dict[str, list[str]] = {name: [] for name in SPLITS}
    # Big groups first, while there is still room to balance around them.
    for group in sorted(order, key=len, reverse=True):
        name = max(SPLITS, key=lambda n: SPLITS[n] * total - len(splits[n]))
        splits[name] += group
    return splits


def score(
    truth: list[list[Box]], found: list[list[tuple[Box, float]]], names: list[str]
) -> dict[str, Any]:
    """COCO mAP, one list of boxes per photo. A class with no true box scores None."""
    ids = {name: i for i, name in enumerate(names)}

    def row(image: int, box: Box) -> dict[str, Any]:
        return {
            "image_id": image,
            "category_id": ids[box.name],
            "bbox": [box.x, box.y, box.width, box.height],
            "area": box.width * box.height,
            "iscrowd": 0,
        }

    annotations = [row(i, box) for i, boxes in enumerate(truth) for box in boxes]
    for n, annotation in enumerate(annotations, start=1):
        annotation["id"] = n  # 0 would read as "unmatched" to pycocotools
    detections = [
        row(i, box) | {"score": confidence}
        for i, boxes in enumerate(found)
        for box, confidence in boxes
    ]
    with contextlib.redirect_stdout(io.StringIO()):  # pycocotools prints as it goes
        gold = COCO()
        gold.dataset = {
            "images": [{"id": i} for i in range(len(truth))],
            "annotations": annotations,
            "categories": [{"id": i} for i in ids.values()],
        }
        gold.createIndex()
        if detections:
            predicted = gold.loadRes(detections)
        else:  # loadRes refuses an empty list
            predicted = COCO()
            predicted.dataset = gold.dataset | {"annotations": []}
            predicted.createIndex()
        evaluation = COCOeval(gold, predicted, "bbox")
        evaluation.evaluate()
        evaluation.accumulate()
    # IoU thresholds x recall points x classes, for all box sizes and 100 detections a photo.
    precision = evaluation.eval["precision"][:, :, :, 0, -1]

    def mean(values: NDArray[Any]) -> float | None:
        known = values[values > -1]
        return round(float(known.mean()), 4) if known.size else None

    return {
        "map50": mean(precision[0]),
        "map50_95": mean(precision),
        "per_class": {
            name: {"map50": mean(precision[0, :, i]), "map50_95": mean(precision[:, :, i])}
            for name, i in ids.items()
        },
    }


def lies_on(damage: Box, part: Box) -> bool:
    """Whether at least half of the damage box is inside the part box."""
    width = min(damage.x + damage.width, part.x + part.width) - max(damage.x, part.x)
    height = min(damage.y + damage.height, part.y + part.height) - max(damage.y, part.y)
    return max(width, 0) * max(height, 0) >= 0.5 * damage.width * damage.height


def damaged_parts(
    parts: list[list[Box]],
    truth: list[list[Box]],
    found: list[list[tuple[Box, float]]],
    cutoff: float,
) -> dict[str, int]:
    """Over every part of every photo: is it damaged by the labels, and by the detector?"""
    counted = {"caught": 0, "missed": 0, "false_alarms": 0}
    for photo_parts, labelled, detections in zip(parts, truth, found, strict=True):
        kept = [box for box, confidence in detections if confidence >= cutoff]
        for part in photo_parts:
            real = any(lies_on(box, part) for box in labelled)
            said = any(lies_on(box, part) for box in kept)
            if real or said:
                counted["caught" if real and said else "missed" if real else "false_alarms"] += 1
    return counted
