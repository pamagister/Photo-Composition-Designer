"""Small geometry and path helpers shared across the package."""

from __future__ import annotations

import sys
from pathlib import Path


def mm_to_px(mm: float | int, dpi: float | int = 300) -> int:
    """Convert millimeters to pixels based on DPI."""
    return int(round(float(mm) * dpi / 25.4))


def get_base_path() -> Path:
    """Return the base path for bundled resources.

    Bundled resources (``res/maps/`` shapefiles and the ``*.ini`` files) live
    inside the package so wheels/PyPI installs contain them; this returns the
    package directory in a source checkout and in an installed wheel alike.
    Under PyInstaller (``sys._MEIPASS``) this points at the temporary
    extraction directory, where the Makefile places the same resources at its
    root. A legacy checkout/installer layout with ``res/`` next to the project
    root is still honoured when the package itself carries no resources.
    """
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    package_dir = Path(__file__).resolve().parent.parent
    if (package_dir / "res" / "maps").is_dir():
        return package_dir
    project_root = package_dir.parent.parent
    if (project_root / "res" / "maps").is_dir():
        return project_root
    return package_dir
