"""End-to-end browser tests for the editor workflow with Playwright.

The suite runs against a real uvicorn server and an isolated workspace. It is
skipped locally when Playwright or browser binaries are unavailable, but those
missing dependencies fail CI. Install the engines with:

    uv run playwright install chromium firefox
    uv run pytest tests/test_browser_workflow.py -m browser

The tests cover both keyboard-accessible controls and HTML5 drag-and-drop.
Every workflow runs in Chromium; the representative assign, drag-and-drop and
keyboard workflows also run in Firefox, whose engine-specific behaviour is
the only thing a second full pass would exercise.
"""

from __future__ import annotations

import importlib
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from photo_composition_designer.core.appdata import data_dir
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.project.inventory import InventoryService
from photo_composition_designer.project.models import LayoutSlot
from photo_composition_designer.project.repositories import (
    LayoutRepository,
    PageRepository,
)
from photo_composition_designer.project.services import ProjectService

try:
    playwright_api = importlib.import_module("playwright.sync_api")
except ImportError as exc:
    if os.environ.get("CI"):
        pytest.fail(f"Playwright is required in CI: {exc}", pytrace=False)
    pytest.skip("Playwright is unavailable", allow_module_level=True)

expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

pytestmark = pytest.mark.browser

BROWSERS = ("chromium", "firefox")

#: Small page size keeps preview and export rendering fast in the test suite.
TEST_PROFILE = {
    "size": {"width": 100, "height": 80, "dpi": 72},
}


def _free_port() -> int:
    """Return a currently unused local TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_photo(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)


def _seed_workspace(tmp_path: Path) -> tuple[int, list[int], list[int], list[int]]:
    """Create a project with two pages, two slots per page and three photos."""
    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    try:
        service = ProjectService(database)
        project = service.create_project(
            name="Browser workflow",
            page_count=2,
            start_date=datetime(2027, 1, 4),
            output_profile=TEST_PROFILE,
        )

        source = tmp_path / "source"
        for index in range(3):
            _write_photo(source / f"photo_{index:02d}.jpg", (index * 60, 20, 40))
        inventory = InventoryService(database)
        root = inventory.add_source_root(project.id, source)
        inventory.scan(project.id, source_root_id=root.id)

        page_slots: list[int] = []
        with database.transaction() as connection:
            layouts = LayoutRepository(connection)
            pages = PageRepository(connection)
            for page in pages.list(project.id):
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
                layout = layouts.add(f"browser_{page.page_index}", 1, "Browser", slots)
                pages.set_layout(page.id, layout.id, layout.version)
                page_slots.extend(slot.id for slot in layout.slots)

        photo_ids = [
            int(row["id"])
            for row in database.connect().execute("SELECT id FROM photos ORDER BY id")
        ]
        page_ids = [page.id for page in PageRepository(database.connect()).list(project.id)]
        return project.id, page_ids, photo_ids, page_slots
    finally:
        database.close()


def _wait_for_server(port: int, *, timeout: float = 15.0) -> None:
    """Wait until the health endpoint answers."""
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            time.sleep(0.1)
    raise RuntimeError(f"live server did not start on port {port}")


@pytest.fixture()
def live_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Run the web application on a real port with an isolated workspace."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    project_id, page_ids, photo_ids, slot_ids = _seed_workspace(tmp_path)

    import uvicorn

    from photo_composition_designer.gui.app import create_app
    from photo_composition_designer.gui.settings import GuiSettings

    settings = GuiSettings()
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(settings),
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_for_server(port)
    try:
        yield {
            "base_url": f"http://127.0.0.1:{port}",
            "project_id": project_id,
            "page_ids": page_ids,
            "photo_ids": photo_ids,
            "slot_ids": slot_ids,
        }
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture(params=["chromium"])
def browser_page(request):
    """Yield a browser page; CI treats unavailable browser engines as failures.

    Defaults to Chromium for every workflow. Tests that also need Firefox
    override the parameter with an indirect ``parametrize`` over
    :data:`BROWSERS`.
    """
    with sync_playwright() as playwright:
        try:
            browser = getattr(playwright, request.param).launch()
        except Exception as exc:  # pragma: no cover - depends on local install
            if os.environ.get("CI"):
                pytest.fail(f"{request.param} is required in CI: {exc}", pytrace=False)
            pytest.skip(f"{request.param} is unavailable: {exc}")
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        page = context.new_page()
        page.set_default_timeout(20_000)
        try:
            yield page
        finally:
            context.close()
            browser.close()


def _slot(page, key: str):
    return page.locator(f'.slot[data-slot-key="{key}"]')


def _open_editor(page, live_server, page_id: int) -> None:
    page.goto(f"{live_server['base_url']}/projects/{live_server['project_id']}?page={page_id}")
    expect(page.locator(".editor-canvas")).to_be_visible()
    expect(page.locator("#page-detail")).to_be_visible()


def _wait_for_page_previews(page, page_id: int) -> None:
    """Wait until both the large preview and its sidebar thumbnail have image data."""
    page.wait_for_function(
        """(pageId) => {
          const images = [
            document.querySelector(".page-preview-image"),
            document.getElementById(`page-thumb-preview-${pageId}`)
          ];
          return images.every((image) => image && image.complete && image.naturalWidth > 1);
        }""",
        arg=page_id,
    )


@pytest.mark.parametrize("browser_page", BROWSERS, indirect=True)
def test_assign_replace_move_and_remove(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])
    project_id = live_server["project_id"]

    first_slot = _slot(page, "slot_0")

    # Add: assign the first unused photo to the empty first slot.
    first_slot.locator("select[name=photo_id]").select_option(str(photo_ids[0]))
    first_slot.get_by_role("button", name="Assign").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo assigned.")
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    _wait_for_page_previews(page, live_server["page_ids"][0])

    # Replace: swap in a different unused photo and return the old one to the pool.
    first_slot = _slot(page, "slot_0")
    first_slot.locator(".replace-controls summary").click()
    first_slot.locator(".replace-controls select[name=photo_id]").select_option(str(photo_ids[1]))
    first_slot.locator(".replace-controls").get_by_role("button", name="Replace").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo replaced.")
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )

    # Move: transfer the photo to the empty second slot.
    first_slot = _slot(page, "slot_0")
    first_slot.locator(".move-controls summary").click()
    first_slot.locator(".move-controls select[name=slot_b]").select_option(
        str(live_server["slot_ids"][1])
    )
    first_slot.locator(".move-controls").get_by_role("button", name="Move").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photos swapped.")
    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )
    expect(_slot(page, "slot_0")).to_have_class("slot empty")

    # Remove: the photo returns to the unused pool and the slot becomes empty.
    _slot(page, "slot_1").locator(".slot-remove button").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo removed.")
    expect(_slot(page, "slot_1")).to_have_class("slot empty")
    expect(page.locator(".unused-pool").get_by_text("photo_01.jpg")).to_be_visible()

    # The page URL and project still render after the edits.
    page.goto(f"{live_server['base_url']}/projects/{project_id}")
    expect(page.locator(".editor-canvas")).to_be_visible()


def test_multi_select_assigns_two_photos(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    # Check two unused photos and use the bulk assign action.
    checkboxes = page.locator(".unused-item-checkbox")
    checkboxes.nth(0).check()
    checkboxes.nth(1).check()
    expect(page.locator(".selection-count")).to_have_text("2 selected")

    page.get_by_role("button", name="Assign selected").click()
    expect(page.locator("#workspace-status")).to_contain_text("Assigned 2 photo(s).")

    # Both slots on the page are now occupied by the selected photos.
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )

    # The strip refreshes and the assigned photos leave the unused pool.
    expect(page.locator(".unused-pool").get_by_text("photo_00.jpg")).to_have_count(0)


def test_assign_selected_can_reuse_a_photo(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    )
    page.wait_for_load_state("networkidle")
    page.locator("#photo-filter").select_option("all")
    page.wait_for_load_state("networkidle")
    used_photo = page.locator(f'.unused-item-checkbox[value="{photo_ids[0]}"]')
    expect(used_photo).to_be_visible()
    used_photo.check()
    expect(page.get_by_role("button", name="Assign selected")).to_be_enabled()
    page.get_by_role("button", name="Assign selected").click()

    expect(page.locator("#workspace-status")).to_contain_text("Assigned 1 photo(s).")
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )


@pytest.mark.parametrize("browser_page", BROWSERS, indirect=True)
def test_dropzone_drag_assigns_replaces_and_swaps(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    empty_zone = page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    other_zone = page.locator('.slot-dropzone[data-slot-key="slot_1"]')
    first_photo = page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]')
    second_photo = page.locator(f'.unused-item[data-photo-id="{photo_ids[1]}"]')

    # Drag a strip photo onto the empty dropzone -> assign.
    first_photo.drag_to(empty_zone)
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    _wait_for_page_previews(page, live_server["page_ids"][0])
    expect(page.locator('.slot-dropzone[data-slot-key="slot_0"]')).to_have_class(
        "slot-dropzone occupied"
    )

    # Drag a second strip photo onto the occupied dropzone -> replace.
    second_photo.drag_to(page.locator('.slot-dropzone[data-slot-key="slot_0"]'))
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )

    # Drop the second strip photo onto the still-empty other dropzone -> assign.
    page.locator(f'.unused-item[data-photo-id="{photo_ids[2]}"]').drag_to(other_zone)
    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[2])
    )

    # Drag one occupied dropzone onto the other -> swap.
    page.locator('.slot-dropzone[data-slot-key="slot_0"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_1"]')
    )
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[2])
    )
    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )


def test_drop_leaves_no_empty_thumb_frame_in_canvas(live_server, browser_page):
    """Regression: the OOB thumbnail must not leave an empty gray block behind.

    The out-of-band thumbnail is a bare <img> so htmx removes it cleanly. A
    wrapper span in the fragment would survive the swap as an empty
    ``.page-thumb-frame`` that renders as a large gray block above the editor.
    """
    page = browser_page
    photo_ids = live_server["photo_ids"]
    page_id = live_server["page_ids"][0]
    _open_editor(page, live_server, page_id)

    # No leftover frame inside the canvas before the drop.
    expect(page.locator(".editor-canvas .page-thumb-frame")).to_have_count(0)

    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    )
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )

    # The swap must not introduce an empty frame wrapper in the canvas.
    expect(page.locator(".editor-canvas .page-thumb-frame")).to_have_count(0)

    # The sidebar thumbnail is still updated out-of-band: its revision matches
    # the canvas revision and it has image data.
    page.wait_for_function(
        """(pageId) => {
          const canvas = document.querySelector('.editor-canvas');
          const thumb = document.getElementById(`page-thumb-preview-${pageId}`);
          return canvas && thumb &&
            thumb.dataset.revision === canvas.dataset.renderRevision &&
            thumb.complete && thumb.naturalWidth > 1;
        }""",
        arg=page_id,
    )


def test_dragging_selected_photos_assigns_target_then_next_empty_slot(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    checkboxes = page.locator(".unused-item-checkbox")
    checkboxes.nth(0).check()
    checkboxes.nth(1).check()
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_1"]')
    )

    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )
    expect(page.locator("#workspace-status")).to_contain_text("Assigned 2 photo(s).")


def test_dragging_selected_photos_can_reuse_a_photo(live_server, browser_page):
    page = browser_page
    page_ids = live_server["page_ids"]
    photo_ids = live_server["photo_ids"]

    _open_editor(page, live_server, page_ids[1])
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    )
    page.wait_for_load_state("networkidle")

    _open_editor(page, live_server, page_ids[0])
    page.locator("#photo-filter").select_option("all")
    page.wait_for_load_state("networkidle")
    used_photo = page.locator(f'.unused-item-checkbox[value="{photo_ids[0]}"]')
    unused_photo = page.locator(f'.unused-item-checkbox[value="{photo_ids[1]}"]')
    used_photo.check()
    unused_photo.check()

    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator('.slot-dropzone[data-slot-key="slot_1"]')
    )

    expect(_slot(page, "slot_1").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[1])
    )
    expect(page.locator("#workspace-status")).to_contain_text("Assigned 2 photo(s).")


def test_dropzone_selects_matching_slot(live_server, browser_page):
    page = browser_page
    _open_editor(page, live_server, live_server["page_ids"][0])

    # Clicking an empty dropzone highlights its matching right-hand slot.
    zone = page.locator('.slot-dropzone[data-slot-key="slot_1"]')
    zone.press("Enter")
    expect(_slot(page, "slot_1")).to_have_class("slot empty selected")
    expect(page.locator('.slot-dropzone[data-slot-key="slot_1"]')).to_have_class(
        "slot-dropzone empty selected"
    )

    # Clicking a right-hand slot highlights its dropzone instead. Click the
    # non-interactive placeholder so the slot card (not a form control) handles
    # the click.
    _slot(page, "slot_0").locator(".slot-placeholder").click()
    expect(page.locator('.slot-dropzone[data-slot-key="slot_0"]')).to_have_class(
        "slot-dropzone empty selected"
    )
    expect(_slot(page, "slot_1")).not_to_have_class(re.compile("selected"))


def test_selected_slot_shows_photo_metadata_instead_of_hint(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    hint = page.locator("[data-preview-hint]")
    info = page.locator("[data-preview-photo-info]")
    expect(hint).to_be_visible()
    expect(info).to_be_hidden()

    # Selecting an empty slot keeps the hint.
    page.locator('.slot-dropzone[data-slot-key="slot_1"]').click()
    expect(hint).to_be_visible()
    expect(info).to_be_hidden()

    # Selecting the occupied slot replaces the hint with the photo metadata.
    zone = page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(zone)
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    zone.click()
    expect(info).to_be_visible()
    expect(info).to_contain_text("photo_00.jpg")
    expect(info).to_contain_text("40 × 30 px")
    expect(hint).to_be_hidden()

    # Deselecting the slot restores the hint.
    zone.click()
    expect(hint).to_be_visible()
    expect(info).to_be_hidden()


@pytest.mark.parametrize("browser_page", BROWSERS, indirect=True)
def test_keyboard_crop_adjusts_focus_and_refreshes_preview(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    # Assign a photo, then select its dropzone so the crop keyboard path is live.
    zone = page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(zone)
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )
    page.locator('.slot-dropzone[data-slot-key="slot_0"]').click()

    slot = _slot(page, "slot_0")
    focus_x = slot.locator('input[name="crop_focus_x"]')
    zoom = slot.locator('input[name="crop_zoom"]')
    initial_focus = float(focus_x.input_value())
    initial_zoom = float(zoom.input_value())
    preview = page.locator(".page-preview-image")
    initial_src = preview.get_attribute("src")

    # Zoom slightly before panning; at 1x there is no crop area to move.
    page.keyboard.press("+")
    expect(zoom).to_have_value(f"{initial_zoom + 0.02:.2f}")
    expect(preview).not_to_have_attribute("src", initial_src)

    # Arrow keys nudge the focal point; the preview revision must change.
    zoom_src = preview.get_attribute("src")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(preview).not_to_have_attribute("src", zoom_src)
    assert float(focus_x.input_value()) > initial_focus

    zoom_src = preview.get_attribute("src")
    page.keyboard.press("+")
    expect(preview).not_to_have_attribute("src", zoom_src)
    assert float(zoom.input_value()) == pytest.approx(initial_zoom + 0.04)

    zoom_src = preview.get_attribute("src")
    page.keyboard.press("-")
    expect(preview).not_to_have_attribute("src", zoom_src)
    assert float(zoom.input_value()) == pytest.approx(initial_zoom + 0.02)

    zoom_src = preview.get_attribute("src")
    page.keyboard.press("-")
    expect(preview).not_to_have_attribute("src", zoom_src)
    assert float(zoom.input_value()) == pytest.approx(initial_zoom)

    # Arrow keys inside a form field must not change the crop.
    description = page.locator("textarea[name=description]")
    description.click()
    before_field = focus_x.input_value()
    page.keyboard.press("ArrowRight")
    assert focus_x.input_value() == before_field


def test_keyboard_pan_at_minimal_zoom_reaches_and_stops_at_crop_edge(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    zone = page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(zone)
    if "selected" not in (zone.get_attribute("class") or ""):
        zone.click()
    expect(zone).to_have_class("slot-dropzone occupied selected")

    slot = _slot(page, "slot_0")
    focus_x = slot.locator('input[name="crop_focus_x"]')
    focus_y = slot.locator('input[name="crop_focus_y"]')
    preview = page.locator(".page-preview-image")
    initial_src = preview.get_attribute("src")

    # At 1x the source is wider than this slot, so horizontal panning remains
    # possible while vertical movement has no uncropped source area to reveal.
    for _ in range(25):
        page.keyboard.press("ArrowLeft")
    assert float(focus_x.input_value()) == pytest.approx(0.0)
    assert float(focus_y.input_value()) == pytest.approx(0.5)
    expect(preview).not_to_have_attribute("src", initial_src)

    for _ in range(50):
        page.keyboard.press("ArrowRight")
    assert float(focus_x.input_value()) == pytest.approx(1.0)
    page.keyboard.press("ArrowRight")
    assert float(focus_x.input_value()) == pytest.approx(1.0)


def test_keyboard_pan_accelerates_on_rapid_repeated_taps(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    zone = page.locator('.slot-dropzone[data-slot-key="slot_0"]')
    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(zone)
    if "selected" not in (zone.get_attribute("class") or ""):
        zone.click()
    expect(zone).to_have_class("slot-dropzone occupied selected")

    slot = _slot(page, "slot_0")
    focus_x = slot.locator('input[name="crop_focus_x"]')
    initial_focus = float(focus_x.input_value())

    # Ten rapid taps in the same direction must move further than ten fine
    # 0.02 steps: collected strokes accelerate the pan.
    for _ in range(10):
        page.keyboard.press("ArrowRight")
    accelerated = float(focus_x.input_value())
    assert accelerated > initial_focus + 10 * 0.02 + 0.01

    # After a pause the streak resets, so a single tap is a fine 0.02 step.
    page.wait_for_timeout(400)
    page.keyboard.press("ArrowRight")
    assert float(focus_x.input_value()) == pytest.approx(accelerated + 0.02)


def test_auto_layout_add_reflow_and_remove_empty(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    page_id = live_server["page_ids"][0]
    _open_editor(page, live_server, page_id)

    # Switch the page to the automatic layout (no photos are displaced, so the
    # preview shows no confirm button; use the Apply layout button).
    page.locator(".layout-change summary").click()
    page.locator('.layout-change select[name="layout_key"]').select_option("auto")
    page.get_by_role("button", name="Preview change").click()
    preview = page.locator("#layout-change-preview")
    expect(preview).to_contain_text("Automatic")
    expect(preview).to_contain_text("No photos will be displaced.")
    page.locator(".layout-change").get_by_role("button", name="Apply layout").click()
    expect(page.locator("#workspace-status")).to_contain_text("Layout changed.")

    # Add two photos through the auto add form; each add reflows the grid.
    auto_select = page.locator(".auto-add-form select[name=photo_id]")
    auto_select.select_option(str(photo_ids[0]))
    page.locator(".auto-add-form").get_by_role("button", name="Add photo").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo added and layout reflowed.")
    auto_select = page.locator(".auto-add-form select[name=photo_id]")
    auto_select.select_option(str(photo_ids[1]))
    page.locator(".auto-add-form").get_by_role("button", name="Add photo").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo added and layout reflowed.")
    expect(page.locator(".slot-grid .slot")).to_have_count(2)
    _wait_for_page_previews(page, page_id)

    # Remove one photo: the slot stays as an empty hole and the grid does not move.
    page.locator(".slot-grid .slot").first.locator(".slot-remove button").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo removed.")
    expect(page.locator(".slot-grid .slot.empty")).to_have_count(1)

    # Remove empty slots drops the hole, leaving one slot per photo.
    page.get_by_role("button", name="Remove empty slots").click()
    expect(page.locator("#workspace-status")).to_contain_text("Empty slots removed.")
    expect(page.locator(".slot-grid .slot")).to_have_count(1)

    # Reflow regenerates one slot per assigned photo.
    page.get_by_role("button", name="Reflow").click()
    expect(page.locator("#workspace-status")).to_contain_text("Layout reflowed.")
    expect(page.locator(".slot-grid .slot")).to_have_count(1)

    # Drag a photo from the strip onto the generic auto dropzone to add it.
    page.locator(f'.unused-item[data-photo-id="{photo_ids[2]}"]').drag_to(
        page.locator(".auto-dropzone")
    )
    expect(page.locator("#workspace-status")).to_contain_text("Photo added")
    expect(page.locator(".slot-grid .slot")).to_have_count(2)
    _wait_for_page_previews(page, page_id)


def test_auto_dropzone_adds_all_selected_photos(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    page_id = live_server["page_ids"][0]
    _open_editor(page, live_server, page_id)

    page.locator(".layout-change summary").click()
    page.locator('.layout-change select[name="layout_key"]').select_option("auto")
    page.get_by_role("button", name="Preview change").click()
    preview = page.locator("#layout-change-preview")
    expect(preview).to_contain_text("Automatic")
    page.locator(".layout-change").get_by_role("button", name="Apply layout").click()
    expect(page.locator("#workspace-status")).to_contain_text("Layout changed.")

    for photo_id in photo_ids[:2]:
        page.locator(f'.unused-item-checkbox[value="{photo_id}"]').check()
    expect(page.get_by_role("button", name="Assign selected")).to_be_enabled()

    page.locator(f'.unused-item[data-photo-id="{photo_ids[0]}"]').drag_to(
        page.locator(".auto-dropzone")
    )

    expect(page.locator("#workspace-status")).to_contain_text("2 photos added and layout reflowed.")
    expect(page.locator(".slot-grid .slot")).to_have_count(2)
    expect(page.locator(".unused-pool").get_by_text("photo_00.jpg")).to_have_count(0)
    expect(page.locator(".unused-pool").get_by_text("photo_01.jpg")).to_have_count(0)


def test_layout_change_and_page_navigation(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    page_ids = live_server["page_ids"]
    _open_editor(page, live_server, page_ids[0])

    # Assign two photos so switching to a single-slot layout displaces one.
    for index, key in enumerate(("slot_0", "slot_1")):
        slot = _slot(page, key)
        slot.locator("select[name=photo_id]").select_option(str(photo_ids[index]))
        slot.get_by_role("button", name="Assign").click()
        expect(slot.locator("img")).to_have_attribute("data-photo-id", str(photo_ids[index]))

    page.locator(".layout-change summary").click()
    page.locator('.layout-change select[name="layout_key"]').select_option("single_full")
    page.get_by_role("button", name="Preview change").click()
    preview = page.locator("#layout-change-preview")
    expect(preview).to_contain_text("keeps 1 photo(s)")
    expect(preview).to_contain_text("1 photo(s) will return to the unused pool")
    preview.get_by_role("button", name="Confirm layout change").click()
    expect(page.locator("#workspace-status")).to_contain_text("Layout changed.")
    expect(page.locator(".slot")).to_have_count(1)
    expect(page.locator(".unused-pool").get_by_text("photo_01.jpg")).to_be_visible()

    # Page navigation keeps the active state and the page URL in sync.
    page.locator(f'a.page-thumb[href$="page={page_ids[1]}"]').click()
    expect(page).to_have_url(
        f"{live_server['base_url']}/projects/{live_server['project_id']}?page={page_ids[1]}"
    )
    expect(page.locator("#workspace-status")).to_contain_text("2027-01-04")
    expect(page.locator(".page-thumb.active")).to_have_attribute("aria-current", "page")


def test_pages_sidebar_arrow_keys_navigate(live_server, browser_page):
    page = browser_page
    page_ids = live_server["page_ids"]
    base = f"{live_server['base_url']}/projects/{live_server['project_id']}"
    _open_editor(page, live_server, page_ids[0])

    first = page.locator(f'a.page-thumb[href$="page={page_ids[0]}"]')
    first.focus()
    page.keyboard.press("ArrowUp")
    expect(page).to_have_url(f"{base}?page={page_ids[0]}")

    page.keyboard.press("ArrowDown")
    expect(page).to_have_url(f"{base}?page={page_ids[1]}")

    second = page.locator(f'a.page-thumb[href$="page={page_ids[1]}"]')
    second.focus()
    page.keyboard.press("ArrowDown")
    expect(page).to_have_url(f"{base}?page={page_ids[1]}")

    page.keyboard.press("ArrowUp")
    expect(page).to_have_url(f"{base}?page={page_ids[0]}")


def test_delete_key_removes_selected_slot_photo(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    slot = _slot(page, "slot_0")
    slot.locator("select[name=photo_id]").select_option(str(photo_ids[0]))
    slot.get_by_role("button", name="Assign").click()
    expect(page.locator("#workspace-status")).to_contain_text("Photo assigned.")
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[0])
    )

    # Selecting the occupied slot and pressing Delete empties it.
    _slot(page, "slot_0").click()
    expect(_slot(page, "slot_0")).to_have_class("slot occupied selected")
    page.keyboard.press("Delete")
    expect(page.locator("#workspace-status")).to_contain_text("Photo removed.")
    expect(_slot(page, "slot_0")).to_have_class("slot empty selected")
    expect(page.locator(".unused-pool").get_by_text("photo_00.jpg")).to_be_visible()


def test_delete_key_ignores_empty_slot_and_form_fields(live_server, browser_page):
    page = browser_page
    _open_editor(page, live_server, live_server["page_ids"][0])

    # An empty selected slot must not trigger a request or a status change.
    empty_slot = _slot(page, "slot_0")
    empty_slot.focus()
    page.keyboard.press("Enter")
    expect(_slot(page, "slot_0")).to_have_class("slot empty selected")
    page.keyboard.press("Delete")
    expect(page.locator("#workspace-status")).not_to_contain_text("Photo removed.")

    # Delete while typing in a form field must be left to the field.
    _slot(page, "slot_0").locator("select[name=photo_id]").focus()
    page.keyboard.press("Delete")
    expect(page.locator("#workspace-status")).not_to_contain_text("Photo removed.")


def test_photo_strip_keeps_scroll_position_across_page_switch(live_server, browser_page):
    page = browser_page
    page_ids = live_server["page_ids"]
    _open_editor(page, live_server, page_ids[0])

    # Narrow the viewport so the project-wide strip overflows horizontally.
    page.set_viewport_size({"width": 240, "height": 900})
    pool = page.locator(".unused-pool")
    page.wait_for_function(
        "() => { const el = document.querySelector('.unused-pool');"
        " return el && el.scrollWidth > el.clientWidth; }"
    )
    pool.evaluate("el => el.scrollLeft = el.scrollWidth")
    before = pool.evaluate("el => el.scrollLeft")
    assert before > 0

    # Switching calendar pages keeps the strip at the same horizontal offset.
    page.locator(f'a.page-thumb[href$="page={page_ids[1]}"]').click()
    expect(page.locator(".editor-canvas")).to_be_visible()
    page.wait_for_function(
        "(expected) => { const el = document.querySelector('.unused-pool');"
        " return el && Math.abs(el.scrollLeft - expected) < 2; }",
        arg=before,
    )


def test_photo_strip_keeps_scroll_position_after_drag_and_drop(live_server, browser_page):
    page = browser_page
    photo_ids = live_server["photo_ids"]
    _open_editor(page, live_server, live_server["page_ids"][0])

    # Show every photo so the strip keeps the same content across the drop.
    page.locator("#photo-filter").select_option("all")
    expect(page.locator(".unused-pool .unused-item")).to_have_count(3)

    # Narrow the viewport so the strip overflows horizontally.
    page.set_viewport_size({"width": 240, "height": 900})
    pool = page.locator(".unused-pool")
    page.wait_for_function(
        "() => { const el = document.querySelector('.unused-pool');"
        " return el && el.scrollWidth > el.clientWidth; }"
    )
    pool.evaluate("el => el.scrollLeft = el.scrollWidth")
    before = pool.evaluate("el => el.scrollLeft")
    assert before > 0

    # Drag the right-most (already visible) photo onto the empty first slot.
    page.locator(f'.unused-item[data-photo-id="{photo_ids[2]}"]').drag_to(_slot(page, "slot_0"))
    expect(page.locator("#workspace-status")).to_contain_text("Photo assigned.")
    expect(_slot(page, "slot_0").locator("img")).to_have_attribute(
        "data-photo-id", str(photo_ids[2])
    )

    # The strip refresh after the drop keeps the horizontal offset.
    page.wait_for_function(
        "(expected) => { const el = document.querySelector('.unused-pool');"
        " return el && Math.abs(el.scrollLeft - expected) < 2; }",
        arg=before,
    )


def test_calendar_language_switch_shows_matching_holiday_group(live_server, browser_page):
    page = browser_page
    page.goto(f"{live_server['base_url']}/projects/{live_server['project_id']}/settings")
    language = page.locator("#calendar-language")

    language.select_option("de_AT")
    expect(page.locator('[data-holiday-country="AT"]')).to_be_visible()
    expect(page.locator('[data-holiday-country="DE"]')).to_be_hidden()
    page.locator('[data-holiday-country="AT"] input[value="9"]').check()

    language.select_option("en_US")
    expect(page.locator('[data-holiday-country="US"]')).to_be_visible()
    expect(page.locator('[data-holiday-country="AT"]')).to_be_hidden()
    expect(page.locator('[data-holiday-country="AT"] input[value="9"]')).not_to_be_checked()


def test_export_workflow(live_server, browser_page):
    page = browser_page
    project_id = live_server["project_id"]
    _open_editor(page, live_server, live_server["page_ids"][0])
    page.get_by_role("link", name="Export photos").click()
    expect(page.get_by_role("heading", name="Export project")).to_be_visible()

    # DPI also applies to a PDF-only export, so it must stay enabled (and be
    # submitted) when JPG is unchecked; only JPEG quality is JPG-specific.
    page.locator("#export-jpg").uncheck()
    expect(page.locator("#export-dpi")).to_be_enabled()
    expect(page.locator("#export-quality")).to_be_disabled()
    page.locator("#export-jpg").check()
    expect(page.locator("#export-quality")).to_be_enabled()

    page.get_by_role("button", name="Export pages").click()
    result = page.locator("#export-result")
    expect(result).to_contain_text("Exported 2 of 2 page(s)", timeout=60_000)
    expect(result.get_by_role("link", name="Download PDF")).to_be_visible()
    expect(result.locator(".export-files a")).to_have_count(2)
    first_file = result.locator(".export-files a").first
    assert f"/projects/{project_id}/export/files" in first_file.get_attribute("href")


def test_preview_keeps_page_aspect_ratio_on_wide_and_narrow_viewports(live_server, browser_page):
    """The large preview letterboxes instead of stretching.

    A wide, short viewport must produce side bars; a narrow, tall viewport keeps
    the existing top/bottom bars. In both cases the rendered frame ratio has to
    match the configured page ratio.
    """
    page = browser_page
    _open_editor(page, live_server, live_server["page_ids"][0])

    cases = (
        ({"width": 1600, "height": 560}, "side"),
        ({"width": 500, "height": 1000}, "vertical"),
    )
    for viewport, expected_bars in cases:
        page.set_viewport_size(viewport)
        page.wait_for_function(
            """() => {
              const frame = document.querySelector('.page-preview-frame');
              if (!frame) return false;
              const box = frame.getBoundingClientRect();
              if (box.width < 1 || box.height < 1) return false;
              const expected = parseFloat(
                getComputedStyle(frame).getPropertyValue('--page-aspect')
              );
              return Math.abs(box.width / box.height - expected) < 0.01;
            }"""
        )
        metrics = page.evaluate(
            """() => {
              const frame = document.querySelector('.page-preview-frame');
              const container = document.querySelector('.page-preview');
              const box = frame.getBoundingClientRect();
              const area = container.getBoundingClientRect();
              return {
                width: box.width,
                height: box.height,
                containerWidth: area.width,
                containerHeight: area.height,
              };
            }"""
        )
        if expected_bars == "side":
            assert metrics["width"] < metrics["containerWidth"] - 1
        else:
            assert metrics["height"] < metrics["containerHeight"] - 1
