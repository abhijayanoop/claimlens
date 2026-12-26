"""The detector service: finds car parts and damage in one photo at a time.

It returns every box with its confidence. The worker decides which ones count. Torch is imported
only when the models load, so the rest of the app and its tests don't need it.
"""

import hashlib
import io
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import Body, FastAPI
from PIL import Image, ImageOps

# One box in pixels: name, confidence, left, top, right, bottom.
Found = tuple[str, float, float, float, float, float]
# The parts and the damage in one upright RGB photo.
Find = Callable[[Image.Image], tuple[list[Found], list[Found]]]


def open_upright(source: Path | io.BytesIO) -> Image.Image | None:
    """The photo as RGB, turned the right way up, or None if it cannot be opened.

    Photo areas are placed on this, so everything that looks at a photo must open it this way.
    """
    try:
        with Image.open(source) as stored:
            return ImageOps.exif_transpose(stored).convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None


def _fractions(boxes: list[Found], width: int, height: int) -> list[dict[str, Any]]:
    """Each box as fractions of the photo, cut to what is inside it."""
    placed = []
    for name, confidence, left, top, right, bottom in boxes:
        x0, x1 = (min(max(x / width, 0), 1) for x in (left, right))
        y0, y1 = (min(max(y / height, 0), 1) for y in (top, bottom))
        if x1 > x0 and y1 > y0:
            box = {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}
            placed.append({"name": name, "confidence": confidence} | box)
    return placed


def create_detector_app(find: Find, model_version: str) -> FastAPI:
    app = FastAPI(title="ClaimLens detector")
    one_at_a_time = threading.Lock()  # one photo on the GPU at once, whatever the claims

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"model_version": model_version}

    @app.post("/detect")
    def detect(
        photo: Annotated[bytes, Body(media_type="application/octet-stream")],
    ) -> dict[str, Any]:
        image = open_upright(io.BytesIO(photo))
        if image is None:
            # Trying again would end the same way. A claim with no usable photo is refused.
            return {"model_version": model_version, "parts": [], "damage": []}
        with one_at_a_time:
            parts, damage = find(image)
        return {
            "model_version": model_version,
            "parts": _fractions(parts, *image.size),
            "damage": _fractions(damage, *image.size),
        }

    return app


def load_models(weights: Path) -> tuple[Find, str]:
    """Both detectors, on the GPU if there is one, and a version naming their exact weights."""
    import torch
    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    device = "cuda" if torch.cuda.is_available() else "cpu"
    loaded, versions = [], []
    for kind in ("parts", "damage"):
        folder = weights / kind
        if not (folder / "model.safetensors").is_file():
            raise SystemExit(f"No {kind} weights in {folder}. Train them first; see the README.")
        with (folder / "model.safetensors").open("rb") as file:
            versions.append(f"{kind}-{hashlib.file_digest(file, 'sha256').hexdigest()[:12]}")
        model = AutoModelForObjectDetection.from_pretrained(folder).to(device).eval()
        loaded.append((model, AutoImageProcessor.from_pretrained(folder)))

    def find_one(model: Any, processor: Any, image: Image.Image) -> list[Found]:
        with torch.no_grad():
            outputs = model(**processor(images=image, return_tensors="pt").to(device))
        [result] = processor.post_process_object_detection(
            outputs, threshold=0.0, target_sizes=[(image.height, image.width)]
        )
        return [
            (model.config.id2label[label], confidence, *corners)
            for confidence, label, corners in zip(
                result["scores"].tolist(),
                result["labels"].tolist(),
                result["boxes"].tolist(),
                strict=True,
            )
        ]

    def find(image: Image.Image) -> tuple[list[Found], list[Found]]:
        parts, damage = (find_one(model, processor, image) for model, processor in loaded)
        return parts, damage

    print(f"Detectors {' '.join(versions)} on {device}", flush=True)
    return find, " ".join(versions)


def main() -> None:
    find, version = load_models(Path(os.environ.get("WEIGHTS_DIR", "weights")))
    host = os.environ.get("API_HOST", "127.0.0.1")
    uvicorn.run(create_detector_app(find, version), host=host, port=8001)


if __name__ == "__main__":
    main()
