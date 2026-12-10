"""Page-size presets for the weekly desk calendar from wir-machen-druck.de.

Each preset carries the finished (trim) size and the data format
(finished size plus 3 mm bleed on every side). Selecting a preset in the
project forms fills the width/height fields with the data format, which is
what the renderer uses as page size. The preset itself is not persisted:
the width/height values remain the source of truth, so any size can still
be entered freely ("custom").
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PageSizePreset:
    """One selectable page-size preset; ``width``/``height`` are the data format."""

    key: str
    label: str
    trim_width: int
    trim_height: int
    width: int
    height: int

    @property
    def is_custom(self) -> bool:
        """Return whether this is the free-form custom entry."""
        return self.key == CUSTOM_PAGE_SIZE_PRESET


CUSTOM_PAGE_SIZE_PRESET = "custom"

_CUSTOM = PageSizePreset(CUSTOM_PAGE_SIZE_PRESET, "Custom", 0, 0, 0, 0)

_PAGE_SIZE_PRESETS = (
    PageSizePreset("din-a5-landscape", "DIN A5 landscape (210 × 148 mm)", 210, 148, 216, 154),
    PageSizePreset("din-a4-landscape", "DIN A4 landscape (297 × 210 mm)", 297, 210, 303, 216),
    PageSizePreset("din-long-landscape", "DIN long landscape (210 × 105 mm)", 210, 105, 216, 111),
    PageSizePreset("square-148", "Square 148 mm (148 × 148 mm)", 148, 148, 154, 154),
    PageSizePreset("square-210", "Square 210 mm (210 × 210 mm)", 210, 210, 216, 216),
    PageSizePreset("din-a5-portrait", "DIN A5 portrait (148 × 210 mm)", 148, 210, 154, 216),
)


def page_size_preset_options() -> tuple[PageSizePreset, ...]:
    """Return the selectable presets in display order, custom first."""
    return (_CUSTOM, *_PAGE_SIZE_PRESETS)


def page_size_preset_by_key(key: str) -> PageSizePreset | None:
    """Return the preset for ``key`` or ``None`` when it is not a known preset."""
    for preset in page_size_preset_options():
        if preset.key == key:
            return preset
    return None


def preset_key_for_size(width: int, height: int) -> str:
    """Return the preset key matching a data-format size, else ``"custom"``."""
    for preset in _PAGE_SIZE_PRESETS:
        if preset.width == width and preset.height == height:
            return preset.key
    return CUSTOM_PAGE_SIZE_PRESET


__all__ = [
    "CUSTOM_PAGE_SIZE_PRESET",
    "PageSizePreset",
    "page_size_preset_by_key",
    "page_size_preset_options",
    "preset_key_for_size",
]
