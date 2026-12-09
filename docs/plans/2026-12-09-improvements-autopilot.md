# Improvements Autopilot — Best 5 Project Improvements

**Mode:** autopilot — **Date:** 2026-12-09 — **Branch:** `main` (default, clean at
`47dce65` when planned)

## 1. Objective and desired outcome

An evidence-based review (usability, features, performance, architecture) found a
sound codebase: no TODOs, no god files, clean SQLite → services → renderer
separation, good accessibility and error UX. The best five improvements are
selected by impact × feasibility × risk. Each becomes one phase, implemented
independently (fresh subagent/session per phase to bound context), committed,
pushed and CI-gated at the phase boundary.

## 2. Analysis summary (selection rationale)

Considered and rejected/deferred: full-resolution page cache for re-exports
(staleness/overwrite semantics need a design first), unit tests only for pure
core modules (valuable, but folded into every phase instead), keyboard-help
overlay (nice-to-have, deferred), enabling mypy (commented out in `Makefile`;
separate tooling decision), renderer/GUI rewrite (explicitly unnecessary).

## 3. Scope, constraints, non-goals

- Surgical changes only; no new heavy dependencies; no DB schema change.
- Preserve existing HTMX/fragment contracts and error responses (400 + inline
  error) unless a phase explicitly extends them.
- Non-goals: cloud sync, new image formats, layout changes, release packaging.
- Every phase: relevant tests green locally. **Push only once at the very end after all phases** (user instruction 2026-12-09, overrides per-phase push batching); NO push at all at the end either — local commits only (user instruction, latest).

## 4. Architecture and decisions

- **P1 Export job:** a small in-process job registry on `app.state` next to the
  existing `ExportProgressTracker` (per project). Validation stays synchronous
  (400 before any thread starts). The render runs on a daemon thread; the
  progress endpoint gains the job's terminal state. `export.js` polls until
  `done`/`error`, then refreshes the result fragment (HTMX swap) instead of
  stopping at `htmx:afterRequest`. One running job per project: a second POST
  while running returns the running state instead of starting a duplicate.
- **P2 Preview workers:** `PreviewWorker` gains `worker_count` (default small,
  e.g. 2, constructor-injected — no new settings UI). Workers share the one
  priority queue and coalescing sets; `stop()` enqueues one sentinel per
  thread and joins all. `ObjectDetector.detect` calls are serialized with a
  lock (thread-safety not proven for the YOLO backend); crop/compose stays
  parallel. SQLite connections stay per-render as today.
- **P3 Detection cache:** disk cache (JSON file per photo or one index file in
  the existing cache dir) keyed by resolved path + `st_mtime_ns` + `st_size`.
  Keyed lookup wraps the detector in `render/slot_renderer.py` call path or a
  small caching detector wrapper — implementer picks the smaller seam and
  documents it. Corrupt/mismatched entries are a miss, never an error.
- **P4 Preview retry:** new POST retry endpoint reusing `worker.submit(...,
  priority=0)` (which already clears the recorded job error). `editor.js`
  shows a retry button when `/preview-status` reports `error`. No new state.
- **P5 Doctor decode check:** extend `_check_sources_and_photos` with bounded
  header-decode probing (Pillow `Image.open(...).verify()`/header read, closed
  immediately) for present photo files, summarized per project with ≤3
  examples (mirrors missing-file reporting). Unreadable roots reported when
  `os.access(root, R_OK)` fails. Exit codes unchanged (error ⇒ 1).

## 5. Phases

### Phase 1: Background export job — perf/usability `[x]`

**Objective:** Large exports no longer block/time out the HTTP request.

- [x] P1-W01: Add per-project export job execution (thread + duplicate guard); POST returns immediately after synchronous validation; progress endpoint reports running/done/error.
- [x] P1-W02: Update `export.js` to poll to a terminal state and refresh the result fragment.
- [x] P1-W03: Tests: POST returns before a slow fake render finishes; polling reaches done and error; duplicate POST does not start a second render; validation still 400.

**Acceptance criteria**

- Existing export UI flow (JPG/PDF flags, dpi, quality, continuous PDF) unchanged.
- A failed background render surfaces its message via progress + result fragment.
- `uv run pytest tests/test_export_ui.py -q` and `make test` green.

**Phase gate:** CI (`main.yml`) green. Done: commit `d14658c`, CI run 48405572779 success (pushed before the push-at-end instruction).

### Phase 2: Parallel preview workers — performance `[x]`

**Objective:** Visible-page previews no longer wait behind slow background renders.

- [x] P2-W01: Multi-thread draining of the shared priority queue; sentinel-per-thread shutdown; detector calls serialized.
- [x] P2-W02: Tests: N jobs all complete on >1 worker; same-key coalescing and warm-up de-dup preserved; `stop()` leaves no live worker threads; error recording unchanged.

**Acceptance criteria**

- Single-worker behaviour (ordering by priority/seq, coalescing) preserved per-key.
- No new settings surface; worker count is a constructor parameter with a conservative default.

**Phase gate:** local checks green. Done locally: worker pool + detector lock + thread-local DB connections (parallel-render race fix) + synchronous startup cleanup.

### Phase 3: Persistent object-detection cache — performance/architecture `[x]`

**Objective:** Cold previews after a restart reuse previous detection boxes.

- [x] P3-W01: Verified existing fingerprint disk cache satisfies identity/geometry/session criteria — no duplicate cache built.
- [x] P3-W02: Tests: detect once across geometries+sessions, re-detects after file change, corrupt entry is a miss.

**Acceptance criteria**

- No DB schema migration; cache lives under the existing cache dir and is safe to delete.
- Detection results identical for cache hit vs. miss (same boxes).

**Phase gate:** local checks green; push deferred to end.

### Phase 4: Retry failed previews — usability `[x]`

**Objective:** A stuck preview error has an in-UI recovery path.

- [x] P4-W01: Retry POST endpoint (priority-0 resubmit, clears recorded error).
- [x] P4-W02: Editor UI: retry affordance shown on preview `error` status, wired via existing delegation.
- [x] P4-W03: Tests: error path → retry → fresh job/cleared error via TestClient.

**Phase gate:** local checks green; push deferred to end.

### Phase 5: Doctor decode checks — robustness/feature `[x]`

**Objective:** Users learn about unreadable roots and corrupt photos from `doctor`, not mid-edit.

- [x] P5-W01: Bounded per-project decode/readability reporting in `doctor.py` (≤3 examples, existing levels).
- [x] P5-W02: Tests: corrupt image and unreadable root fixtures; exit-code semantics unchanged.

**Phase gate:** all phases committed locally; NO push (user instruction); issues #138–#142 left open with a summary comment (not pushed, CI not run remotely).

## 6. Dependencies, risks, open questions

- Order is dependency-driven: P1 before any export-adjacent work; P2 before P4
  (retry lands on the multi-worker queue); P3 after P2 (detector threading
  settled first). P5 is independent and last.
- Risks: detector thread-safety (mitigated by lock in P2); browser polling
  lifecycle in P1 (mitigate with the existing `export.js` pattern + tests);
  cache staleness in P3 (mitigated by mtime+size key).
- Open questions: none blocking. Worker-count default and cache file layout
  are implementation details bounded by the acceptance criteria above.

## Progress / Handoff

- **Mode:** autopilot — **completed locally; NO push (user instruction), issues left open**
- **Plan:** `docs/plans/2026-12-09-improvements-autopilot.md`
- **Issues:** P1 #138 (pushed+CI green pre-cancel), P2 #139, P3 #140, P4 #141, P5 #142 — all have local commits; none pushed (except P1), none closed
- **Completed:** P1 `d14658c`; P2 `b2e4ab2` + `70a0418` + format; P3 `b262ed3`; P4 `36d720b`; P5 doctor commit (Refs #142)
- **Local-only commits ahead of origin/main (`d14658c`):** see `git log origin/main..HEAD`
- **Active:** none — all 5 phases done
- **Next:** user decides on push; on push, watch CI and close #139-#142 (created by this run) after green; #138 closeable too
- **Relevant files:** `gui/routes/export.py`, `gui/preview_worker.py`, `db/schema.py` (thread-local connections), `render/object_detector.py` (detect lock), `gui/routes/project_preview.py` (retry), `cli/commands/doctor.py`
- **Decisions:** existing detector disk cache sufficient for P3 (no duplicate cache); detector detect() serialized; startup cleanup synchronous; thread-local SQLite connections; doctor probe = PIL header verify()
- **Blockers:** none. Known: slow/browser tests not run in final verification (fast suite only)
- **Last verified:** 2026-12-09, `uv run pytest tests/ -m fast` → 602 passed (main run); ruff check clean + format clean after format commit
- **Context status:** clean — all phases done, fresh subagent was used per phase
