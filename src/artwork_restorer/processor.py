"""Single-image restoration pipeline with atomic output replacement."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from time import perf_counter
from collections.abc import Callable

import numpy as np
from PIL import Image, ImageOps

from .background import create_alpha_mask
from .enhance import enhance_rgba, upscale_rgba
from .models import (
    BackgroundMode,
    FileJob,
    Outcome,
    OverwritePolicy,
    ProcessingResult,
    ProcessingSettings,
)


@dataclass(frozen=True, slots=True)
class PreviewResult:
    source_png_bytes: bytes
    png_bytes: bytes
    source_size: tuple[int, int]
    output_size: tuple[int, int]
    warnings: tuple[str, ...] = ()


def _png_bytes(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return stream.getvalue()


def _review_warnings(
    source_alpha: np.ndarray,
    output_alpha: np.ndarray,
    removal_requested: bool,
) -> tuple[str, ...]:
    warnings: list[str] = []
    retained = np.count_nonzero(output_alpha) / output_alpha.size
    if retained < 0.01:
        warnings.append("Retained foreground is under 1% of the image; review the mask.")

    opaque_source = source_alpha > 0
    source_count = np.count_nonzero(opaque_source)
    if source_count:
        removed = np.count_nonzero(opaque_source & (output_alpha == 0)) / source_count
        if removed > 0.98:
            warnings.append("Mask removed over 98% of the opaque source; review the result.")

    if removal_requested:
        transparency_added = np.count_nonzero(
            opaque_source & (output_alpha < source_alpha)
        ) / max(source_count, 1)
        if transparency_added < 0.001:
            warnings.append(
                "Background removal added under 0.1% transparency; review the result."
            )
    return tuple(warnings)


def _render(
    source: Path,
    settings: ProcessingSettings,
    automatic_remove: Callable[[bytes], bytes] | None,
    realesrgan: Callable[[np.ndarray, int], np.ndarray] | None,
) -> tuple[Image.Image, Image.Image, tuple[str, ...]]:
    effective = settings.strict_safe()
    with Image.open(source) as opened:
        original = ImageOps.exif_transpose(opened).convert("RGBA")
        rgba = np.asarray(original, dtype=np.uint8).copy()

    source_alpha = rgba[..., 3].copy()
    alpha = create_alpha_mask(rgba, effective, automatic_remove)
    working = rgba.copy()
    working[..., 3] = alpha
    enhanced = enhance_rgba(working, effective)
    output = upscale_rgba(enhanced, effective.upscale, realesrgan)
    warnings = _review_warnings(
        source_alpha,
        enhanced[..., 3],
        effective.background_mode != BackgroundMode.EXISTING_ALPHA,
    )
    return original, Image.fromarray(output, "RGBA"), warnings


def render_preview(
    source: Path,
    settings: ProcessingSettings,
    automatic_remove: Callable[[bytes], bytes] | None = None,
    realesrgan: Callable[[np.ndarray, int], np.ndarray] | None = None,
) -> PreviewResult:
    original, output, warnings = _render(
        Path(source), settings, automatic_remove, realesrgan
    )
    return PreviewResult(
        source_png_bytes=_png_bytes(original),
        png_bytes=_png_bytes(output),
        source_size=original.size,
        output_size=output.size,
        warnings=warnings,
    )


def _save_png(image: Image.Image, path: Path) -> None:
    image.save(path, format="PNG", optimize=True)


def _atomic_save_png(image: Image.Image, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        _save_png(image, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _available_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination
    number = 1
    while True:
        candidate = destination.with_name(
            f"{destination.stem}_{number}{destination.suffix}"
        )
        if not candidate.exists():
            return candidate
        number += 1


def process_file(
    job: FileJob,
    settings: ProcessingSettings,
    automatic_remove: Callable[[bytes], bytes] | None = None,
    realesrgan: Callable[[np.ndarray, int], np.ndarray] | None = None,
) -> ProcessingResult:
    started = perf_counter()
    destination = job.destination
    if destination.exists() and settings.overwrite == OverwritePolicy.SKIP:
        return ProcessingResult(job, Outcome.SKIPPED, perf_counter() - started)
    if settings.overwrite == OverwritePolicy.APPEND_NUMBER:
        destination = _available_destination(destination)
        job = FileJob(job.source, destination, job.relative_path)

    try:
        original, output, warnings = _render(
            job.source, settings, automatic_remove, realesrgan
        )
        _atomic_save_png(output, destination)
        return ProcessingResult(
            job=job,
            outcome=Outcome.SUCCESS,
            elapsed_seconds=perf_counter() - started,
            warnings=warnings,
            source_size=original.size,
            output_size=output.size,
        )
    except Exception as exc:
        return ProcessingResult(
            job=job,
            outcome=Outcome.FAILED,
            elapsed_seconds=perf_counter() - started,
            error=f"{type(exc).__name__}: {exc}",
        )
