# Consolidated Final Review Fix Report

## Status

Implemented all eight requested final-review fixes using regression-first tests. No rembg model downloads were attempted.

## Root causes and RED/GREEN evidence

1. **Strict RGB preservation** — `ProcessingSettings`, `config.json`, and built-in presets enabled RGB filtering by default.
   - RED: default-control assertion and retained-pixel end-to-end PNG assertion failed (`artifact_reduction=10`, `sharpen=10`, retained RGB differed).
   - GREEN: defaults/config/all built-ins now disable artifact reduction, denoise, sharpen, and contrast; byte-for-byte retained RGB test passes.
2. **Session logging integration** — production entry points never constructed `SessionLogger`.
   - RED: CLI log was absent and GUI had no `_start_session_logger`.
   - GREEN: CLI and GUI create one logger per batch, log each progress result synchronously (which flushes), and close on completion, failure, cancellation completion, keyboard interrupt, and window close. GUI/CLI result-count tests pass.
3. **Intra-batch destination collision** — `reserved` was consulted only for append-number.
   - RED: flattened same-stem SKIP and OVERWRITE cases planned duplicate destinations.
   - GREEN: both policies reject with an explicit `Intra-batch output collision`; append-number remains deterministic.
4. **Recursion rescan** — checkbox was connected only to approval invalidation.
   - RED: toggling recursion left the representative membership unchanged.
   - GREEN: toggle rescans the current input and repopulates the representative list.
5. **GUI close lifecycle** — no `closeEvent` existed.
   - RED: close dispatched to the inherited Qt method and did not cancel/wait.
   - GREEN: active batch cancellation is requested, active preview/batch threads are waited, timeout ignores close rather than destroying a running thread, and logger is closed.
6. **Central validation** — `strict_safe` returned non-strict values untouched and omitted tolerance/color/suffix/enums/booleans.
   - RED: malformed direct/config values survived, including tolerance `999999`.
   - GREEN: every processing control is normalized centrally; strict/non-strict numeric limits, RGB channels, tolerance (0–100), suffix, enums, and booleans are safe.
7. **Nested output rediscovery** — discovery had no exclusion boundary.
   - RED: restored output was returned by recursive discovery.
   - GREEN: optional resolved excluded subtree is honored and wired through GUI and CLI.
8. **CLI spelling** — argparse accepted only `append_number` while README demonstrated `append-number`.
   - RED: argparse returned code 2 for `append-number`.
   - GREEN: both spellings map to the internal `append_number` enum; README's documented command is valid.

## Commands and evidence

Initial command-path check (environmental, not a product regression):

```powershell
$env:QT_QPA_PLATFORM='offscreen'; pytest -q ...
```

Result: `pytest` was not on PATH. All subsequent runs used the worktree virtual environment.

Focused RED:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_models.py tests/test_processor.py::test_default_strict_processing_preserves_retained_rgb_byte_for_byte tests/test_scanner.py tests/test_cli.py::test_cli_accepts_hyphenated_append_number tests/test_cli.py::test_cli_logs_each_result_and_summary_count_matches tests/test_config.py::test_config_clamps_extreme_tolerance_and_color_channels tests/test_gui.py::test_recursion_change_rescans_current_input tests/test_gui.py::test_gui_progress_is_logged_live_and_closed_on_completion tests/test_gui.py::test_close_during_active_batch_cancels_and_waits
```

Result: `12 failed, 11 passed` for the expected missing behaviors.

Focused GREEN (same command): `23 passed, 3 warnings`.

First full-suite compatibility run:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q
```

Result: `6 failed, 84 passed`; failures were stale test mocks lacking the new keyword argument and one old default expectation. Tests were updated to the new public behavior.

Final fresh verification after the last lifecycle hardening change:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_models.py tests/test_config.py tests/test_processor.py::test_default_strict_processing_preserves_retained_rgb_byte_for_byte tests/test_scanner.py tests/test_cli.py::test_cli_accepts_hyphenated_append_number tests/test_cli.py::test_cli_logs_each_result_and_summary_count_matches tests/test_gui.py::test_recursion_change_rescans_current_input tests/test_gui.py::test_gui_progress_is_logged_live_and_closed_on_completion tests/test_gui.py::test_close_during_active_batch_cancels_and_waits; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; .\.venv\Scripts\python.exe -m pytest -q
```

Result: focused `32 passed, 3 warnings`; full suite `91 passed, 14 warnings`.

## Files changed

- `config.json`
- `src/artwork_restorer/{models,config,scanner,cli,gui}.py`
- `tests/test_{models,config,processor,scanner,cli,gui}.py`
- `.superpowers/sdd/final-review-fix-report.md`

## Self-review

- Collision behavior is intentionally explicit rejection for SKIP/OVERWRITE, avoiding silent loss when two sources flatten to one name.
- Logger writes remain live because `SessionLogger._write` flushes every JSONL record.
- Close timeout does not force-quit or destroy a running `QThread`; the close is ignored if cleanup does not finish within 10 seconds.
- Exclusion uses resolved path ancestry and works whether output is nested or separate.
- Validation preserves the established non-strict 0–100 adjustment range while applying stricter strict-mode maxima.

## Warnings / concerns

- Pillow emits existing `mode`-parameter deprecation warnings (removal scheduled for Pillow 13); unrelated to these fixes.
- Qt emits an environment font-directory warning in some focused runs; tests remain functional offscreen.
- GUI close may wait up to 10 seconds for a currently executing atomic file operation; this is deliberate to avoid unsafe `QThread` destruction.

## Second final-review GUI lifecycle/state wave

### Root causes and RED/GREEN evidence

1. **Deleted worker/thread wrappers remained referenced** — `MainWindow` assigned each pair but never cleared it when `QThread.finished` fired, so later close handling could call methods on a C++ object already deleted by `deleteLater`.
   - RED: `test_completed_real_thread_clears_references_before_window_close` failed because `_track_worker_thread` did not exist; the window retained the pair.
   - GREEN: tracked pairs now install a `finished` callback, clear only when both identities still match, handle already-finished/deleted wrappers, and `closeEvent` catches deleted-wrapper `RuntimeError`. A real QThread finishes, deferred cleanup is processed, and the window closes without error. A separate stale-pair test proves an old completion cannot clear a newer job.
2. **Output changes left stale discovery/approval** — output text changes only refreshed button state and `_choose_output` did not rescan.
   - RED: choosing a nested output left its restored PNG in `discovered_files` and retained approved state.
   - GREEN: output changes rescan the current input with `excluded_subtree`, repopulate representatives, and invalidate approval. The regression starts with recursive discovery containing the nested restored file and proves it is removed after output selection.
3. **Editable folder fields bypassed state transitions** — users could type paths without chooser/drop discovery logic.
   - RED: both `QLineEdit` controls reported editable and accepted keyboard mutation.
   - GREEN: both fields are read-only while `setText` remains usable by chooser/drop/tests. Input chooser and folder drop tests prove discovery refresh and approval invalidation.

### Commands and results

Focused RED:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_gui.py::test_completed_real_thread_clears_references_before_window_close tests/test_gui.py::test_output_choice_rescans_and_excludes_nested_outputs tests/test_gui.py::test_folder_line_edits_are_read_only_but_programmatic_updates_work tests/test_gui.py::test_input_choice_refreshes_discovery_and_invalidates_approval
```

Result: `3 failed, 1 passed` for the three missing behaviors.

Initial focused aggregate after implementation:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_gui.py tests/test_workers.py tests/test_scanner.py
```

Result: `38 passed, 2 teardown errors`; the new stale-completion test intentionally installed non-Qt sentinels but failed to reset them before pytest-qt closed the fixture. This was test isolation, not production behavior; the test now restores the window references.

Focused GREEN (same aggregate command): `39 passed`.

Full fresh verification:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q
```

Result: `97 passed, 14 warnings`.

### Files changed

- `src/artwork_restorer/gui.py`
- `tests/test_gui.py`
- `.superpowers/sdd/final-review-fix-report.md`

### Self-review and warnings

- Completion cleanup uses pair identity checks, so an old thread cannot erase a newly started worker/thread pair.
- Close handling never force-quits a worker and tolerates underlying Qt object deletion.
- Output `textChanged` is safe for programmatic helpers and is now the single rescan path used by output selection.
- Existing warnings remain Pillow `mode` deprecations only; no new warnings were introduced.

## Final run-defining control lock

### Root cause and RED/GREEN evidence

`_apply_state` previously managed only action buttons. During `PREFLIGHT_RUNNING` and `BATCH_RUNNING`, folder selectors, presets, representative selection, and processing controls remained interactive; drag/drop also bypassed widget enablement entirely.

- RED command:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_gui.py::test_run_defining_controls_lock_during_preflight_and_batch
```

Result: `1 failed`; `_run_defining_controls` was absent and controls were not centrally locked.

- GREEN: the central control tuple now includes input/output fields and browse buttons, preset selector/actions, representative, recursion/structure, background/solid/tolerance, strict, every cleanup slider, upscale, suffix, and overwrite. `_apply_state` disables the tuple in both running states and restores it otherwise. Drag-enter/drop explicitly ignore folder mutation while running. Cancel remains enabled only in `BATCH_RUNNING`; Open Output continues to use the read-only output path.

Focused GUI verification:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_gui.py
```

Result: `24 passed`.

The first full run produced `1 failed, 97 passed`: the tiny real-thread lifecycle test emitted `finished` before its `waitSignal` subscription. The regression was made timing-safe by polling the observable cleared-reference outcome while Qt processes deferred events.

Final fresh focused + full verification:

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests/test_gui.py; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; .\.venv\Scripts\python.exe -m pytest -q
```

Result: focused `24 passed`; full `98 passed, 14 warnings`.

### Files changed and concerns

- `src/artwork_restorer/gui.py`
- `tests/test_gui.py`
- `.superpowers/sdd/final-review-fix-report.md`
- Warnings are the existing Pillow `mode` deprecations only.
