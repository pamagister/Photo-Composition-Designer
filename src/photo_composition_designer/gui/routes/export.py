"""Browser export routes for rendered project pages and PDF output."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from photo_composition_designer.core.errors import ProjectError, ProjectNotFoundError
from photo_composition_designer.core.output_profile import OutputProfile
from photo_composition_designer.db.schema import WorkspaceDatabase
from photo_composition_designer.gui.dependencies import (
    ObjectDetectorDependency,
    ProjectServiceDependency,
    SettingsDependency,
)
from photo_composition_designer.gui.settings import GuiSettings
from photo_composition_designer.gui.templating import TEMPLATES
from photo_composition_designer.io.export import (
    ExportJob,
    ExportJobRegistry,
    ExportProgressTracker,
    ExportResult,
    ProjectExporter,
    normalize_color_mode,
)
from photo_composition_designer.project.rendering import profile_from_project
from photo_composition_designer.project.services import ProjectService
from photo_composition_designer.render.object_detector import ObjectDetector

router = APIRouter()


def _export_folder(
    settings: GuiSettings,
    project_id: int,
    folder: str,
) -> tuple[Path, str]:
    """Resolve a chosen local export folder or a workspace-relative folder."""
    normalized = folder.strip()
    if normalized:
        chosen = Path(normalized).expanduser()
        if chosen.is_absolute():
            target = chosen.resolve()
            if target == Path(target.anchor):
                raise ValueError("export folder cannot be a filesystem root")
            return target, str(target)
        relative = chosen
    else:
        relative = Path(f"project_{project_id}")
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("export folder must be a relative path inside the export directory")
    root = settings.export_dir().resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target == root:
        raise ValueError("export folder must stay inside the export directory")
    return target, relative.as_posix()


def _pictures_directory() -> Path | None:
    """Return the configured OS pictures directory when it exists."""
    home = Path.home()
    candidates: list[Path] = []
    if os.name == "nt":
        candidates.append(Path(os.environ.get("USERPROFILE", home)) / "Pictures")
    elif sys.platform == "darwin":
        candidates.append(home / "Pictures")
    else:
        user_dirs = home / ".config" / "user-dirs.dirs"
        if user_dirs.is_file():
            for line in user_dirs.read_text(encoding="utf-8").splitlines():
                if line.startswith("XDG_PICTURES_DIR="):
                    configured = line.split("=", 1)[1].strip().strip('"')
                    candidates.append(Path(configured.replace("$HOME", str(home))).expanduser())
                    break
        candidates.extend((home / "Pictures", home / "Bilder"))
    return next((candidate for candidate in candidates if candidate.is_dir()), None)


def _default_export_folder(settings: GuiSettings, project_id: int) -> Path:
    """Choose a project-specific directory under Pictures when available."""
    pictures = _pictures_directory()
    if pictures is not None:
        return pictures / "Photo-Composition-Designer" / f"project_{project_id}"
    return settings.export_dir() / f"project_{project_id}"


def _open_in_file_manager(path: Path) -> bool:
    """Open a folder in the platform file manager, returning success."""
    try:
        if sys.platform == "win32":
            start_file = getattr(os, "startfile", None)
            if start_file is None:
                return False
            start_file(path)
        elif sys.platform == "darwin":
            command = ["open", str(path)]
        else:
            command = ["xdg-open", str(path)]
        if sys.platform != "win32":
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except OSError:
        return False
    return True


def _export_file_url(project_id: int, folder: str, path: Path) -> str:
    """Return a safe download URL for one exported file."""
    return f"/projects/{project_id}/export/files?folder={quote(folder)}&name={quote(path.name)}"


def _export_context(
    settings: GuiSettings,
    project_id: int,
    *,
    folder: str = "",
    result: ExportResult | None = None,
    error: str = "",
    notice: str = "",
    open_error: str = "",
    profile: OutputProfile | None = None,
    dpi: str = "",
    jpeg_quality: str = "",
    color_mode: str = "CMYK",
) -> dict[str, object]:
    """Build the template context for export pages and fragments."""
    effective_profile = profile or OutputProfile.default()
    try:
        selected_color_mode = normalize_color_mode(color_mode)
    except ValueError:
        selected_color_mode = color_mode.strip().upper()
    default_folder = folder.strip() or str(_default_export_folder(settings, project_id))
    file_rows: list[dict[str, object]] = []
    pdf_url = ""
    if result is not None:
        file_rows = [
            {
                "name": path.name,
                "size": path.stat().st_size if path.is_file() else 0,
                "url": _export_file_url(project_id, default_folder, path),
            }
            for path in result.rendered
        ]
        if result.pdf_path is not None:
            pdf_url = _export_file_url(project_id, default_folder, result.pdf_path)
    return {
        "project_id": project_id,
        "folder": default_folder,
        "export_root": settings.export_dir(),
        "dpi": dpi.strip() or str(effective_profile.size.dpi),
        "jpeg_quality": jpeg_quality.strip() or str(effective_profile.size.jpeg_quality),
        "color_mode": selected_color_mode,
        "result": result,
        "file_rows": file_rows,
        "pdf_url": pdf_url,
        "folder_url": f"/projects/{project_id}/export/folder?folder={quote(default_folder)}",
        "error": error,
        "notice": notice,
        "open_error": open_error,
    }


def _get_project(service: ProjectService, project_id: int):
    """Return one project or raise a 404 response."""
    try:
        return service.get_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


def _export_page(
    request: Request,
    service: ProjectService,
    settings: GuiSettings,
    project_id: int,
    *,
    context: dict[str, object] | None = None,
    status_code: int = 200,
    error: str = "",
    notice: str = "",
    open_error: str = "",
) -> HTMLResponse:
    """Render the full export page."""
    project = _get_project(service, project_id)
    profile = profile_from_project(project)
    return TEMPLATES.TemplateResponse(
        request,
        "export.html",
        {
            "page_title": f"Export - {project.name}",
            "project": project,
            "profile": profile,
            "save_state": "Saved",
            **(
                _export_context(
                    settings,
                    project_id,
                    profile=profile,
                    error=error,
                    notice=notice,
                    open_error=open_error,
                )
                if context is None
                else context
            ),
        },
        status_code=status_code,
    )


@router.get("/projects/{project_id}/export", response_class=HTMLResponse)
def export_page(
    request: Request,
    project_id: int,
    service: ProjectServiceDependency,
    settings: SettingsDependency,
) -> HTMLResponse:
    """Show the project export form and effective output settings."""
    notice = "Export folder opened." if request.query_params.get("opened") == "1" else ""
    open_error = request.query_params.get("open_error", "")
    return _export_page(
        request,
        service,
        settings,
        project_id,
        notice=notice,
        open_error=open_error,
    )


@router.get("/projects/{project_id}/export/folder")
def open_export_folder(
    request: Request,
    project_id: int,
    settings: SettingsDependency,
    folder: str = "",
) -> RedirectResponse:
    """Open a previously exported folder in the OS file manager."""
    try:
        target, _ = _export_folder(settings, project_id, folder)
    except ValueError as exc:
        raise HTTPException(404, "export folder not found") from exc
    if target.resolve() not in request.app.state.export_paths or not target.is_dir():
        raise HTTPException(404, "export folder not found")
    if not _open_in_file_manager(target):
        return RedirectResponse(
            f"/projects/{project_id}/export?open_error="
            f"{quote('Could not open the export folder in the file manager.')}",
            status_code=303,
        )
    return RedirectResponse(f"/projects/{project_id}/export?opened=1", status_code=303)


def _background_export(
    workspace_path: str,
    anniversaries_path: Path | None,
    object_detector: ObjectDetector | None,
    project_id: int,
    target: Path,
    write_pdf: bool,
    write_pages: bool,
    image_format: str,
    jpeg_quality: int,
    dpi: int,
    color_mode: str,
    pdf_continuous: bool,
    progress: ExportProgressTracker,
    jobs: ExportJobRegistry,
    job: ExportJob,
    export_paths: set[Path],
) -> None:
    """Render one project on a daemon thread and publish its terminal outcome.

    The thread opens its own workspace database so it does not depend on the
    request-scoped connection (which is closed when the HTTP response is sent).
    Progress is reported through the shared tracker while the render runs; the
    outcome (``done`` with the result, or ``error`` with the message) is
    published to both the tracker and the job registry so the browser can poll
    it and refresh the result fragment.
    """
    database = WorkspaceDatabase(workspace_path)
    try:
        result = ProjectExporter(
            database,
            anniversaries_path=anniversaries_path,
            object_detector=object_detector,
        ).render_project(
            project_id,
            target,
            write_pdf=write_pdf,
            write_pages=write_pages,
            image_format=image_format,
            jpeg_quality=jpeg_quality,
            dpi=dpi,
            color_mode=color_mode,
            pdf_continuous=pdf_continuous,
            progress=lambda completed, total: progress.update(project_id, completed, total),
        )
    except Exception as exc:  # noqa: BLE001 - thread has no caller to report to
        progress.finish(project_id, status="error", error=str(exc))
        jobs.finish(project_id, status="error", error=str(exc))
        return
    finally:
        database.close()
    export_paths.add(target.resolve())
    progress.finish(project_id, status="done")
    jobs.finish(project_id, status="done", result=result)


def _job_response(
    request: Request,
    service: ProjectService,
    settings: GuiSettings,
    project_id: int,
    job: ExportJob,
    *,
    status_code: int = 200,
) -> HTMLResponse:
    """Render the export result fragment (HTMX) or full page for one job."""
    project = _get_project(service, project_id)
    profile = profile_from_project(project)
    context = _export_context(
        settings,
        project_id,
        folder=job.folder,
        result=job.result,
        error=job.error,
        profile=profile,
        dpi=job.dpi,
        jpeg_quality=job.jpeg_quality,
        color_mode=job.color_mode,
    )
    context["status"] = job.status
    if request.headers.get("HX-Request") == "true":
        return TEMPLATES.TemplateResponse(
            request,
            "partials/export_result.html",
            {
                "project": project,
                "profile": profile,
                "save_state": "Saved",
                **context,
            },
            status_code=status_code,
        )
    return _export_page(
        request,
        service,
        settings,
        project_id,
        context={**context},
        status_code=status_code,
    )


@router.post("/projects/{project_id}/export", response_model=None)
def run_export(
    request: Request,
    project_id: int,
    service: ProjectServiceDependency,
    settings: SettingsDependency,
    detector: ObjectDetectorDependency,
    folder: Annotated[str, Form()] = "",
    jpg: Annotated[str, Form()] = "",
    pdf: Annotated[str, Form()] = "",
    pdf_continuous: Annotated[str, Form()] = "",
    dpi: Annotated[str, Form()] = "",
    jpeg_quality: Annotated[str, Form()] = "",
    color_mode: Annotated[str, Form()] = "CMYK",
) -> HTMLResponse:
    """Export project pages as JPG files and/or a PDF into the chosen folder.

    Validation runs synchronously: invalid input returns a 400 with inline
    errors before any thread is started. A valid export is rendered on a daemon
    background thread and this response returns immediately with the running
    state. One job per project: a second POST while a job is running returns
    the running state instead of starting a duplicate render.
    """
    project = _get_project(service, project_id)
    profile = profile_from_project(project)
    requested_dpi = dpi.strip()
    requested_quality = jpeg_quality.strip()
    requested_color_mode = color_mode.strip() or "CMYK"
    progress = request.app.state.export_progress
    jobs = request.app.state.export_jobs
    try:
        write_jpg = bool(jpg)
        write_pdf = bool(pdf)
        if not write_jpg and not write_pdf:
            raise ValueError("Select at least one export format: JPG or PDF.")
        if pdf_continuous.strip() and not write_pdf:
            raise ValueError("Continuous-flip ordering requires the PDF format.")
        effective_color_mode = normalize_color_mode(requested_color_mode)
        effective_dpi = int(requested_dpi) if requested_dpi else profile.size.dpi
        if effective_dpi < 1:
            raise ValueError("DPI must be at least 1")
        if write_jpg:
            effective_quality = (
                int(requested_quality) if requested_quality else profile.size.jpeg_quality
            )
            if not 1 <= effective_quality <= 100:
                raise ValueError("JPEG quality must be between 1 and 100")
        else:
            effective_quality = profile.size.jpeg_quality
        requested_folder = folder.strip() or str(_default_export_folder(settings, project_id))
        target, relative_folder = _export_folder(settings, project_id, requested_folder)
    except (OSError, ValueError, ProjectError) as exc:
        context = _export_context(
            settings,
            project_id,
            folder=folder,
            error=str(exc),
            profile=profile,
            dpi=requested_dpi,
            jpeg_quality=requested_quality,
            color_mode=requested_color_mode,
        )
        return _export_response(
            request,
            service,
            settings,
            project_id,
            context,
            profile=profile,
            status_code=400,
        )

    job = ExportJob(
        status="running",
        folder=relative_folder,
        dpi=str(effective_dpi),
        jpeg_quality=str(effective_quality),
        color_mode=effective_color_mode,
    )
    existing = jobs.start(project_id, job)
    if existing is not None:
        # A job is already running for this project: do not start a duplicate.
        return _job_response(request, service, settings, project_id, existing, status_code=200)

    progress.start(project_id)
    thread = threading.Thread(
        target=_background_export,
        args=(
            settings.workspace_path(),
            settings.anniversaries_path,
            detector,
            project_id,
            target,
            write_pdf,
            write_jpg,
            "JPEG",
            effective_quality,
            effective_dpi,
            effective_color_mode,
            bool(pdf_continuous.strip()),
            progress,
            jobs,
            job,
            request.app.state.export_paths,
        ),
        daemon=True,
        name=f"export-{project_id}",
    )
    job.thread = thread
    thread.start()
    return _job_response(request, service, settings, project_id, job, status_code=202)


@router.get("/projects/{project_id}/export/progress")
def export_progress(request: Request, project_id: int) -> JSONResponse:
    """Return the current export progress for the browser indicator.

    Reports ``running``/``done``/``error`` including the error message when a
    background render failed.
    """
    state = request.app.state.export_progress.get(project_id)
    return JSONResponse(
        {
            "status": state.status,
            "completed": state.completed,
            "total": state.total,
            "percent": state.percent,
            "error": state.error,
        }
    )


@router.get("/projects/{project_id}/export/result")
def export_result(
    request: Request,
    project_id: int,
    service: ProjectServiceDependency,
    settings: SettingsDependency,
) -> HTMLResponse:
    """Return the export result fragment for the latest job of a project.

    The browser refreshes this fragment once a background export reaches a
    terminal state, so the rendered files or the error message stay visible.
    With no job yet it renders the empty state.
    """
    job = request.app.state.export_jobs.get(project_id)
    if job is None:
        job = ExportJob()
    return _job_response(request, service, settings, project_id, job)


def _export_response(
    request: Request,
    service: ProjectService,
    settings: GuiSettings,
    project_id: int,
    context: dict[str, object],
    *,
    profile: OutputProfile,
    status_code: int = 200,
) -> HTMLResponse:
    """Return a fragment for HTMX requests or the full export page."""
    if request.headers.get("HX-Request") == "true":
        project = _get_project(service, project_id)
        return TEMPLATES.TemplateResponse(
            request,
            "partials/export_result.html",
            {
                "project": project,
                "profile": profile,
                "save_state": "Saved",
                **context,
            },
            status_code=status_code,
        )
    return _export_page(
        request,
        service,
        settings,
        project_id,
        context={**context},
        status_code=status_code,
    )


@router.get("/projects/{project_id}/export/files")
def export_file(
    request: Request,
    project_id: int,
    settings: SettingsDependency,
    folder: str = "",
    name: str = "",
) -> FileResponse:
    """Serve an exported file from inside the workspace export directory."""
    try:
        target, _ = _export_folder(settings, project_id, folder)
    except ValueError as exc:
        raise HTTPException(404, "export file not found") from exc
    if target.resolve() not in request.app.state.export_paths:
        raise HTTPException(404, "export file not found")
    filename = Path(name)
    if not name or filename.name != name:
        raise HTTPException(404, "export file not found")
    candidate = (target / filename).resolve()
    if not candidate.is_relative_to(target) or not candidate.is_file():
        raise HTTPException(404, "export file not found")
    suffix = candidate.suffix.lower()
    if suffix == ".pdf":
        media_type = "application/pdf"
    elif suffix in {".jpg", ".jpeg"}:
        media_type = "image/jpeg"
    else:
        media_type = "image/png"
    return FileResponse(
        candidate,
        media_type=media_type,
        filename=candidate.name,
        headers={"Cache-Control": "no-store"},
    )


__all__ = ["router"]
