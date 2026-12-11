"""Ordered full-page rendering and image/PDF export from project data.

Renders each page in project order using the project's own output profile and
the persisted layout snapshot and assignments, then writes the requested output
formats: individual JPEG/PNG pages and/or a combined PDF.
"""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from photo_composition_designer.core.output_profile import OutputProfile
from photo_composition_designer.core.settings import Settings
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.project.models import CalendarPage
from photo_composition_designer.project.rendering import PageRenderInput, ProjectRenderingService
from photo_composition_designer.project.repositories import PageRepository
from photo_composition_designer.render.object_detector import ObjectDetector
from photo_composition_designer.render.page import PageComposer

_IMAGE_SUFFIXES = {"JPEG": ".jpg", "PNG": ".png"}

COLOR_MODES = ("CMYK", "RGB")


def normalize_color_mode(color_mode: str) -> str:
    """Return the canonical CMYK/RGB spelling or raise ``ValueError``."""
    normalized = str(color_mode).strip().upper()
    if normalized not in COLOR_MODES:
        raise ValueError(f"Color mode must be CMYK or RGB: {color_mode!r}")
    return normalized


def convert_image_color_mode(image: Image.Image, color_mode: str) -> Image.Image:
    """Return ``image`` converted to RGB or CMYK.

    The CMYK conversion extracts the key (black) channel properly
    (``K = 255 - max(R, G, B)``) instead of Pillow's naive conversion,
    which would render neutrals and black as rich CMY black without any
    K. This is a plain RGB-to-CMYK computation without an ICC profile,
    so colors can shift relative to a color-managed conversion.
    """
    mode = normalize_color_mode(color_mode)
    rgb = image.convert("RGB")
    if mode == "RGB":
        return rgb
    array = np.asarray(rgb, dtype=np.int32)
    maximum = array.max(axis=2)
    key = 255 - maximum
    channels = []
    for component in range(3):
        channel = np.zeros(maximum.shape, dtype=np.int32)
        np.floor_divide(
            (255 - array[:, :, component] - key) * 255 + maximum // 2,
            maximum,
            out=channel,
            where=maximum > 0,
        )
        channels.append(channel)
    cmyk = np.stack([*channels, key], axis=2).astype(np.uint8)
    return Image.fromarray(cmyk, mode="CMYK")


def continuous_pdf_order(count: int) -> list[int]:
    """Return page indices for continuous top-bound duplex flipping.

    Fronts are read in order, then the calendar is turned once and the backs
    are read in reverse sheet order. For ``count`` pages the sequence is
    ``[0, count - 1, 1, count - 2, 2, ...]`` (0-based indices).
    """
    order: list[int] = []
    left, right = 0, count - 1
    while left <= right:
        order.append(left)
        if right != left:
            order.append(right)
        left += 1
        right -= 1
    return order


@dataclass(frozen=True)
class ExportResult:
    """Outcome of a project export."""

    pages: int
    rendered: list[Path]
    pdf_path: Path | None
    warnings: tuple[str, ...] = ()
    rendered_pages: int = 0
    color_mode: str = "RGB"


@dataclass
class ExportProgress:
    """Mutable progress record for one project export."""

    status: str = "idle"
    completed: int = 0
    total: int = 0
    error: str = ""

    @property
    def percent(self) -> int:
        """Return completion as an integer percentage."""
        if self.total <= 0:
            return 0
        return min(100, round(self.completed * 100 / self.total))


class ExportProgressTracker:
    """Thread-safe progress records shared by the export route and poller."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[int, ExportProgress] = {}

    def start(self, project_id: int) -> None:
        """Mark an export as running and reset its counters."""
        with self._lock:
            self._states[project_id] = ExportProgress(status="running")

    def update(self, project_id: int, completed: int, total: int) -> None:
        """Record the number of processed pages."""
        with self._lock:
            state = self._states.setdefault(project_id, ExportProgress(status="running"))
            state.completed = completed
            state.total = total

    def finish(self, project_id: int, *, status: str, error: str = "") -> None:
        """Mark an export as done or failed."""
        with self._lock:
            state = self._states.setdefault(project_id, ExportProgress())
            state.status = status
            state.error = error
            if status == "done":
                state.completed = state.total

    def get(self, project_id: int) -> ExportProgress:
        """Return a snapshot of the current progress record."""
        with self._lock:
            return replace(self._states.get(project_id, ExportProgress()))


@dataclass
class ExportJob:
    """Terminal outcome and inputs of one background export job per project."""

    status: str = "idle"  # idle | running | done | error
    error: str = ""
    result: ExportResult | None = None
    folder: str = ""
    dpi: str = ""
    jpeg_quality: str = ""
    color_mode: str = "CMYK"
    thread: threading.Thread | None = None


class ExportJobRegistry:
    """Thread-safe per-project export job registry with a duplicate guard.

    One job per project may run at a time. A second export for the same project
    while one is running is detected atomically and reported as the existing
    running job instead of starting a duplicate render.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[int, ExportJob] = {}

    def start(self, project_id: int, job: ExportJob) -> ExportJob | None:
        """Register ``job`` unless a job for ``project_id`` is already running.

        Returns the existing running job when a duplicate is detected so the
        caller can surface the running state. Returns ``None`` when the job was
        registered and the caller may proceed with the render.
        """
        with self._lock:
            existing = self._jobs.get(project_id)
            if existing is not None and existing.status == "running":
                return existing
            self._jobs[project_id] = job
            return None

    def finish(
        self,
        project_id: int,
        *,
        status: str,
        error: str = "",
        result: ExportResult | None = None,
    ) -> None:
        """Publish the terminal outcome (``done`` or ``error``) of a job."""
        with self._lock:
            job = self._jobs.get(project_id)
            if job is not None:
                job.status = status
                job.error = error
                job.result = result

    def get(self, project_id: int) -> ExportJob | None:
        """Return the job record for ``project_id`` if one exists."""
        with self._lock:
            return self._jobs.get(project_id)


class ProjectExporter:
    """Render project pages in order and write the requested output formats."""

    def __init__(
        self,
        database: WorkspaceDatabase,
        settings: Settings | None = None,
        *,
        composer: PageComposer | None = None,
        anniversaries_path: Path | None = None,
        object_detector: ObjectDetector | None = None,
    ) -> None:
        self._database = database
        self._composer = composer or PageComposer(object_detector=object_detector)
        self._default_profile = (
            OutputProfile.from_settings(settings) if settings is not None else None
        )
        self._anniversaries_path = anniversaries_path

    def _service(self) -> ProjectRenderingService:
        return ProjectRenderingService(
            self._database,
            composer=self._composer,
            default_profile=self._default_profile,
            anniversaries_path=self._anniversaries_path,
        )

    @staticmethod
    def _render_input_at_dpi(render_input: PageRenderInput, dpi: int) -> PageRenderInput:
        """Return ``render_input`` with its profile DPI replaced by ``dpi``.

        Rendering at the requested DPI (instead of only stamping it as
        metadata on save) keeps the physical page size unchanged.
        """
        profile = render_input.output_profile
        if profile.size.dpi == dpi:
            return render_input
        return replace(
            render_input,
            output_profile=replace(profile, size=replace(profile.size, dpi=dpi)),
        )

    def _save_page(
        self,
        image: Image.Image,
        page: CalendarPage,
        output_dir: Path,
        *,
        image_format: str,
        quality: int,
        dpi: int,
        color_mode: str = "RGB",
    ) -> Path:
        """Write one rendered page in the requested image format and color mode."""
        image_format = image_format.upper()
        suffix = _IMAGE_SUFFIXES[image_format]
        output_path = Path(output_dir) / f"page_{page.page_index:03d}{suffix}"
        if image_format == "JPEG":
            convert_image_color_mode(image, color_mode).save(
                output_path,
                format="JPEG",
                quality=quality,
                dpi=(dpi, dpi),
                optimize=True,
            )
        else:
            # PNG has no CMYK color space, so PNG pages always stay RGB.
            image.convert("RGB").save(output_path, format="PNG", dpi=(dpi, dpi))
        return output_path

    def render_page(
        self,
        connection,
        project_id: int,
        page: CalendarPage,
        output_dir: Path,
        *,
        image_format: str = "PNG",
        quality: int = 90,
        dpi: int = 300,
        color_mode: str = "RGB",
    ) -> Path:
        """Render one full page to an image file at ``dpi``."""
        service = self._service()
        render_input = self._render_input_at_dpi(service.build_input(connection, page), dpi)
        image = service.render_input(render_input)
        return self._save_page(
            image,
            page,
            output_dir,
            image_format=image_format,
            quality=quality,
            dpi=dpi,
            color_mode=color_mode,
        )

    def render_project(
        self,
        project_id: int,
        output_dir: Path,
        *,
        write_pdf: bool = True,
        write_pages: bool = True,
        image_format: str = "PNG",
        jpeg_quality: int | None = None,
        dpi: int | None = None,
        pdf_continuous: bool = False,
        color_mode: str = "RGB",
        progress: Callable[[int, int], None] | None = None,
    ) -> ExportResult:
        """Render all pages in project order and write the requested outputs.

        Individual page images are written when ``write_pages`` is true. The PDF
        is always composed from a lossless render of each page, so disabling the
        JPEG output does not reduce the PDF quality. Missing or unavailable
        assets are reported as warnings instead of aborting the export.

        When ``pdf_continuous`` is true the PDF pages are reordered for
        continuous flipping of a top-bound, double-sided calendar: all fronts in
        order, then all backs after a single turn. The individual page images
        are always written in project order and are unaffected.

        ``dpi`` overrides the project profile DPI for this export: pages are
        rendered at ``dpi`` (and stamped with it), so the physical page size
        is unchanged. Without ``dpi`` the profile DPI is used.

        ``color_mode`` selects CMYK or RGB for the JPEG pages and the PDF
        (PNG pages always stay RGB). The PDF is composed from lossless
        temporary renders, so a CMYK PDF is built from TIFF sources rather
        than the lossy JPEG pages.

        ``progress`` is called with ``(completed, total)`` before rendering and
        after every page, including pages that could not be rendered. This lets
        callers expose a live progress indicator without changing the synchronous
        export contract.
        """
        image_format = image_format.upper()
        if image_format not in _IMAGE_SUFFIXES:
            raise ValueError(f"unsupported export image format: {image_format}")
        effective_color_mode = normalize_color_mode(color_mode)

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        warnings: list[str] = []
        rendered: list[Path] = []
        rendered_pages = 0

        connection = self._database.connect()
        service = self._service()
        profile = service.profile_for(connection, project_id)
        pages = PageRepository(connection).list(project_id)
        total_pages = len(pages)
        if progress is not None:
            progress(0, total_pages)
        effective_dpi = int(dpi) if dpi is not None else profile.size.dpi
        effective_quality = (
            int(jpeg_quality) if jpeg_quality is not None else profile.size.jpeg_quality
        )

        with tempfile.TemporaryDirectory(prefix="pcd-export-") as temporary:
            temporary_dir = Path(temporary)
            pdf_sources: list[Path] = []
            processed_pages = 0
            for page in pages:
                try:
                    try:
                        render_input, page_warnings = service.build_input_with_warnings(
                            connection, page
                        )
                    except (OSError, ValueError) as error:
                        warnings.extend(service.assignment_warnings(connection, page))
                        warnings.append(f"page {page.page_index} could not be rendered: {error}")
                        continue
                    warnings.extend(page_warnings)
                    render_input = self._render_input_at_dpi(render_input, effective_dpi)
                    try:
                        image = service.render_input(render_input)
                    except (OSError, ValueError) as error:
                        warnings.append(f"page {page.page_index} could not be rendered: {error}")
                        continue
                    rendered_pages += 1
                    if write_pages:
                        rendered.append(
                            self._save_page(
                                image,
                                page,
                                output_dir,
                                image_format=image_format,
                                quality=effective_quality,
                                dpi=effective_dpi,
                                color_mode=effective_color_mode,
                            )
                        )
                    if write_pdf:
                        if write_pages and image_format == "PNG" and effective_color_mode == "RGB":
                            pdf_sources.append(rendered[-1])
                        elif effective_color_mode == "CMYK":
                            pdf_source = temporary_dir / f"page_{page.page_index:03d}.tiff"
                            convert_image_color_mode(image, effective_color_mode).save(
                                pdf_source, format="TIFF"
                            )
                            pdf_sources.append(pdf_source)
                        else:
                            pdf_source = temporary_dir / f"page_{page.page_index:03d}.png"
                            image.save(pdf_source, format="PNG")
                            pdf_sources.append(pdf_source)
                finally:
                    processed_pages += 1
                    if progress is not None:
                        progress(processed_pages, total_pages)

            pdf_path: Path | None = None
            if write_pdf and pdf_sources:
                if pdf_continuous:
                    pdf_sources = [
                        pdf_sources[index] for index in continuous_pdf_order(len(pdf_sources))
                    ]
                pdf_path = self._write_pdf(
                    pdf_sources,
                    output_dir / "output.pdf",
                    dpi=effective_dpi,
                    color_mode=effective_color_mode,
                )

        return ExportResult(
            pages=len(pages),
            rendered=rendered,
            pdf_path=pdf_path,
            warnings=tuple(warnings),
            rendered_pages=rendered_pages,
            color_mode=effective_color_mode,
        )

    def _write_pdf(
        self,
        images: list[Path],
        output_path: Path,
        *,
        dpi: int,
        color_mode: str = "RGB",
    ) -> Path | None:
        """Combine rendered page images into a single PDF."""
        effective_color_mode = normalize_color_mode(color_mode)
        opened: list[Image.Image] = []
        sources: list[Image.Image] = []
        try:
            for path in images:
                source = Image.open(path)
                sources.append(source)
                source.load()
                opened.append(convert_image_color_mode(source, effective_color_mode))
            if not opened:
                return None
            opened[0].save(
                output_path,
                "PDF",
                save_all=True,
                append_images=opened[1:],
                resolution=dpi,
            )
            return output_path
        finally:
            for image in opened:
                image.close()
            for source in sources:
                source.close()


__all__ = [
    "COLOR_MODES",
    "ExportJob",
    "ExportJobRegistry",
    "ExportProgress",
    "ExportProgressTracker",
    "ExportResult",
    "ProjectExporter",
    "continuous_pdf_order",
    "convert_image_color_mode",
    "normalize_color_mode",
]
