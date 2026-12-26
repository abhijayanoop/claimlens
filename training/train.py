"""Trains the damage and parts detectors and measures them.

    uv run --group train python training/train.py

Needs an NVIDIA GPU. Downloads the dataset to datasets/, writes weights to weights/ and the split
and scores to training/results/. Shots are grouped across both label sets, so a car that is in one
detector's test split is in neither detector's training.
"""

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import torch
from dataset import Box, group_near_duplicates, label_set, score, split_groups, to_boxes
from huggingface_hub import snapshot_download
from PIL import Image
from torch.optim.swa_utils import AveragedModel
from torchvision import tv_tensors
from torchvision.transforms import v2
from transformers import AutoImageProcessor, AutoModel, AutoModelForObjectDetection

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "car-parts-and-damage"
RESULTS = ROOT / "training" / "results"
WEIGHTS = ROOT / "weights"

DATASET = "DrBimmer/car-parts-and-damage-dataset"
DATASET_REVISION = "2dbf46f7e23eb0d6f551d38e4f77a11fe9d045b9"
DETECTOR = "PekingU/rtdetr_v2_r18vd"
DETECTOR_REVISION = "5650961749fa93567c0d46fc7f43ea4f9e914107"
EMBEDDER = "facebook/dinov2-small"
EMBEDDER_REVISION = "ed25f3a31f01632728cabb09d1542f84ab7b0056"
# Cosine similarity that counts as the same shot. Chosen by eye: at 0.86 two shots of one car still
# match. Many matches are different cars seen from one angle, which only makes the split less even.
NEAR_DUPLICATE = 0.86
SIZE = 640
BATCH = 8
# Each worker loads its own copy of torch; six ran a 24 GB laptop out of memory.
WORKERS = 2
WARMUP_STEPS = 300
EVERY = 2  # epochs between validations


def load_labels() -> tuple[dict[str, dict[Path, list[Box]]], dict[str, int]]:
    """The labelled photos of each detector, and how many invalid boxes each dropped."""
    labels: dict[str, dict[Path, list[Box]]] = {}
    dropped: dict[str, int] = {}
    for folder in sorted(DATA.glob("*/File1")):
        photos: dict[Path, list[Box]] = {}
        invalid = 0
        for photo in sorted((folder / "img").iterdir()):
            annotation = json.loads((folder / "ann" / f"{photo.name}.json").read_text("utf-8"))
            size = annotation["size"]
            photos[photo], bad = to_boxes(annotation["objects"], size["width"], size["height"])
            invalid += bad
        kind = label_set({box.name for boxes in photos.values() for box in boxes})
        labels[kind], dropped[kind] = photos, invalid
    if set(labels) != {"damage", "parts"}:
        raise SystemExit(f"expected damage and part labels under {DATA}, found {sorted(labels)}")
    return labels, dropped


def key(photo: Path) -> str:
    return photo.relative_to(DATA).as_posix()


@torch.no_grad()
def embed(photos: list[Path]) -> Any:
    processor = AutoImageProcessor.from_pretrained(EMBEDDER, revision=EMBEDDER_REVISION)
    model = AutoModel.from_pretrained(EMBEDDER, revision=EMBEDDER_REVISION).cuda().eval()
    rows = []
    for start in range(0, len(photos), 32):
        images = [Image.open(p).convert("RGB") for p in photos[start : start + 32]]
        inputs = processor(images=images, return_tensors="pt").to("cuda")
        rows.append(model(**inputs).last_hidden_state[:, 0].cpu())
    return torch.nn.functional.normalize(torch.cat(rows), dim=1).numpy()


class TrainingPhotos(torch.utils.data.Dataset[Any]):
    def __init__(self, photos: list[tuple[Path, list[Box]]], names: list[str]) -> None:
        self.photos = photos
        self.ids = {name: i for i, name in enumerate(names)}
        self.augment = v2.Compose(
            [
                v2.RandomPhotometricDistort(p=0.5),
                v2.RandomZoomOut(side_range=(1.0, 2.0), p=0.5),
                v2.RandomApply([v2.RandomIoUCrop()], p=0.5),
                # No class is left or right, so a mirrored photo keeps its labels.
                v2.RandomHorizontalFlip(),
                v2.Resize((SIZE, SIZE)),
                v2.SanitizeBoundingBoxes(),
                v2.ToDtype(torch.float32, scale=True),
            ]
        )

    def __len__(self) -> int:
        return len(self.photos)

    def __getitem__(self, i: int) -> tuple[Any, dict[str, Any]]:
        path, boxes = self.photos[i]
        image = v2.functional.to_image(Image.open(path).convert("RGB"))
        corners = [[b.x, b.y, b.x + b.width, b.y + b.height] for b in boxes]
        sample = self.augment(
            {
                "image": image,
                "boxes": tv_tensors.BoundingBoxes(
                    torch.tensor(corners, dtype=torch.float32).reshape(-1, 4),
                    format="XYXY",
                    canvas_size=image.shape[-2:],
                ),
                "labels": torch.tensor([self.ids[b.name] for b in boxes], dtype=torch.int64),
            }
        )
        x0, y0, x1, y1 = (sample["boxes"].as_subclass(torch.Tensor) / SIZE).unbind(1)
        centred = torch.stack([(x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0], dim=1)
        pixels = sample["image"].as_subclass(torch.Tensor)
        return pixels, {"class_labels": sample["labels"], "boxes": centred}


def collate(batch: list[tuple[Any, dict[str, Any]]]) -> tuple[Any, list[dict[str, Any]]]:
    return torch.stack([pixels for pixels, _ in batch]), [target for _, target in batch]


@torch.no_grad()
def predict(
    model: Any, processor: Any, photos: list[tuple[Path, list[Box]]], names: list[str]
) -> list[list[tuple[Box, float]]]:
    """Every box the model offers on each photo, with its confidence."""
    model.eval()
    found: list[list[tuple[Box, float]]] = []
    for start in range(0, len(photos), BATCH):
        images = [Image.open(p).convert("RGB") for p, _ in photos[start : start + BATCH]]
        outputs = model(**processor(images=images, return_tensors="pt").to("cuda"))
        results = processor.post_process_object_detection(
            outputs, threshold=0.0, target_sizes=[(im.height, im.width) for im in images]
        )
        for result in results:
            found.append(
                [
                    (Box(names[label], x0, y0, x1 - x0, y1 - y0), confidence)
                    for confidence, label, (x0, y0, x1, y1) in zip(
                        result["scores"].tolist(),
                        result["labels"].tolist(),
                        result["boxes"].tolist(),
                        strict=True,
                    )
                ]
            )
    return found


def evaluate(
    model: Any, processor: Any, photos: list[tuple[Path, list[Box]]], names: list[str]
) -> dict[str, Any]:
    return score([boxes for _, boxes in photos], predict(model, processor, photos, names), names)


def moving_average(average: Any, current: Any, updates: Any) -> Any:
    """RT-DETR's weight average. The decay ramps up, so early steps don't keep the start."""
    if not current.is_floating_point():
        return current
    decay = 0.999 * (1 - math.exp(-(int(updates) + 1) / 500))
    return average + (1 - decay) * (current - average)


def train(
    kind: str, splits: dict[str, list[tuple[Path, list[Box]]]], epochs: int, seed: int
) -> dict[str, Any]:
    torch.manual_seed(seed)
    names = sorted({box.name for photos in splits.values() for _, boxes in photos for box in boxes})
    processor = AutoImageProcessor.from_pretrained(DETECTOR, revision=DETECTOR_REVISION)
    model = AutoModelForObjectDetection.from_pretrained(
        DETECTOR,
        revision=DETECTOR_REVISION,
        id2label=dict(enumerate(names)),
        label2id={name: i for i, name in enumerate(names)},
        ignore_mismatched_sizes=True,
    ).cuda()
    average = AveragedModel(model, avg_fn=moving_average, use_buffers=True)
    averaged: Any = average.module
    backbone = [p for n, p in model.named_parameters() if "backbone" in n]
    rest = [p for n, p in model.named_parameters() if "backbone" not in n]
    optimizer = torch.optim.AdamW(
        [{"params": rest, "lr": 1e-4}, {"params": backbone, "lr": 1e-5}], weight_decay=1e-4
    )
    order = torch.Generator().manual_seed(seed)
    loader = torch.utils.data.DataLoader(
        TrainingPhotos(splits["train"], names),
        batch_size=BATCH,
        shuffle=True,
        drop_last=True,
        num_workers=WORKERS,
        persistent_workers=True,
        pin_memory=True,
        collate_fn=collate,
        generator=order,
    )
    # Warm up, then drop the rate tenfold for the last fifth.
    drop_at = int(0.8 * epochs * len(loader))
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimizer,
        lambda step: min(1.0, (step + 1) / WARMUP_STEPS) * (0.1 if step >= drop_at else 1),
    )

    best, best_epoch, done, started = -1.0, 0, 0, time.time()
    out = WEIGHTS / kind
    last = out / "last.pt"  # everything needed to carry on after the run is killed
    stateful = {"model": model, "average": average, "optimizer": optimizer, "schedule": schedule}
    if last.exists():
        state = torch.load(last, map_location="cpu", weights_only=True)
        if state["run"] != [seed, epochs]:
            raise SystemExit(f"{last} is from another seed or epoch count; delete it to start over")
        for name, part in stateful.items():
            part.load_state_dict(state[name])
        order.set_state(state["order"])
        best, best_epoch, done = state["best"], state["best_epoch"], state["epoch"]
        print(f"{kind} resuming after epoch {done}", flush=True)
    for epoch in range(done + 1, epochs + 1):
        model.train()
        total = 0.0
        for pixels, targets in loader:
            targets = [{k: v.cuda() for k, v in t.items()} for t in targets]
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = model(pixel_values=pixels.cuda(non_blocking=True), labels=targets).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 0.1)
            optimizer.step()
            optimizer.zero_grad()
            schedule.step()
            average.update_parameters(model)
            total += loss.item()
        line = f"{kind} epoch {epoch}/{epochs} loss {total / len(loader):.2f}"
        if epoch % EVERY == 0 or epoch == epochs:
            val = evaluate(averaged, processor, splits["val"], names)
            line += f" val mAP50 {val['map50']:.3f} mAP50-95 {val['map50_95']:.3f}"
            if val["map50_95"] > best:
                best, best_epoch = val["map50_95"], epoch
                averaged.save_pretrained(out)
                processor.save_pretrained(out)
        out.mkdir(parents=True, exist_ok=True)
        state = {name: part.state_dict() for name, part in stateful.items()}
        state |= {"run": [seed, epochs], "order": order.get_state(), "epoch": epoch}
        state |= {"best": best, "best_epoch": best_epoch}
        torch.save(state, last.with_suffix(".tmp"))
        last.with_suffix(".tmp").replace(last)
        print(f"{line} ({(time.time() - started) / 60:.0f} min)", flush=True)

    # The test split is read once, with the checkpoint validation chose.
    chosen = AutoModelForObjectDetection.from_pretrained(out).cuda()
    result = {
        "seed": seed,
        "epochs": epochs,
        "best_epoch": best_epoch,
        "photos": {name: len(photos) for name, photos in splits.items()},
        "val": evaluate(chosen, processor, splits["val"], names),
        "test": evaluate(chosen, processor, splits["test"], names),
    }
    last.unlink()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--only", choices=["damage", "parts"], help="train one detector")
    args = parser.parse_args()

    snapshot_download(
        DATASET,
        repo_type="dataset",
        revision=DATASET_REVISION,
        local_dir=DATA,
        allow_patterns=["*/File1/img/*", "*/File1/ann/*"],
    )
    labels, dropped = load_labels()
    print("invalid boxes dropped:", dropped, flush=True)

    photos = sorted((p for photos in labels.values() for p in photos), key=key)
    groups = group_near_duplicates([key(p) for p in photos], embed(photos), NEAR_DUPLICATE)
    splits = split_groups(groups, args.seed)
    print(f"{len(photos)} photos in {len(groups)} groups", flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "split.json").write_text(json.dumps(splits, indent=1) + "\n", "utf-8")

    for kind in [args.only] if args.only else ["damage", "parts"]:
        by_key = {key(p): (p, boxes) for p, boxes in labels[kind].items()}
        kind_splits = {
            name: [by_key[k] for k in sorted(keys) if k in by_key] for name, keys in splits.items()
        }
        result = train(kind, kind_splits, args.epochs, args.seed)
        result["invalid_boxes_dropped"] = dropped[kind]
        (RESULTS / f"{kind}.json").write_text(json.dumps(result, indent=1) + "\n", "utf-8")
        test = result["test"]
        print(f"{kind} TEST mAP50 {test['map50']} mAP50-95 {test['map50_95']}")
        for name, values in test["per_class"].items():
            print(f"  {name:20} {values['map50']} {values['map50_95']}")


if __name__ == "__main__":
    main()
