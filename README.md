# ArtworkRestorer

ArtworkRestorer is a Windows desktop and command-line batch tool for cleaning supplied artwork while preserving its original pixels whenever possible. It removes backgrounds, cleans alpha edges, offers conservative enhancement controls, and always writes PNG output. It is deliberately non-generative: it does not invent missing artwork or replace foreground RGB during strict alpha-only processing.

## Windows development setup

Python 3.11 (64-bit) is the supported runtime. From PowerShell in the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -v
```

Launch the desktop app with:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m artwork_restorer.main
```

The source tree is configured through `pyproject.toml`; run commands from the repository root.

## Workflow

1. Choose input and output folders and scan. PNG, JPG/JPEG, and WEBP are supported; other formats are ignored. Corrupt supported files are reported as failures without stopping later jobs.
2. Choose a representative image and generate a preflight preview. No batch can start until that preview is approved. Changing an image or processing control invalidates approval.
3. Inspect transparency against the checkerboard, zoom, and compare views, then approve and process.
4. Review the completion summary and `processing.log`, whose per-file results include warnings and match the summary counts.

Automatic background removal uses rembg. White removes edge-connected near-white regions while retaining enclosed white artwork. Solid Color uses the selected RGB value and tolerance. Existing useful alpha is retained. Automatic mode may download its model on first actual use; scanning, startup, and non-Automatic modes do not require a download. For offline work, pre-place the rembg ONNX model in the location described by rembg (normally `%USERPROFILE%\.u2net`) before processing.

Strict mode is enabled by default. It clamps color-affecting controls and learned upscaling to preservation-safe values; alpha cleanup retains original RGB. This protects supplied artwork but cannot reconstruct clipped detail, repair a poor source, or guarantee perfect segmentation. Inspect every representative preflight at high zoom.

Controls cover edge cleanup, halo removal, artifact reduction, denoise, sharpen, contrast, solid-color tolerance, output suffix, recursion, structure preservation, and overwrite policy. Built-in presets are read-only; user presets can be saved and deleted. Skip leaves existing output untouched, Overwrite replaces it atomically, and Append Number chooses a collision-free numbered filename. Recursive runs can preserve the input directory structure. Cancellation permits the current atomic write to finish and cancels later files.

Output is RGBA PNG named `<source-stem><suffix>.png` (default suffix `_restored`). Logs are written as `processing.log` in the output folder. Keep source and output directories separate.

## Command line

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m artwork_restorer.cli --input .\artwork --output .\restored
.\.venv\Scripts\python.exe -m artwork_restorer.cli --input .\artwork --output .\restored --recursive --background white --overwrite append-number
.\.venv\Scripts\python.exe -m artwork_restorer.cli --input .\artwork --output .\restored --config .\config.json --strict --upscale lanczos-2x
```

Use `--help` for all choices. Exit code 0 means no file failed, 1 means at least one file failed, 2 means invalid arguments/configuration, and 130 means cancellation or keyboard interruption.

## Optional Real-ESRGAN

The learned upscaler is intentionally isolated because its Windows/PyTorch dependency chain is large and may require platform-specific compatible wheels:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-realesrgan.txt
```

Real-ESRGAN may download weights on first use and is disabled by strict mode. Install and cache its weights before going offline. The core app and Lanczos 2x do not require it.

## Tests and packaging

Tests run headlessly and must not download inference models:

```powershell
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m pytest -v
```

Build the reliable one-directory Windows distribution with:

```powershell
.\.venv\Scripts\pyinstaller.exe --clean ArtworkRestorer.spec
.\dist\ArtworkRestorer\ArtworkRestorer.exe
```

Keep the entire `dist\ArtworkRestorer` directory together. The specification bundles Qt platform plugins, rembg/onnxruntime runtime data, `styles.qss`, and the strict default `config.json`; inference weights remain external.

## Troubleshooting

- If Qt reports that no platform plugin can initialize, rebuild from a clean Python 3.11 environment and keep the distribution directory intact.
- If Automatic mode fails offline, cache the required rembg model first or use White/Solid Color mode.
- If Real-ESRGAN import or CUDA errors occur, remove the optional dependency and use None or Lanczos 2x; confirm PyTorch and driver compatibility before reinstalling.
- If output is skipped, select Overwrite/Append Number or remove the existing destination.
- If foreground disappears or transparency barely changes, review the completion warnings, adjust background mode/tolerance, regenerate the preflight, and approve it again.
- If a run fails, inspect `processing.log`; one bad image should not prevent later images from completing.
