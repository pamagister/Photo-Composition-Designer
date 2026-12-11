"""Tests for the immutable preview asset route and retention policy.

The asset route serves cached previews by their content-derived cache key
without consulting mutable page state. New revisions produce new keys and
therefore new URLs, with old assets retained for the advertised cache lifetime.

These tests guard the contract:

* the asset route serves with ``Cache-Control: public, max-age=...,
  immutable``;
* the route never renders on a miss (returns 404 when the file is absent);
* stale files expire after 30 days without removing current or in-flight assets.
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

from PIL import Image
from starlette.testclient import TestClient

from photo_composition_designer.core.appdata import data_dir
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.gui.app import create_app
from photo_composition_designer.gui.preview_cache import (
    PREVIEW_ASSET_LEASES,
    PREVIEW_ASSET_MAX_AGE_SECONDS,
    cleanup_stale_preview_assets,
)
from photo_composition_designer.gui.settings import GuiSettings
from photo_composition_designer.project.inventory import InventoryService
from photo_composition_designer.project.rendering import ProjectRenderingService
from photo_composition_designer.project.repositories import PageRepository
from photo_composition_designer.project.services import ProjectService


def _write_photo(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), color).save(path)


def _seed(tmp_path: Path, *, page_count: int = 1) -> tuple[int, int]:
    """Seed a workspace with a project and one page; return (project_id, page_id)."""
    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    try:
        project = ProjectService(database).create_project(
            name="Asset",
            page_count=page_count,
            start_date=datetime(2027, 1, 4),
        )
        source = tmp_path / "asset-source"
        for index in range(4):
            _write_photo(source / f"photo_{index:02d}.jpg", (index * 50, 0, 0))
        inventory = InventoryService(database)
        root = inventory.add_source_root(project.id, source)
        inventory.scan(project.id, source_root_id=root.id)
        with database.connect() as connection:
            page = PageRepository(connection).list(project.id)[0]
        return project.id, page.id
    finally:
        database.close()


def _cache_key(
    tmp_path: Path,
    project_id: int,
    page_id: int,
    *,
    max_width: int = 200,
) -> str:
    """Compute the preview cache key for a page using the same inputs the renderer uses."""
    from photo_composition_designer.project.rendering import (
        ProjectRenderingService,
        preview_cache_key_for,
    )

    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    try:
        rendering = ProjectRenderingService(database)
        connection = database.connect()
        page = PageRepository(connection).get(page_id)
        assert page is not None
        return preview_cache_key_for(rendering, connection, page, max_width=max_width)
    finally:
        connection.close()
        database.close()


def test_preview_asset_serves_immutable(tmp_path, monkeypatch):
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # Render the preview to create the file on disk.
    rendered = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200}
    )
    assert rendered.status_code == 200
    assert rendered.headers["cache-control"] == "no-cache"

    # The immutable asset route serves the same bytes with a 30-day cache.
    key = _cache_key(tmp_path, project_id, page_id, max_width=200)
    asset = client.get(f"/projects/{project_id}/preview-assets/{key}.jpg")
    assert asset.status_code == 200
    assert asset.headers["content-type"] == "image/jpeg"
    assert "immutable" in asset.headers["cache-control"]
    assert f"max-age={PREVIEW_ASSET_MAX_AGE_SECONDS}" in asset.headers["cache-control"]
    assert asset.content == rendered.content

    asset_path = tmp_path / "cache" / "previews" / "pages" / f"{key}.jpg"
    expired_at = time.time() - PREVIEW_ASSET_MAX_AGE_SECONDS - 1
    os.utime(asset_path, (expired_at, expired_at))
    removed = cleanup_stale_preview_assets(
        tmp_path / "cache" / "previews",
        current_keys=set(),
    )
    assert removed == 1


def test_preview_asset_returns_404_when_file_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # No preview has been rendered yet, so the asset route must not render.
    key = _cache_key(tmp_path, project_id, page_id, max_width=200)
    response = client.get(f"/projects/{project_id}/preview-assets/{key}.jpg")
    assert response.status_code == 404


def test_preview_asset_rejects_invalid_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, _ = _seed(tmp_path)

    # A path-traversal attempt must be rejected before touching the filesystem.
    response = client.get(f"/projects/{project_id}/preview-assets/../../etc/passwd.jpg")
    assert response.status_code == 404
    response = client.get(f"/projects/{project_id}/preview-assets/NOTAHEXKEY123456789012.jpg")
    assert response.status_code == 400


def test_preview_asset_old_revision_serves_original_bytes(tmp_path, monkeypatch):
    """An in-flight request for an old revision's URL must still serve the
    original complete bytes after a new revision is rendered."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # Render the preview at the initial revision.
    client.get(f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200})
    old_key = _cache_key(tmp_path, project_id, page_id, max_width=200)
    old_bytes = client.get(f"/projects/{project_id}/preview-assets/{old_key}.jpg").content

    # Change the page (assign a photo) to bump the revision.
    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    try:
        with database.connect() as connection:
            photo_id = connection.execute("SELECT id FROM photos ORDER BY id LIMIT 1").fetchone()[0]
            layout = connection.execute(
                "SELECT layout_id FROM pages WHERE id = ?", (page_id,)
            ).fetchone()
            slot_id = None
            if layout and layout[0] is not None:
                slot = connection.execute(
                    "SELECT id FROM layout_slots WHERE layout_id = ? ORDER BY position LIMIT 1",
                    (layout[0],),
                ).fetchone()
                slot_id = slot[0] if slot else None
    finally:
        database.close()

    if slot_id is not None:
        assign = client.post(
            f"/projects/{project_id}/pages/{page_id}/assign",
            data={"slot_id": slot_id, "photo_id": photo_id},
        )
        assert assign.status_code == 200

        # Render the preview at the new revision.
        client.get(f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200})
        new_key = _cache_key(tmp_path, project_id, page_id, max_width=200)
        assert new_key != old_key

        # The old asset URL still serves the original complete bytes.
        old_response = client.get(f"/projects/{project_id}/preview-assets/{old_key}.jpg")
        assert old_response.status_code == 200
        assert old_response.content == old_bytes


def test_cleanup_expires_only_superseded_unleased_previews(tmp_path):
    preview_dir = tmp_path / "previews"
    pages_dir = preview_dir / "pages"
    pages_dir.mkdir(parents=True)
    current = pages_dir / f"{'a' * 24}.jpg"
    expired = pages_dir / f"{'b' * 24}.jpg"
    recent = pages_dir / f"{'c' * 24}.jpg"
    leased = pages_dir / f"{'d' * 24}.jpg"
    for path in (current, expired, recent, leased):
        path.write_bytes(b"preview")

    now = PREVIEW_ASSET_MAX_AGE_SECONDS * 3
    old_mtime = now - PREVIEW_ASSET_MAX_AGE_SECONDS - 1
    os.utime(current, (old_mtime, old_mtime))
    os.utime(expired, (old_mtime, old_mtime))
    os.utime(recent, (now - PREVIEW_ASSET_MAX_AGE_SECONDS + 1,) * 2)
    os.utime(leased, (old_mtime, old_mtime))
    assert PREVIEW_ASSET_LEASES.acquire(leased)
    try:
        removed = cleanup_stale_preview_assets(
            preview_dir,
            current_keys={current.stem},
            now=now,
        )
        assert removed == 1
        assert current.is_file()
        assert recent.is_file()
        assert leased.is_file()
        assert not expired.exists()
    finally:
        PREVIEW_ASSET_LEASES.release(leased)

    removed = cleanup_stale_preview_assets(preview_dir, current_keys=set(), now=now)
    assert removed == 2
    assert not current.exists()
    assert not leased.exists()
    assert recent.is_file()


def test_preview_status_returns_ready_when_file_exists(tmp_path, monkeypatch):
    """The status endpoint returns 'ready' when the preview file exists."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # Render the preview to create the file.
    client.get(f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200})

    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    data = status.json()
    assert data["status"] == "ready"
    assert data["revision"] >= 0


def test_preview_status_is_scoped_to_the_requested_job(tmp_path, monkeypatch):
    """A stale failure for another width must not fail the requested preview."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    worker = client.app.state.preview_worker
    worker._job_errors[("other", 0, 0, "preview")] = "unrelated stale failure"

    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    assert status.json()["status"] in ("ready", "refreshing")


def test_preview_status_reports_only_the_failed_job(tmp_path, monkeypatch):
    """The status endpoint returns the error for the exact requested job."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # The status endpoint submits the requested job, which clears its prior
    # failure. Seed the error after submission via a one-shot submit that
    # raises before the endpoint's status check.
    worker = client.app.state.preview_worker
    worker._job_errors[("unrelated", 0, 0, "preview")] = "unrelated stale failure"

    original_submit = worker.submit

    def submit_then_fail(project_id, page_id, **kwargs):
        original_submit(project_id, page_id, **kwargs)
        key = (project_id, page_id, kwargs["max_width"], kwargs.get("mode", "preview"))
        worker._job_errors[key] = "boom"

    worker.submit = submit_then_fail
    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    assert status.json()["status"] == "error"
    assert status.json()["error"] == "boom"

    # A different width for the same page is not affected by the 200 failure.
    worker.submit = original_submit
    worker._job_errors.pop((project_id, page_id, 800, "preview"), None)
    other = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 800}
    )
    assert other.json()["status"] in ("ready", "refreshing")


def test_preview_status_reports_recorded_error_without_resubmitting(tmp_path, monkeypatch):
    """A recorded render failure stays visible instead of looping on refreshing.

    Regression: preview-status submitted on every poll, and submit() clears
    the previous job error, so a permanently failing render (e.g. a missing
    map shapefile in a broken install) was reported as "refreshing" forever.
    """
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    worker = client.app.state.preview_worker
    worker._job_errors[(project_id, page_id, 200, "preview")] = "missing shapefile"

    for _ in range(2):
        status = client.get(
            f"/projects/{project_id}/pages/{page_id}/preview-status",
            params={"max_width": 200},
        )
        assert status.status_code == 200
        assert status.json()["status"] == "error"
        assert status.json()["error"] == "missing shapefile"


def test_preview_status_returns_refreshing_or_ready_when_file_absent(tmp_path, monkeypatch):
    """The status endpoint returns 'refreshing' (or 'ready' with sync worker)
    when the file is absent."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    # No preview has been rendered yet.
    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    data = status.json()
    # With the sync worker, the status endpoint submits a job that renders
    # inline, so by the time the response is built the file may exist.
    assert data["status"] in ("ready", "refreshing")


def test_preview_route_returns_200_with_sync_worker(tmp_path, monkeypatch):
    """The preview route returns 200 with a real image (sync worker renders
    inline, so the file exists by the time the route checks)."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    response = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200}
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert len(response.content) > 100  # Not the 1x1 placeholder


def test_preview_retry_resubmits_after_error(tmp_path, monkeypatch):
    """Retry re-submits a failed preview; once the cause is fixed it renders.

    The render failure is real: ``ProjectRenderingService.render_preview``
    is monkeypatched to raise (the same seam ``test_preview_worker`` uses)
    while ``failing`` is enabled, so the synchronous worker records the
    error for the exact job instead of a seeded dict entry.
    """
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)
    worker = client.app.state.preview_worker

    calls: list[tuple[int, int, int]] = []
    failing = {"enabled": True}
    original_render = ProjectRenderingService.render_preview

    def flaky_render(self, proj_id, pg_id, *, max_width=800, mode="preview"):
        calls.append((proj_id, pg_id, max_width))
        if failing["enabled"]:
            raise RuntimeError("boom render failed")
        return original_render(self, proj_id, pg_id, max_width=max_width, mode=mode)

    monkeypatch.setattr(ProjectRenderingService, "render_preview", flaky_render)

    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    assert status.json()["status"] == "error"
    assert "boom render failed" in status.json()["error"]
    assert worker.error_for(project_id, page_id, max_width=200) is not None
    assert len(calls) == 1

    # Retrying while the cause persists submits a fresh job (second render
    # attempt) and records the failure again.
    retry = client.post(
        f"/projects/{project_id}/pages/{page_id}/preview/retry", params={"max_width": 200}
    )
    assert retry.status_code == 200
    assert retry.json()["status"] == "error"
    assert "boom render failed" in retry.json()["error"]
    assert len(calls) == 2
    assert worker.error_for(project_id, page_id, max_width=200) is not None

    # Fix the cause; the next retry clears the recorded error, submits a
    # fresh job, and the preview renders.
    failing["enabled"] = False
    retry = client.post(
        f"/projects/{project_id}/pages/{page_id}/preview/retry", params={"max_width": 200}
    )
    assert retry.status_code == 202
    assert retry.json()["status"] == "retrying"
    assert retry.json()["revision"] >= 0
    assert len(calls) == 3
    assert worker.error_for(project_id, page_id, max_width=200) is None

    status = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview-status", params={"max_width": 200}
    )
    assert status.status_code == 200
    assert status.json()["status"] == "ready"

    preview = client.get(
        f"/projects/{project_id}/pages/{page_id}/preview", params={"max_width": 200}
    )
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/jpeg"
    assert len(preview.content) > 100  # Not the 1x1 placeholder


def test_preview_retry_unknown_page_or_project_errors_like_preview_status(tmp_path, monkeypatch):
    """Retry validates project/page like preview-status and submits nothing."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)
    worker = client.app.state.preview_worker

    submissions: list[tuple[int, int]] = []
    original_submit = worker.submit

    def recording_submit(proj_id, pg_id, **kwargs):
        submissions.append((proj_id, pg_id))
        return original_submit(proj_id, pg_id, **kwargs)

    worker.submit = recording_submit

    missing_page = client.post(
        f"/projects/{project_id}/pages/9999/preview/retry", params={"max_width": 200}
    )
    assert missing_page.status_code == 404
    assert missing_page.json() == {
        "status": "error",
        "revision": 0,
        "error": "page not found",
    }

    missing_project = client.post(
        f"/projects/9999/pages/{page_id}/preview/retry", params={"max_width": 200}
    )
    assert missing_project.status_code == 404
    assert missing_project.json()["status"] == "error"
    assert missing_project.json()["error"] == "page not found"

    # The sibling status endpoint errors the same way for an unknown page.
    sibling = client.get(
        f"/projects/{project_id}/pages/9999/preview-status", params={"max_width": 200}
    )
    assert sibling.status_code == 404
    assert sibling.json()["error"] == "page not found"

    assert submissions == []


def test_editor_canvas_shows_hidden_preview_retry_button(tmp_path, monkeypatch):
    """The editor canvas carries a hidden, keyboard-operable retry button."""
    monkeypatch.setenv("PCD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PCD_CACHE_DIR", str(tmp_path / "cache"))
    client = TestClient(create_app(GuiSettings(), sync_preview_worker=True))
    project_id, page_id = _seed(tmp_path)

    response = client.get(f"/projects/{project_id}/pages/{page_id}")

    assert response.status_code == 200
    assert 'class="page-preview-retry" role="alert" hidden' in response.text
    assert "data-preview-retry" in response.text
    assert 'aria-label="Retry loading the page preview"' in response.text
    assert ">Retry preview</button>" in response.text
