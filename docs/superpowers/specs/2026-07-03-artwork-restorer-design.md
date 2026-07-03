# ArtworkRestorer Design

## Goal

Build a Windows desktop application that converts folders of production artwork, shirt mockups, screenshots, and low-quality source images into transparent PNG files while preserving original artwork pixels wherever possible. The application is a deterministic restoration utility, not a generative image tool: it must not redraw lettering, replace fonts, invent details, vectorize artwork, or reinterpret unclear content.

This implementation replaces the existing browser prototype and targets the `paulfjjohnson/ArtworkRestorer` repository.

## Product Principles

- Treat every input as production artwork.
- Never modify source files.
- Keep Strict Artwork Preservation enabled by default.
- Prefer incomplete background removal over destructive artwork removal.
- Apply approved settings consistently across a batch.
- Report uncertainty rather than guessing.
- Continue after per-file errors and make every outcome auditable.

## User Workflow

1. The user selects input and output folders.
2. The application discovers PNG, JPG, JPEG, and WEBP files, optionally recursively.
3. The user configures background removal, cleanup, upscale, naming, overwrite, and folder-structure options.
4. The user selects one representative image and generates a side-by-side preflight preview.
5. The user adjusts settings and approves that sample.
6. The application locks the approved settings and enables batch processing.
7. A background worker processes the batch while showing the current filename, progress, elapsed time, estimated remaining time, and live log.
8. Per-file errors do not stop the batch. Suspicious results are flagged for review.
9. The completion summary reports succeeded, failed, skipped, cancelled, and flagged files and offers to open the output folder.

Changing a processing setting after approval invalidates the approval and requires a new preflight.

## Architecture

The application uses Python 3.11+ and PySide6. Processing is split into focused modules with explicit interfaces so the engine can be tested independently and reused by a future CLI.

- `src/main.py`: application entry point, Qt initialization, and top-level error handling.
- `src/gui.py`: main window, controls, preview, progress, and log presentation.
- `src/models.py`: typed immutable processing settings, file jobs, results, and summaries.
- `src/scanner.py`: supported-file discovery, relative-path calculation, and output planning.
- `src/background.py`: `rembg` mask generation plus deterministic white/solid-background removal.
- `src/enhance.py`: alpha-edge cleanup, halo cleanup, artifact reduction, denoising, contrast, sharpening, and non-generative interpolation.
- `src/processor.py`: single-image pipeline, output encoding, review heuristics, and batch orchestration.
- `src/workers.py`: Qt worker objects and signals for preflight, batch progress, cancellation, and completion.
- `src/logger.py`: session logging and structured per-file outcome records.
- `src/config.py`: validated configuration loading, migration-safe defaults, and atomic saving.
- `src/cli.py`: optional command-line entry point that uses the same scanner and processor.

The GUI creates validated `ProcessingSettings`, requests preflight processing, and sends the approved immutable settings to the batch worker. Processing modules do not import GUI modules.

## Processing Pipeline

For each input, the processor:

1. Opens the file read-only and normalizes orientation.
2. Converts it to an internal RGBA representation without changing visible RGB data.
3. Generates an alpha mask using the selected background mode.
4. Cleans and feathers only the alpha boundary by default.
5. Applies enabled conservative image cleanup.
6. Applies optional 2x or 4x upscaling.
7. Calculates review heuristics.
8. Writes a transparent PNG atomically to a temporary file and renames it only after successful encoding.
9. Records timing, settings, dimensions, output path, warnings, and outcome.

### Background Modes

- **Automatic subject mask:** uses `rembg` to estimate transparency. Its output supplies the alpha mask; the original RGB pixels supply retained artwork color.
- **White background:** uses edge-connected color distance and alpha cleanup to remove near-white backgrounds without deleting enclosed white artwork.
- **Solid color:** samples or accepts a chosen color and removes edge-connected regions within an adjustable tolerance.
- **Keep existing transparency:** preserves the input alpha channel and applies only requested cleanup.

Automatic masking is optional at runtime. If `rembg` or its model is unavailable, the deterministic modes remain usable and the GUI displays an actionable explanation.

### Strict Artwork Preservation

Strict mode is enabled by default. It permits background masking, conservative alpha-edge cleanup, mild compression-artifact reduction, light sharpening, and OpenCV interpolation. It clamps allowed values to safe ranges and disables strong denoising, strong contrast, aggressive sharpening, and Real-ESRGAN.

The processor enforces strict-mode limits independently of the GUI so configuration files and CLI usage cannot bypass them accidentally.

### Upscaling

- None, 2x, and 4x are supported.
- Strict mode uses OpenCV Lanczos interpolation for RGB and a suitable alpha interpolation path.
- Real-ESRGAN is optional, disabled in strict mode, and labeled as less conservative because learned upscaling can synthesize detail.
- Missing Real-ESRGAN dependencies never prevent the application from starting.

## Review Heuristics

The application flags output for review rather than rejecting it when one or more conservative heuristics fire:

- unusually high foreground removal;
- almost no transparency added when removal was requested;
- retained foreground occupies only a tiny region;
- the retained subject touches many image borders unexpectedly;
- output dimensions or alpha extrema are inconsistent with the requested operation.

Flags are warnings, not claims of correctness. They appear in the live log, completion summary, and `processing.log`.

## Output Rules

- The default filename is `<stem>_restored.png`.
- Folder structure is optionally preserved and defaults to enabled for recursive batches.
- Existing outputs default to **skip**. Other explicit policies are **overwrite** and **append number**.
- Writes are atomic. A failed process cannot leave a partial file with the final output name.
- Source paths are never used as output paths, even when folders overlap.
- A session `processing.log` is written under the selected output folder and includes session settings plus one record per file.

## GUI Design

The main PySide6 window uses a dark production-tool appearance with restrained gold accents and accessible contrast.

### Left Panel

- Input and output folder selectors with drag-and-drop support.
- Recursive discovery and preserve-structure controls.
- Representative-file selector.
- Background mode and mode-specific controls.
- Strict Artwork Preservation checkbox.
- Conservative sliders for sharpening, alpha-edge cleanup, halo removal, artifact reduction, noise reduction, and contrast.
- Upscale selection.
- Naming and overwrite controls.
- Preset save, load, and delete actions.

### Right Panel

- Original and result preflight views on a checkerboard background.
- Side-by-side and draggable split comparison modes.
- Zoom, fit, dimensions, file type, and source/output size metadata.
- Preflight, Approve Settings, Start, Cancel, and Open Output Folder actions.
- Progress bar, current filename, elapsed time, estimated remaining time, outcome counts, and filterable log.

Start remains disabled until a successful preflight has been approved. Cancel becomes active only during processing and takes effect after the current file reaches a safe stopping point.

## Concurrency and Cancellation

Preflight and batch work run outside the GUI thread using Qt worker objects. Workers communicate only through signals carrying immutable progress/result data. The processor checks a thread-safe cancellation token between major stages and files. The GUI remains responsive, and cancellation cannot interrupt an atomic output rename.

Only one batch runs at a time. Initial processing is sequential because model inference and large images can consume substantial memory; the module boundaries allow measured concurrency to be added later if benchmarks justify it.

## Configuration and Presets

`config.json` stores safe defaults for sharpening, artifact reduction, upscale, strict mode, suffix, overwrite behavior, background mode, recursion, and folder preservation. Invalid or missing fields fall back individually to documented defaults rather than invalidating the entire file. Saves use atomic replacement.

User presets contain processing settings but never machine-specific input/output paths. Built-in `Strict Production` and `Gentle Cleanup` presets cannot be overwritten.

## Error Handling and Logging

- Unsupported or unreadable files produce per-file failures with readable messages.
- Processing exceptions include filename, elapsed time, exception class, and details in the log.
- The batch continues after individual failures.
- Configuration errors generate warnings and safe fallback values.
- Model availability is detected lazily so optional integrations do not break startup.
- Top-level GUI errors are logged and shown without exposing an unusable stack trace to the user.

## Testing Strategy

Automated tests use generated fixtures and mocked model inference; they never require production artwork or network downloads.

- Scanner tests cover extensions, recursion, relative paths, naming, collisions, and source/output separation.
- Configuration tests cover defaults, partial invalid data, strict constraints, presets, and atomic saves.
- Background tests cover deterministic masks and preservation of enclosed artwork-colored regions.
- Enhancement tests verify alpha operations, RGB preservation, strict-mode clamps, dimensions, and deterministic interpolation.
- Processor tests cover ordering, atomic output, metadata, review flags, failures, skips, overwrites, and append-number behavior.
- Batch tests cover continuation, cancellation, progress counts, ETA inputs, summaries, and logging.
- GUI tests cover approval invalidation, action states, settings binding, worker signals, and completion summaries without downloading models.
- CLI tests cover argument validation, exit codes, and shared processing behavior.
- Packaging checks verify imports and PyInstaller configuration on supported Windows environments.

Manual acceptance testing uses representative user-owned artwork to compare original retained pixels, inspect alpha edges at high zoom, cancel a batch, test missing optional models, and open a packaged build on Windows.

## Packaging and Documentation

Deliverables include complete source, `config.json`, pinned core requirements, optional Real-ESRGAN requirements, PyInstaller specification, Windows build instructions, usage documentation, troubleshooting guidance, and test commands. Large inference models are not committed to Git; the README explains first-use model behavior and offline placement.

## Included First-Release Enhancements

- One-image preflight approval before every batch.
- Drag-and-drop folder selection.
- Saved processing presets.
- Low-confidence review flags and completion report.
- Checkerboard before/after preview with zoom and split comparison.
- File metadata and source/output dimensions.
- Optional CLI backed by the same processing engine.

## Deferred Enhancements

Plugin loading, Photoshop integration, watch folders, ICC-aware conversion, CMYK soft proofing, GPU configuration UI, print-readiness analysis, automatic DPI recommendations, and parallel batch processing are deferred. Each requires separate validation to avoid weakening preservation guarantees or release reliability.

## Acceptance Criteria

- The packaged application starts on supported Windows systems without optional Real-ESRGAN dependencies.
- Supported folders can be scanned, previewed, approved, processed, cancelled, and resumed as a new run.
- Every successful output is a valid transparent PNG with deterministic naming and atomic writing.
- Strict mode is the default and is enforced in the processing engine.
- Retained original RGB values are unchanged unless the user explicitly enables a color-affecting cleanup control or upscaling.
- Errors do not terminate the remaining batch.
- Every file receives a logged outcome and suspicious results are visibly flagged.
- The GUI remains responsive during preflight and batch processing.
- Automated tests pass without model downloads.

