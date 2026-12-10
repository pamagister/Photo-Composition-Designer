"""Pure ordering helpers for the project photo inventory.

The photo strip can be ordered by capture date (the default), by file name,
or by the distribution selection score ("best"). The date order uses a
fallback chain per photo so that images without EXIF metadata still sort
sensibly:

1. EXIF/metadata capture date (``captured_at``),
2. a timestamp parsed from the file name (for example
   ``IMG_20251228_213212.jpg``, ``PXL_20251220_100328048.MP.jpg`` or
   ``signal-2026-07-14-17-11-08-367.jpg``),
3. the file modification/creation time (``mtime``).

Photos without any usable date sort last. Ties break by file name so the order
is deterministic. The module performs no I/O.
"""

from __future__ import annotations

import re
from datetime import datetime

from photo_composition_designer.project.models import PhotoAsset

#: Sort the photo strip by capture date (default).
SORT_DATE = "date"

#: Sort the photo strip by file name.
SORT_NAME = "name"

#: Sort the photo strip by descending distribution selection score.
SORT_BEST = "best"

#: Recognised sort keys mapped to their canonical value.
_SORT_KEYS = frozenset({SORT_DATE, SORT_NAME, SORT_BEST})

# File-name timestamp patterns, tried in priority order. Each named group is
# validated by the ``datetime`` constructor, so impossible dates are rejected.
_FILENAME_PATTERNS: tuple[re.Pattern[str], ...] = (
    # 2026-07-14-17-11-08, 2026-07-14_17.11.08, 2026-07-14T17:11:08
    re.compile(
        r"(?<!\d)(?P<year>\d{4})[-_.](?P<month>\d{2})[-_.](?P<day>\d{2})"
        r"[ _T-](?P<hour>\d{2})[-_.:]?(?P<minute>\d{2})[-_.:]?(?P<second>\d{2})"
    ),
    # 20260714_171108, 20260714-171108, 20260714 171108
    re.compile(
        r"(?<!\d)(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})"
        r"[ _-](?P<hour>\d{2})(?P<minute>\d{2})(?P<second>\d{2})"
    ),
    # Date only with separators: 2026-07-14, 2026_07_14, 2026.07.14
    re.compile(r"(?<!\d)(?P<year>\d{4})[-_.](?P<month>\d{2})[-_.](?P<day>\d{2})(?!\d)"),
    # Date only compact: 20260714
    re.compile(r"(?<!\d)(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})(?!\d)"),
)


def normalize_sort_key(value: str | None) -> str:
    """Return a recognised sort key, defaulting to :data:`SORT_DATE`."""
    return value if value in _SORT_KEYS else SORT_DATE


def parse_filename_datetime(filename: str) -> datetime | None:
    """Return a timestamp parsed from ``filename`` or ``None``.

    Several common camera and messenger naming schemes are recognised. The
    first pattern that yields a valid calendar date and time wins.
    """
    for pattern in _FILENAME_PATTERNS:
        match = pattern.search(filename)
        if match is None:
            continue
        parts = match.groupdict()
        try:
            return datetime(
                year=int(parts["year"]),
                month=int(parts["month"]),
                day=int(parts["day"]),
                hour=int(parts.get("hour") or 0),
                minute=int(parts.get("minute") or 0),
                second=int(parts.get("second") or 0),
            )
        except ValueError:
            continue
    return None


def effective_timestamp(photo: PhotoAsset) -> float | None:
    """Return the best-effort capture timestamp for ``photo``.

    Resolution order is ``captured_at``, then a file-name timestamp, then
    ``mtime``. ``None`` is returned when no usable value is available.
    """
    if photo.captured_at:
        try:
            return datetime.fromisoformat(photo.captured_at).timestamp()
        except (ValueError, OSError, OverflowError):
            pass
    parsed = parse_filename_datetime(photo.filename)
    if parsed is not None:
        try:
            return parsed.timestamp()
        except (ValueError, OSError, OverflowError):
            pass
    if photo.mtime is not None:
        return float(photo.mtime)
    return None


def sort_photos(
    photos: list[PhotoAsset],
    key: str | None,
    scores: dict[int, float] | None = None,
) -> list[PhotoAsset]:
    """Return ``photos`` ordered by ``key`` without mutating the input.

    ``key`` is ``"date"`` (default), ``"name"`` or ``"best"``. Unrecognised
    values fall back to date order. For ``"best"``, ``scores`` maps photo ids
    to selection scores (see ``distribution.selection_scores``); photos are
    ordered by descending score with the distribution tie-break (capture
    date, then photo id). Photos without a score sort last, in the same
    tie-break order.
    """
    normalized = normalize_sort_key(key)
    if normalized == SORT_NAME:
        return sorted(photos, key=lambda photo: (photo.filename.lower(), photo.relative_path))
    if normalized == SORT_BEST:
        scored = scores if scores is not None else {}
        return sorted(photos, key=lambda photo: _best_sort_key(photo, scored))
    return sorted(photos, key=_date_sort_key)


def _best_sort_key(
    photo: PhotoAsset, scores: dict[int, float]
) -> tuple[bool, float, datetime, int]:
    """Return the distribution ranking key for ``photo`` under ``scores``."""
    return (
        photo.id not in scores,
        -scores.get(photo.id, 0.0),
        _captured_at(photo) or datetime.max,
        photo.id,
    )


def _captured_at(photo: PhotoAsset) -> datetime | None:
    """Return the parsed ``captured_at`` value or ``None`` when unusable."""
    if not photo.captured_at:
        return None
    try:
        return datetime.fromisoformat(photo.captured_at)
    except ValueError:
        return None


def _date_sort_key(photo: PhotoAsset) -> tuple[bool, float, str, str]:
    """Return a sort key placing dated photos first, then by file name."""
    timestamp = effective_timestamp(photo)
    return (
        timestamp is None,
        timestamp if timestamp is not None else 0.0,
        photo.filename.lower(),
        photo.relative_path,
    )


__all__ = [
    "SORT_BEST",
    "SORT_DATE",
    "SORT_NAME",
    "effective_timestamp",
    "normalize_sort_key",
    "parse_filename_datetime",
    "sort_photos",
]
