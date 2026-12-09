"""Tests for layout loading, validation and slot-aware rendering."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from photo_composition_designer.core.settings import Settings
from photo_composition_designer.layouts.loader import (
    LayoutValidationError,
    load_catalogue,
    load_layout_file,
    validate_layout,
)
from photo_composition_designer.render.slot_renderer import SlotAwareRenderer, SlotPhoto


def test_catalogue_loads_curated_layouts() -> None:
    catalogue = load_catalogue()
    assert {
        "single_full",
        "two_columns",
        "two_rows",
        "three_equal",
        "four_quadrants",
        "portrait_two_landscapes",
        "four_staggered_x",
        "four_staggered_y",
        "five_two_three",
        "five_split_center",
        "large_left_four_tiles",
        "large_right_four_tiles",
        "large_left_three_tiles",
        "large_right_three_tiles",
        "tiles_3_rows_4col",
        "tiles_3_rows_5col",
        "tiles_3_rows_mixed",
        "tiles_4_rows_5col",
        "tiles_4_rows_6col",
        "tiles_4_rows_mixed",
        "tiles_5_rows_5col",
        "tiles_5_rows_6col",
        "tiles_5_rows_mixed",
    } <= set(catalogue)
    assert catalogue["two_columns"].version == 1
    assert len(catalogue["two_columns"].slots) == 2
    assert len(catalogue["two_rows"].slots) == 2
    assert len(catalogue["four_staggered_x"].slots) == 4
    assert len(catalogue["four_staggered_y"].slots) == 4
    assert len(catalogue["five_two_three"].slots) == 5
    assert len(catalogue["five_split_center"].slots) == 5
    assert len(catalogue["large_left_four_tiles"].slots) == 5
    assert len(catalogue["large_right_four_tiles"].slots) == 5
    assert len(catalogue["large_left_three_tiles"].slots) == 4
    assert len(catalogue["large_right_three_tiles"].slots) == 4
    assert len(catalogue["tiles_3_rows_4col"].slots) == 12
    assert len(catalogue["tiles_3_rows_5col"].slots) == 15
    assert len(catalogue["tiles_3_rows_mixed"].slots) == 12
    assert len(catalogue["tiles_4_rows_5col"].slots) == 20
    assert len(catalogue["tiles_4_rows_6col"].slots) == 24
    assert len(catalogue["tiles_4_rows_mixed"].slots) == 24
    assert len(catalogue["tiles_5_rows_5col"].slots) == 25
    assert len(catalogue["tiles_5_rows_6col"].slots) == 30
    assert len(catalogue["tiles_5_rows_mixed"].slots) == 31


def test_every_catalogue_snapshot_roundtrips() -> None:
    for template in load_catalogue().values():
        snapshot = validate_layout(template.as_dict())
        assert snapshot == template


def test_validate_rejects_out_of_bounds_slot() -> None:
    with pytest.raises(LayoutValidationError):
        validate_layout(
            {
                "key": "bad",
                "version": 1,
                "name": "bad",
                "slots": [
                    {"key": "s", "x": 0.8, "y": 0.0, "width": 0.5, "height": 1.0},
                ],
            }
        )


def test_validate_rejects_duplicate_slot_keys() -> None:
    with pytest.raises(LayoutValidationError):
        validate_layout(
            {
                "key": "bad",
                "version": 1,
                "name": "bad",
                "slots": [
                    {"key": "s", "x": 0.0, "y": 0.0, "width": 0.5, "height": 1.0},
                    {"key": "s", "x": 0.5, "y": 0.0, "width": 0.5, "height": 1.0},
                ],
            }
        )


def test_validate_rejects_unsupported_crop_mode() -> None:
    with pytest.raises(LayoutValidationError):
        validate_layout(
            {
                "key": "bad",
                "version": 1,
                "name": "bad",
                "slots": [
                    {
                        "key": "s",
                        "x": 0.0,
                        "y": 0.0,
                        "width": 1.0,
                        "height": 1.0,
                        "crop_mode": "zoom",
                    },
                ],
            }
        )


def test_load_layout_file_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "custom.yaml"
    path.write_text(
        "key: custom\nversion: 1\nname: Custom\nslots:\n"
        "  - key: main\n    x: 0.0\n    y: 0.0\n    width: 1.0\n    height: 1.0\n",
        encoding="utf-8",
    )
    template = load_layout_file(path)
    assert template.key == "custom"
    assert template.slots[0].key == "main"


def test_slot_renderer_fills_slots(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    layout = catalogue["two_columns"]

    left = tmp_path / "left.jpg"
    right = tmp_path / "right.jpg"
    Image.new("RGB", (100, 100), (255, 0, 0)).save(left)
    Image.new("RGB", (100, 100), (0, 0, 255)).save(right)

    renderer = SlotAwareRenderer(Settings())
    page = renderer.render(
        layout,
        {"left": SlotPhoto(left), "right": SlotPhoto(right)},
        page_width=200,
        page_height=100,
        background_color=(0, 0, 0),
    )

    assert page.size == (200, 100)
    red, green, blue = page.getpixel((25, 50))
    assert red > 200 and blue < 60
    red, green, blue = page.getpixel((175, 50))
    assert blue > 200 and red < 60


def test_slot_renderer_leaves_empty_slots_as_background(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    layout = catalogue["two_columns"]
    left = tmp_path / "left.jpg"
    Image.new("RGB", (100, 100), (255, 0, 0)).save(left)

    renderer = SlotAwareRenderer(Settings())
    page = renderer.render(
        layout,
        {"left": SlotPhoto(left)},
        page_width=200,
        page_height=100,
        background_color=(0, 128, 0),
    )

    red, green, blue = page.getpixel((175, 50))
    assert (red, green, blue) == (0, 128, 0)


def test_large_photo_tile_layouts_place_slots(tmp_path: Path) -> None:
    """The large photo and the four edge tiles render at their slot centres."""
    catalogue = load_catalogue()
    settings = Settings()
    settings.layout.spacing.value = 0
    settings.layout.useRoundedCorners.value = False
    renderer = SlotAwareRenderer(settings)

    main_color = (255, 0, 0)
    tile_colors = [(0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255)]
    colors = {"main": main_color}
    colors.update({f"tile_{index + 1}": color for index, color in enumerate(tile_colors)})

    # Pixel coordinates of each slot centre on a 200x120 page.
    cases = {
        "large_left_four_tiles": {
            "main": (115, 60),
            "tile_1": (15, 15),
            "tile_2": (15, 45),
            "tile_3": (15, 75),
            "tile_4": (15, 105),
        },
        "large_right_four_tiles": {
            "main": (85, 60),
            "tile_1": (185, 15),
            "tile_2": (185, 45),
            "tile_3": (185, 75),
            "tile_4": (185, 105),
        },
    }

    for key, points in cases.items():
        layout = catalogue[key]
        assignments: dict[str, SlotPhoto] = {}
        for slot in layout.slots:
            path = tmp_path / f"{key}_{slot.key}.png"
            Image.new("RGB", (100, 100), colors[slot.key]).save(path)
            assignments[slot.key] = SlotPhoto(path)

        page = renderer.render(
            layout,
            assignments,
            page_width=200,
            page_height=120,
            background_color=(0, 0, 0),
        )

        for slot_key, (x, y) in points.items():
            assert page.getpixel((x, y)) == colors[slot_key], (key, slot_key)


def test_large_photo_three_tile_layouts_have_square_tiles() -> None:
    """Three tiles stack on one side and stay square like the four-tile variants.

    Going from four tiles (height 1/4, width 0.15) to three tiles (height 1/3)
    grows each tile height by 4/3, so the column width grows by the same
    factor (0.15 -> 0.20) to keep the tiles square.
    """
    catalogue = load_catalogue()
    cases = {
        "large_left_three_tiles": (0.0, 0.2),
        "large_right_three_tiles": (0.8, 0.0),
    }

    for key, (tile_x, main_x) in cases.items():
        layout = catalogue[key]
        slots = {slot.key: slot for slot in layout.slots}
        assert set(slots) == {"main", "tile_1", "tile_2", "tile_3"}

        main = slots["main"]
        assert (main.x, main.y, main.width, main.height) == (main_x, 0.0, 0.8, 1.0)

        for index, tile_key in enumerate(("tile_1", "tile_2", "tile_3")):
            tile = slots[tile_key]
            assert tile.x == tile_x
            assert tile.y == pytest.approx(index / 3, abs=1e-6)
            assert tile.width == 0.2
            assert tile.height == pytest.approx(1 / 3, abs=1e-6)
            # Square on the 200x120 page used by the four-tile layouts:
            # 0.2 * 200 == (1/3) * 120.
            assert tile.width * 200 == pytest.approx(tile.height * 120, abs=0.01)
