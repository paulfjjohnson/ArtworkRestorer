# ArtworkRestorer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a production-safe PySide6 Windows desktop application that preflights and batch-processes artwork into transparent PNG files without generative reconstruction.

**Architecture:** A GUI-independent processing engine scans folders, validates immutable settings, generates conservative alpha masks, applies deterministic cleanup, and writes outputs atomically. PySide6 worker objects run preflight and batch jobs outside the GUI thread, while the main window owns approval state, previews, progress, and user interaction. The same engine is exposed through an optional CLI.

**Tech Stack:** Python 3.11+, PySide6, OpenCV, Pillow, NumPy, rembg, onnxruntime, pytest, pytest-qt, PyInstaller; optional Real-ESRGAN.

## Global Constraints

- Supported inputs are PNG, JPG, JPEG, and WEBP; successful outputs are transparent PNG files.
- Strict Artwork Preservation defaults to enabled and is enforced by the engine, not only the GUI.
- The application must never redraw, vectorize, reinterpret, replace lettering, invent objects, or silently alter colors.
- Source files are read-only; output writes are atomic; existing outputs default to skip.
- An approved representative-image preflight is required before GUI batch processing.
- Per-file failures do not stop a batch; every file receives a logged outcome.
- Core tests must run without network access, model downloads, or production artwork.

## File Map

- `src/artwork_restorer/main.py`: application entry point.
- `src/artwork_restorer/models.py`: enums and immutable settings/result records.
- `src/artwork_restorer/config.py`: config and preset persistence.
- `src/artwork_restorer/scanner.py`: discovery and output planning.
- `src/artwork_restorer/background.py`: alpha-mask providers.
- `src/artwork_restorer/enhance.py`: deterministic cleanup and resizing.
- `src/artwork_restorer/processor.py`: single-file pipeline and review heuristics.
- `src/artwork_restorer/batch.py`: sequential orchestration, cancellation, progress, and summaries.
- `src/artwork_restorer/logging_utils.py`: text session log.
- `src/artwork_restorer/workers.py`: Qt worker objects and signals.
- `src/artwork_restorer/gui.py`: main window and widgets.
- `src/artwork_restorer/cli.py`: command-line entry point.
- `tests/`: generated-fixture unit, integration, CLI, and GUI tests.
- `config.json`: documented safe defaults.
- `ArtworkRestorer.spec`: PyInstaller configuration.

---

### Task 1: Replace the Prototype and Establish Domain Models

**Files:**
- Delete: `app/`, `static/`, `tests/test_api.py`, `tests/test_image_tools.py`
- Create: `src/artwork_restorer/__init__.py`
- Create: `src/artwork_restorer/models.py`
- Create: `tests/conftest.py`
- Create: `tests/test_models.py`
- Modify: `.gitignore`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: no application interfaces.
- Produces: `BackgroundMode`, `UpscaleMode`, `OverwritePolicy`, `Outcome`, `ProcessingSettings.strict_safe()`, `FileJob`, `ProcessingResult`, `BatchSummary`.

- [ ] **Step 1: Remove the obsolete FastAPI/browser implementation with `apply_patch` and create the package marker**

```python
# src/artwork_restorer/__init__.py
"""ArtworkRestorer production-artwork preservation toolkit."""

__version__ = "1.0.0"
```

- [ ] **Step 2: Write failing model tests**

```python
# tests/test_models.py
from artwork_restorer.models import ProcessingSettings, UpscaleMode


def test_strict_settings_clamp_color_affecting_controls():
    settings = ProcessingSettings(
        strict=True, sharpen=90, denoise=80, contrast=30,
        artifact_reduction=70, upscale=UpscaleMode.REALESRGAN_2X,
    ).strict_safe()
    assert settings.sharpen == 20
    assert settings.denoise == 15
    assert settings.contrast == 10
    assert settings.artifact_reduction == 30
    assert settings.upscale == UpscaleMode.LANCZOS_2X


def test_non_strict_settings_are_not_clamped():
    settings = ProcessingSettings(strict=False, sharpen=70)
    assert settings.strict_safe().sharpen == 70
```

- [ ] **Step 3: Run the tests and confirm the missing package failure**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_models.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'artwork_restorer'`.

- [ ] **Step 4: Implement the complete domain model**

```python
# src/artwork_restorer/models.py
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path


class BackgroundMode(StrEnum):
    AUTOMATIC = "automatic"
    WHITE = "white"
    SOLID = "solid"
    EXISTING_ALPHA = "existing_alpha"


class UpscaleMode(StrEnum):
    NONE = "none"
    LANCZOS_2X = "lanczos_2x"
    LANCZOS_4X = "lanczos_4x"
    REALESRGAN_2X = "realesrgan_2x"
    REALESRGAN_4X = "realesrgan_4x"


class OverwritePolicy(StrEnum):
    SKIP = "skip"
    OVERWRITE = "overwrite"
    APPEND_NUMBER = "append_number"


class Outcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ProcessingSettings:
    background_mode: BackgroundMode = BackgroundMode.AUTOMATIC
    strict: bool = True
    edge_cleanup: int = 10
    halo_removal: int = 5
    artifact_reduction: int = 10
    denoise: int = 0
    sharpen: int = 10
    contrast: int = 0
    solid_color: tuple[int, int, int] = (255, 255, 255)
    color_tolerance: int = 24
    upscale: UpscaleMode = UpscaleMode.NONE
    suffix: str = "_restored"
    overwrite: OverwritePolicy = OverwritePolicy.SKIP
    recursive: bool = False
    preserve_structure: bool = True

    def strict_safe(self) -> "ProcessingSettings":
        if not self.strict:
            return self
        upscale = self.upscale
        if upscale == UpscaleMode.REALESRGAN_2X:
            upscale = UpscaleMode.LANCZOS_2X
        elif upscale == UpscaleMode.REALESRGAN_4X:
            upscale = UpscaleMode.LANCZOS_4X
        return replace(
            self,
            edge_cleanup=min(max(self.edge_cleanup, 0), 25),
            halo_removal=min(max(self.halo_removal, 0), 20),
            artifact_reduction=min(max(self.artifact_reduction, 0), 30),
            denoise=min(max(self.denoise, 0), 15),
            sharpen=min(max(self.sharpen, 0), 20),
            contrast=min(max(self.contrast, -10), 10),
            upscale=upscale,
        )


@dataclass(frozen=True, slots=True)
class FileJob:
    source: Path
    destination: Path
    relative_path: Path


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    job: FileJob
    outcome: Outcome
    elapsed_seconds: float
    warnings: tuple[str, ...] = ()
    error: str | None = None
    source_size: tuple[int, int] | None = None
    output_size: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class BatchSummary:
    results: tuple[ProcessingResult, ...] = field(default_factory=tuple)

    def count(self, outcome: Outcome) -> int:
        return sum(result.outcome == outcome for result in self.results)

    @property
    def flagged(self) -> int:
        return sum(bool(result.warnings) for result in self.results)
```

- [ ] **Step 5: Configure imports, dependencies, and generated-file exclusions**

```text
# requirements.txt
PySide6>=6.7,<7
opencv-python>=4.10,<5
pillow>=11,<12
numpy>=2,<3
rembg>=2.0.60,<3
onnxruntime>=1.20,<2
tqdm>=4.67,<5
pytest>=8,<9
pytest-qt>=4.4,<5
pyinstaller>=6,<7
```

Add `__pycache__/`, `.pytest_cache/`, `.venv/`, `build/`, `dist/`, `*.spec.bak`, `logs/`, `output/`, and downloaded `models/` contents to `.gitignore`. Add `pythonpath = ["src"]` under `[tool.pytest.ini_options]` in a new `pyproject.toml`.

- [ ] **Step 6: Run model tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_models.py -v`

Expected: 2 passed.

- [ ] **Step 7: Commit**

```powershell
git add -A app static tests/test_api.py tests/test_image_tools.py src tests/conftest.py tests/test_models.py .gitignore requirements.txt pyproject.toml
git commit -m "feat: establish ArtworkRestorer domain model"
```

---

### Task 2: Configuration, Presets, File Discovery, and Output Planning

**Files:**
- Create: `src/artwork_restorer/config.py`
- Create: `src/artwork_restorer/scanner.py`
- Create: `tests/test_config.py`
- Create: `tests/test_scanner.py`
- Create: `config.json`

**Interfaces:**
- Consumes: `ProcessingSettings`, `FileJob`, `OverwritePolicy`.
- Produces: `load_config(path)`, `save_config(path, settings)`, `PresetStore`, `discover_images(root, recursive)`, `plan_jobs(input_root, output_root, files, settings)`.

- [ ] **Step 1: Write failing configuration tests**

```python
def test_invalid_config_fields_fall_back_individually(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"strict": false, "sharpen": "bad", "suffix": "_clean"}')
    loaded = load_config(path)
    assert loaded.strict is False
    assert loaded.sharpen == 10
    assert loaded.suffix == "_clean"


def test_save_config_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    save_config(path, ProcessingSettings())
    assert path.exists()
    assert not path.with_suffix(".json.tmp").exists()
```

- [ ] **Step 2: Write failing scanner tests**

```python
def test_discovery_is_sorted_and_filters_extensions(tmp_path):
    (tmp_path / "b.webp").write_bytes(b"x")
    (tmp_path / "a.PNG").write_bytes(b"x")
    (tmp_path / "ignore.gif").write_bytes(b"x")
    assert [p.name for p in discover_images(tmp_path, False)] == ["a.PNG", "b.webp"]


def test_recursive_job_preserves_structure(tmp_path):
    source = tmp_path / "in" / "team" / "shirt.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"x")
    settings = ProcessingSettings(recursive=True, preserve_structure=True)
    jobs = plan_jobs(tmp_path / "in", tmp_path / "out", [source], settings)
    assert jobs[0].destination == tmp_path / "out" / "team" / "shirt_restored.png"
```

- [ ] **Step 3: Run focused tests and verify missing functions**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_config.py tests/test_scanner.py -v`

Expected: collection errors for missing modules.

- [ ] **Step 4: Implement validated configuration and built-in presets**

Implement enum-aware JSON conversion, per-field fallback, integer clamping through `strict_safe()`, and atomic `Path.replace()`. `PresetStore` must keep `Strict Production` and `Gentle Cleanup` read-only and save user presets without input/output paths.

```python
def save_config(path: Path, settings: ProcessingSettings) -> None:
    payload = settings_to_dict(settings)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)
```

- [ ] **Step 5: Implement discovery and collision-safe output planning**

```python
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def discover_images(root: Path, recursive: bool) -> list[Path]:
    iterator = root.rglob("*") if recursive else root.iterdir()
    return sorted(
        (path for path in iterator if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS),
        key=lambda path: str(path).casefold(),
    )
```

`plan_jobs()` must reject identical resolved source/destination paths, honor preserved subfolders, and implement append-number as `_restored_2.png`, `_restored_3.png`, and so on.

- [ ] **Step 6: Add safe defaults to `config.json` and run tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_config.py tests/test_scanner.py -v`

Expected: all tests pass.

- [ ] **Step 7: Commit**

```powershell
git add src/artwork_restorer/config.py src/artwork_restorer/scanner.py tests/test_config.py tests/test_scanner.py config.json
git commit -m "feat: add safe configuration and batch planning"
```

---

### Task 3: Conservative Background Masking

**Files:**
- Create: `src/artwork_restorer/background.py`
- Create: `tests/test_background.py`

**Interfaces:**
- Consumes: RGBA `numpy.ndarray`, `BackgroundMode`, solid RGB color, tolerance.
- Produces: `create_alpha_mask(rgba, settings, automatic_remove=None) -> np.ndarray` with `uint8` alpha values.

- [ ] **Step 1: Write generated-image mask tests**

```python
def test_white_mode_keeps_enclosed_white_artwork():
    rgba = np.zeros((9, 9, 4), dtype=np.uint8)
    rgba[:] = (255, 255, 255, 255)
    rgba[2:7, 2:7, :3] = (0, 0, 0)
    rgba[4, 4, :3] = (255, 255, 255)
    mask = create_alpha_mask(rgba, ProcessingSettings(background_mode=BackgroundMode.WHITE))
    assert mask[0, 0] == 0
    assert mask[4, 4] == 255


def test_automatic_mode_uses_returned_alpha_but_not_returned_rgb():
    rgba = np.full((4, 4, 4), (10, 20, 30, 255), dtype=np.uint8)
    def fake_remove(_: bytes) -> bytes:
        image = Image.new("RGBA", (4, 4), (250, 0, 0, 123))
        stream = BytesIO(); image.save(stream, "PNG"); return stream.getvalue()
    mask = create_alpha_mask(rgba, ProcessingSettings(), fake_remove)
    assert np.all(mask == 123)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_background.py -v`

Expected: FAIL because `background.py` does not exist.

- [ ] **Step 3: Implement edge-connected deterministic removal**

Use color distance to create candidate background pixels, seed flood fill only from image borders, and remove only candidate regions connected to those borders. Existing-alpha mode returns the input alpha unchanged.

```python
def _edge_connected(candidate: np.ndarray) -> np.ndarray:
    count, labels = cv2.connectedComponents(candidate.astype(np.uint8), connectivity=8)
    border_labels = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    return np.isin(labels, border_labels[border_labels != 0])
```

- [ ] **Step 4: Implement lazy automatic masking**

Import `rembg.remove` only inside the automatic-mode path. Serialize the source RGBA to PNG, run the injectable callable, decode only its alpha channel, validate matching dimensions, and raise `BackgroundModelUnavailable` with an actionable message on import/model failures.

- [ ] **Step 5: Run tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_background.py -v`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add src/artwork_restorer/background.py tests/test_background.py
git commit -m "feat: add conservative background masks"
```

---

### Task 4: Alpha Cleanup, Deterministic Enhancement, and Upscaling

**Files:**
- Create: `src/artwork_restorer/enhance.py`
- Create: `tests/test_enhance.py`

**Interfaces:**
- Consumes: RGBA array and validated `ProcessingSettings`.
- Produces: `clean_alpha(alpha, edge_cleanup, halo_removal)`, `enhance_rgba(rgba, settings)`, `upscale_rgba(rgba, mode, realesrgan=None)`.

- [ ] **Step 1: Write preservation and resize tests**

```python
def test_alpha_only_cleanup_does_not_change_rgb():
    rgba = generated_rgba_fixture()
    output = clean_and_enhance(rgba, ProcessingSettings(edge_cleanup=15))
    assert np.array_equal(output[:, :, :3], rgba[:, :, :3])


def test_lanczos_2x_doubles_dimensions():
    rgba = np.zeros((10, 20, 4), dtype=np.uint8)
    output = upscale_rgba(rgba, UpscaleMode.LANCZOS_2X)
    assert output.shape == (20, 40, 4)


def test_realesrgan_requires_explicit_injected_engine():
    with pytest.raises(UpscalerUnavailable):
        upscale_rgba(np.zeros((2, 2, 4), dtype=np.uint8), UpscaleMode.REALESRGAN_2X)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_enhance.py -v`

Expected: FAIL because enhancement functions are missing.

- [ ] **Step 3: Implement alpha cleanup and deterministic controls**

Map 0–100 UI values into bounded kernel sizes/strengths. Apply morphology and a small Gaussian edge feather to alpha. Apply color operations only when their controls are nonzero. Use bilateral filtering for mild denoise/artifact reduction, unsharp masking for sharpening, and a centered linear contrast transform.

```python
def _unsharp(rgb: np.ndarray, amount: float) -> np.ndarray:
    blurred = cv2.GaussianBlur(rgb, (0, 0), 1.0)
    return np.clip(cv2.addWeighted(rgb, 1.0 + amount, blurred, -amount, 0), 0, 255).astype(np.uint8)
```

- [ ] **Step 4: Implement channel-safe upscaling**

Resize RGB with `cv2.INTER_LANCZOS4` and alpha separately with `cv2.INTER_LINEAR`, then merge. Learned modes require an explicit adapter and validate returned dimensions and RGBA dtype.

- [ ] **Step 5: Run tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_enhance.py -v`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add src/artwork_restorer/enhance.py tests/test_enhance.py
git commit -m "feat: add deterministic artwork cleanup"
```

---

### Task 5: Single-File Processing, Atomic Output, and Review Flags

**Files:**
- Create: `src/artwork_restorer/processor.py`
- Create: `tests/test_processor.py`

**Interfaces:**
- Consumes: `FileJob`, `ProcessingSettings`, optional mask/upscale adapters.
- Produces: `process_file(job, settings, automatic_remove=None, realesrgan=None) -> ProcessingResult`, `render_preview(source, settings, ...) -> PreviewResult`.

- [ ] **Step 1: Write end-to-end processor tests**

```python
def test_process_file_writes_rgba_png_atomically(tmp_path):
    source = write_rgb_image(tmp_path / "source.jpg", size=(16, 12))
    destination = tmp_path / "out" / "source_restored.png"
    job = FileJob(source, destination, Path("source.jpg"))
    result = process_file(job, ProcessingSettings(background_mode=BackgroundMode.WHITE))
    output = Image.open(destination)
    assert result.outcome == Outcome.SUCCESS
    assert output.mode == "RGBA"
    assert output.size == (16, 12)
    assert not destination.with_suffix(".png.tmp").exists()


def test_failed_encode_does_not_replace_existing_output(tmp_path, monkeypatch):
    destination = tmp_path / "restored.png"
    destination.write_bytes(b"original")
    monkeypatch.setattr("artwork_restorer.processor._save_png", Mock(side_effect=OSError("disk full")))
    result = process_file(make_job(tmp_path, destination), overwrite_settings())
    assert result.outcome == Outcome.FAILED
    assert destination.read_bytes() == b"original"
```

- [ ] **Step 2: Write review-heuristic tests**

Assert warnings for masks retaining under 1% foreground, removing over 98% of an opaque source, and adding under 0.1% transparency when removal was requested.

- [ ] **Step 3: Run tests and verify failure**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_processor.py -v`

Expected: FAIL because `processor.py` does not exist.

- [ ] **Step 4: Implement image loading and preview rendering**

Use `ImageOps.exif_transpose`, convert to RGBA, preserve a copy of the source RGB, generate/clean alpha, apply explicitly requested color cleanup and upscale, and return preview bytes plus dimensions and warnings without writing a file.

- [ ] **Step 5: Implement overwrite decisions and atomic PNG writing**

```python
def _atomic_save_png(image: Image.Image, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        image.save(temporary, format="PNG", optimize=True)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
```

Return `SKIPPED` before loading the source when policy is skip and destination exists. Catch per-file exceptions into `FAILED` results with exception class and message.

- [ ] **Step 6: Run processor tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_processor.py -v`

Expected: all tests pass.

- [ ] **Step 7: Commit**

```powershell
git add src/artwork_restorer/processor.py tests/test_processor.py
git commit -m "feat: add atomic restoration pipeline"
```

---

### Task 6: Batch Orchestration, Cancellation, ETA, and Logging

**Files:**
- Create: `src/artwork_restorer/batch.py`
- Create: `src/artwork_restorer/logging_utils.py`
- Create: `tests/test_batch.py`
- Create: `tests/test_logging_utils.py`

**Interfaces:**
- Consumes: list of `FileJob`, `ProcessingSettings`, processor callable.
- Produces: `CancellationToken`, `ProgressUpdate`, `run_batch(...) -> BatchSummary`, `SessionLogger`.

- [ ] **Step 1: Write continuation and cancellation tests**

```python
def test_batch_continues_after_failure():
    outcomes = iter((Outcome.FAILED, Outcome.SUCCESS))
    summary = run_batch(two_jobs(), ProcessingSettings(), processor=fake_processor(outcomes))
    assert summary.count(Outcome.FAILED) == 1
    assert summary.count(Outcome.SUCCESS) == 1


def test_cancel_stops_before_next_file():
    token = CancellationToken()
    def processor(job, settings):
        token.cancel()
        return successful(job)
    summary = run_batch(two_jobs(), ProcessingSettings(), processor=processor, cancellation=token)
    assert len(summary.results) == 2
    assert summary.results[1].outcome == Outcome.CANCELLED
```

- [ ] **Step 2: Write progress and log tests**

Verify monotonic completed counts, nonnegative ETA after the first completion, settings header, one parseable outcome line per file, warning inclusion, and error inclusion.

- [ ] **Step 3: Run tests and verify failure**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_batch.py tests/test_logging_utils.py -v`

Expected: collection errors for missing modules.

- [ ] **Step 4: Implement cancellation and batch iteration**

```python
class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()
    def cancel(self) -> None:
        self._event.set()
    @property
    def cancelled(self) -> bool:
        return self._event.is_set()
```

Emit `ProgressUpdate(current, total, filename, elapsed_seconds, eta_seconds, result)` after each file. Mark all unstarted jobs cancelled when cancellation is observed, so summary totals remain stable.

- [ ] **Step 5: Implement append-only session logging**

Create output folders as needed, write UTF-8 `processing.log`, record ISO timestamps and sanitized one-line error text, and flush after every file so a crash cannot erase prior outcomes.

- [ ] **Step 6: Run tests**

Run: `\.venv\Scripts\python.exe -m pytest tests/test_batch.py tests/test_logging_utils.py -v`

Expected: all tests pass.

- [ ] **Step 7: Commit**

```powershell
git add src/artwork_restorer/batch.py src/artwork_restorer/logging_utils.py tests/test_batch.py tests/test_logging_utils.py
git commit -m "feat: add resilient batch processing"
```

---

### Task 7: Qt Workers and Preflight-Aware Main Window

**Files:**
- Create: `src/artwork_restorer/workers.py`
- Create: `src/artwork_restorer/gui.py`
- Create: `src/artwork_restorer/main.py`
- Create: `tests/test_workers.py`
- Create: `tests/test_gui.py`

**Interfaces:**
- Consumes: scanner, config, processor, batch, and model interfaces.
- Produces: `PreviewWorker`, `BatchWorker`, `MainWindow`, `main()`.

- [ ] **Step 1: Write worker signal tests**

```python
def test_preview_worker_emits_result(qtbot, tmp_path):
    worker = PreviewWorker(source_image(tmp_path), ProcessingSettings(), renderer=fake_preview)
    with qtbot.waitSignal(worker.succeeded, timeout=1000) as signal:
        worker.run()
    assert signal.args[0].output_size == (20, 20)


def test_batch_worker_cancel_sets_token():
    worker = BatchWorker([], ProcessingSettings())
    worker.cancel()
    assert worker.cancellation.cancelled
```

- [ ] **Step 2: Write GUI state tests**

```python
def test_start_requires_approved_preflight(qtbot, window):
    window.set_discovered_files([Path("sample.png")])
    assert not window.start_button.isEnabled()
    window.accept_preview(fake_preview_result())
    assert not window.start_button.isEnabled()
    qtbot.mouseClick(window.approve_button, Qt.MouseButton.LeftButton)
    assert window.start_button.isEnabled()


def test_setting_change_invalidates_approval(qtbot, approved_window):
    approved_window.sharpen_slider.setValue(approved_window.sharpen_slider.value() + 1)
    assert not approved_window.start_button.isEnabled()
```

- [ ] **Step 3: Run GUI tests headlessly and verify failure**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest tests/test_workers.py tests/test_gui.py -v`

Expected: collection errors for missing Qt modules.

- [ ] **Step 4: Implement Qt workers**

Use `QObject` workers with `Signal` members for succeeded, failed, progress, and finished. Move each worker to its own `QThread`; never access widgets from worker code. Ensure thread cleanup connects worker finished to `thread.quit`, `worker.deleteLater`, and `thread.deleteLater`.

- [ ] **Step 5: Build the main layout and settings bindings**

Create a `QMainWindow` with a scrollable left settings panel and right preview/progress splitter. Include folder selectors, drag-and-drop, representative-file combo, mode-specific stacked controls, strict checkbox, six sliders, upscale, suffix, overwrite, recursive/structure controls, preset controls, preview panes, zoom/split controls, metadata, progress, timing, outcome labels, log filter, and action buttons.

Every processing control connects to `invalidate_approval()`. Strict mode updates enabled states and clamps displayed values to `ProcessingSettings.strict_safe()`.

- [ ] **Step 6: Implement preflight and batch UI state transitions**

Define explicit states `EMPTY`, `READY_TO_PREFLIGHT`, `PREFLIGHT_RUNNING`, `READY_TO_APPROVE`, `APPROVED`, `BATCH_RUNNING`, and `COMPLETE`. A single `_apply_state()` method controls button availability. Store a fingerprint of approved settings plus representative path; Start checks the fingerprint again before launching.

- [ ] **Step 7: Implement previews and accessible styling**

Convert PNG bytes into `QPixmap`; render transparency over a checkerboard; support fit, 100%, zoom, side-by-side, and split comparison. Put styling in `src/artwork_restorer/styles.qss` using near-black surfaces, `#D8A85F` accents, visible focus outlines, minimum 44px primary controls, and readable disabled states.

- [ ] **Step 8: Run GUI tests**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest tests/test_workers.py tests/test_gui.py -v`

Expected: all tests pass.

- [ ] **Step 9: Commit**

```powershell
git add src/artwork_restorer/workers.py src/artwork_restorer/gui.py src/artwork_restorer/main.py src/artwork_restorer/styles.qss tests/test_workers.py tests/test_gui.py
git commit -m "feat: add preflight-first desktop interface"
```

---

### Task 8: Presets, CLI, Completion Report, and Output Opening

**Files:**
- Create: `src/artwork_restorer/cli.py`
- Create: `tests/test_cli.py`
- Modify: `src/artwork_restorer/gui.py`
- Modify: `tests/test_gui.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Consumes: config, scanner, processor, and batch interfaces.
- Produces: `artwork-restorer` and `artwork-restorer-cli` entry points.

- [ ] **Step 1: Write CLI tests**

```python
def test_cli_requires_explicit_input_and_output(capsys):
    assert cli_main([]) == 2
    assert "--input" in capsys.readouterr().err


def test_cli_returns_nonzero_when_any_file_fails(tmp_path, monkeypatch):
    monkeypatch.setattr("artwork_restorer.cli.run_batch", failing_summary)
    code = cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")])
    assert code == 1
```

- [ ] **Step 2: Write completion-dialog and preset GUI tests**

Verify all five outcome counts, Open Output Folder disabled before a valid output selection, Windows folder opening through `os.startfile`, built-in preset protection, and user-preset round trips.

- [ ] **Step 3: Run focused tests and verify failure**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest tests/test_cli.py tests/test_gui.py -v`

Expected: CLI import failure and missing completion behavior.

- [ ] **Step 4: Implement CLI arguments and exit codes**

Use `argparse` with `--input`, `--output`, `--recursive`, `--background`, `--strict/--no-strict`, `--upscale`, `--overwrite`, `--suffix`, and `--config`. Return 0 for no failures, 1 for any failed file, 2 for invalid usage/configuration, and 130 for cancellation.

- [ ] **Step 5: Finish presets and completion interactions**

Wire save/load/delete actions, confirm destructive preset deletion, display a completion dialog with success/failure/skip/cancel/flag counts, add log filtering, and open the resolved output folder only after verifying it exists.

- [ ] **Step 6: Add console scripts**

```toml
[project.scripts]
artwork-restorer = "artwork_restorer.main:main"
artwork-restorer-cli = "artwork_restorer.cli:entrypoint"
```

- [ ] **Step 7: Run tests**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest tests/test_cli.py tests/test_gui.py -v`

Expected: all tests pass.

- [ ] **Step 8: Commit**

```powershell
git add src/artwork_restorer/cli.py src/artwork_restorer/gui.py tests/test_cli.py tests/test_gui.py pyproject.toml
git commit -m "feat: complete presets CLI and batch reporting"
```

---

### Task 9: Packaging, Documentation, and End-to-End Verification

**Files:**
- Create: `ArtworkRestorer.spec`
- Create: `requirements-realesrgan.txt`
- Create: `tests/test_smoke.py`
- Rewrite: `README.md`
- Modify: `config.json`

**Interfaces:**
- Consumes: completed application.
- Produces: documented development workflow and Windows executable build.

- [ ] **Step 1: Write import/startup smoke tests**

```python
def test_package_imports_without_optional_realesrgan():
    import artwork_restorer.main
    import artwork_restorer.cli


def test_default_config_is_strict():
    settings = load_config(Path("config.json"))
    assert settings.strict is True
    assert settings.overwrite == OverwritePolicy.SKIP
```

- [ ] **Step 2: Run the full suite before packaging**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest -v`

Expected: all tests pass without downloads.

- [ ] **Step 3: Add PyInstaller specification**

Collect PySide6 platform plugins and rembg/onnxruntime data through PyInstaller hooks, include `styles.qss` and `config.json`, exclude development test packages, set application name `ArtworkRestorer`, and build a windowed one-directory distribution for reliable model handling.

- [ ] **Step 4: Rewrite README and optional dependency instructions**

Document Python 3.11 setup, run commands, strict-mode guarantees and limits, preflight workflow, background modes, controls, presets, CLI examples, model first-use/offline placement, Real-ESRGAN caveat, tests, PyInstaller build, troubleshooting, output naming, logs, and the non-generative preservation policy.

Create `requirements-realesrgan.txt` with the optional learned-upscaler dependency isolated from the core installation:

```text
-r requirements.txt
realesrgan>=0.3.0,<0.4
```

- [ ] **Step 5: Build the Windows package**

Run: `\.venv\Scripts\pyinstaller.exe --clean ArtworkRestorer.spec`

Expected: exit code 0 and `dist\ArtworkRestorer\ArtworkRestorer.exe` exists.

- [ ] **Step 6: Smoke-test the packaged executable**

Run: `Start-Process -FilePath '.\dist\ArtworkRestorer\ArtworkRestorer.exe' -WindowStyle Hidden -PassThru`

Expected: process remains alive long enough to create the main window and writes no startup exception to the application log; terminate the smoke-test process afterward.

- [ ] **Step 7: Run final automated verification**

Run: `$env:QT_QPA_PLATFORM='offscreen'; \.venv\Scripts\python.exe -m pytest -v`

Expected: all tests pass.

- [ ] **Step 8: Inspect repository status and commit**

```powershell
git status --short
git add ArtworkRestorer.spec requirements-realesrgan.txt tests/test_smoke.py README.md config.json
git commit -m "docs: package and document ArtworkRestorer"
```

---

## Final Acceptance Checklist

- [ ] Launch the source GUI and confirm no model download occurs before Automatic mode is used.
- [ ] Scan a folder containing PNG, JPG, JPEG, WEBP, an unsupported GIF, and a corrupt supported file.
- [ ] Generate and approve one representative preflight; confirm changing a slider invalidates approval.
- [ ] Process the batch; confirm corrupt-file failure does not stop later files.
- [ ] Inspect outputs at high zoom for valid alpha and retained original RGB in strict alpha-only processing.
- [ ] Confirm skip, overwrite, append-number, recursive, and preserved-structure behaviors.
- [ ] Cancel a batch and verify the current atomic write completes while later files become cancelled.
- [ ] Confirm `processing.log` and the completion summary contain matching counts and warnings.
- [ ] Run the CLI against generated fixtures and verify exit codes.
- [ ] Launch the packaged Windows executable and open its output folder action.
- [ ] Update the Obsidian vault with the repository, architecture, build instructions, verification results, and deferred enhancements.
