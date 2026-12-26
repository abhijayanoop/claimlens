"""How well a damage detector tells damaged parts from undamaged ones.

    uv run --group train python training/damaged_parts.py weights/damage [--split test --cutoff 0.3]

Parts come from the parts detector, on the damage-labelled photos of one split. Without --cutoff it
tries a range and marks the best; choose on val, then read test once with that cut-off.
"""

import argparse
import json
from pathlib import Path

from dataset import damaged_parts
from train import DATA, RESULTS, WEIGHTS, load_labels, predict
from transformers import AutoImageProcessor, AutoModelForObjectDetection

from claimlens.damage import Cutoffs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path, help="damage detector folder")
    parser.add_argument("--split", choices=["val", "test"], default="val")
    parser.add_argument("--cutoff", type=float)
    args = parser.parse_args()

    keys = set(json.loads((RESULTS / "split.json").read_text("utf-8"))[args.split])
    photos = [
        (photo, boxes)
        for photo, boxes in load_labels()[0]["damage"].items()
        if photo.relative_to(DATA).as_posix() in keys
    ]
    found = {}
    for kind, folder in [("parts", WEIGHTS / "parts"), ("damage", args.weights)]:
        model = AutoModelForObjectDetection.from_pretrained(folder).cuda()
        processor = AutoImageProcessor.from_pretrained(folder)
        names = [model.config.id2label[i] for i in range(model.config.num_labels)]
        found[kind] = predict(model, processor, photos, names)
    parts = [[box for box, sure in photo if sure >= Cutoffs.part] for photo in found["parts"]]
    truth = [boxes for _, boxes in photos]

    rows = []
    for cutoff in [args.cutoff] if args.cutoff else [n / 20 for n in range(1, 17)]:
        c = damaged_parts(parts, truth, found["damage"], cutoff)
        precision = c["caught"] / max(c["caught"] + c["false_alarms"], 1)
        recall = c["caught"] / max(c["caught"] + c["missed"], 1)
        f1 = 2 * precision * recall / max(precision + recall, 1e-9)
        rows.append((f1, cutoff, precision, recall, c))
    print(f"{args.weights} on {args.split}: {len(photos)} photos, {sum(map(len, parts))} parts")
    for f1, cutoff, precision, recall, c in rows:
        print(
            f"  cut-off {cutoff:.2f} precision {precision:.3f} recall {recall:.3f} F1 {f1:.3f} {c}"
            + ("  <- best" if f1 == max(rows)[0] else "")
        )


if __name__ == "__main__":
    main()
