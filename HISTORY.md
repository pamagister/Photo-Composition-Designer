Changelog
=========


(unreleased)
------------
- Fix(calendar): show Easter Sunday and Whit Sunday for DE holidays Refs
  #149. [Paul Magister]

  python-holidays only carries Easter Sunday and Whit Sunday under
  the Brandenburg subdivision, although both are public holidays in
  all German states. For country DE, merge the BB Sunday entries into
  the combined holidays so both days are labelled in the calendar
  strip for every subdivision and the nationwide set.
- Fix(export): render at overridden DPI instead of only stamping it Refs
  #148. [Paul Magister]

  The local DPI field on the Export photos page only changed the
  JPEG/PDF resolution metadata while pages were still rendered at the
  project profile DPI, halving the physical page size at 600 DPI.
  Render inputs now get the effective export DPI (mirroring the draft
  preview profile pattern), for both render_project and render_page.

  Also keep the DPI field enabled and submitted for PDF-only exports:
  export.js disabled every quality field when JPG was unchecked, so a
  PDF-only export silently fell back to the profile DPI. Only JPEG
  quality is now tied to the JPG checkbox.
- Revert "feat(gui): add Best photo sort using distribution score and
  respect it when filling slots Refs #146" [Paul Magister]

  This reverts commit 34fafdb3a99d0f1ba08438cc20156a29d02aba96.
- Feat(gui): add desk-calendar page-size presets and CMYK export option.
  [Paul Magister]
- Test(tests): cut suite runtime by removing near-duplicate cases Refs
  #147. [Paul Magister]

  Full suite 379.9s -> 187.5s (-51%), fast suite 98.8s -> 68.0s (-31%), 795 -> 662 tests. Browser flows run in Chromium with Firefox kept for three representative workflows; map-cache bound test stubs the real renderer; tiling/draft-preview parametrizations reduced to diverse representatives; page-rendering pixel scans vectorized with numpy. Coverage of affected modules unchanged (2361/7528 lines before and after).
- Feat(gui): add Best photo sort using distribution score and respect it
  when filling slots Refs #146. [Paul Magister]
- Feat(layouts): add two-tile, 65/35 and portrait-staggered layouts Refs
  #145. [Paul Magister]
- Feat(gui): fill empty page descriptions from GPS coordinates Refs
  #144. [Paul Magister]

  Add an Extras menu action that derives place labels (city, region, country) from the GPS coordinates of a page's assigned photos using geopy/Nominatim and writes them into still-empty page descriptions.

  Lookups are cached in the new geocode_cache table (schema migration v6, additive CREATE TABLE only), keyed by 0.01-degree grid cell and shared across projects, so repeat runs make no network calls and respect Nominatim's 1 req/s policy (1.1 s throttle, 3 attempts with backoff, ported from fs-tool). Only successful labels are cached; failures are retried next run. Existing descriptions are never overwritten.
- Fix(tests): make unreadable-source doctor test work on Windows Refs
  #142. [Paul Magister]

  os.getuid does not exist on Windows and chmod(0) does not make a directory unreadable there (ACLs govern access). Guard getuid with hasattr and, on Windows, deny os.access(R_OK) for the seeded source root at the boundary doctor checks; POSIX keeps the real chmod behaviour.
- Fix(editor): unblock pan axes with uncropped area and accelerate rapid
  taps Refs #143. [Paul Magister]

  Compute the crop target ratio from the collage box (the geometry the renderer crops against) instead of the full page, so arrow-key panning at 1x zoom is allowed along axes that still have uncropped source area. Rapid repeated arrow taps in one direction now collect into progressively larger steps, flushed on a 120 ms throttle instead of a debounce that only fired after a pause.
- Feat(doctor): report unreadable roots and undecodable photos Refs
  #142. [Paul Magister]

  Header-only PIL verify() probe per present photo (WARNING, <=3 examples, mirroring missing files); unreadable roots ERROR/WARNING mirroring missing roots and skipped for photo checks. Existing messages, levels and exit codes unchanged.
- Style(preview): apply ruff formatting to preview worker. [Paul
  Magister]
- Feat(preview): add retry affordance for failed page previews Refs
  #141. [Paul Magister]

  POST preview/retry re-submits at priority 0 (JSON contract mirroring preview-status); editor shows a retry button on error status and resumes polling. Unknown page/project returns the sibling 404 shape and submits nothing.
- Test(detector): prove detection cache reuse across geometries and
  sessions Refs #140. [Paul Magister]

  Existing fingerprint disk cache already persists across sessions and is geometry-independent (detect always receives the full photo): no duplicate cache built. Adds tests for reuse, re-detection after file change, and corrupt-entry-as-miss.
- Fix(db): thread-local connections for parallel preview renders Refs
  #139. [Paul Magister]

  Worker pool exposed a shared-singleton connection race (sqlite API misuse, interleaved results). Connections are now thread-local; startup preview cleanup runs synchronously in start() before workers take jobs; multi-worker test stops its pool in finally.
- Feat(preview): drain preview queue with a small worker pool Refs #139.
  [Paul Magister]

  worker_count threads share one priority queue with coalescing preserved; ObjectDetector.detect is serialized (backend not thread-safe, mutates shared caches) while crop/compose stays parallel. Lifecycle hardening: idempotent start, safe stop-before-start, restart support.
- Feat(export): run project export as background job Refs #138. [Paul
  Magister]

  POST validates synchronously, renders on a daemon thread with a per-project duplicate guard, and the UI polls progress to a terminal state before refreshing the result fragment. Fixes a DB-connection leak on the error path found in review.


2.1.3 (2026-12-09)
------------------
- Docs: Update HISTORY.md for release 2.1.3. [Paul Magister]
- Ci(release): build macOS artifact on tags and manual dispatch Refs
  #137. [Paul Magister]
- Feat(gui): show selected photo metadata in preview line Refs #136.
  [Paul Magister]

  Selecting an occupied slot now replaces the drag/keyboard hint below the preview with a one-line summary of the assigned photo: filename, capture date/time, pixel dimensions, file size, format and GPS coordinates when known. Unknown fields are omitted, long lines truncate with an ellipsis and keep the full text in the title attribute. Deselecting or selecting an empty slot restores the hint, and the line stays in sync after htmx canvas swaps.
- Modify gitignore. [Paul Magister]
- Feat(layouts): add three-tile large-photo layouts, rename four-tile
  ones Refs #135. [Paul Magister]


2.1.2 (2026-12-07)
------------------
- Docs: Update HISTORY.md for release 2.1.2. [Paul Magister]
- Feat(gui): sort Photos strip by date with a sort dropdown Refs #134.
  [Paul Magister]

  Order the bottom Photos strip by capture date by default, falling back
  per photo to a file-name timestamp and then the file mtime. Add a
  "Sort by" dropdown (Date default / File name) left of the inventory
  counter; sort and filter compose and both survive re-renders.
- Fix(editor): keep photo strip scroll after drag and drop Refs #132.
  [Paul Magister]

  The project-wide strip is re-fetched (pcd:refresh-unused) after a drop,
  which reset its horizontal scroll. Carry the .unused-pool offset across
  the htmx swap so it stays in place.
- Feat(editor): delete key removes slot photo and preserve strip scroll
  Refs #132, #133. [Paul Magister]

  - Pressing Delete on a selected occupied slot removes its photo via the
    existing /remove endpoint, mirroring the remove button.
  - The project-wide photo strip keeps its horizontal scroll offset when
    switching calendar pages in the sidebar.
- Fix(gui): drop leftover OOB thumb wrapper gray block Refs #131. [Paul
  Magister]

  #130 wrapped the out-of-band thumbnail <img> in a .page-thumb-frame span
  inside editor_canvas.html. On drop, htmx removes only the element carrying
  hx-swap-oob (the img), leaving the empty wrapper span behind in the swapped
  canvas. The span renders as a large gray block above the editor until a
  reload. Emit the bare OOB img again; the sidebar wrapper in project.html is
  preserved. Add a browser regression test (Chromium + Firefox).


2.1.1 (2026-12-06)
------------------
- Docs: Update HISTORY.md for release 2.1.1. [Paul Magister]
- Feat(gui): optional per-edge preview trim for print provider Refs
  #130. [Paul Magister]

  Add a global preview_trim_mm setting (default 0) that crops the on-screen
  preview at display time without touching the cached previews or the export.
  The trim is a display-only concern and lives in GuiSettings so the output
  profile hash, preview cache keys and the full-resolution export stay
  unchanged.
- Fix(calendar): start calendar on configured date with title page.
  [Paul Magister]

  When a title page is enabled it now occupies the week before the configured calendar start, so the first real calendar page begins on the configured date instead of one week later. The settings and new-project labels are renamed from "First page start date" to "Calendar start date" to match the new semantics.
- Feat(settings): show field explanations as tooltips Refs #129. [Paul
  Magister]

  Move the calendar side margin explanation into a native title tooltip and add concise tooltips to the remaining margins/layout and map detail fields, matching the export page style.
- Feat(settings): allow fractional millimetre layout values. [Paul
  Magister]

  Slot spacing and the layout margins (top, bottom, side, calendar side)
  were restricted to whole millimetres: the browser number inputs defaulted
  to step=1 and the backend coerced the values to int. Allow fractional
  millimetres (e.g. 1.5 mm) by using step="0.1" on the inputs and parsing
  the fields as floats end to end. Rendering already converts millimetres
  to pixels via mm_to_px, which accepts floats.

  New defaults: slot spacing 1.5 mm, side margin 2 mm.
- Feat(export): add continuous-flip PDF page order for top-bound
  calendars Refs #128. [Paul Magister]

  Reorder PDF pages for double-sided top-bound printing so the calendar can be
  flipped continuously: all front pages in order, then all back pages after a
  single 180 degree turn. Add a "Continuous-flip page order (PDF)" checkbox with
  an explanatory tooltip to the export dialog and wire it through the export
  route. Individual JPG pages remain in project order.
- Feat(settings): add absolute calendar side margin Refs #127. [Paul
  Magister]

  Add a second, absolute side margin for the calendar area that is measured from the page edge and independent of the photo side margin. It positions the calendar strip text, local map and page description so they survive the ~3 mm print trim, while photos keep using the side margin and stay borderless.

  New defaults: side margin 1 mm, calendar side margin 5 mm. Move the rounded-corners and page-description toggles onto their own row.
- Fix(preview): resolve anniversaries path live in worker Refs #126.
  [Paul Magister]
- Perf(preview): cache the collage layer independently of the calendar
  Refs #125. [Paul Magister]

  The preview cache key includes the anniversaries signature, so editing
  anniversaries.ini invalidated every page preview and forced a full re-render
  (photo decode + resize dominate). Split the composer into prepare /
  render_collage / compose and cache the collage layer on disk under a key that
  omits anniversaries. A calendar-only change now reuses the cached collage and
  only re-renders the cheap calendar, map and description before compositing.

  The single-image preview API, background worker, frontend and full-resolution
  export path are unchanged; export output stays byte-identical. The collage
  cache lives under preview_dir/collage and follows the same 30-day,
  current-key-preserving cleanup as page previews.
- Add _version to gitignore. [Paul Magister]
- Fix(detector): persist detection cache under app cache dir Refs #124.
  [Paul Magister]
- Feat(editor): insert or delete individual calendar pages Refs #123.
  [Paul Magister]
- Feat(distribute): context-aware mode and strategy controls Refs #122.
  [Paul Magister]

  The form always showed every strategy plus the photo-count range and seed
  field, so invalid mode/strategy combinations could be selected and only
  failed on preview. The data-show-for-mode attribute was dead code.

  Add distribution.js (delegated and re-applied after htmx swaps) that keeps
  only valid strategies selectable, shows the range only in best mode and the
  seed only for random strategies, and auto-selects a valid strategy when the
  mode changes. Rename the date strategies for clarity.
- Feat(distribute): random variable photo count per page Refs #121.
  [Paul Magister]

  Add a random_grouped strategy (best mode) that draws one random photo count
  per page from the selected range and fills pages with the best remaining
  photos, keeping same-day photos together where possible via the date-aware
  partition. Pages are switched to Automatic and the effective seed is carried
  from preview to apply so a fresh (unseeded) preview can still be confirmed.

  Extend partition_by_date with optional per-page target sizes and expose the
  strategy in the distribution UI.
- Fix(distribute): apply proposal with object detection enabled Refs
  #120. [Paul Magister]

  The preview endpoint built the proposal without the object detector while
  the apply endpoint used it. Object-aware importance ranking changes the
  selected photos in best mode, so the preview and apply digests differed and
  the confirmation was rejected as out-of-date, leaving pages empty.

  Thread the detector through the preview, initial page and apply response so
  both sides compute the same proposal. Add a regression test asserting the
  preview runs the detector and the confirmation persists.
- Feat(layouts): add large-photo layouts with four edge tiles Refs #119.
  [Paul Magister]


2.1.0 (2026-11-29)
------------------
- Docs: Update HISTORY.md for release 2.1.0. [Paul Magister]
- Docs: animated workflow GIF for index.md hero Refs #118. [Paul
  Magister]
- Ci: run the full browser suite on every push Refs #117. [Copilot, Paul
  Magister]

  Run make testall in Linux CI after installing Chromium and Firefox, and fail CI if browser dependencies are unavailable. Replace the load-sensitive wall-clock threshold with a deterministic candidate-search budget.
- Feat(cache): expire stale page previews Refs #116. [Copilot, Paul
  Magister]

  Align immutable asset caching with a 30-day retention window. Prune expired superseded assets daily while preserving current keys and leased in-flight responses.
- Perf(render): reuse resolved assignment data Refs #115. [Copilot, Paul
  Magister]

  Resolve export warnings and render inputs from one batched photo/source-root lookup per page. Benchmark preparation cost and enforce constant query count.
- Refactor(project): separate page editing workflows Refs #114.
  [Copilot, Paul Magister]
- Feat(gui): compact project tiles and regroup settings layout Refs
  #113. [Paul Magister]

  - Show up to five project tiles per row and tighten card spacing/fonts.
  - Calendar settings: stack the four checkboxes and place Language and
    Holiday countries in a right-hand column; bold the Language label.
  - Map settings: move Minimal map extension and Map size to the right of
    the Local map radio group.
  - Stack both split groups below 1000px.


2.0.6 (2026-11-23)
------------------
- Docs: Update HISTORY.md for release 2.0.6. [Paul Magister]
- Fix(settings): align Save/Cancel in sticky header, simplify app
  settings save Refs #109. [Paul Magister]
- Style(tests): apply ruff formatting Refs #107, #108, #109, #110, #112.
  [Paul Magister]
- Perf(settings): avoid regeneration on page-count change, pre-render
  new pages Refs #111. [Paul Magister]
- Perf(scan): skip auto-layout regeneration when only new photos added
  Refs #112. [Paul Magister]
- Feat(settings): add sticky top-right save button Refs #109. [Paul
  Magister]
- Feat(nav): auto-close other top menus when one opens Refs #110. [Paul
  Magister]
- Fix(editor): constrain empty auto drop zone to collage area Refs #108.
  [Paul Magister]
- Feat(editor): add automatic layout fill control Refs #107. [Paul
  Magister]
- Fix(layout): lower default image_score_factor to 0.3 Refs #106. [Paul
  Magister]
- Docs(distribution): validate against real project 4 copy Refs #105.
  [Paul Magister]
- Docs(distribution): complete plan and verification handoff Refs #105.
  [Paul Magister]
- Feat(distribution): mode-aware UI, routes and CLI Refs #104. [Paul
  Magister]
- Feat(distribution): date-aware DP, all/best modes and proposal model
  Refs #102, #103. [Paul Magister]
- Feat(gui): reset all layouts to automatic from Extras Refs #101. [Paul
  Magister]
- Feat(distribution): add modes, date grouping and quality selection
  Refs #100. [Paul Magister]
- Feat(gui): increase preview width and show full thumbnails Refs #99.
  [Paul Magister]
- Feat(gui): make the description preview area a jump target Refs #98.
  [Paul Magister]
- Fix(layouts): add all selected photos on automatic pages Refs #97.
  [Paul Magister]
- Docs(layouts): document and verify automatic collage layout Refs #96.
  [Paul Magister]
- Feat(layouts): distribution and settings for automatic pages Refs #95.
  [Paul Magister]
- Feat(layouts): content-aware importance for automatic layouts Refs
  #94. [Paul Magister]
- Feat(layouts): photo management on automatic pages Refs #93. [Paul
  Magister]
- Feat(layouts): selectable automatic layout with persisted snapshots
  Refs #92. [Paul Magister]
- Feat(layouts): add deterministic auto collage layout engine Refs #91.
  [Paul Magister]
- Add plan, ignore collages. [Paul Magister]
- Docs: use shields.io endpoint for Read the Docs badge [no ci] [Paul
  Magister]
- Feat(legal): adopt MIT licensing and third-party notices Refs #90.
  [Paul Magister]

  Add MIT project metadata and a generated THIRD_PARTY_NOTICES.md. Stop shipping the AGPL YOLO model and Natural Earth website pages; keep the model as a user/test download. Include license files in the PyInstaller bundle and release tree.
- Refactor(detector): resolve YOLO model from local cache Refs #90.
  [Paul Magister]

  The repository model path is no longer used as the default. ObjectDetector now resolves PCD_YOLO_MODEL, a repository-local test cache, or the per-user data directory. The test fixture downloads the model once on an interactive first run and skips cleanly in CI.
- Fix rtd badge. [Paul Magister]
- Docs: document uv tool install and update-safe install commands. [Paul
  Magister]


2.0.5 (2026-11-21)
------------------
- Docs: Update HISTORY.md for release 2.0.5. [Paul Magister]
- Fix(build): quote the Windows release ZIP glob for PowerShell Refs
  #89. [Paul Magister]

  Bash expanded release/* before Compress-Archive ran, so PowerShell received many positional paths. Quote the wildcard so PowerShell expands it.


2.0.4 (2026-11-21)
------------------
- Docs: Update HISTORY.md for release 2.0.4. [Paul Magister]
- Fix(build): prevent MSYS path conversion for Inno Setup Refs #89.
  [Paul Magister]

  Git Bash rewrote /DMyAppVersion=... into a path, so iscc received two script filenames. Disable MSYS path conversion for the installer command.


2.0.3 (2026-11-21)
------------------
- Docs: Update HISTORY.md for release 2.0.3. [Paul Magister]
- New main gui image. [Paul Magister]
- Test(windows): isolate USERPROFILE in the Pictures export test Refs
  #88. [Paul Magister]

  Windows resolves Path.home() from USERPROFILE, so the test must override both HOME and USERPROFILE to exercise the pictures-directory branch.
- Docs: document the Windows installer and --open-browser Refs #87.
  [Paul Magister]

  Make the Windows installer the primary standalone option, describe the Start Menu starter and stop behavior, document --open-browser, and add release build instructions. Regenerate README.md from docs/index.md.
- Ci: make Windows release builds unconditional and remove macOS Refs
  #88. [Paul Magister]

  Add fast Windows tests on main and pull requests targeting main. Replace the opt-in flags/macOS jobs with a quality-windows gate, an Inno Setup preparation step, release-content verification and installer upload.
- Feat(cli): add --open-browser for the GUI launcher Refs #84. [Paul
  Magister]

  Add a daemon readiness check that opens the web UI once uvicorn accepts a connection. Add a shared release-content verifier, a Windows Inno Setup installer, and cross-platform PyInstaller data separators.
- Build(deps): declare starlette as a direct dependency. [Paul Magister]

  gui/app.py imports Response and Scope from starlette directly. FastAPI only provides it transitively, which deptry 0.25.1 reports as DEP003. Declaring it makes the dependency explicit and keeps uv.lock in sync.
- Docs: rebuild the landing page and unify the project favicon. [Paul
  Magister]

  - Rework docs/index.md into an end-user landing page with the editor screenshot, collage example, badges, install/start/settings/storage guidance and pointers to the detailed guides.
  - Replace the docs favicon.png/logo.png with the SVG favicon used by the GUI and make the readthedocs theme actually serve it.
  - Teach update_readme.py to rewrite architecture/develop links.
  - Refresh the editor screenshots.
- Style(gui): compact photo strip controls into one row Refs #82. [Paul
  Magister]
- Fix(gui): keep extras clear action compact and revalidate static
  assets Refs #82. [Paul Magister]
- Refactor(cli): extract GUI/CLI launch dispatch into launcher Refs #83.
  [Paul Magister]

  Move the GUI-first argv dispatch out of cli.app into a dedicated launcher module. The PyInstaller entry point, python -m entry point and console script now share one implementation.
- Fix(gui): use compact project trash icon for clear actions Refs #82.
  [Paul Magister]
- Feat(gui): add page and project assignment clear actions Refs #82.
  [Paul Magister]
- Docs: finalize plan_review handoff. [Paul Magister]
- Refactor(gui): split project routes by responsibility Refs #80, #81.
  [Paul Magister]
- Fix(preview): scope worker errors to the requested job Refs #78, #79.
  [Paul Magister]


2.0.2 (2026-11-20)
------------------
- Docs: Update HISTORY.md for release 2.0.2. [Paul Magister]
- Feat(gui): polish export, navigation and settings Refs #73, #74, #75,
  #76, #77. [Paul Magister]
- Fix(layout): center descriptions and inset map with rounded corners
  Refs #72. [Paul Magister]

  - Treat the description renderer's center alignment as centered instead of falling through to right alignment.\n- Start the local map one slot spacing below the collage while keeping it flush to the side and bottom margins.\n- Apply the rounded-photo-corner setting to the local map using the same radius rule as slot photos.
- Feat(layout): add text margins, description alignment and map modes
  Refs #71. [Paul Magister]

  - Add layout.text_margin (1.5 mm) between collage, description and calendar.
  - Add project and per-page description alignment with a centered title page by default.
  - Replace the map boolean with off/auto/always map modes.
  - Span the map across the calendar and description column and require a visible calendar strip.
  - Persist the per-page center_description override and migrate existing profiles and pages.
- Feat(layouts): generalize layout helper with generate command Refs
  #70. [Paul Magister]

  - Move scripts/layouts/validate_layouts.py to scripts/layouts_helper.py.
  - Add validate, generate and write-templates subcommands.
  - Generate row layouts from column counts and optional row height percentages.
  - Update layout catalogue agent notes and add helper tests.
- Feat(gui): add stop-server button to the header Refs #69. [Paul
  Magister]
- Feat(layouts): rework tiled layouts into row-based templates and add
  validator Refs #68. [Paul Magister]

  Replace the old image-count-based tile templates (fourteen/thirty/fortyfive
  tiles) with row-based templates named by row count:

  - tiles_3_rows_*: 4-col, 5-col, and mixed 3-4-5 with 40/35/25 row heights
  - tiles_4_rows_*: 5-col, 6-col, and mixed 6-7-5-6 with equal row heights
  - tiles_5_rows_*: 5-col, 6-col, and mixed 6-7-5-6-7 with equal row heights

  Add scripts/layouts/validate_layouts.py which validates exact tiling (no
  gaps, no overlaps) and simulates the renderer's pixel insets so collapsed
  spacing gaps (neighbour edges not recognised due to sub-pixel rounding) are
  reported as errors.

  Update slot_renderer.py neighbour tolerance from 1e-9 to 1e-4 so rounded
  YAML coordinates such as 0.133333 vs 0.13334 are still recognised as
  touching neighbours and receive the spacing gutter.

  Adjust tests/test_layouts.py to assert the new row-based tile templates
  instead of the removed legacy ones.
- Feat(gui): rework project tiles and actions Refs #66. [Paul Magister]

  Show projects as responsive tiles with a cached first-page title image or a neutral placeholder. Add direct Duplicate, Export .pcd and confirmed Delete actions, and generate incrementing copy names without a name dialog.
- Feat(gui): rework global navigation Refs #66. [Paul Magister]

  Replace the brand link and per-project action row with one top navigation. Settings and Extras use dropdowns, project-specific entries appear only while a project is loaded, and Help opens the stable docs in a new tab. Move Preview under Extras and keep Export photos as the primary action.
- Fix(gui): preserve preview aspect ratio on wide viewports Refs #67.
  [Paul Magister]
- .gitignore: .idea/shelf and .serena. [Paul Magister]
- Docs(plan): complete many-photo performance plan and clean up temp
  harness Refs #58, #59, #60, #61, #62. [Paul Magister]

  Close the render-performance plan: Phase 5 is reviewed and closed as not
  needed (Phase 1-4 meet the latency target), Phase 6 is done.

  - Add docs/develop/preview-pipeline.md documenting the render paths, draft
    profile, cache-key contract, atomic publication, background worker, immutable
    asset URLs, map LRU and detection caching, including the no-stale invariants.
  - Promote harness_common.py to scripts/ and remove temp/performance-artifacts/
    plus leftover test output images; benchmark_render.py is now self-contained.
  - Record the final benchmark (2026-11-20) versus the original baseline in
    Section 1.2 and update the handoff.
  - Update HISTORY.md.

  Verified: make fmt, make lint, make test (246 passed); benchmark runs with and
  without --gps.
- Bugfix: aktualisierungs-Lifecycle: jetzt geht es. Es hing vermutlich
  von vornherein am browser-cache. [Paul Magister]
- Bugfix: aktualisierungs-Lifecycle: teilweise behoben: Erst wenn ich
  auf die kleine Vorschau-Kachel klicke, wird die kleine Kachel und die
  große Vorschau neu gerendert und aktualisiert. Nach einem normalen
  Drag-and-drop aus dem Inventar auf eine Drop-Zone werden kleien und
  große Vorschau schwarz und bleiben komplett schwarz. [Paul Magister]
- Delete serena config locally. it is configured globally. [Paul
  Magister]
- Docs(plan): mark Phase 4 complete and update handoff Refs #62. [Paul
  Magister]
- Perf(gui): warm object detection in the background Refs #62. [Paul
  Magister]

  Share one cached ONNX detector between request handling and the preview worker, and enqueue low-priority detection warm-ups for available project photos when object-aware cropping is enabled. Warm-up jobs coalesce, run below preview work, and are skipped when detection is disabled. Sidebar thumbnails now decode asynchronously. Adds worker and slot-render tests proving a warmed photo performs no YOLO inference.
- Test(render): align profile invalidation with draft preview Refs #62.
  [Paul Magister]

  Draft previews derive their cache key from the reduced-DPI profile, so a full-profile DPI change above the draft DPI does not change the rendered bytes. Assert that behavior and keep a real style change for invalidation coverage.
- Style: format test_preview_worker.py Refs #61. [Paul Magister]
- Perf(render): bounded LRU cache for map renders (P3-W04) Refs #61.
  [Paul Magister]

  Add a module-level OrderedDict LRU (cap 16) in render/layout_geometry.py
  keyed by (profile_hash, map_width, map_height, sorted(gps_coordinates)).
  _render_map checks the cache before rendering and stores the result after.
  Custom renderers (test doubles) bypass the cache. clear_map_cache() is
  exported for tests.

  Calendar and description are not cached: the calendar strip is ~38 ms
  with a per-date key (few hits), and the description is small.

  Tests in test_render_performance.py prove the key changes on
  coordinate/profile/dimension changes, a repeat is a hit, and the cache
  stays bounded.

  Phase 3 is now complete: draft render (P3-W01), background worker
  (P3-W02), client state (P3-W03), and map LRU (P3-W04).
- Feat(gui): refreshing/ready/error preview client state (P3-W03) Refs
  #61. [Paul Magister]

  The preview route no longer renders on a cache miss. If the file is
  absent, it submits a high-priority background job and returns 202
  Accepted with a 1x1 transparent PNG placeholder. A new status endpoint
  (GET /projects/{project_id}/pages/{page_id}/preview-status) returns
  JSON {status: ready|refreshing|error, revision: N}.

  The editor template adds a .page-preview-refreshing overlay (spinner +
  'Refreshing preview...') and editor.js polls the status endpoint every
  500 ms (30 s timeout), reloads the image with a cache-busting timestamp
  when ready, and logs errors to the console. Sidebar thumbnails keep
  their loading=lazy behaviour.

  Stale bytes are never presented as current: the cache key includes the
  revision, so a new revision produces a new key and a new URL. The
  placeholder is shown only while the current revision's preview is
  rendering.

  Tests in test_preview_assets.py cover the status endpoint (ready when
  file exists, refreshing/ready when absent) and the 200-with-real-image
  path (sync worker).
- Perf(gui): background preview worker for bulk refresh (D3) Refs #61.
  [Paul Magister]

  Add an app-lifespan-owned in-process worker (gui/preview_worker.py) that
  renders previews off the request thread. The worker coalesces duplicate
  jobs (same project/page/width/mode) and prioritises visible-page previews
  (priority 0) over background page refresh (priority 1). SQLite
  connections are created and closed in the worker thread.

  Convert _render_project_previews, preview_project, and apply_distribution
  so request handlers submit jobs instead of rendering every page inline.
  The assign/replace/swap/crop/live routes enqueue a high-priority job for
  the affected page so the visible preview catches up in the background.

  A SynchronousPreviewWorker renders inline for tests. All test fixtures
  use sync_preview_worker=True for deterministic timing.

  tests/test_preview_worker.py guards coalescing, priority order,
  start/stop, and error capture.
- Perf(rendering): draft-profile preview render (D1) Refs #61. [Paul
  Magister]

  Derive a preview-only draft profile from the project profile and the
  requested preview width. The draft scales only size.dpi to the smallest
  integer that covers max_width at 1.5x device pixels, capped at the full
  profile DPI so a draft never renders above full resolution.

  render_preview now keys the cache by the draft profile's hash and renders
  with the draft profile, cutting both the JPEG decode and the resize cost
  in the slot renderer. render_page_image and the exporter keep the full
  profile and pixel-exact output.

  Regression test test_draft_profile_derivation_covers_preview_width proves
  the draft covers 320/640 and never exceeds full DPI. The existing
  draft-vs-full closeness test and export-parity test still pass.
- Feat(preview): immutable asset URLs for sidebar thumbnails Refs #60.
  [Paul Magister]

  Add GET /projects/{project_id}/preview-assets/{cache_key}.jpg that serves a
  cached preview by its content-derived cache key without consulting mutable
  page state. The route never renders on a miss (404) and serves with
  Cache-Control: public, max-age=31536000, immutable so the browser can cache
  the sidebar thumbnails permanently.

  Migrate the sidebar page thumbnails in project.html and editor_canvas.html
  to the immutable asset URL. The cache key is computed per page from the
  same render inputs the preview renderer uses (revision, layout, profile
  hash, anniversaries signature, mode, width). The large selected-page preview
  stays on the existing database-resolved route so it always renders on a
  cache miss.

  Old revisions' files are retained on disk so an in-flight request for an
  old URL still serves the original complete bytes. Tests in
  tests/test_preview_assets.py guard the contract: immutable headers, 404 on
  absent file, 400 on invalid key, and old-revision bytes stability.
- Fix(build): resolve pytest and httpx warnings in make precommit Refs
  #65. [Paul Magister]
- Docs(plan): mark Phase 0 and Phase 1 complete, update handoff Refs
  #58, #59. [Paul Magister]
- Perf(detector): faster full-image fingerprint with versioned cache
  Refs #59. [Paul Magister]
- Fix(inventory): invalidate previews when source photo bytes change
  Refs #59. [Paul Magister]
- Perf(rendering): batch build_input photo and root lookups Refs #59.
  [Paul Magister]
- Test(perf): add render benchmark harness and correctness guards Refs
  #58. [Paul Magister]
- Plan: performance. [Paul Magister]
- Feat(cli): start web UI by default Refs #57. [Paul Magister]

  Running the entry point without arguments now starts the local web UI; any argument keeps the Typer CLI. Collect package data in PyInstaller so templates and static assets are present in frozen builds.


2.0.1 (2026-11-19)
------------------

Fix
~~~
- Add favicon.svg. [Paul Magister]

Other
~~~~~
- Docs: Update HISTORY.md for release 2.0.1. [Paul Magister]
- Fix(build): add PyInstaller entry point for restructured package Refs
  #56. [Paul Magister]
- Test: add fast baseline subset and testall target. [Paul Magister]

  Add fast/slow pytest markers applied via tests/conftest.py so new tests
  default to the fast baseline. Default 'make test' runs only the fast subset
  (~205 tests, ~21s); 'make testall' (alias 'test-all') runs the full suite
  with coverage. 'precommit' uses the fast target.
- Build(deps): resolve deptry warnings and run deptry in test gate Refs
  #55. [Paul Magister]


2.0.0 (2026-11-19)
------------------

Fix
~~~
- Favicon in browser and description of title. [Paul Magister]

Other
~~~~~
- Docs: Update HISTORY.md for release 2.0.0. [Paul Magister]
- Bugfixes #54: dnd functionality: - fix zoom. [Paul Magister]
- Bugfixes #54: dnd functionality: - bei Photos: Assign selected für
  bereits verwendete photos --> geht - - multi-select und dnd für unused
  photos --> geht. [Paul Magister]
- Bugfixes #54: dnd functionality: - Motiv innerhalb der Collage mit DnD
  tauschen - einzelne Bilder aus der Photos-Leiste direkt auf eine
  Dropzone ziehen - Bilder aus der Photos-Leiste auf bestehende bereits
  vorhandene Slots ziehen. - Fill empty slots with unused photos geht
  auch super - bei Photos: Assign selected für unused photos - multi-
  select und dnd für unused photos. [Paul Magister]

  Was leider noch nicht geht:
  - bei Photos: Assign selected für bereits verwendete photos --> geht nicht, soll aber auch gehen
  - - multi-select und dnd für unused photos --> geht nicht, soll aber auch gehen
- Docs(plans): mark collage image workflow complete Refs #52, #53, #54.
  [Paul Magister]
- Feat(gui): selection sync and keyboard crop on the preview Refs #54.
  [Paul Magister]

  Add a live crop endpoint (POST .../crop/live) that clamps and persists a
  keyboard crop adjustment and returns 204 with X-Page-Revision plus
  HX-Trigger pcd:crop-updated. editor.js now synchronises selection between a
  dropzone and its right-hand slot, and with an occupied slot selected the arrow
  keys nudge crop_focus_x/y by 0.02 while +/- adjust zoom by 0.02 (clamped to
  [0,1] and [1,3]). Changes are debounced and update the preview image and
  sliders in place without a full canvas re-render; keys inside form fields are
  ignored. The crop sliders use finer steps to match. A usage hint explains the
  shortcut and the web UI docs are updated.

  Covered by TestClient crop/live tests, markup checks and Chromium/Firefox
  Playwright tests for selection sync and keyboard crop.
- Feat(gui): add dropzone preview overlay with drag-and-drop Refs #53.
  [Paul Magister]

  Extract the collage content-box computation from PageComposer.render into a
  shared render/layout_geometry module (CollageBox, compute_collage_box,
  prepare_collage) so the renderer and the editor overlay cannot drift. The
  page context builders now expose per-slot overlay rectangles as page
  percentages.

  Wrap the large preview in an aspect-ratio-locked frame with absolutely
  positioned .slot-dropzone elements (empty/occupied/hover/drag-over states).
  editor.js treats dropzones like the existing .slot drop targets: strip drags
  assign or replace, and occupied-dropzone drags swap, reusing the existing
  endpoints and data-transfer types.

  Covered by compute_collage_box/slot_overlay_rectangles unit tests, TestClient
  markup tests and a Chromium/Firefox Playwright drag test.
- Feat(gui): add multi-select assign to the photo strip Refs #52. [Paul
  Magister]

  Add PageEditingService.assign_selected and the POST .../assign-selected
  endpoint to assign several unused photos to the empty slots of the current
  page in one action. The photo strip gains per-photo checkboxes and a
  selection toolbar (count, Assign selected, Clear) wired through editor.js
  using document-level delegation so it survives strip refreshes.

  Covered by service unit tests, a TestClient route test, a markup test and a
  Chromium/Firefox Playwright test.
- Chore(config): remove obsolete config.yaml Refs #51. [Paul Magister]

  config.yaml was a leftover from the removed config_cli_gui framework and is not read by any runtime code. Remove the file plus its PyInstaller, prepare-release and gitignore references, and correct the stale generated-docs instructions in AGENTS.md. Add handoff_settings.md describing the duplicated defaults in core/settings.py and core/output_profile.py.
- Feat(gui): add populate action to fill empty slots Refs #50. [Paul
  Magister]
- Feat(gui): cap slot grid at three columns Refs #49. [Paul Magister]
- Feat(distribution): match photo orientation to slot orientation. [Paul
  Magister]

  During auto-distribution, reorder each page's proposed photos so
  portrait photos prefer portrait slots and landscape photos prefer
  landscape slots. Slot orientation is derived from normalized slot
  geometry and the page aspect ratio; unmatched photos fall back to
  proposal order. Refs #48
- Feat(render): wire object detection into the live render pipeline.
  [Paul Magister]

  Remove the unused CollageRenderer and its test, keep SmartCrop and
  ObjectDetector, and route a globally configured YOLO model through
  PageComposer so object-aware cropping actually runs.

  Move the object recognition toggle from per-project settings to the
  global app settings (default off) and add model download and test
  actions on the settings page.
- Feat(layouts): refine tiled layouts with varied tile sizes Refs #47.
  [Paul Magister]

  - Replace six/seven/eight/nine/ten/eleven/twelve_tiles with:
    fourteen_tiles_3x5 (5-5-4), thirty_tiles_4x8 (6-8-7-9),
    fortyfive_tiles_5x9 (8-10-7-11-9). Each row mixes slot
    widths and heights so tiles vary between portrait/landscape/
    square, creating staggered lines without gaps or overlaps.

  - Sort layout catalogue ascending by slot count (1 -> 45) so
    the dropdown starts with the simplest layout.

  - Pre-select the currently active layout in the Change layout
    dropdown via current_layout_key in the template context.

  - Show slot count as a right-aligned [N] prefix in the
    dropdown instead of a verbose suffix.
- Feat(layouts): add staggered and tiled slot templates Refs #47. [Paul
  Magister]

  New built-in YAML layouts:

  - four_staggered_x/y: 4 images with offset splits (no continuous center line)
  - five_two_three, five_split_center: 5-image compositions
  - six_tiles_3x4 .. twelve_tiles_5x10: dense tiled layouts (6-12 images)
    with moderate portrait/landscape/square mix and zero gaps/overlaps

  load_catalogue() now returns templates sorted by slot count (descending)
  so the layout dropdowns can iterate directly and show the image count.

  Update templates to display "Name (N Bilder)" and cover the new keys
  in tests/test_layouts.py.
- Feat(gui): add extras subpages and refine project actions layout Refs
  #46. [Paul Magister]

  - Stack the export format checkboxes vertically.
  - Keep the duplicate project name field and button on one line.
  - Replace the left-expanding Extras panel with a right-expanding menu that links to the distribute and check subpages.
- Feat(gui): add jpg/pdf export options and project overview actions
  Refs #46. [Paul Magister]

  - Export JPG pages and/or a combined PDF with per-export DPI and JPEG quality overrides.
  - Remove the project-level PDF toggle and duplicate form.
  - Move .pcd import/export and duplication to a vertical projects overview.
  - Group project Extras into Distribution and Check sections.
- Feat(gui): add status emoji to page tiles and align layout summaries
  Refs #45. [Paul Magister]

  Show an info emoji after the page number when a rendered description is empty and a warning emoji when a page has unfilled slots. Share the tile meta markup between the full page and an out-of-band refresh so the hints update after edits. Remove the horizontal padding that pushed the Page overrides summary out of alignment with Change layout.
- Feat(gui): move page date to status line and add description hint Refs
  #44. [Paul Magister]

  Show the page start date in the top status line after the page number and drop the redundant page header row from the layout column. Add the page number (bold, left) beside the start date (right, muted) in the left page thumbnails. When a description is rendered but still empty, show a small (i) overlay over the page preview.
- Feat(gui): consolidate editor status and compact canvas layout Refs
  #43. [Paul Magister]

  Move the per-page overrides into the layout panel above Change layout and drop the editor toolbar so the large preview no longer loses vertical space to page identity and status text.

  Show the page date and page number as a narrow header at the top of the layout column. Consolidate the top status line into clearly separated groups: calendar facts (name, page count, last calendar update), current page facts (page number, last page save) and the latest save/status message. Label them "Calendar updated" and "Page saved" to clarify the difference; the page timestamp now reflects actual page edits instead of the stale project-level timestamp.

  Reduce the top editor region by roughly 10% so the bottom Photos strip is reachable on laptop viewports. Transient notices are swapped into the top status via an out-of-band htmx update.
- Feat: add per-page overrides and stabilize map rendering. [Paul
  Magister]

  Serialize map rendering to prevent corrupted maps when previews are rendered concurrently, for example after saving a description. Add per-page hide overrides for the map, calendar strip and description in a collapsible toolbar area, and respect global toggles by hiding unavailable overrides. Add a project-level use_title_page setting, move the composition title into the Project group, and default title pages to hide the map and description while still showing the title. Bump the schema to version 4.
- Feat: place local map beside the calendar strip. [Paul Magister]

  Replace the separate map width/height settings with a single map size that is the map width for horizontal calendars and the map height for vertical ones. The map now sits at the bottom-right, matches the calendar height, and narrows the calendar strip. Empty maps show Europe centered on Berlin without a marker. Existing profiles fall back to the former map width.
- Feat: render default maps and make location lookup configurable. [Paul
  Magister]

  Resolve photo locations from the bundled English and German location files during scans, add an optional custom locations.ini on top, and show the built-in file formats in app settings. Render a Berlin-centered map when no coordinates are available, omit maps on the title page, and add a per-page hide-map override. Bump the schema and render cache version, and include the renamed location-test images.
- Fix(gui): refresh selected page preview Refs #42. [Paul Magister]

  Keep the selected page in the Preview link and route, render the large preview for that page in addition to the thumbnails, and return to the same page. This prevents the large preview from appearing stale after edits.
- Fix(render): compact description spacing and reserve empty space Refs
  #40, #41. [Paul Magister]

  Align the description ink bottom with the calendar's first text ink row so the descender touches the ascender without an extra spacing gap. Always render the description block when the toggle is enabled, even for empty text, so the layout does not jump when text is added.
- Fix(render): align calendar margins and reorder description Refs #38,
  #39. [Paul Magister]

  The horizontal calendar header and day columns now respect both side margins. The page description is composed between the photo collage and the calendar strip instead of below the calendar. Both layouts are covered by rendering regression tests.
- Fix(gui): persist nested font settings Refs #37. [Paul Magister]

  Font fields use three-level form paths such as style.font_large.size. The settings parser only split once, so OutputProfile.from_dict never received nested font data and fell back to the default size 9.0 and white color. Store dotted form fields as nested mappings and cover the round trip with a regression test.
- Ignore .idea/jsonSchemas.xml. [Paul Magister]
- Chore(config): replace hard-coded home paths with portable references.
  [Paul Magister]
- Chore(tooling): add IDE, Serena and OpenCode project config. [Paul
  Magister]
- Fix(gui): track missing route modules and project archive files Refs
  #36. [Paul Magister]
- Ignore serena logs. [Paul Magister]
- Rendering and UI enhancements have been implemented: slot spacing and
  corner rounding are now accounted for, the calendar is positioned
  below the photos, and previews update automatically following any
  changes. Additional features include project settings for start date
  and page count, global anniversary settings, versioned layouts, a
  filterable photo strip with indicators for multiple-use instances, and
  reference-based .pcd import and export. Render exports can be saved to
  any chosen location, with the system’s default image folder suggested
  as the destination. [Paul Magister]
- Gui starter. [Paul Magister]
- Docs: describe the shipped project workflow and release checks Refs
  #35. [Paul Magister]
- Test(browser): add Playwright workflow suite for Chromium and Firefox
  Refs #35. [Paul Magister]
- Perf(previews): serve cached page previews without rendering Refs #35.
  [Paul Magister]
- Fix(distribution): accept blank seed in the preview form Refs #35.
  [Paul Magister]
- Feat(editor): add accessible swap and replace controls Refs #35. [Paul
  Magister]
- Feat(cli): add project scan, distribution, duplicate and doctor
  commands Refs #34. [Paul Magister]
- Feat(export): add browser export and full-project previews Refs #33.
  [Paul Magister]
- Feat(projects): add project settings and workspace duplication Refs
  #28. [Paul Magister]
- Feat(distribution): add preview samples and idempotent confirmation
  Refs #32. [Paul Magister]
- Feat(sources): add safe browser relinking and source management Refs
  #29. [Paul Magister]
- Feat(editor): add page editing, crops and cached previews Refs #31.
  [Paul Magister]

  Implement deterministic layout changes with displaced-photo previews and confirmation, per-assignment crop and focal-point controls, page-description editing, cached page previews with sidebar thumbnails, and unused-pool refresh after edits. Add a two_rows catalogue layout and Phase 2 tests.
- Feat(render): add full-page composition and output profiles Refs #30.
  [Paul Magister]
- Docs(plan): revise web UI continuation plan for current baseline.
  [Paul Magister]
- Update README.md from docs/index.md. [github-actions]
- Merge pull request #27 from pamagister/plan/web-ui-calendar-project-
  workflow. [Paul Magister]

  Web UI first project workflow
- Fix(idea): use uv GUI entry point Refs #26. [Paul Magister]

  The PyCharm run configuration now launches the installed uv project entry point with the gui argument, uses the current module name and the project module SDK.
- Docs(phase-9): finalize documentation and release readiness Refs #23.
  [Paul Magister]
- Feat(phase-8): add project export and remove legacy workflow code Refs
  #22. [Paul Magister]
- Feat(phase-7): add guided project creation and distribution preview
  Refs #24. [Paul Magister]
- Feat(phase-6): add three-panel editor with drag-and-drop and keyboard
  alternatives Refs #21. [Paul Magister]
- Feat(phase-5): add distribution proposals and page editing services
  Refs #25. [Paul Magister]
- Feat(phase-4): add YAML layout catalogue and slot-aware renderer Refs
  #20. [Paul Magister]
- Feat(phase-3): harden inventory, GPS fallback and cached local map
  Refs #17. [Paul Magister]
- Feat(gui): add local web foundation and project workflow. [Paul
  Magister]

  Refs #19
- Docs(phase-1): update handoff for Phase 2 web foundation Refs #18.
  [Paul Magister]
- Feat(phase-1): restructure into photo_composition_designer package;
  drop Tkinter/config-cli-gui Refs #18. [Paul Magister]
- Chore(phase-0): replace old week fixtures with flat Pixabay collection
  Refs #16. [Paul Magister]
- Plan for web ui. [Paul Magister]
- Feat(project): add workspace schema and project lifecycle Refs #15.
  [Paul Magister]
- Docs(architecture): lock web UI project workflow baseline Refs #13.
  [Paul Magister]
- Ci: run checks on every branch push Refs #12. [Paul Magister]
- Playwright-cli for web-ui inspection. [Paul Magister]
- Docs: refine project storage and portability decisions. [Paul
  Magister]
- Docs: correct plan self-reference. [Paul Magister]
- Docs: add web UI calendar editor refactoring plan. [Paul Magister]
- Ci(Photo-Composition-Designer): clarify required Linux check in main
  workflow. [Paul Magister]

  Refs #11
- Ci(Photo-Composition-Designer): Linux always-on, Win/macOS opt-in via
  --all. [Paul Magister]

  - flags job detects --all opt-in from commit subject / PR title / input
  - Linux test job (make test) always runs
  - Windows/macOS test jobs only run with build_all=true
  - Release DAG: quality gate blocks release/PyPI; build-linux always,
    build-windows/build-macos only opt-in
  - Separate build-*-yml workflows consolidated into release.yml
  - setup-environment uses cached setup-uv@v10.3.3

  Refs #11


1.0.7 (2026-10-09)
------------------
- Docs: Update HISTORY.md for release 1.0.7. [Paul Magister]
- Update AGENTS.md. [Paul Magister]
- Vibe-coding session: [Paul Magister]

  CompositionDesigner verwendet jetzt den CompositionFileOperations-Vertrag. Die Application-Factory bündelt den Aufbau der Datei- und Renderer-Kollaboratoren und injiziert sie; direkte Konstruktion bleibt als Kompatibilitätspfad erhalten. Echte Integrationstests rendern temporäre Fotos und prüfen JPEG- und PDF-Ausgaben. Außerdem löscht der CLI-Test keine projektweiten Collagen mehr.
- Vibe-coding session: [Paul Magister]

  Die erste große Verbesserung ist umgesetzt: CLI und GUI erstellen Composition-Workflows jetzt über einen gemeinsamen CompositionApplicationFactory. Auch Vorschauen verwenden dieselbe Designer-Factory; sie nutzen die Seitengröße des bestehenden Designers, statt dafür einen zusätzlichen Designer zu erzeugen. Die GUI greift für Verzeichnisse und Cache-Steuerung über den Workflow zu. Fortschritt wird typisiert beim Erzeugen übergeben; leere Verarbeitungsläufe lösen keinen GUI-Fehler mehr aus.
- Vibe-coding session: [Paul Magister]

  Die Renderer-Abhängigkeiten werden jetzt im neuen CompositionRendererBuilder aufgebaut und als typisierte CompositionRenderComponents an CompositionDesigner übergeben. Bestehende Aufrufe bleiben kompatibel; Tests können die Komponenten gezielt injizieren. In TODO.md habe ich den bereits vorhandenen Schnitt als erledigt markiert, die nächsten Architekturthemen priorisiert und „tests with teeth“ ergänzt.
- Vibe-coding session: [Paul Magister]

  CompositionDesigner ist jetzt in fokussierte Komponenten aufgeteilt: CompositionLayout berechnet Maße und Beschreibungsoptionen, CompositionPageRenderer rendert die Seite und CompositionIO übernimmt Fotoeingabe sowie Bild-/PDF-Ausgabe. Die Designer-Klasse koordiniert diese Aufgaben weiter; bei der Stapelverarbeitung werden Fotoordner nur noch einmal aufgelistet.
- Vibe-coding session: [Paul Magister]

  Die erste Architekturverbesserung ist umgesetzt: MainGui delegiert Kompositionsmodi, Vorschau-Erstellung und Fotoverteilung jetzt an UI-unabhängige Dienste im neuen Paket src/Photo_Composition_Designer/application/. Tkinter, Hintergrundthreads und Fortschrittsanzeige bleiben in der GUI; das bisherige Verhalten der Abläufe bleibt erhalten.
- Fix text color: Only red text if holiday. [Paul Magister]
- #5 vertical calendar: first approach. [Paul Magister]
- #5 vertical calendar: first approach. [Paul Magister]
- Add tests for new flag feature. [Paul Magister]
- Merge pull request #2 from
  pamagister/dependabot/github_actions/actions/setup-python-6. [Paul
  Magister]

  Bump actions/setup-python from 4 to 6
- Merge branch 'main' into dependabot/github_actions/actions/setup-
  python-6. [Paul Magister]
- Bump actions/setup-python from 4 to 6. [dependabot[bot]]

  Bumps [actions/setup-python](https://github.com/actions/setup-python) from 4 to 6.
  - [Release notes](https://github.com/actions/setup-python/releases)
  - [Commits](https://github.com/actions/setup-python/compare/v4...v6)

  ---
  updated-dependencies:
  - dependency-name: actions/setup-python
    dependency-version: '6'
    dependency-type: direct:production
    update-type: version-update:semver-major
  ...
- #4 fix filename length. [Paul Magister]
- Introduce flags in description:   - `[no-calendar]` — prevents a
  calendar from being generated for this photo.   - `[no-description]` —
  suppresses the generated photo description. [Paul Magister]
- Merge pull request #3 from
  pamagister/dependabot/github_actions/actions/checkout-6. [Paul
  Magister]

  Bump actions/checkout from 4 to 6
- Bump actions/checkout from 4 to 6. [dependabot[bot]]

  Bumps [actions/checkout](https://github.com/actions/checkout) from 4 to 6.
  - [Release notes](https://github.com/actions/checkout/releases)
  - [Changelog](https://github.com/actions/checkout/blob/main/CHANGELOG.md)
  - [Commits](https://github.com/actions/checkout/compare/v4...v6)

  ---
  updated-dependencies:
  - dependency-name: actions/checkout
    dependency-version: '6'
    dependency-type: direct:production
    update-type: version-update:semver-major
  ...


1.0.6 (2026-06-25)
------------------
- Docs: Update HISTORY.md for release 1.0.6. [Paul Magister]
- Fix gui: no duplicated button frame. [Paul Magister]
- Add documentation for new feature, fix links in README.md, new images.
  [Paul Magister]
- Transparent description text. [Paul Magister]


1.0.5 (2026-06-24)
------------------
- Docs: Update HISTORY.md for release 1.0.5. [Paul Magister]
- Collages in Portrait mode: improve layouting for portrait collages.
  [Paul Magister]
- Collages in Portrait mode: improve layouting for portrait collages.
  [Paul Magister]
- Use side margins also for collage to avoid images to be cropped in
  print shop. [Paul Magister]
- More intuitive workflow concept: New button structure and alignment.
  [Paul Magister]


1.0.4 (2026-06-24)
------------------
- Docs: Update HISTORY.md for release 1.0.4. [Paul Magister]
- Clear cache only optionally with explicit menu entry. [Paul Magister]
- Fix last used config issue: pass config into MainGui. [Paul Magister]
- Align title description centrally. [Paul Magister]
- Do not run precommit twice on make release. [Paul Magister]


1.0.3 (2026-06-23)
------------------
- Docs: Update HISTORY.md for release 1.0.3. [Paul Magister]
- Fix test for github actions. [Paul Magister]
- Bugfix: fix essencial bug due to overwrite size.dpi setting because of
  copy-by-reference mistake. [Paul Magister]
- Bugfix: fix linux locale problem with languages. [Paul Magister]
- Pass language to python-holidays so holiday names are localized; load
  subdivisions per-language. [Paul Magister]

  Added test to ensure German names and Saxony holidays are present (tests/test_CalendarRenderer.py)\n\nCo-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>


1.0.2 (2026-06-22)
------------------
- Docs: Update HISTORY.md for release 1.0.2. [Paul Magister]
- Improve layouting: distribute 2x2 images more equally. Use image
  importance weight where useful. Consider object area when calculating
  importance. Clear cache at session start. [Paul Magister]
- No more workspace.xml in vcs. [Paul Magister]
- Calculate image weights better. [Paul Magister]
- Calculate image weights better. [Paul Magister]
- Improve reactivity: add file cache to store image recognition data.
  [Paul Magister]
- Improve reactivity: render preview only as large as needed. [Paul
  Magister]
- Update config-cli-gui: improved gui handling, reload last config.yaml,
  move AppConfig into general base class. [Paul Magister]
- Use ttkbootstrap for modern gui design. [Paul Magister]
- CollageRenderer.py: imageScoreFactor: Factor how much the objects
  (humans, animals, ...) in the image are considered for weighting the
  image size. [Paul Magister]
- CollageRenderer.py: add rounded corner functionality: add parameter.
  [Paul Magister]
- CollageRenderer.py: add rounded corner functionality. [Paul Magister]
- CollageRenderer.py: improve tests, more variants, shorter P and L for
  portrait and landscape. Overweight portraits in one row so that they
  get more space. [Paul Magister]
- Adjust weight in SmartCrop. [Paul Magister]
- Code formatting and import optimization. [Paul Magister]
- Algorithm finally working. [Paul Magister]
- Draft: spezielle Behandlung für 3: fast perfekt: fix gap bug. [Paul
  Magister]
- Draft: spezielle Behandlung für 3: fast perfekt. [Paul Magister]
- Draft: spezielle Behandlung für 3. [Paul Magister]
- Draft: neues arrangement mit fitting algo: schon viel besser, aber bei
  3 Bildern geht es nicht. [Paul Magister]
- Draft: neues arrangement mit fitting algo: schon viel besser, aber bei
  3 Bildern geht es nicht. [Paul Magister]
- Draft: neues arrangement mit fitting algo. [Paul Magister]
- Make pytree: improvements on show_tree.py: doc external tool. [Paul
  Magister]
- Improve cropping boxes and test visualization. [Paul Magister]
- CollageRenderer.py: rename private methods. [Paul Magister]


1.0.1 (2026-06-14)
------------------
- Docs: Update HISTORY.md for release 1.0.1. [Paul Magister]
- Object recognition: improve cropping: prevent crash on None. [Paul
  Magister]
- Object recognition: improve cropping. [Paul Magister]
- Object recognition: add tests, add improved cropping and object
  prioritization, add test images. [Paul Magister]
- Object recognition: add tests, add improved cropping and object
  prioritization, add test images. [Paul Magister]
- Object recognition: improve module structure, add SmartCrop test.
  [Paul Magister]
- Object recognition: improve module structure. [Paul Magister]
- Image recognition: add parameter whether to use object recognition.
  [Paul Magister]
- Image recognition: add example images for improved testing. [Paul
  Magister]
- Image recognition: use onnx file and onnxruntime instead of
  ultralytics and pytorch. [Paul Magister]
- Image recognition: detect not only persons, but different objects.
  [Paul Magister]
- Collage designer: using YOLO for object recognition. [Paul Magister]
- Make pytree: consider doc strings. [Paul Magister]
- Make pytree: improvements on show_tree.py: rename to
  project_structure.py. [Paul Magister]
- Make pytree: improvements on show_tree.py: doc external tool. [Paul
  Magister]
- Make pytree: improvements on show_tree.py: bild compact llm
  understandable json, consider functions. [Paul Magister]
- Make pytree: improvements on show_tree.py: - class attributes,
  instance attributes. [Paul Magister]
- Pipx in doc, support python until <4.0. [Paul Magister]


1.0.0 (2025-12-04)
------------------
- Docs: Update HISTORY.md for release 1.0.0. [Paul Magister]
- Upgrade libs. [Paul Magister]
- Fix doc: start app from pypi. [Paul Magister]


0.1.5 (2025-12-04)
------------------
- Add collages with transparency. [Paul Magister]
- Update README.md from docs/index.md. [github-actions]
- Rename installer download zip. [Paul Magister]
- Improve doc, add collages.png example image. [Paul Magister]


0.1.4 (2025-12-04)
------------------
- Docs: Update HISTORY.md for release 0.1.4. [Paul Magister]
- Update lib, probably fix windows font issue. [Paul Magister]


0.1.3 (2025-12-03)
------------------
- Docs: Update HISTORY.md for release 0.1.3. [Paul Magister]
- Docs: Update HISTORY.md for release 0.1.2. [Paul Magister]
- Update README.md from docs/index.md. [github-actions]


0.1.2 (2025-12-03)
------------------
- Docs: Update HISTORY.md for release 0.1.2. [Paul Magister]
- Improve doc. [Paul Magister]
- Use logging module from lib. [Paul Magister]
- Selection and preview issue fixed, remove tight layout parameter.
  [Paul Magister]
- Code structure refactorings, new config_cli_gui version with preserved
  config order and logger. [Paul Magister]
- Code structure refactorings, new config_cli_gui version with preserved
  config order and logger. [Paul Magister]
- Remove unused helpers. [Paul Magister]
- Use new Font class, use dpi awareness so that the fonts do not change
  in size relatively if dpi is changed. [Paul Magister]
- Use new Font class. [Paul Magister]
- Update config_cli_gui. [Paul Magister]


0.1.1 (2025-12-01)
------------------
- Docs: Update HISTORY.md for release 0.1.1. [Paul Magister]
- Make font configurable. [Paul Magister]


0.1.0 (2025-12-01)
------------------
- Docs: Update HISTORY.md for release 0.1.0. [Paul Magister]
- Gitignore. [Paul Magister]
- Docs: Update HISTORY.md for release 0.0.9. [Paul Magister]
- Docs: Update HISTORY.md for release 0.0.8. [Paul Magister]
- Fix test. [Paul Magister]
- Update README.md from docs/index.md. [github-actions]


0.0.9 (2025-12-01)
------------------
- Docs: Update HISTORY.md for release 0.0.9. [Paul Magister]


0.0.8 (2025-12-01)
------------------
- Docs: Update HISTORY.md for release 0.0.8. [Paul Magister]
- Fix test. [Paul Magister]
- Progress bar, logger in base.py, lifecycle fixes. [Paul Magister]
- Improved logging. [Paul Magister]
- Update README.md from docs/index.md. [github-actions]
- Set up nice documentation. [Paul Magister]


0.0.7 (2025-11-30)
------------------
- Docs: Update HISTORY.md for release 0.0.7. [Paul Magister]
- Remove zip function from makefile. [Paul Magister]


0.0.6 (2025-11-30)
------------------
- Docs: Update HISTORY.md for release 0.0.6. [Paul Magister]
- Fix zip linux. [Paul Magister]
- Fix more import errors. [Paul Magister]


0.0.5 (2025-11-30)
------------------
- Docs: Update HISTORY.md for release 0.0.5. [Paul Magister]
- Improve path issue with relative paths to res/ini files. [Paul
  Magister]
- Fix test_cli.py for windows. [Paul Magister]
- Add ini files individually, fix test_cli.py for windows. [Paul
  Magister]


0.0.4 (2025-11-29)
------------------
- Docs: Update HISTORY.md for release 0.0.4. [Paul Magister]
- Add ini files individually. [Paul Magister]
- Move all ini files top-level so that the user can find them
  immediately. [Paul Magister]
- Cli tests. [Paul Magister]
- Fix cli, update requirements. [Paul Magister]
- Button to open alternative config, reload config functionality. [Paul
  Magister]


0.0.3 (2025-11-29)
------------------
- Docs: Update HISTORY.md for release 0.0.3. [Paul Magister]
- Remove duplicated clean from Makefile. [Paul Magister]
- Fix main.py startup. [Paul Magister]
- Exclude some more folders. [Paul Magister]
- Build stage for linux. [Paul Magister]
- Add docs and res folders to build artifacts. [Paul Magister]


0.0.2 (2025-11-28)
------------------
- Docs: Update HISTORY.md for release 0.0.2. [Paul Magister]
- Step to every image with arrows. [Paul Magister]
- Tooltips, generate preview immediately. [Paul Magister]


0.0.1 (2025-11-28)
------------------
- Docs: Update HISTORY.md for release 0.0.1. [Paul Magister]
- Remove logger from CompositionDesigner.py. [Paul Magister]
- Remove unused module. [Paul Magister]
- Generate all compositions from gui. [Paul Magister]
- Smoothly update preview image, fix exceptions on empty folder, fix
  title image issue. [Paul Magister]
- Gui elements do resize. [Paul Magister]
- Show preview image in gui. [Paul Magister]
- Update config-cli-gui. [Paul Magister]
- Refactor generate_composition method. [Paul Magister]
- Consistent renaming of the render modules. [Paul Magister]
- First gui adaption. [Paul Magister]
- Correct typing, CompositionDesigner.py generate_composition returns
  image object. [Paul Magister]
- Remove unused images, restructure test. [Paul Magister]
- Only use Image.Image in CollageGenerator.py. [Paul Magister]
- Consistently rename core methods. [Paul Magister]
- * move all generators that create images to image * typings *
  refactorings. [Paul Magister]
- Add tests for CompositionDesigner.py, fix issue with font. [Paul
  Magister]
- Add anniversaries.ini and locations_de.ini. [Paul Magister]
- Adjusted version of CompositionDesigner.py. [Paul Magister]
- Original version of CompositionDesigner.py. [Paul Magister]
- Use to_pil function of new cli_config_gui. [Paul Magister]
- Add CalendarGenerator.py and. [Paul Magister]
- Add CalendarGenerator.py. [Paul Magister]
- Add MapGenerator.py. [Paul Magister]
- Add DescriptionGenerator.py. [Paul Magister]
- Add GeoPlotter.py, move logging.py so that it does not interfere with
  general built-in logging. [Paul Magister]
- Add PhotoLayoutManager.py. [Paul Magister]
- Add further basic functionality. [Paul Magister]
- Move common into project dir. [Paul Magister]
- Add common functions and according tests. [Paul Magister]
- Only use on py file to show tree with or without python classes. [Paul
  Magister]
- Add show_filelist.py to be able to run on linux. Add new libraries.
  [Paul Magister]
- Add maps data for displaying contours. [Paul Magister]
- Add example images. [Paul Magister]
- Use new updated config_cli_gui. Adjust parameters to the calendar
  project. [Paul Magister]
- ✅ Project renamed from template. [github-actions[bot]]
- Initial commit. [Paul Magister]


