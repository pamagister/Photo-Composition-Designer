"""Render command: render project pages to PNG and optionally PDF."""

from __future__ import annotations

from pathlib import Path

from photo_composition_designer.core.appdata import data_dir
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.gui.settings import load_gui_settings
from photo_composition_designer.io.export import ProjectExporter, normalize_color_mode
from photo_composition_designer.render.object_detector import build_object_detector


def run(
    project_id: int,
    *,
    output_dir: Path | None = None,
    pdf: bool = True,
    color_mode: str = "CMYK",
) -> int:
    """Render a project and write a PDF.

    ``color_mode`` selects CMYK (default, for print) or RGB for the PDF;
    PNG pages always stay RGB because PNG has no CMYK color space.
    """
    effective_color_mode = normalize_color_mode(color_mode)
    database = WorkspaceDatabase(data_dir() / "workspace.sqlite3")
    gui_settings = load_gui_settings()
    detector = build_object_detector(
        enabled=gui_settings.object_detection_enabled,
        model_path=gui_settings.yolo_model_path,
    )
    exporter = ProjectExporter(database, object_detector=detector)
    target = output_dir or (data_dir() / "exports" / f"project_{project_id}")
    result = exporter.render_project(
        project_id, target, write_pdf=pdf, color_mode=effective_color_mode
    )
    print(f"Rendered {len(result.rendered)} page(s) to {target}")
    if result.pdf_path is not None:
        print(f"PDF: {result.pdf_path}")
    for warning in result.warnings:
        print(f"warning: {warning}")
    return 0
