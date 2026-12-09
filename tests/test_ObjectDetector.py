"""Tests for the ONNX-based object detector.

The detector is exercised against the flat Pixabay fixture collection in
``images/``. Specific object counts are not asserted because the fixture set
no longer contains hand-curated scenes with known object counts; the tests
verify that detection runs, produces bounding boxes and caches results.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
from PIL import Image, ImageDraw

from photo_composition_designer.render.object_detector import ObjectDetector

from .TestHelper import temp_dir

print(f"Use temp dir: {temp_dir}")


def _first_image() -> Path:
    """Return the first Pixabay JPEG in the flat fixture directory."""
    images = sorted(Path("images").glob("*.jpg"))
    assert images, "expected at least one image in images/"
    return images[0]


def test_object_detector(yolo_model_path: Path, temp_dir):
    detector = ObjectDetector(model_path=str(yolo_model_path))

    image_path = _first_image()
    img = Image.open(image_path).convert("RGB")

    detections = detector.detect(img)

    # The detector must return a list of detections (may be empty for some
    # images) and must not raise on a real photograph.
    assert isinstance(detections, list)

    draw = ImageDraw.Draw(img)
    for det in detections:
        draw.rectangle(det.bbox, outline="red", width=4)
        draw.text((det.bbox[0], det.bbox[1]), det.class_name, fill="red")

    img.save(temp_dir / f"detector_{image_path.name}")


def test_object_detector_caching(temp_dir):
    import onnxruntime as ort

    mock_session = MagicMock()
    mock_input = MagicMock()
    mock_input.name = "input"
    mock_session.get_inputs.return_value = [mock_input]
    mock_session.run = MagicMock(
        return_value=[np.array([[[10.0, 20.0, 100.0, 120.0, 0.9, 0.0]]], dtype=np.float32)]
    )

    ort.InferenceSession = lambda *args, **kwargs: mock_session
    model_path = str(Path(temp_dir) / "model.onnx")

    detector = ObjectDetector(model_path=model_path, confidence_threshold=0.5, cache_dir=temp_dir)
    detector.clear_cache()

    dummy_image = Image.open(_first_image()).convert("RGB")

    detector.detect(dummy_image)
    assert mock_session.run.call_count == 1

    detector2 = ObjectDetector(model_path=model_path, confidence_threshold=0.5, cache_dir=temp_dir)
    detector2.detect(dummy_image)
    assert mock_session.run.call_count == 1

    json_files = list(Path(temp_dir).glob("*.json"))
    assert len(json_files) >= 1

    detector.clear_cache()
    assert not any(Path(temp_dir).glob("*.json"))

    detector3 = ObjectDetector(model_path=model_path, confidence_threshold=0.5, cache_dir=temp_dir)
    detector3.detect(dummy_image)
    assert mock_session.run.call_count == 2


def test_fingerprint_is_stable_and_full_image():
    """The fingerprint is deterministic and covers the whole image (P1-W03)."""
    from photo_composition_designer.render.object_detector import compute_image_fingerprint

    image = Image.new("RGB", (200, 150), (10, 20, 30))
    assert compute_image_fingerprint(image) == compute_image_fingerprint(image)

    # Same size but different content must produce a different fingerprint.
    changed = Image.new("RGB", (200, 150), (10, 20, 30))
    for x in range(0, 60):
        for y in range(0, 60):
            changed.putpixel((x, y), (250, 250, 250))
    assert compute_image_fingerprint(changed) != compute_image_fingerprint(image)

    # A different size must also change the fingerprint.
    resized = image.resize((201, 150))
    assert compute_image_fingerprint(resized) != compute_image_fingerprint(image)


def test_fingerprint_detects_change_outside_centre():
    """A same-size edit away from the centre changes the fingerprint.

    This guards against a crop-based fingerprint that would reuse detections for
    photos that differ only outside a sampled region.
    """
    from photo_composition_designer.render.object_detector import compute_image_fingerprint

    base = Image.new("RGB", (300, 200), (0, 0, 0))
    edited = base.copy()
    draw = ImageDraw.Draw(edited)
    # Paint a block in the bottom-right corner, far from the centre.
    draw.rectangle((240, 150, 299, 199), fill=(255, 255, 255))

    assert compute_image_fingerprint(base) != compute_image_fingerprint(edited)


def _mock_detector_session(monkeypatch, detections):
    """Patch ``ort.InferenceSession`` so no real ONNX model is required.

    Returns the shared mock session so callers can count ``run`` invocations
    across detector instances (a fresh instance simulates a new session).
    """
    from unittest.mock import MagicMock

    import onnxruntime as ort

    mock_session = MagicMock()
    mock_input = MagicMock()
    mock_input.name = "input"
    mock_session.get_inputs.return_value = [mock_input]
    mock_session.run = MagicMock(return_value=[detections])
    monkeypatch.setattr(ort, "InferenceSession", lambda *args, **kwargs: mock_session)
    return mock_session


def _render_slot(renderer, layout, photo_path, page_width, page_height):
    """Render one slot with the given photo and return the page image."""
    from photo_composition_designer.render.slot_renderer import SlotPhoto

    return renderer.render(
        layout,
        {"main": SlotPhoto(photo_path)},
        page_width=page_width,
        page_height=page_height,
        background_color=(0, 0, 0),
    )


def test_detector_cache_reuses_across_slot_geometries_and_session(tmp_path, monkeypatch):
    """Same photo at two slot geometries across two detector instances (new session)
    triggers detection exactly once.

    The disk cache is keyed by photo content (whole image), so it is independent
    of slot geometry and survives a fresh detector instance over the same cache
    directory. This proves no duplicate per-geometry detection occurs.
    """
    import numpy as np

    from photo_composition_designer.core.settings import Settings
    from photo_composition_designer.layouts.loader import LayoutTemplate, SlotTemplate
    from photo_composition_designer.render.object_detector import ObjectDetector
    from photo_composition_designer.render.slot_renderer import SlotAwareRenderer

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (400, 300), (120, 160, 200)).save(photo)

    detections = np.array([[[10.0, 20.0, 100.0, 120.0, 0.9, 0.0]]], dtype=np.float32)
    mock_session = _mock_detector_session(monkeypatch, detections)

    cache_dir = tmp_path / "detector-cache"

    narrow = LayoutTemplate(
        key="narrow",
        version=1,
        name="Narrow",
        slots=(SlotTemplate("main", 0.0, 0.0, 0.5, 1.0),),
    )
    wide = LayoutTemplate(
        key="wide",
        version=1,
        name="Wide",
        slots=(SlotTemplate("main", 0.0, 0.0, 1.0, 0.5),),
    )

    # First render: narrow slot, first detector instance (cold).
    detector1 = ObjectDetector(model_path=str(tmp_path / "model.onnx"), cache_dir=cache_dir)
    renderer1 = SlotAwareRenderer(Settings(), object_detector=detector1)
    _render_slot(renderer1, narrow, photo, 200, 200)
    assert mock_session.run.call_count == 1

    # Second render: wide slot, fresh detector instance = new session over the
    # same cache dir. Same photo content => same fingerprint => disk cache hit,
    # so no new detection despite different geometry and a new instance.
    detector2 = ObjectDetector(model_path=str(tmp_path / "model.onnx"), cache_dir=cache_dir)
    renderer2 = SlotAwareRenderer(Settings(), object_detector=detector2)
    _render_slot(renderer2, wide, photo, 400, 100)
    assert mock_session.run.call_count == 1


def test_detector_cache_redetects_after_file_change(tmp_path, monkeypatch):
    """Changing the photo (size/mtime/content) invalidates the cache and re-detects."""
    import numpy as np

    from photo_composition_designer.core.settings import Settings
    from photo_composition_designer.layouts.loader import LayoutTemplate, SlotTemplate
    from photo_composition_designer.render.object_detector import ObjectDetector
    from photo_composition_designer.render.slot_renderer import SlotAwareRenderer

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (400, 300), (120, 160, 200)).save(photo)

    detections = np.array([[[10.0, 20.0, 100.0, 120.0, 0.9, 0.0]]], dtype=np.float32)
    mock_session = _mock_detector_session(monkeypatch, detections)
    cache_dir = tmp_path / "detector-cache"

    layout = LayoutTemplate(
        key="main",
        version=1,
        name="Main",
        slots=(SlotTemplate("main", 0.0, 0.0, 1.0, 1.0),),
    )

    # Cold render populates the disk cache.
    detector1 = ObjectDetector(model_path=str(tmp_path / "model.onnx"), cache_dir=cache_dir)
    renderer1 = SlotAwareRenderer(Settings(), object_detector=detector1)
    _render_slot(renderer1, layout, photo, 200, 200)
    assert mock_session.run.call_count == 1

    # Rewrite the photo with different size and content (mtime_ns + size change).
    Image.new("RGB", (500, 400), (200, 50, 80)).save(photo)

    # Fresh detector instance over the same cache dir: fingerprint changed =>
    # cache miss => re-detection.
    detector2 = ObjectDetector(model_path=str(tmp_path / "model.onnx"), cache_dir=cache_dir)
    renderer2 = SlotAwareRenderer(Settings(), object_detector=detector2)
    _render_slot(renderer2, layout, photo, 200, 200)
    assert mock_session.run.call_count == 2


def test_detector_cache_corrupt_entry_is_miss_not_error(tmp_path, monkeypatch):
    """A corrupt cache file is treated as a miss: detection runs and no error
    propagates; the corrupt entry is overwritten with valid data."""
    import numpy as np

    from photo_composition_designer.render.object_detector import (
        CACHE_VERSION,
        ObjectDetector,
        compute_image_fingerprint,
    )

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (400, 300), (120, 160, 200)).save(photo)
    image = Image.open(photo).convert("RGB")

    detections = np.array([[[10.0, 20.0, 100.0, 120.0, 0.9, 0.0]]], dtype=np.float32)
    mock_session = _mock_detector_session(monkeypatch, detections)
    cache_dir = tmp_path / "detector-cache"

    detector = ObjectDetector(model_path=str(tmp_path / "model.onnx"), cache_dir=cache_dir)

    # Corrupt the cache file the detector will look up for this photo.
    fingerprint = compute_image_fingerprint(image)
    cache_key = f"{CACHE_VERSION}-{fingerprint}-{detector.confidence_threshold:.3f}"
    cache_file = cache_dir / f"{cache_key}.json"
    cache_file.write_text("this is not valid json {{{", encoding="utf-8")

    # Must fall back to live detection and return detections without raising.
    result = detector.detect(image)
    assert mock_session.run.call_count == 1
    assert isinstance(result, list)
    assert len(result) == 1
