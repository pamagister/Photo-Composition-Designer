"""Browser tests for project export, downloads and full-project previews."""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from starlette.testclient import TestClient

from photo_composition_designer.core.helpers import mm_to_px
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.gui.app import create_app
from photo_composition_designer.gui.routes import export as export_route
from photo_composition_designer.gui.routes.export import _default_export_folder
from photo_composition_designer.gui.settings import GuiSettings
from photo_composition_designer.io.export import ExportResult
from photo_composition_designer.project.distribution import DistributionService
from photo_composition_designer.project.inventory import InventoryService
from photo_composition_designer.project.models import LayoutSlot
from photo_composition_designer.project.repositories import (
    LayoutRepository,
    PageRepository,
)
from photo_composition_designer.project.services import ProjectService


def _wait_for_terminal(client: TestClient, project_id: int, timeout: float = 10.0):
    """Poll the progress endpoint until the export reaches a terminal state."""
    deadline = time.time() + timeout
    state: dict[str, object] = {}
    while time.time() < deadline:
        state = client.get(f"/projects/{project_id}/export/progress").json()
        if state.get("status") in ("done", "error"):
            return state
        time.sleep(0.05)
    raise AssertionError(f"export did not reach a terminal state, last={state!r}")


def _result_fragment(client: TestClient, project_id: int) -> str:
    """Return the rendered export result fragment text."""
    response = client.get(f"/projects/{project_id}/export/result")
    assert response.status_code == 200
    return response.text


class _BlockingExporter:
    """Fake ProjectExporter whose render blocks until the test releases it."""

    def __init__(self) -> None:
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()
        self.error: Exception | None = None

    def render_project(self, *args, **kwargs):
        self.calls += 1
        self.started.set()
        if self.error is not None:
            raise self.error
        self.release.wait()
        return ExportResult(pages=2, rendered=[], pdf_path=None)


@pytest.fixture()
def gui_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GuiSettings:
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("PCD_DATA_DIR", str(data_dir))
    monkeypatch.setenv("PCD_CACHE_DIR", str(cache_dir))
    return GuiSettings(data_dir=data_dir, cache_dir=cache_dir)


@pytest.fixture()
def client(gui_settings: GuiSettings):
    with TestClient(create_app(gui_settings, sync_preview_worker=True)) as test_client:
        yield test_client


def _write_photo(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)


def _seed_project(
    gui_settings: GuiSettings,
    tmp_path: Path,
    *,
    name: str = "Export",
    width: int = 100,
    height: int = 80,
    dpi: int = 100,
) -> tuple[int, Path]:
    """Create a project with two pages, two photos and one assignment per page."""
    database = WorkspaceDatabase(gui_settings.workspace_path())
    try:
        service = ProjectService(database)
        project = service.create_project(
            name=name,
            page_count=2,
            start_date=datetime(2027, 1, 4),
            output_profile={
                "size": {"width": width, "height": height, "dpi": dpi, "calendar_height": 10},
                "geo": {"use_photo_location_maps": False},
                "layout": {"margin_top": 3, "margin_bottom": 2, "margin_sides": 2, "spacing": 1},
            },
        )

        source = tmp_path / f"source-{project.id}"
        for index in range(2):
            _write_photo(source / f"p{index}.jpg", (index * 80 + 40, 0, 0))
        inventory = InventoryService(database)
        root = inventory.add_source_root(project.id, source)
        inventory.scan(project.id, source_root_id=root.id)

        with database.transaction() as connection:
            layout_repository = LayoutRepository(connection)
            page_repository = PageRepository(connection)
            slots = [
                LayoutSlot(
                    id=0,
                    layout_id=0,
                    slot_key=f"slot_{index}",
                    position=index,
                    x=index * 0.5,
                    y=0.0,
                    width=0.5,
                    height=1.0,
                    z_index=0,
                    crop_mode="cover",
                )
                for index in range(2)
            ]
            layout = layout_repository.add(f"two_columns_{project.id}", 1, "Two columns", slots)
            for page in page_repository.list(project.id):
                page_repository.set_layout(page.id, layout.id, layout.version)

        distribution = DistributionService(database)
        proposal = distribution.propose(project.id, strategy="equal")
        distribution.apply(project.id, proposal)
        return project.id, source
    finally:
        database.close()


def _first_page_id(gui_settings: GuiSettings, project_id: int) -> int:
    database = WorkspaceDatabase(gui_settings.workspace_path())
    try:
        return PageRepository(database.connect()).list(project_id)[0].id
    finally:
        database.close()


def test_export_page_shows_effective_profile_and_actions(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.get(f"/projects/{project_id}/export")

    assert response.status_code == 200
    assert "Effective output settings" in response.text
    assert "100 x 80 mm" in response.text
    assert 'name="folder"' in response.text
    assert 'name="jpg"' in response.text
    assert 'name="pdf"' in response.text
    assert 'name="pdf_continuous"' in response.text
    assert 'name="dpi"' in response.text
    assert 'name="jpeg_quality"' in response.text
    assert f"project_{project_id}" in response.text
    assert "Source originals are" in response.text


def test_export_progress_endpoint_tracks_export(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    idle = client.get(f"/projects/{project_id}/export/progress")
    assert idle.status_code == 200
    assert idle.json()["status"] == "idle"
    assert idle.json()["percent"] == 0

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "progress", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    # Validation is synchronous and the render is backgrounded: the POST
    # returns immediately with the running state.
    assert response.status_code == 202

    done = _wait_for_terminal(client, project_id)
    assert done["status"] == "done"
    assert done["completed"] == done["total"] == 2
    assert done["percent"] == 100


def test_web_export_writes_ordered_pages_and_pdf(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "run-one", "jpg": "1", "pdf": "1", "dpi": "100", "jpeg_quality": "90"},
    )
    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    fragment = _result_fragment(client, project_id)
    assert "Exported 2 of 2 page(s)" in fragment
    assert "page_000.jpg" in fragment
    assert "page_001.jpg" in fragment
    assert "Download PDF" in fragment

    output_dir = gui_settings.export_dir() / "run-one"
    assert (output_dir / "page_000.jpg").is_file()
    assert (output_dir / "page_001.jpg").is_file()
    assert (output_dir / "output.pdf").read_bytes().startswith(b"%PDF-")
    expected_size = (mm_to_px(100, 100), mm_to_px(80, 100))
    with Image.open(output_dir / "page_000.jpg") as page:
        assert page.format == "JPEG"
        assert page.size == expected_size
        assert tuple(round(value) for value in page.info.get("dpi", (0, 0))) == (100, 100)
    with Image.open(output_dir / "page_001.jpg") as page:
        assert page.size == expected_size

    page_response = client.get(
        f"/projects/{project_id}/export/files?folder=run-one&name=page_000.jpg"
    )
    assert page_response.status_code == 200
    assert page_response.headers["content-type"] == "image/jpeg"
    pdf_response = client.get(f"/projects/{project_id}/export/files?folder=run-one&name=output.pdf")
    assert pdf_response.status_code == 200
    assert pdf_response.headers["content-type"] == "application/pdf"


def test_web_export_renders_at_overridden_dpi(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    """The local DPI override re-renders pages/PDF at that DPI (profile is 100)."""
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "dpi-override", "jpg": "1", "pdf": "1", "dpi": "200", "jpeg_quality": "90"},
    )
    assert response.status_code == 202
    _wait_for_terminal(client, project_id)

    output_dir = gui_settings.export_dir() / "dpi-override"
    with Image.open(output_dir / "page_000.jpg") as page:
        assert page.size == (mm_to_px(100, 200), mm_to_px(80, 200))
        assert tuple(round(value) for value in page.info.get("dpi", (0, 0))) == (200, 200)
    match = re.search(rb"MediaBox\s*\[([^\]]+)\]", (output_dir / "output.pdf").read_bytes())
    assert match is not None
    box = [float(value) for value in match.group(1).split()]
    assert box[2] == pytest.approx(100 / 25.4 * 72, abs=1)
    assert box[3] == pytest.approx(80 / 25.4 * 72, abs=1)


def test_web_export_pdf_only_writes_no_page_images(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "pdf-only", "jpg": "", "pdf": "1", "jpeg_quality": "0"},
    )

    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    fragment = _result_fragment(client, project_id)
    assert "Exported 2 of 2 page(s)" in fragment
    assert "Download PDF" in fragment
    output_dir = gui_settings.export_dir() / "pdf-only"
    assert list(output_dir.glob("page_*")) == []
    assert (output_dir / "output.pdf").read_bytes().startswith(b"%PDF-")


def test_web_export_continuous_requires_pdf(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "cont-bad", "jpg": "1", "pdf": "", "pdf_continuous": "1"},
    )

    assert response.status_code == 400
    assert "Continuous-flip ordering requires the PDF format" in response.text


def test_web_export_continuous_pdf_order(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={
            "folder": "continuous",
            "jpg": "",
            "pdf": "1",
            "pdf_continuous": "1",
            "dpi": "100",
        },
    )

    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    fragment = _result_fragment(client, project_id)
    assert "Download PDF" in fragment
    output_dir = gui_settings.export_dir() / "continuous"
    assert (output_dir / "output.pdf").read_bytes().startswith(b"%PDF-")


def test_web_export_requires_one_format(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "none", "jpg": "", "pdf": ""},
    )

    assert response.status_code == 400
    assert "Select at least one export format" in response.text
    assert not (gui_settings.export_dir() / "none").exists()


def test_web_export_rejects_invalid_jpeg_quality(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "bad", "jpg": "1", "pdf": "", "jpeg_quality": "0"},
    )

    assert response.status_code == 400
    assert "JPEG quality must be between 1 and 100" in response.text
    assert 'value="0"' in response.text


def test_web_export_reports_missing_assets(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, source = _seed_project(gui_settings, tmp_path)
    (source / "p0.jpg").unlink()

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "missing", "jpg": "1", "pdf": ""},
    )

    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    fragment = _result_fragment(client, project_id)
    assert "Warnings" in fragment
    assert "p0.jpg is missing at" in fragment
    assert "Exported 2 of 2 page(s)" in fragment


def test_web_export_rejects_traversal_and_accepts_absolute_destination(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "../escape", "jpg": "1", "pdf": ""},
    )

    assert response.status_code == 400
    assert "relative path inside the export directory" in response.text
    assert not (gui_settings.cache_dir / "escape").exists()

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": str(tmp_path / "absolute"), "jpg": "1", "pdf": ""},
    )
    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    fragment = _result_fragment(client, project_id)
    assert "Exported 2 of 2 page(s)" in fragment
    assert (tmp_path / "absolute" / "page_000.jpg").is_file()
    download = client.get(
        f"/projects/{project_id}/export/files",
        params={"folder": str(tmp_path / "absolute"), "name": "page_000.jpg"},
    )
    assert download.status_code == 200


def test_export_uses_each_project_profile(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    first_id, _ = _seed_project(gui_settings, tmp_path, name="First", width=100)
    second_id, _ = _seed_project(gui_settings, tmp_path, name="Second", width=120)

    for project_id, folder in ((first_id, "first"), (second_id, "second")):
        response = client.post(
            f"/projects/{project_id}/export",
            data={"folder": folder, "jpg": "1", "pdf": ""},
        )
        assert response.status_code == 202
        _wait_for_terminal(client, project_id)
        assert "Exported 2 of 2 page(s)" in _result_fragment(client, project_id)

    with Image.open(gui_settings.export_dir() / "first" / "page_000.jpg") as first_page:
        assert first_page.width == mm_to_px(100, 100)
    with Image.open(gui_settings.export_dir() / "second" / "page_000.jpg") as second_page:
        assert second_page.width == mm_to_px(120, 100)


def test_export_defaults_to_os_pictures_directory(
    gui_settings: GuiSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    home = tmp_path / "home"
    pictures = home / "Pictures"
    pictures.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    assert _default_export_folder(gui_settings, 12) == (
        pictures / "Photo-Composition-Designer" / "project_12"
    )


def test_preview_route_renders_pages_in_project_order(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    first_page_id = _first_page_id(gui_settings, project_id)

    response = client.get(f"/projects/{project_id}/preview", follow_redirects=False)

    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert location.path == f"/projects/{project_id}"
    query = parse_qs(location.query)
    assert query["page"] == [str(first_page_id)]
    assert query["previewed"] == ["1"]

    response = client.get(response.headers["location"])
    assert response.status_code == 200
    assert "Page previews refreshed." in response.text
    previews = list((gui_settings.preview_dir() / "pages").glob("*.jpg"))
    assert len(previews) == 3  # one thumbnail per page plus the large selected preview


def test_export_folder_link_opens_only_exported_folders(
    client: TestClient,
    gui_settings: GuiSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "opened", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    assert response.status_code == 202

    _wait_for_terminal(client, project_id)
    assert f"/projects/{project_id}/export/folder?folder=opened" in _result_fragment(
        client, project_id
    )

    opened: list[Path] = []
    monkeypatch.setattr(
        export_route,
        "_open_in_file_manager",
        lambda path: opened.append(path) or True,
    )
    response = client.get(
        f"/projects/{project_id}/export/folder?folder=opened",
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("opened=1")
    assert opened == [(gui_settings.export_dir() / "opened").resolve()]

    unknown = client.get(
        f"/projects/{project_id}/export/folder?folder=unknown",
        follow_redirects=False,
    )
    assert unknown.status_code == 404


def test_export_folder_open_failure_returns_to_export_page(
    client: TestClient,
    gui_settings: GuiSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    client.post(
        f"/projects/{project_id}/export",
        data={"folder": "opened", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    _wait_for_terminal(client, project_id)
    monkeypatch.setattr(export_route, "_open_in_file_manager", lambda path: False)

    response = client.get(
        f"/projects/{project_id}/export/folder?folder=opened",
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "open_error=" in response.headers["location"]


def test_export_post_returns_before_slow_render_finishes(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    exporter = _BlockingExporter()
    monkeypatch.setattr(export_route, "ProjectExporter", lambda *args, **kwargs: exporter)

    started = time.time()
    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "slow", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    # The POST returns immediately once validation passed; the render is still
    # blocked in the background thread.
    assert response.status_code == 202
    assert time.time() - started < 2.0

    state = client.get(f"/projects/{project_id}/export/progress").json()
    assert state["status"] == "running"

    exporter.release.set()
    done = _wait_for_terminal(client, project_id)
    assert done["status"] == "done"


def test_export_polling_reaches_error_with_message(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    exporter = _BlockingExporter()
    exporter.error = ValueError("the render exploded")
    monkeypatch.setattr(export_route, "ProjectExporter", lambda *args, **kwargs: exporter)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "boom", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    assert response.status_code == 202

    terminal = _wait_for_terminal(client, project_id)
    assert terminal["status"] == "error"
    assert "the render exploded" in terminal["error"]

    fragment = _result_fragment(client, project_id)
    assert "the render exploded" in fragment


def test_export_duplicate_post_does_not_start_second_render(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    exporter = _BlockingExporter()
    monkeypatch.setattr(export_route, "ProjectExporter", lambda *args, **kwargs: exporter)

    first = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "dup", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    assert first.status_code == 202
    exporter.started.wait(timeout=5.0)
    assert exporter.started.is_set()

    second = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "dup", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    # The duplicate is not rendered: only the running state is returned.
    assert second.status_code == 200
    assert exporter.calls == 1

    exporter.release.set()
    _wait_for_terminal(client, project_id)
    assert exporter.calls == 1


def test_export_page_shows_color_mode_default_cmyk(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.get(f"/projects/{project_id}/export")

    assert response.status_code == 200
    assert 'name="color_mode"' in response.text
    segment = response.text.split('value="CMYK"', 1)[1].split("</option>", 1)[0]
    assert "selected" in segment
    assert 'value="RGB"' in response.text


def test_web_export_defaults_to_cmyk(client: TestClient, gui_settings: GuiSettings, tmp_path: Path):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "cmyk-default", "jpg": "1", "pdf": "1", "dpi": "100"},
    )
    assert response.status_code == 202
    _wait_for_terminal(client, project_id)

    output_dir = gui_settings.export_dir() / "cmyk-default"
    with Image.open(output_dir / "page_000.jpg") as page:
        assert page.mode == "CMYK"
    assert b"/DeviceCMYK" in (output_dir / "output.pdf").read_bytes()


def test_web_export_rgb_color_mode(client: TestClient, gui_settings: GuiSettings, tmp_path: Path):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={
            "folder": "rgb-explicit",
            "jpg": "1",
            "pdf": "1",
            "dpi": "100",
            "color_mode": "RGB",
        },
    )
    assert response.status_code == 202
    _wait_for_terminal(client, project_id)

    output_dir = gui_settings.export_dir() / "rgb-explicit"
    with Image.open(output_dir / "page_000.jpg") as page:
        assert page.mode == "RGB"
    assert b"/DeviceRGB" in (output_dir / "output.pdf").read_bytes()


def test_web_export_rejects_invalid_color_mode(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path
):
    project_id, _ = _seed_project(gui_settings, tmp_path)

    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "bad-color", "jpg": "1", "pdf": "", "color_mode": "Lab"},
    )

    assert response.status_code == 400
    assert "Color mode must be CMYK or RGB" in response.text
    assert not (gui_settings.export_dir() / "bad-color").exists()


def test_export_validation_still_synchronous_400(
    client: TestClient, gui_settings: GuiSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    project_id, _ = _seed_project(gui_settings, tmp_path)
    exporter = _BlockingExporter()
    monkeypatch.setattr(export_route, "ProjectExporter", lambda *args, **kwargs: exporter)

    # Invalid input is rejected synchronously and never starts a render.
    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "bad", "jpg": "", "pdf": ""},
    )
    assert response.status_code == 400
    assert "Select at least one export format" in response.text
    assert exporter.calls == 0

    # Invalid input is rejected even while another job for the project runs.
    client.post(
        f"/projects/{project_id}/export",
        data={"folder": "running", "jpg": "1", "pdf": "", "dpi": "100"},
    )
    exporter.started.wait(timeout=5.0)
    response = client.post(
        f"/projects/{project_id}/export",
        data={"folder": "bad", "jpg": "", "pdf": ""},
    )
    assert response.status_code == 400
    assert "Select at least one export format" in response.text
    assert exporter.calls == 1

    exporter.release.set()
    _wait_for_terminal(client, project_id)
