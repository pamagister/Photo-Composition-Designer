"""Tests for the pure photo-strip ordering helpers."""

from __future__ import annotations

from datetime import datetime

from photo_composition_designer.project.models import PhotoAsset
from photo_composition_designer.project.photo_sort import (
    SORT_BEST,
    SORT_DATE,
    SORT_NAME,
    effective_timestamp,
    normalize_sort_key,
    parse_filename_datetime,
    sort_photos,
)


def _photo(
    *,
    filename: str,
    captured_at: str | None = None,
    mtime: float | None = None,
    photo_id: int = 0,
) -> PhotoAsset:
    """Build a minimal photo asset for ordering tests."""
    return PhotoAsset(
        id=photo_id,
        project_id=1,
        source_root_id=1,
        relative_path=filename,
        filename=filename,
        file_size=1,
        mtime=mtime,
        digest=None,
        width=1,
        height=1,
        captured_at=captured_at,
        gps_lat=None,
        gps_lon=None,
        available=True,
        created_at="2026-01-01T00:00:00+00:00",
    )


def test_parse_filename_datetime_recognises_common_patterns() -> None:
    assert parse_filename_datetime("IMG_20251228_213212.jpg") == datetime(2025, 12, 28, 21, 32, 12)
    assert parse_filename_datetime("PXL_20251220_100328048.MP.jpg") == datetime(
        2025, 12, 20, 10, 3, 28
    )
    assert parse_filename_datetime("signal-2026-07-14-17-11-08-367.jpg") == datetime(
        2026, 7, 14, 17, 11, 8
    )
    assert parse_filename_datetime("2026-07-14 09-30-00.png") == datetime(2026, 7, 14, 9, 30, 0)
    assert parse_filename_datetime("20260714.jpg") == datetime(2026, 7, 14)
    assert parse_filename_datetime("holiday.jpg") is None


def test_parse_filename_datetime_rejects_impossible_dates() -> None:
    assert parse_filename_datetime("IMG_20251340_213212.jpg") is None


def test_effective_timestamp_prefers_captured_then_filename_then_mtime() -> None:
    captured = _photo(filename="IMG_20200101_000000.jpg", captured_at="2027-01-04T12:00:00")
    assert effective_timestamp(captured) == datetime(2027, 1, 4, 12, 0, 0).timestamp()

    from_filename = _photo(filename="IMG_20251228_213212.jpg", mtime=1.0)
    assert effective_timestamp(from_filename) == datetime(2025, 12, 28, 21, 32, 12).timestamp()

    from_mtime = _photo(filename="holiday.jpg", mtime=1000.0)
    assert effective_timestamp(from_mtime) == 1000.0

    undated = _photo(filename="holiday.jpg")
    assert effective_timestamp(undated) is None


def test_sort_photos_by_date_uses_fallback_chain_and_sorts_undated_last() -> None:
    photos = [
        _photo(filename="c.jpg", captured_at="2027-01-03T00:00:00"),
        _photo(filename="a.jpg", captured_at="2027-01-01T00:00:00"),
        _photo(filename="b.jpg", mtime=datetime(2027, 1, 2).timestamp()),
        _photo(filename="d.jpg"),
    ]

    ordered = sort_photos(photos, SORT_DATE)

    assert [photo.filename for photo in ordered] == ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]


def test_sort_photos_by_date_breaks_ties_by_filename() -> None:
    photos = [
        _photo(filename="b.jpg", captured_at="2027-01-01T00:00:00"),
        _photo(filename="a.jpg", captured_at="2027-01-01T00:00:00"),
    ]

    ordered = sort_photos(photos, SORT_DATE)

    assert [photo.filename for photo in ordered] == ["a.jpg", "b.jpg"]


def test_sort_photos_by_name_is_case_insensitive() -> None:
    photos = [
        _photo(filename="beta.jpg"),
        _photo(filename="Alpha.jpg"),
    ]

    ordered = sort_photos(photos, SORT_NAME)

    assert [photo.filename for photo in ordered] == ["Alpha.jpg", "beta.jpg"]


def test_sort_photos_does_not_mutate_input() -> None:
    photos = [
        _photo(filename="b.jpg", captured_at="2027-01-02T00:00:00"),
        _photo(filename="a.jpg", captured_at="2027-01-01T00:00:00"),
    ]

    sort_photos(photos, SORT_DATE)

    assert [photo.filename for photo in photos] == ["b.jpg", "a.jpg"]


def test_normalize_sort_key_defaults_to_date() -> None:
    assert normalize_sort_key(None) == SORT_DATE
    assert normalize_sort_key("nonsense") == SORT_DATE
    assert normalize_sort_key("name") == SORT_NAME
    assert normalize_sort_key("date") == SORT_DATE
    assert normalize_sort_key("best") == SORT_BEST


def test_sort_photos_by_best_uses_scores_then_capture_date_then_id() -> None:
    photos = [
        _photo(filename="late.jpg", photo_id=1, captured_at="2027-01-03T00:00:00"),
        _photo(filename="early.jpg", photo_id=2, captured_at="2027-01-01T00:00:00"),
        _photo(filename="top.jpg", photo_id=3, captured_at="2027-01-04T00:00:00"),
        _photo(filename="unscored.jpg", photo_id=4, captured_at="2026-01-01T00:00:00"),
    ]
    scores = {1: 0.5, 2: 0.5, 3: 0.9}

    ordered = sort_photos(photos, SORT_BEST, scores)

    assert [photo.filename for photo in ordered] == [
        "top.jpg",
        "early.jpg",
        "late.jpg",
        "unscored.jpg",
    ]


def test_sort_photos_by_best_without_scores_falls_back_to_capture_then_id() -> None:
    photos = [
        _photo(filename="b.jpg", photo_id=2, captured_at="2027-01-02T00:00:00"),
        _photo(filename="a.jpg", photo_id=1, captured_at="2027-01-02T00:00:00"),
        _photo(filename="c.jpg", photo_id=3),
    ]

    ordered = sort_photos(photos, SORT_BEST)

    assert [photo.filename for photo in ordered] == ["a.jpg", "b.jpg", "c.jpg"]
