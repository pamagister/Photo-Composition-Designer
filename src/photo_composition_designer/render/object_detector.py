import hashlib
import json
import os
import tempfile
import threading
from dataclasses import dataclass
from logging import Logger
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

from photo_composition_designer.core.appdata import cache_dir as app_cache_dir
from photo_composition_designer.core.logging_utils import get_logger, initialize_logging
from photo_composition_designer.core.model_assets import resolve_yolo_model_path


@dataclass(slots=True)
class Detection:
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]


#: Bump when the fingerprint algorithm or detection cache layout changes so old
#: cache entries are ignored instead of being trusted.
CACHE_VERSION = 1

#: Edge length of the square thumbnail used to fingerprint an image.
_FINGERPRINT_SIZE = 32


def compute_image_fingerprint(image: Image.Image) -> str:
    """Compute a fast, stable fingerprint for an image.

    Strategy: convert to RGB, downscale the *entire* image to a small square
    thumbnail and hash the thumbnail bytes together with the original size.
    The whole image contributes to the thumbnail, so a change anywhere in the
    photo alters the fingerprint (unlike a crop-based prototype that ignores
    most of the image). BILINEAR resampling is used because it is several times
    faster than LANCZOS at this scale while still averaging the full image.
    """
    img_copy = image.convert("RGB")
    thumb = img_copy.resize((_FINGERPRINT_SIZE, _FINGERPRINT_SIZE), Image.Resampling.BILINEAR)
    m = hashlib.md5()
    # Include the original size to reduce collisions for images that share the
    # same downsampled content.
    m.update(f"{image.size[0]}x{image.size[1]}".encode())
    m.update(thumb.tobytes())
    return m.hexdigest()


class ObjectDetector:
    """
    YOLO ONNX wrapper.
    """

    # https://docs.ultralytics.com/datasets/segment/coco#sample-images-and-annotations
    # https://gist.github.com/rcland12/dc48e1963268ff98c8b2c4543e7a9be8
    WANTED_CLASSES = {
        0: "person",
        1: "bicycle",
        2: "car",
        3: "motorcycle",
        4: "airplane",
        5: "bus",
        6: "train",
        8: "boat",
        14: "bird",
        15: "cat",
        16: "dog",
        17: "horse",
        18: "sheep",
        19: "cow",
        32: "sports ball",
        39: "bottle",
        40: "wine glass",
        41: "cup",
    }

    def __init__(
        self,
        model_path: str | Path | None = None,
        confidence_threshold: float = 0.25,
        cache_dir: Path | str | None = None,
    ) -> None:
        """Create an ObjectDetector.

        Args:
            model_path: Path to the ONNX model. If omitted, the model is
                resolved from ``PCD_YOLO_MODEL``, the repository test cache or
                the per-user data directory.
            confidence_threshold: Minimum confidence for detections.
            cache_dir: Directory to store per-image cache JSON files. If None,
                a temp subfolder will be used.

        Raises:
            FileNotFoundError: If no model path is provided and none can be
                resolved.
        """
        initialize_logging()

        self.logger: Logger = get_logger("base")

        self.confidence_threshold = confidence_threshold

        if model_path is None:
            resolved_path = resolve_yolo_model_path()
            if resolved_path is None:
                raise FileNotFoundError(
                    "YOLO model not found. Set PCD_YOLO_MODEL or download the model "
                    "from the application settings."
                )
            model_path = resolved_path

        # Initialize ONNX session
        self.session = ort.InferenceSession(
            str(model_path),
            providers=["CPUExecutionProvider"],
        )

        self.input_name = self.session.get_inputs()[0].name

        # In-memory per-process cache for speed
        self._memory_cache: dict[str, list[Detection]] = {}

        # Serialize detection calls: thread-safety of the ONNX backend is
        # unproven and detect() mutates the shared in-memory and filesystem
        # caches. Cropping and composition around each detect call stay
        # parallel; only detection is serialized.
        self._detect_lock = threading.Lock()

        # Persistent cache directory
        if cache_dir is None:
            base = Path(tempfile.gettempdir()) / "photo_composition_detector_cache"
        else:
            base = Path(cache_dir)

        base.mkdir(parents=True, exist_ok=True)
        self.cache_dir: Path = base

    def detect(self, image: Image.Image) -> list[Detection]:
        """Run object detection for ``image`` and return the matching detections.

        Calls on one instance are serialized with :attr:`_detect_lock`:
        thread-safety of the YOLO backend is unproven and ``detect`` mutates
        the shared in-memory and filesystem caches. Cropping and composition
        around each detect call stay parallel; only detection is serialized.
        """
        with self._detect_lock:
            return self._detect_unlocked(image)

    def _detect_unlocked(self, image: Image.Image) -> list[Detection]:
        # Compute a fast, stable fingerprint for the image and include the
        # current confidence threshold so that changes to the threshold
        # result in different cache entries.
        image_hash = self._compute_image_fingerprint(image)
        cache_key = f"{CACHE_VERSION}-{image_hash}-{self.confidence_threshold:.3f}"

        # Fast in-memory hit
        if cache_key in self._memory_cache:
            self.logger.debug(
                "Returning cached detections from memory for cache key: %s",
                cache_key,
            )
            return self._memory_cache[cache_key]

        # Check filesystem cache
        cache_file = self.cache_dir / f"{cache_key}.json"
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as fh:
                    data = json.load(fh)

                detections = [self._detection_from_dict(d) for d in data]
                self._memory_cache[cache_key] = detections
                self.logger.debug(
                    "Returning cached detections from file for cache key: %s",
                    cache_key,
                )
                return detections
            except Exception as exc:  # narrow to IO/JSON errors is fine here
                self.logger.warning(
                    "Failed to read cache file %s (%s), performing detection",
                    cache_file,
                    exc,
                )

        self.logger.debug("Performing YOLO detection for cache key: %s", cache_key)

        orig_w, orig_h = image.size

        resized = image.resize((640, 640))

        img = np.asarray(resized, dtype=np.float32)
        img /= 255.0
        img = np.transpose(img, (2, 0, 1))
        img = np.expand_dims(img, axis=0)

        outputs = self.session.run(
            None,
            {self.input_name: img},
        )

        detections = outputs[0][0]

        scale_x = orig_w / 640.0
        scale_y = orig_h / 640.0

        result: list[Detection] = []

        for det in detections:
            x1, y1, x2, y2, conf, cls_id = det

            cls_id = int(cls_id)

            if conf < self.confidence_threshold:
                continue

            if cls_id not in self.WANTED_CLASSES:
                continue

            class_name = self.WANTED_CLASSES[cls_id]

            self.logger.info(f"Object detected: {class_name}: {conf:.3f}")

            result.append(
                Detection(
                    class_name=class_name,
                    confidence=float(conf),
                    bbox=(
                        float(x1 * scale_x),
                        float(y1 * scale_y),
                        float(x2 * scale_x),
                        float(y2 * scale_y),
                    ),
                )
            )

        # Persist to filesystem (atomic write) and memory cache
        try:
            serial = [self._detection_to_dict(d) for d in result]
            tmp_path = cache_file.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(serial, fh, ensure_ascii=False)
            os.replace(tmp_path, cache_file)
        except Exception as exc:  # do not raise for cache write failures
            self.logger.warning("Failed to write cache file %s (%s)", cache_file, exc)

        self._memory_cache[cache_key] = result
        return result

    def clear_cache(self, key: str | None = None) -> None:
        """Clear the detector cache.

        If key is None, remove all cache files and clear in-memory cache.
        If key is provided, remove only the corresponding cache entry.
        """
        # Clear in-memory cache
        if key is None:
            self._memory_cache.clear()
        else:
            self._memory_cache.pop(key, None)

        # Clear filesystem cache
        try:
            if key is None:
                for file in self.cache_dir.glob("*.json"):
                    try:
                        file.unlink()
                    except Exception:
                        self.logger.debug("Failed to remove cache file %s", file)
            else:
                file = self.cache_dir / f"{key}.json"
                if file.exists():
                    try:
                        file.unlink()
                    except Exception:
                        self.logger.debug("Failed to remove cache file %s", file)
        except Exception as exc:
            self.logger.warning("Failed clearing cache in %s (%s)", self.cache_dir, exc)

    def _detection_to_dict(self, det: Detection) -> dict:
        """Serialize a Detection to a JSON-serializable dict."""
        return {
            "class_name": det.class_name,
            "confidence": float(det.confidence),
            "bbox": [float(x) for x in det.bbox],
        }

    def _detection_from_dict(self, data: dict) -> Detection:
        """Deserialize a dict into a Detection."""
        return Detection(
            class_name=str(data["class_name"]),
            confidence=float(data["confidence"]),
            bbox=tuple(float(x) for x in data["bbox"]),
        )

    def _compute_image_fingerprint(self, image: Image.Image) -> str:
        """Compute a fast, stable fingerprint for an image.

        Delegates to :func:`compute_image_fingerprint` so the algorithm can be
        tested without loading the ONNX model.
        """
        return compute_image_fingerprint(image)


def build_object_detector(
    *,
    enabled: bool,
    model_path: Path | str | None,
) -> ObjectDetector | None:
    """Return a configured detector, or ``None`` when it should not be used.

    Loading the ONNX model is comparatively expensive, so callers should cache
    the returned instance. ``None`` is returned when detection is disabled, no
    model path is configured, the file is missing, or the model cannot be
    loaded; rendering then falls back to plain geometric cropping.

    The per-image detection cache is stored under the application cache
    directory (``cache_dir/detector``) instead of the system temp directory so
    results survive process restarts and temp-directory cleanup.

    Args:
        enabled: Whether object detection is switched on globally.
        model_path: Filesystem path to the YOLO ONNX model.

    Returns:
        A ready-to-use :class:`ObjectDetector`, or ``None``.
    """
    if not enabled or model_path is None:
        return None

    path = Path(model_path)
    if not path.is_file():
        return None

    logger = get_logger("base")
    try:
        return ObjectDetector(model_path=str(path), cache_dir=app_cache_dir() / "detector")
    except Exception:
        logger.warning("Failed to load object detection model at %s", path, exc_info=True)
        return None
