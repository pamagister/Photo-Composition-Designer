"""Fill empty page descriptions with place names derived from photo GPS data.

Reverse geocoding is delegated to the geopy ``Nominatim`` geocoder. Results
are cached in the workspace database (``geocode_cache`` table) instead of a
volatile in-memory cache: labels then survive restarts, are shared across
projects, and repeated runs do not re-hit Nominatim's 1 request/second
usage policy. The cache key is a 0.01-degree grid cell (roughly 1.1 km of
latitude), the same raster the fs-tool photosort uses; finer cells would
multiply network calls without changing the place name, coarser cells
would name neighbouring towns incorrectly. Only successful labels are
cached, so failures are retried on the next run.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Protocol

from photo_composition_designer.core.errors import ProjectError
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.project.repositories import (
    AssignmentRepository,
    GeocodeCacheRepository,
    PageRepository,
    PhotoRepository,
    ProjectRepository,
)

#: Grid resolution of the cache raster: 100 cells per degree (~1.1 km).
CELL_SCALE = 100

#: Minimum spacing between network calls, per the Nominatim usage policy.
MIN_INTERVAL_S = 1.1

#: Total lookup attempts per cell before giving up (with exponential backoff).
MAX_ATTEMPTS = 3

#: Seconds a single Nominatim request may take before it counts as failed.
REQUEST_TIMEOUT_S = 10.0

_CITY_KEYS = ("city", "town", "village", "municipality", "hamlet")
_REGION_KEYS = ("state", "region", "county")


def geocode_cell(lat: float, lon: float) -> tuple[int, int]:
    """Return the integer grid-cell key for a coordinate.

    Cells are ``round(lat * CELL_SCALE)`` / ``round(lon * CELL_SCALE)``, so
    the key is exact in SQL and all photos inside one cell share one label.
    """
    return (round(lat * CELL_SCALE), round(lon * CELL_SCALE))


def _first_value(address: Mapping[str, object], keys: tuple[str, ...]) -> str:
    """Return the first non-empty string value among ``keys``."""
    for key in keys:
        value = address.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def label_from_address(address: Mapping[str, object]) -> str:
    """Build a page-description label from a Nominatim address mapping.

    The label is ``"<city>, <region>, <country>"`` with missing parts
    dropped and duplicates (e.g. a city-state appearing as both city and
    region) collapsed. Returns an empty string when no part is present.
    """
    parts = [
        _first_value(address, _CITY_KEYS),
        _first_value(address, _REGION_KEYS),
        _first_value(address, ("country",)),
    ]
    unique: list[str] = []
    seen: set[str] = set()
    for part in parts:
        folded = part.casefold()
        if part and folded not in seen:
            seen.add(folded)
            unique.append(part)
    return ", ".join(unique)


class ReverseGeocoder(Protocol):
    """Lookup returning the Nominatim address mapping for a coordinate."""

    def reverse_address(self, lat: float, lon: float) -> Mapping[str, object] | None:
        """Return the address components for ``(lat, lon)``, or ``None``."""
        ...


class NominatimReverseGeocoder:
    """Throttled, retrying reverse geocoder backed by geopy/Nominatim."""

    def __init__(
        self,
        language: str = "de",
        *,
        user_agent: str = "photo-composition-designer",
        min_interval_s: float = MIN_INTERVAL_S,
        max_attempts: int = MAX_ATTEMPTS,
        timeout_s: float = REQUEST_TIMEOUT_S,
        inner: object | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._language = language
        self._user_agent = user_agent
        self._min_interval_s = min_interval_s
        self._max_attempts = max_attempts
        self._timeout_s = timeout_s
        self._inner = inner
        self._inner_failed = False
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request_at: float | None = None

    def _ensure_inner(self) -> object | None:
        """Create the geopy geocoder lazily; ``None`` if geopy is unavailable."""
        if self._inner is not None or self._inner_failed:
            return self._inner
        try:
            from geopy.geocoders import Nominatim

            self._inner = Nominatim(user_agent=self._user_agent)
        except Exception:  # noqa: BLE001 - geocoding must never break the GUI
            self._inner_failed = True
            return None
        return self._inner

    def _throttle(self) -> None:
        """Wait until the minimum interval since the last request has passed."""
        if self._last_request_at is None:
            return
        wait = self._min_interval_s - (self._monotonic() - self._last_request_at)
        if wait > 0:
            self._sleep(wait)

    def reverse_address(self, lat: float, lon: float) -> Mapping[str, object] | None:
        """Return the address mapping for a coordinate, retrying on failure."""
        inner = self._ensure_inner()
        if inner is None:
            return None
        for attempt in range(self._max_attempts):
            self._throttle()
            try:
                location = inner.reverse(  # type: ignore[attr-defined]
                    (lat, lon),
                    language=self._language,
                    exactly_one=True,
                    timeout=self._timeout_s,
                )
            except Exception:  # noqa: BLE001 - any geocoder failure is retried
                location = None
            self._last_request_at = self._monotonic()
            address = getattr(location, "raw", {}).get("address") if location else None
            if isinstance(address, Mapping):
                return address
            if attempt + 1 < self._max_attempts:
                self._sleep(2**attempt)
        return None


def make_nominatim_geocoder(language: str) -> NominatimReverseGeocoder:
    """Create the production Nominatim-backed reverse geocoder."""
    return NominatimReverseGeocoder(language=language or "de")


class DescriptionFromGpsService:
    """Fill still-empty page descriptions from the GPS data of their photos."""

    def __init__(self, database: WorkspaceDatabase, geocoder: ReverseGeocoder) -> None:
        self._database = database
        self._geocoder = geocoder

    def fill_empty_descriptions(self, project_id: int) -> int:
        """Generate descriptions for every page of the project lacking one.

        Only pages whose description is empty are touched; existing text is
        never overwritten. Labels come from the persistent geocode cache
        when available and are combined per page in slot order,
        de-duplicated and joined with ``"; "``. Pages without any GPS photo
        (or without a successful lookup) stay empty.

        Returns the number of pages that received a description.
        """
        filled = 0
        for page_id, coordinates in self._pages_with_gps(project_id):
            labels = self._labels_for(coordinates)
            if not labels:
                continue
            with self._database.transaction() as connection:
                pages = PageRepository(connection)
                page = pages.get(page_id)
                if page is None or page.description != "":
                    continue
                pages.update_description(page_id, "; ".join(labels))
                filled += 1
        return filled

    def _pages_with_gps(self, project_id: int) -> list[tuple[int, list[tuple[float, float]]]]:
        """Collect empty pages and the GPS coordinates of their assigned photos."""
        with self._database.transaction() as connection:
            if ProjectRepository(connection).get(project_id) is None:
                raise ProjectError(f"project {project_id} does not exist")
            pages: list[tuple[int, list[tuple[float, float]]]] = []
            for page in PageRepository(connection).list(project_id):
                if page.description != "":
                    continue
                assignments = AssignmentRepository(connection).list_by_page(page.id)
                photos = PhotoRepository(connection).get_many(
                    [assignment.photo_id for assignment in assignments]
                )
                coordinates: list[tuple[float, float]] = []
                for assignment in assignments:
                    photo = photos.get(assignment.photo_id)
                    if photo is None or photo.gps_lat is None or photo.gps_lon is None:
                        continue
                    coordinates.append((photo.gps_lat, photo.gps_lon))
                if coordinates:
                    pages.append((page.id, coordinates))
            return pages

    def _labels_for(self, coordinates: list[tuple[float, float]]) -> list[str]:
        """Resolve the distinct place labels for a page's coordinates."""
        labels: list[str] = []
        seen_cells: set[tuple[int, int]] = set()
        for lat, lon in coordinates:
            cell = geocode_cell(lat, lon)
            if cell in seen_cells:
                continue
            seen_cells.add(cell)
            label = self._label_for_cell(cell, lat, lon)
            if label and label not in labels:
                labels.append(label)
        return labels

    def _label_for_cell(self, cell: tuple[int, int], lat: float, lon: float) -> str:
        """Return the cached label for a cell, looking it up online on a miss."""
        with self._database.transaction() as connection:
            cached = GeocodeCacheRepository(connection).get(cell[0], cell[1])
        if cached is not None:
            return cached
        address = self._geocoder.reverse_address(lat, lon)
        if address is None:
            return ""
        label = label_from_address(address)
        if label:
            with self._database.transaction() as connection:
                GeocodeCacheRepository(connection).put(cell[0], cell[1], label)
        return label
