"""Tests for the wir-machen-druck weekly desk calendar page-size presets."""

from photo_composition_designer.gui.page_size_options import (
    CUSTOM_PAGE_SIZE_PRESET,
    page_size_preset_by_key,
    page_size_preset_options,
    preset_key_for_size,
)


def test_presets_match_offered_desk_calendar_data_formats():
    """Each preset stores the data format (finished size + 3 mm bleed per side)."""
    expected = {
        "din-a5-landscape": ((210, 148), (216, 154)),
        "din-a4-landscape": ((297, 210), (303, 216)),
        "din-long-landscape": ((210, 105), (216, 111)),
        "square-148": ((148, 148), (154, 154)),
        "square-210": ((210, 210), (216, 216)),
        "din-a5-portrait": ((148, 210), (154, 216)),
    }

    options = page_size_preset_options()
    assert options[0].key == CUSTOM_PAGE_SIZE_PRESET
    assert [preset.key for preset in options[1:]] == list(expected)
    for key, ((trim_width, trim_height), (width, height)) in expected.items():
        preset = page_size_preset_by_key(key)
        assert preset is not None
        assert (preset.trim_width, preset.trim_height) == (trim_width, trim_height)
        assert (preset.width, preset.height) == (width, height)
        assert preset.width == trim_width + 6
        assert preset.height == trim_height + 6


def test_preset_key_for_size_matches_data_formats_only():
    assert preset_key_for_size(216, 154) == "din-a5-landscape"
    assert preset_key_for_size(303, 216) == "din-a4-landscape"
    assert preset_key_for_size(154, 216) == "din-a5-portrait"
    # Finished sizes and free sizes are not presets.
    assert preset_key_for_size(210, 148) == CUSTOM_PAGE_SIZE_PRESET
    assert preset_key_for_size(200, 100) == CUSTOM_PAGE_SIZE_PRESET


def test_unknown_page_size_preset_key():
    assert page_size_preset_by_key("a3") is None
    assert page_size_preset_by_key("") is None
