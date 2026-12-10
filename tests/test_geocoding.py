"""Tests for filling empty page descriptions from photo GPS coordinates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from photo_composition_designer.core.appdata import data_dir
from photo_composition_designer.core.errors import ProjectError
from photo_composition_designer.db.schema import (
    MIGRATIONS,
    WorkspaceDatabase,
    connect,
    ensure_schema,
    read_version,
    write_version,
)
from photo_composition_designer.gui.app import create_app
from photo_composition_designer.gui.settings import GuiSettings
from photo_composition_designer.project.geocoding import (
    DescriptionFromGpsService,
    NominatimReverseGeocoder,
    geocode_cell,
    label_from_address,
)
from photo_composition_designer.project.models import CalendarPage, LayoutDefinition, Project
from photo_composition_designer.project.repositories import (
    AssignmentRepository,
    GeocodeCacheRepository,
    LayoutRepository,
    PageRepository,
    PhotoRepository,
    SourceRootRepository,
)
from tests.project_test_helpers import (
    add_source_root,
    make_layout,
    make_photo,
    make_project,
    make_service,
)

HEIDELBERG = (49.4878, 8.4660)
HEIDELBERG_NEARBY = (49.4881, 8.4662)  # same 0.01-degree cell as above
MANNHEIM = (49.5230, 8.5220)  # different cell than Heidelberg, same label below
FREIBURG = (47.9990, 7.8421)

HEIDELBERG_ADDRESS = {
    "city": "Heidelberg",
    "state": "Baden-Württemberg",
    "country": "Deutschland",
}
HEIDELBERG_LABEL = "Heidelberg, Baden-Württemberg, Deutschland"
FREIBURG_ADDRESS = {"city": "Freiburg", "state": "Baden-Württemberg", "country": "Deutschland"}
FREIBURG_LABEL = "Freiburg, Baden-Württemberg, Deutschland"


class FakeGeocoder:
    """Reverse geocoder stub keyed by grid cell; records every lookup."""

    def __init__(self, addresses: dict[tuple[int, int], dict[str, str] | None]) -> None:
        self._addresses = addresses
        self.calls: list[tuple[float, float]] = []

    def reverse_address(self, lat: float, lon: float) -> dict[str, str] | None:
        self.calls.append((lat, lon))
        return self._addresses.get(geocode_cell(lat, lon))


@dataclass
class SeededProject:
    database: WorkspaceDatabase
    project: Project
    pages: list[CalendarPage]
    layout: LayoutDefinition
    root_id: int


def _seed(tmp_path: Path, *, slot_count: int = 2, page_count: int = 2) -> SeededProject:
    database = WorkspaceDatabase(tmp_path / "workspace.sqlite3")
    project = make_project(make_service(database), page_count=page_count)
    connection = database.connect()
    root = add_source_root(SourceRootRepository(connection), project.id)
    layout = make_layout(LayoutRepository(connection), slot_count=slot_count)
    pages = PageRepository(connection).list(project.id)
    for page in pages:
        PageRepository(connection).set_layout(page.id, layout.id, layout.version)
    connection.commit()
    return SeededProject(database, project, pages, layout, root.id)


def _assign_photo(
    seeded: SeededProject,
    page: CalendarPage,
    slot_index: int,
    name: str,
    lat: float | None,
    lon: float | None,
) -> None:
    connection = seeded.database.connect()
    photo = make_photo(
        PhotoRepository(connection),
        seeded.project.id,
        seeded.root_id,
        relative_path=name,
        gps_lat=lat,
        gps_lon=lon,
    )
    AssignmentRepository(connection).assign(
        seeded.project.id, page.id, seeded.layout.slots[slot_index].id, photo.id
    )
    connection.commit()


def _description(database: WorkspaceDatabase, page_id: int) -> str:
    page = PageRepository(database.connect()).get(page_id)
    assert page is not None
    return page.description


def _cache(database: WorkspaceDatabase) -> GeocodeCacheRepository:
    return GeocodeCacheRepository(database.connect())


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_geocode_cell_uses_0_01_degree_grid():
    assert geocode_cell(*HEIDELBERG) == (4949, 847)
    assert geocode_cell(*HEIDELBERG_NEARBY) == geocode_cell(*HEIDELBERG)
    assert geocode_cell(-33.8688, 151.2093) == (-3387, 15121)
    assert geocode_cell(0.0, 0.0) == (0, 0)


def test_label_from_address_full():
    assert label_from_address(HEIDELBERG_ADDRESS) == HEIDELBERG_LABEL


def test_label_from_address_fallbacks_and_deduplication():
    assert label_from_address({"town": "A", "county": "B", "country": "C"}) == "A, B, C"
    assert label_from_address({"village": "A", "region": "B", "country": "C"}) == "A, B, C"
    assert label_from_address({"municipality": "A", "state": "B", "country": "C"}) == "A, B, C"
    assert label_from_address({"hamlet": "A", "country": "C"}) == "A, C"
    # City-state: identical city and region collapse into one part.
    assert (
        label_from_address({"city": "Berlin", "state": "Berlin", "country": "Deutschland"})
        == "Berlin, Deutschland"
    )
    # Missing country is fine; whitespace is stripped; city wins over town.
    assert label_from_address({"city": " A ", "town": "B"}) == "A"
    assert label_from_address({"city": "A", "state": 42, "country": None}) == "A"
    assert label_from_address({}) == ""
    assert label_from_address({"road": "Hauptstraße"}) == ""


# ---------------------------------------------------------------------------
# Nominatim wrapper (throttle + retries, no network)
# ---------------------------------------------------------------------------


class _FakeLocation:
    def __init__(self, address: dict[str, str]) -> None:
        self.raw = {"address": address}


class _FakeInnerGeocoder:
    def __init__(self, results: list[object]) -> None:
        self._results = list(results)
        self.calls: list[tuple[object, dict[str, object]]] = []

    def reverse(self, query, **kwargs):  # noqa: ANN001, ANN202 - test double
        self.calls.append((query, kwargs))
        result = self._results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_nominatim_geocoder_throttles_and_passes_language():
    inner = _FakeInnerGeocoder([_FakeLocation(HEIDELBERG_ADDRESS)] * 2)
    clock = _FakeClock()
    geocoder = NominatimReverseGeocoder(
        "de", inner=inner, sleep=clock.sleep, monotonic=clock.monotonic
    )

    assert geocoder.reverse_address(*HEIDELBERG) == HEIDELBERG_ADDRESS
    assert clock.sleeps == []  # first request is never throttled
    assert geocoder.reverse_address(*HEIDELBERG_NEARBY) == HEIDELBERG_ADDRESS
    assert clock.sleeps == [1.1]  # second request waits for the 1 req/s policy

    query, kwargs = inner.calls[0]
    assert query == HEIDELBERG
    assert kwargs["language"] == "de"
    assert kwargs["exactly_one"] is True
    assert kwargs["timeout"] == 10.0


def test_nominatim_geocoder_retries_with_backoff_then_gives_up():
    inner = _FakeInnerGeocoder([RuntimeError("offline")] * 3)
    clock = _FakeClock()
    geocoder = NominatimReverseGeocoder(
        "de", inner=inner, min_interval_s=0.0, sleep=clock.sleep, monotonic=clock.monotonic
    )

    assert geocoder.reverse_address(*HEIDELBERG) is None
    assert len(inner.calls) == 3
    assert clock.sleeps == [1, 2]


def test_nominatim_geocoder_recovers_after_a_failed_attempt():
    inner = _FakeInnerGeocoder([RuntimeError("timeout"), _FakeLocation(HEIDELBERG_ADDRESS)])
    clock = _FakeClock()
    geocoder = NominatimReverseGeocoder(
        "de", inner=inner, min_interval_s=0.0, sleep=clock.sleep, monotonic=clock.monotonic
    )

    assert geocoder.reverse_address(*HEIDELBERG) == HEIDELBERG_ADDRESS
    assert len(inner.calls) == 2


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


def test_fill_only_empty_descriptions_and_looks_up_each_cell_once(tmp_path):
    seeded = _seed(tmp_path)
    first, second = seeded.pages
    _assign_photo(seeded, first, 0, "a.jpg", *HEIDELBERG)
    _assign_photo(seeded, first, 1, "b.jpg", *HEIDELBERG_NEARBY)
    _assign_photo(seeded, second, 0, "c.jpg", *FREIBURG)
    with seeded.database.transaction() as connection:
        PageRepository(connection).update_description(second.id, "Manual caption")

    geocoder = FakeGeocoder(
        {
            geocode_cell(*HEIDELBERG): HEIDELBERG_ADDRESS,
            geocode_cell(*FREIBURG): FREIBURG_ADDRESS,
        }
    )
    filled = DescriptionFromGpsService(seeded.database, geocoder).fill_empty_descriptions(
        seeded.project.id
    )

    assert filled == 1
    assert _description(seeded.database, first.id) == HEIDELBERG_LABEL
    assert _description(seeded.database, second.id) == "Manual caption"
    # Both Heidelberg photos share one cell; Freiburg is never looked up
    # because its page already has a description.
    assert geocoder.calls == [HEIDELBERG]
    assert _cache(seeded.database).get(*geocode_cell(*HEIDELBERG)) == HEIDELBERG_LABEL
    seeded.database.close()


def test_fill_joins_distinct_places_in_slot_order(tmp_path):
    seeded = _seed(tmp_path, slot_count=3)
    page = seeded.pages[0]
    _assign_photo(seeded, page, 0, "a.jpg", *FREIBURG)
    _assign_photo(seeded, page, 1, "b.jpg", *HEIDELBERG)
    _assign_photo(seeded, page, 2, "c.jpg", *MANNHEIM)

    geocoder = FakeGeocoder(
        {
            geocode_cell(*FREIBURG): FREIBURG_ADDRESS,
            geocode_cell(*HEIDELBERG): HEIDELBERG_ADDRESS,
            geocode_cell(*MANNHEIM): HEIDELBERG_ADDRESS,  # same label, other cell
        }
    )
    filled = DescriptionFromGpsService(seeded.database, geocoder).fill_empty_descriptions(
        seeded.project.id
    )

    assert filled == 1
    assert _description(seeded.database, page.id) == (f"{FREIBURG_LABEL}; {HEIDELBERG_LABEL}")
    assert geocoder.calls == [FREIBURG, HEIDELBERG, MANNHEIM]
    seeded.database.close()


def test_fill_reuses_persistent_cache_without_network(tmp_path):
    seeded = _seed(tmp_path, page_count=1)
    page = seeded.pages[0]
    _assign_photo(seeded, page, 0, "a.jpg", *HEIDELBERG)
    geocoder = FakeGeocoder({geocode_cell(*HEIDELBERG): HEIDELBERG_ADDRESS})
    service = DescriptionFromGpsService(seeded.database, geocoder)
    assert service.fill_empty_descriptions(seeded.project.id) == 1

    # Clear the description and rerun with a geocoder that must not be called.
    with seeded.database.transaction() as connection:
        PageRepository(connection).update_description(page.id, "")

    class ExplodingGeocoder:
        def reverse_address(self, lat: float, lon: float) -> None:
            raise AssertionError("network lookup despite warm cache")

    rerun = DescriptionFromGpsService(seeded.database, ExplodingGeocoder())
    assert rerun.fill_empty_descriptions(seeded.project.id) == 1
    assert _description(seeded.database, page.id) == HEIDELBERG_LABEL
    seeded.database.close()


def test_fill_failure_is_not_cached_and_is_retried_next_run(tmp_path):
    seeded = _seed(tmp_path, page_count=1)
    page = seeded.pages[0]
    _assign_photo(seeded, page, 0, "a.jpg", *HEIDELBERG)
    geocoder = FakeGeocoder({})  # every lookup fails (returns None)

    service = DescriptionFromGpsService(seeded.database, geocoder)
    assert service.fill_empty_descriptions(seeded.project.id) == 0
    assert _description(seeded.database, page.id) == ""
    assert _cache(seeded.database).get(*geocode_cell(*HEIDELBERG)) is None

    assert service.fill_empty_descriptions(seeded.project.id) == 0
    assert geocoder.calls == [HEIDELBERG, HEIDELBERG]  # retried, not cached
    seeded.database.close()


def test_fill_skips_pages_without_gps_photos(tmp_path):
    seeded = _seed(tmp_path, page_count=1)
    page = seeded.pages[0]
    _assign_photo(seeded, page, 0, "a.jpg", None, None)

    geocoder = FakeGeocoder({geocode_cell(*HEIDELBERG): HEIDELBERG_ADDRESS})
    filled = DescriptionFromGpsService(seeded.database, geocoder).fill_empty_descriptions(
        seeded.project.id
    )

    assert filled == 0
    assert _description(seeded.database, page.id) == ""
    assert geocoder.calls == []
    seeded.database.close()


def test_fill_unknown_project_raises(tmp_path):
    seeded = _seed(tmp_path)
    service = DescriptionFromGpsService(seeded.database, FakeGeocoder({}))
    with pytest.raises(ProjectError, match="does not exist"):
        service.fill_empty_descriptions(9999)
    seeded.database.close()


# ---------------------------------------------------------------------------
# Schema migration
# ---------------------------------------------------------------------------


def test_geocode_cache_migrates_from_schema_v5(tmp_path):
    path = tmp_path / "workspace.sqlite3"
    connection = connect(path)
    try:
        for version in sorted(MIGRATIONS):
            if version <= 5:
                connection.executescript(MIGRATIONS[version])
        write_version(connection, 5)
        connection.commit()
        assert read_version(connection) == 5

        ensure_schema(connection)

        assert read_version(connection) == 6
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'geocode_cache'"
        ).fetchone()
        assert table is not None
        repository = GeocodeCacheRepository(connection)
        repository.put(4949, 847, HEIDELBERG_LABEL)
        connection.commit()
        assert repository.get(4949, 847) == HEIDELBERG_LABEL
        assert repository.get(1, 1) is None
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# GUI route
# ---------------------------------------------------------------------------


@pytest.fixture()
def gui_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    return TestClient(create_app(GuiSettings(), sync_preview_worker=True))


def test_generate_descriptions_from_gps_route(
    gui_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    project = make_project(make_service(database), page_count=1)
    connection = database.connect()
    root = add_source_root(SourceRootRepository(connection), project.id)
    layout = make_layout(LayoutRepository(connection), slot_count=2)
    page = PageRepository(connection).list(project.id)[0]
    PageRepository(connection).set_layout(page.id, layout.id, layout.version)
    seeded = SeededProject(database, project, [page], layout, root.id)
    _assign_photo(seeded, page, 0, "a.jpg", *HEIDELBERG)
    database.close()

    geocoder = FakeGeocoder({geocode_cell(*HEIDELBERG): HEIDELBERG_ADDRESS})
    languages: list[str] = []

    def fake_factory(language: str) -> FakeGeocoder:
        languages.append(language)
        return geocoder

    monkeypatch.setattr(
        "photo_composition_designer.gui.routes.editor.make_nominatim_geocoder",
        fake_factory,
    )

    response = gui_client.post(
        f"/projects/{seeded.project.id}/descriptions/generate-from-gps",
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == f"/projects/{seeded.project.id}?descriptions=1"
    assert languages == ["de"]  # default calendar language de_DE -> de
    reopened = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    try:
        assert _description(reopened, page.id) == HEIDELBERG_LABEL
    finally:
        reopened.close()

    project_page = gui_client.get(f"/projects/{seeded.project.id}?descriptions=1&page={page.id}")
    assert project_page.status_code == 200
    assert "1 empty page description(s) filled from GPS locations." in project_page.text
    assert (
        f'action="/projects/{seeded.project.id}/descriptions/generate-from-gps"'
        in project_page.text
    )
    assert "Fill descriptions from GPS" in project_page.text
