"""Tests for distribution proposals and page editing services."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from photo_composition_designer.core.errors import (
    DuplicateSlotAssignmentError,
)
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.project.distribution import DistributionService
from photo_composition_designer.project.editing import PageEditingService
from photo_composition_designer.project.inventory import InventoryService
from photo_composition_designer.project.models import DistributionProposal, LayoutSlot
from photo_composition_designer.project.repositories import (
    LayoutRepository,
    PageRepository,
    PhotoRepository,
)
from photo_composition_designer.project.services import ProjectService


def _write_photo(path: Path, color: tuple[int, int, int] = (255, 0, 0)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 10), color).save(path)


def _setup(
    tmp_path: Path,
    *,
    page_count: int = 2,
    photo_count: int = 4,
    slots_per_page: int = 2,
    start_date: datetime | None = None,
    auto_layout: bool = False,
) -> tuple[WorkspaceDatabase, DistributionService, PageEditingService, object]:
    database = WorkspaceDatabase(tmp_path / "workspace.sqlite3")
    service = ProjectService(database)
    project = service.create_project(
        name="Dist",
        page_count=page_count,
        start_date=start_date or datetime(2027, 1, 4),
        settings={},
        output_profile={},
        import_metadata={"source": "test"},
    )

    source = tmp_path / "source"
    for index in range(photo_count):
        _write_photo(source / f"photo_{index:02d}.jpg", (index * 30, 0, 0))
    inventory = InventoryService(database)
    root = inventory.add_source_root(project.id, source)
    inventory.scan(project.id, source_root_id=root.id)

    with database.transaction() as connection:
        layout_repo = LayoutRepository(connection)
        page_repo = PageRepository(connection)
        pages = page_repo.list(project.id)
        if auto_layout:
            from photo_composition_designer.layouts.loader import (
                AUTO_LAYOUT_KEY,
                AUTO_LAYOUT_NAME,
            )

            layout = layout_repo.add(AUTO_LAYOUT_KEY, 1, AUTO_LAYOUT_NAME, [])
            for page in pages:
                page_repo.set_layout(page.id, layout.id, layout.version)
            return (
                database,
                DistributionService(database),
                PageEditingService(database),
                project,
            )
        for page in pages:
            slots = [
                LayoutSlot(
                    id=0,
                    layout_id=0,
                    slot_key=f"slot_{i}",
                    position=i,
                    x=i * (1.0 / slots_per_page),
                    y=0.0,
                    width=1.0 / slots_per_page,
                    height=1.0,
                    z_index=0,
                    crop_mode="cover",
                )
                for i in range(slots_per_page)
            ]
            layout = layout_repo.add(f"layout_{page.page_index}", 1, "Test", slots)
            page_repo.set_layout(page.id, layout.id, 1)

    return (
        database,
        DistributionService(database),
        PageEditingService(database),
        project,
    )


def test_equal_proposal_splits_photos_across_pages(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, slots_per_page=2
    )
    proposal = distribution.propose(project.id, strategy="equal")
    assert len(proposal.pages) == 2
    assert sum(len(group) for group in proposal.pages) == 4


def test_equal_proposal_overflow_stays_unassigned(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=1, photo_count=3, slots_per_page=2
    )
    proposal = distribution.propose(project.id, strategy="equal")
    assigned = sum(len(group) for group in proposal.pages)
    assert assigned == 2
    assert len(proposal.unassigned) == 1


def test_random_proposal_is_reproducible(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, slots_per_page=2
    )
    first = distribution.propose(project.id, strategy="random", seed=42)
    second = distribution.propose(project.id, strategy="random", seed=42)
    assert first.pages == second.pages
    assert first.seed == 42


def test_proposal_does_not_mutate_assignments(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, slots_per_page=2
    )
    distribution.propose(project.id, strategy="equal")
    with database.connect() as connection:
        count = connection.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
    assert count == 0


def test_apply_proposal_persists_assignments(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, slots_per_page=2
    )
    proposal = distribution.propose(project.id, strategy="equal")
    distribution.apply(project.id, proposal)
    with database.connect() as connection:
        count = connection.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
        revisions = [page.render_revision for page in PageRepository(connection).list(project.id)]
    assert count == 4
    assert revisions == [2, 2]


def test_apply_matches_photo_orientation_to_slot_orientation(tmp_path: Path) -> None:
    database = WorkspaceDatabase(tmp_path / "workspace.sqlite3")
    project = ProjectService(database).create_project(
        name="Orient", page_count=1, start_date=datetime(2027, 1, 4)
    )
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (20, 40), (255, 0, 0)).save(source / "portrait.jpg")
    Image.new("RGB", (40, 20), (0, 255, 0)).save(source / "landscape.jpg")
    inventory = InventoryService(database)
    root = inventory.add_source_root(project.id, source)
    inventory.scan(project.id, source_root_id=root.id)

    with database.transaction() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).add(
            "orient",
            1,
            "Orient",
            [
                LayoutSlot(0, 0, "portrait", 0, 0.0, 0.0, 0.15, 1.0, 0, "cover"),
                LayoutSlot(0, 0, "landscape", 1, 0.85, 0.0, 0.15, 1.0, 0, "cover"),
            ],
        )
        PageRepository(connection).set_layout(page.id, layout.id, 1)
        photos = {
            photo.filename: photo.id for photo in PhotoRepository(connection).list(project.id)
        }

    # Propose landscape first to prove the order is corrected on apply.
    proposal = DistributionProposal(
        strategy="equal",
        pages=[[photos["landscape.jpg"], photos["portrait.jpg"]]],
    )
    DistributionService(database).apply(project.id, proposal)

    with database.connect() as connection:
        assignments = {
            row["slot_id"]: row["photo_id"]
            for row in connection.execute("SELECT slot_id, photo_id FROM assignments").fetchall()
        }
    assert assignments[layout.slots[0].id] == photos["portrait.jpg"]
    assert assignments[layout.slots[1].id] == photos["landscape.jpg"]


def test_assign_to_empty_slot_and_unused_pool(tmp_path: Path) -> None:
    database, _distribution, editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2
    )
    with database.connect() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).get_by_id(page.layout_id)
        photo = connection.execute("SELECT id FROM photos ORDER BY id LIMIT 1").fetchone()
        slot = layout.slots[0]

    editing.assign_to_empty_slot(project.id, page.id, slot.id, photo["id"])
    pool = editing.unused_pool(project.id)
    assert len(pool) == 1


def test_assign_allows_reusing_photo(tmp_path: Path) -> None:
    database, _distribution, editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2
    )
    with database.connect() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).get_by_id(page.layout_id)
        photos = connection.execute("SELECT id FROM photos ORDER BY id").fetchall()

    editing.assign_to_empty_slot(project.id, page.id, layout.slots[0].id, photos[0]["id"])
    editing.assign_to_empty_slot(project.id, page.id, layout.slots[1].id, photos[0]["id"])

    with database.connect() as connection:
        rows = connection.execute(
            "SELECT photo_id FROM assignments WHERE project_id = ? ORDER BY slot_id",
            (project.id,),
        ).fetchall()
    assert [row["photo_id"] for row in rows] == [photos[0]["id"], photos[0]["id"]]


def test_assign_rejects_occupied_slot(tmp_path: Path) -> None:
    database, _distribution, editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2
    )
    with database.connect() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).get_by_id(page.layout_id)
        photos = connection.execute("SELECT id FROM photos ORDER BY id").fetchall()

    editing.assign_to_empty_slot(project.id, page.id, layout.slots[0].id, photos[0]["id"])
    with pytest.raises(DuplicateSlotAssignmentError):
        editing.assign_to_empty_slot(project.id, page.id, layout.slots[0].id, photos[1]["id"])


def test_remove_returns_photo_to_pool(tmp_path: Path) -> None:
    database, _distribution, editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2
    )
    with database.connect() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).get_by_id(page.layout_id)
        photos = connection.execute("SELECT id FROM photos ORDER BY id").fetchall()

    editing.assign_to_empty_slot(project.id, page.id, layout.slots[0].id, photos[0]["id"])
    assert len(editing.unused_pool(project.id)) == 1
    editing.remove(project.id, page.id, layout.slots[0].id)
    assert len(editing.unused_pool(project.id)) == 2


def test_swap_moves_photos_between_slots(tmp_path: Path) -> None:
    database, _distribution, editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2
    )
    with database.connect() as connection:
        page = PageRepository(connection).list(project.id)[0]
        layout = LayoutRepository(connection).get_by_id(page.layout_id)
        photos = connection.execute("SELECT id FROM photos ORDER BY id").fetchall()

    editing.assign_to_empty_slot(project.id, page.id, layout.slots[0].id, photos[0]["id"])
    editing.assign_to_empty_slot(project.id, page.id, layout.slots[1].id, photos[1]["id"])
    editing.swap(project.id, page.id, layout.slots[0].id, layout.slots[1].id)

    with database.connect() as connection:
        assignments = {
            row["slot_id"]: row["photo_id"]
            for row in connection.execute(
                "SELECT slot_id, photo_id FROM assignments WHERE page_id = ?",
                (page.id,),
            ).fetchall()
        }
    assert assignments[layout.slots[0].id] == photos[1]["id"]
    assert assignments[layout.slots[1].id] == photos[0]["id"]


def test_date_aware_proposal_matches_weeks(tmp_path: Path) -> None:
    start = datetime(2027, 1, 4)
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, slots_per_page=2, start_date=start
    )
    proposal = distribution.propose(project.id, strategy="date_aware")
    assert len(proposal.pages) == 1


def test_all_mode_assigns_every_available_photo_across_auto_pages(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, auto_layout=True
    )
    proposal = distribution.propose(project.id, mode="all", strategy="equal")

    assert proposal.mode == "all"
    assert proposal.reset_layouts is True
    assert sum(len(group) for group in proposal.pages) == 4
    assert proposal.unassigned == []


def test_all_mode_date_grouped_balances_pages(tmp_path: Path) -> None:
    start = datetime(2027, 1, 4)
    database, distribution, _editing, project = _setup(
        tmp_path,
        page_count=2,
        photo_count=12,
        start_date=start,
        auto_layout=True,
    )
    proposal = distribution.propose(project.id, mode="all", strategy="date_grouped")

    assert proposal.strategy == "date_grouped"
    assert [len(group) for group in proposal.pages] == [6, 6]


def test_all_mode_random_is_reproducible(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, auto_layout=True
    )
    first = distribution.propose(project.id, mode="all", strategy="random", seed=42)
    second = distribution.propose(project.id, mode="all", strategy="random", seed=42)

    assert first.pages == second.pages
    assert first.seed == 42


def test_best_mode_selects_about_page_count_times_target(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=10, auto_layout=True
    )
    proposal = distribution.propose(
        project.id, mode="best", strategy="date_grouped", best_range="3-5"
    )

    # 2 pages * target average 4 = 8 selected, 2 left unused.
    assert sum(len(group) for group in proposal.pages) == 8
    assert len(proposal.not_selected) == 2
    assert proposal.reset_layouts is True


def test_best_mode_random_grouped_varies_counts_within_range(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=10, photo_count=60, auto_layout=True
    )
    proposal = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=7, best_range="2-5"
    )

    counts = [len(group) for group in proposal.pages]
    assert all(2 <= count <= 5 for count in counts)
    assert len(set(counts)) > 1
    assert proposal.reset_layouts is True
    assert proposal.seed == 7


def test_random_grouped_is_reproducible_and_seed_sensitive(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=10, photo_count=60, auto_layout=True
    )
    first = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=7, best_range="2-5"
    )
    repeat = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=7, best_range="2-5"
    )
    other = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=8, best_range="2-5"
    )

    assert first.pages == repeat.pages
    assert distribution.digest(first) == distribution.digest(repeat)
    assert distribution.digest(first) != distribution.digest(other)


def test_random_grouped_draws_a_seed_when_left_unset(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=4, photo_count=40, auto_layout=True
    )
    proposal = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=None, best_range="2-5"
    )

    assert proposal.seed is not None


def test_random_grouped_rejected_outside_best_mode(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=10, auto_layout=True
    )
    for mode in ("all", "slots"):
        try:
            distribution.propose(project.id, mode=mode, strategy="random_grouped", best_range="3-5")
        except ValueError as error:
            assert "random_grouped" in str(error)
        else:
            raise AssertionError(f"expected ValueError for random_grouped in {mode} mode")


def test_random_grouped_applies_via_automatic_layout(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=5, photo_count=40, auto_layout=True
    )
    proposal = distribution.propose(
        project.id, mode="best", strategy="random_grouped", seed=3, best_range="2-5"
    )
    distribution.apply(project.id, proposal)

    with database.connect() as connection:
        pages = PageRepository(connection).list(project.id)
        for page in pages:
            assert page.layout_id is not None
            layout = LayoutRepository(connection).get_by_id(page.layout_id)
            assert layout is not None and layout.key == "auto"


def test_apply_all_mode_switches_every_page_to_auto(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=2, photo_count=4, slots_per_page=2
    )
    proposal = distribution.propose(project.id, mode="all", strategy="equal")
    distribution.apply(project.id, proposal)

    with database.connect() as connection:
        pages = PageRepository(connection).list(project.id)
        for page in pages:
            assert page.layout_id is not None
            layout = LayoutRepository(connection).get_by_id(page.layout_id)
            assert layout is not None
            assert layout.key == "auto"


def test_digest_changes_between_modes(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=1, photo_count=4, auto_layout=True
    )
    slots_proposal = distribution.propose(project.id, mode="slots", strategy="equal")
    all_proposal = distribution.propose(project.id, mode="all", strategy="equal")

    assert distribution.digest(slots_proposal) != distribution.digest(all_proposal)


def test_date_grouped_rejected_in_slots_mode(tmp_path: Path) -> None:
    database, distribution, _editing, project = _setup(
        tmp_path, page_count=1, photo_count=2, auto_layout=True
    )
    try:
        distribution.propose(project.id, mode="slots", strategy="date_grouped")
    except ValueError as error:
        assert "date_grouped" in str(error)
    else:
        raise AssertionError("expected ValueError for date_grouped in slots mode")
