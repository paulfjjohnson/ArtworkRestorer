"""Supported-image discovery and deterministic output planning."""

from pathlib import Path

from .config import valid_suffix
from .models import FileJob, OverwritePolicy, ProcessingSettings


SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def discover_images(root: Path, recursive: bool, excluded_subtree: Path | None = None) -> list[Path]:
    root = Path(root)
    excluded = Path(excluded_subtree).resolve() if excluded_subtree is not None else None
    iterator = root.rglob("*") if recursive else root.iterdir()
    return sorted(
        (path for path in iterator if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
         and (excluded is None or not path.resolve().is_relative_to(excluded))),
        key=lambda path: str(path).casefold(),
    )


def plan_jobs(
    input_root: Path,
    output_root: Path,
    files: list[Path],
    settings: ProcessingSettings,
) -> list[FileJob]:
    input_root = Path(input_root)
    output_root = Path(output_root)
    if not valid_suffix(settings.suffix):
        raise ValueError(f"Invalid output suffix: {settings.suffix!r}")
    resolved_output_root = output_root.resolve()
    reserved: set[str] = set()
    jobs: list[FileJob] = []
    for source_value in files:
        source = Path(source_value)
        relative = source.relative_to(input_root)
        parent = relative.parent if settings.preserve_structure else Path()
        base = output_root / parent / f"{source.stem}{settings.suffix}.png"
        if not base.resolve().is_relative_to(resolved_output_root):
            raise ValueError(f"Planned destination escapes output root: {base}")
        destination = base
        if settings.overwrite is OverwritePolicy.APPEND_NUMBER:
            number = 2
            while destination.exists() or str(destination.resolve()).casefold() in reserved:
                destination = base.with_name(f"{base.stem}_{number}.png")
                number += 1
        source_key = str(source.resolve()).casefold()
        destination_key = str(destination.resolve()).casefold()
        if not destination.resolve().is_relative_to(resolved_output_root):
            raise ValueError(f"Planned destination escapes output root: {destination}")
        if source_key == destination_key:
            raise ValueError(f"Output destination cannot equal source path: {source}")
        if destination_key in reserved:
            raise ValueError(f"Intra-batch output collision: {destination}")
        reserved.add(destination_key)
        jobs.append(FileJob(source=source, destination=destination, relative_path=relative))
    return jobs
