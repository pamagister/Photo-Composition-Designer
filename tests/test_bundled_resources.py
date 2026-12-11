"""Tests that bundled resources ship inside the installed package.

Regression guard: wheels built from the repo root layout omitted
``res/maps/`` shapefiles and the bundled ``*.ini`` files, so map pages
failed (and preview polls looped) in PyPI installs while PyInstaller
builds worked. ``get_base_path()`` must resolve inside the package and
every bundled file must be covered by ``[tool.setuptools.package-data]``.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path

import tomllib

from photo_composition_designer.core.helpers import get_base_path
from photo_composition_designer.core.locations import Locations

_PACKAGE_DIR = Path(__file__).resolve().parent.parent / "src" / "photo_composition_designer"
_MAP_FILES = (
    "ne_50m_admin_0_countries/ne_50m_admin_0_countries.shp",
    "ne_50m_admin_0_countries/ne_50m_admin_0_countries.shx",
    "ne_50m_admin_0_countries/ne_50m_admin_0_countries.dbf",
    "ne_50m_admin_0_countries/ne_50m_admin_0_countries.prj",
    "ne_50m_admin_0_countries/ne_50m_admin_0_countries.cpg",
    ("ne_50m_rivers_lake_centerlines_scale_rank/ne_50m_rivers_lake_centerlines_scale_rank.shp"),
)


def _package_data_patterns() -> list[str]:
    pyproject = tomllib.loads(
        (_PACKAGE_DIR.parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    )
    return list(pyproject["tool"]["setuptools"]["package-data"]["photo_composition_designer"])


def test_get_base_path_resolves_bundled_resources_inside_package() -> None:
    base = get_base_path()
    for name in ("anniversaries.ini", "locations_en.ini", "locations_de.ini"):
        assert (base / name).is_file(), name
    for relative in _MAP_FILES:
        assert (base / "res" / "maps" / relative).is_file(), relative


def test_all_bundled_resource_files_are_package_data() -> None:
    patterns = _package_data_patterns()
    bundled = [
        *(p.relative_to(_PACKAGE_DIR).as_posix() for p in _PACKAGE_DIR.glob("*.ini")),
        *(
            p.relative_to(_PACKAGE_DIR).as_posix()
            for p in (_PACKAGE_DIR / "res" / "maps").glob("*/*")
            if p.is_file()
        ),
    ]
    assert bundled, "expected bundled ini and map files under the package"
    for relative in bundled:
        assert any(fnmatch.fnmatch(relative, pattern) for pattern in patterns), (
            f"{relative} is not covered by [tool.setuptools.package-data]: {patterns}"
        )


def test_bundled_locations_load_without_repo_root() -> None:
    locations = Locations()
    assert locations.locations_dict, "bundled locations_*.ini must load from the package"
    assert "berlin" in locations.locations_dict
