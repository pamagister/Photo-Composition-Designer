"""Capture a seamless animated workflow GIF for the documentation hero image.

The script drives the real, already-running local editor (default
``http://127.0.0.1:8767``) with Playwright (Chromium) on an existing project
and page that already has the ``four_staggered_x`` layout assigned:

1. open the editor on the staggered four-slot page (all slots empty),
2. fill every empty slot with unused photos (Fill empty slots),
3. swap two photos via drag-and-drop,
4. page forward to the next, empty calendar page,
5. return to the first page so the last frame matches the first.

Frames are captured on the Playwright main thread at a fixed cadence while the
editor is held on each step, then encoded into a looping GIF with Pillow. The
first and last frames show the same empty page, so the loop is seamless. The
GIF is written to ``docs/_static/img/gui_workflow.gif``.

Run from the repository root (the editor must already be running):

    uv run photo-composition-designer gui
    uv run python scripts/capture_workflow_gif.py

The script only reads the running editor; it never seeds or mutates a
workspace of its own beyond the documented fill/swap/page actions.
"""

from __future__ import annotations

import io
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

#: Repository root (parent of this script's directory).
ROOT = Path(__file__).resolve().parent.parent

#: Output GIF path.
OUTPUT = ROOT / "docs" / "_static" / "img" / "gui_workflow.gif"

#: Base URL of the already-running editor.
BASE_URL = os.environ.get("PCD_GUI_URL", "http://127.0.0.1:8767")

#: Existing project and page to record. The page already uses the
#: ``four_staggered_x`` layout with four empty slots.
PROJECT_ID = int(os.environ.get("PCD_PROJECT_ID", "1"))
PAGE_ID = int(os.environ.get("PCD_PAGE_ID", "31"))
NEXT_PAGE_ID = int(os.environ.get("PCD_NEXT_PAGE_ID", "32"))

#: Browser viewport and output geometry.
VIEWPORT = {"width": 1440, "height": 1000}
OUTPUT_WIDTH = 800

#: Encoded GIF frame duration (milliseconds) and loop count (0 = forever).
GIF_FRAME_MS = 200
GIF_LOOP = 0


def _wait_for_server(url: str, *, timeout: float = 20.0) -> None:
    """Wait until the editor health endpoint answers."""
    deadline = time.monotonic() + timeout
    health = f"{url.rstrip('/')}/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health, timeout=1.0) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            time.sleep(0.1)
    raise RuntimeError(f"editor did not answer at {health}")


def _decode(raw: bytes) -> Image.Image:
    """Decode raw PNG bytes into an RGB image scaled to the output width."""
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    if image.width != OUTPUT_WIDTH:
        height = round(image.height * OUTPUT_WIDTH / image.width)
        image = image.resize((OUTPUT_WIDTH, height), Image.LANCZOS)
    return image


def _encode(images: list[Image.Image]) -> None:
    """Write the frames as a looping GIF.

    Identical consecutive frames are collapsed into a single longer frame so
    that static holds (for example the seamless loop point) do not bloat the
    file. The total duration stays constant regardless of the idle cadence.
    """
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    # Collapse runs of identical frames into (image, repeat_count).
    runs: list[tuple[Image.Image, int]] = []
    for image in images:
        if runs and runs[-1][0].tobytes() == image.tobytes():
            runs[-1] = (runs[-1][0], runs[-1][1] + 1)
        else:
            runs.append((image, 1))

    # The first and last frames show the same empty page but may carry
    # different "saved" timestamps. Reuse the first frame for the loop point so
    # the wrap is pixel-perfect and reads as a continuous flow.
    if len(runs) > 1 and runs[0][0].size == runs[-1][0].size:
        runs[-1] = (runs[0][0], runs[-1][1])

    frames: list[Image.Image] = []
    durations: list[int] = []
    for image, repeat in runs:
        frames.append(image)
        durations.append(GIF_FRAME_MS * repeat)

    frames[0].save(
        OUTPUT,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=GIF_LOOP,
        optimize=True,
        disposal=2,
    )


def main() -> None:
    from playwright.sync_api import sync_playwright

    _wait_for_server(BASE_URL)

    frames: list[bytes] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport=VIEWPORT)
        page = context.new_page()
        page.set_default_timeout(30_000)

        def snap() -> None:
            frames.append(page.screenshot())

        def hold(milliseconds: int) -> None:
            """Hold the current view, sampling a frame roughly every 100 ms."""
            deadline = time.monotonic() + milliseconds / 1000
            while True:
                snap()
                remaining = (deadline - time.monotonic()) * 1000
                if remaining <= 0:
                    break
                page.wait_for_timeout(min(100, int(remaining)))

        # --- Initial state: empty four-slot staggered page (loop start). ---
        page.goto(f"{BASE_URL}/projects/{PROJECT_ID}?page={PAGE_ID}")
        page.locator(".editor-canvas").wait_for()
        page.wait_for_timeout(600)
        hold(3000)

        # --- 1. Fill every empty slot with unused photos. ---
        page.get_by_role("button", name="Fill empty slots with unused photos").click()
        hold(3500)

        # --- 2. Swap two photos via drag-and-drop. ---
        zones = page.locator(".slot-dropzone")
        zones.nth(0).drag_to(zones.nth(1))
        hold(3500)

        # --- 3. Page forward to the next, empty calendar page. ---
        page.goto(f"{BASE_URL}/projects/{PROJECT_ID}?page={NEXT_PAGE_ID}")
        page.locator(".editor-canvas").wait_for()
        hold(2500)

        # --- 4. Return to the first page so the loop is seamless. ---
        page.goto(f"{BASE_URL}/projects/{PROJECT_ID}?page={PAGE_ID}")
        page.locator(".editor-canvas").wait_for()
        hold(3000)

        context.close()
        browser.close()

    images = [_decode(raw) for raw in frames]
    _encode(images)
    print(f"Wrote {OUTPUT} ({len(images)} frames, {OUTPUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
