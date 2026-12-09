"""Shared Jinja2 template environment for the local web application."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from photo_composition_designer.project.models import PhotoAsset

BASE_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _format_file_size(file_size: int) -> str:
    """Return a file size in bytes as a short human-readable string."""
    size = float(file_size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"  # pragma: no cover - loop always returns above


def _format_captured_at(captured_at: str) -> str:
    """Return an ISO capture timestamp as ``YYYY-MM-DD HH:MM`` when parseable."""
    try:
        parsed = datetime.fromisoformat(captured_at)
    except ValueError:
        return captured_at.replace("T", " ")[:16]
    return parsed.strftime("%Y-%m-%d %H:%M")


def photo_meta_line(photo: PhotoAsset | None) -> str:
    """Return the one-line metadata summary for a photo, or an empty string.

    The line combines the filename, capture date/time, pixel dimensions,
    file size, format and GPS coordinates. Fields without a known value are
    omitted so the line only shows data the project actually recorded.
    """
    if photo is None:
        return ""
    parts = [photo.filename]
    if photo.captured_at:
        parts.append(_format_captured_at(photo.captured_at))
    if photo.width > 0 and photo.height > 0:
        parts.append(f"{photo.width} × {photo.height} px")
    if photo.file_size > 0:
        parts.append(_format_file_size(photo.file_size))
    suffix = Path(photo.filename).suffix.lstrip(".").upper()
    if suffix:
        parts.append(suffix)
    if photo.gps_lat is not None and photo.gps_lon is not None:
        parts.append(f"{photo.gps_lat:.4f}, {photo.gps_lon:.4f}")
    return " · ".join(parts)


TEMPLATES.env.filters["photo_meta"] = photo_meta_line
