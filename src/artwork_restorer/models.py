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
    artifact_reduction: int = 0
    denoise: int = 0
    sharpen: int = 0
    contrast: int = 0
    solid_color: tuple[int, int, int] = (255, 255, 255)
    color_tolerance: int = 24
    upscale: UpscaleMode = UpscaleMode.NONE
    suffix: str = "_restored"
    overwrite: OverwritePolicy = OverwritePolicy.SKIP
    recursive: bool = False
    preserve_structure: bool = True

    def strict_safe(self) -> "ProcessingSettings":
        def clamp(value, low, high, default=0):
            if type(value) is not int:
                return default
            return min(max(value, low), high)
        suffix = self.suffix
        forbidden = '<>:"/\\|?*'
        if not isinstance(suffix, str) or ".." in suffix or any(c in forbidden or ord(c) < 32 for c in suffix):
            suffix = "_restored"
        try:
            solid = tuple(clamp(channel, 0, 255, 255) for channel in self.solid_color)
            if len(solid) != 3: raise ValueError
        except (TypeError, ValueError):
            solid = (255, 255, 255)
        strict = self.strict if type(self.strict) is bool else True
        limits = (30, 15, 20, 10) if strict else (100, 100, 100, 100)
        upscale = self.upscale
        try: upscale = UpscaleMode(upscale)
        except (TypeError, ValueError): upscale = UpscaleMode.NONE
        if strict and upscale == UpscaleMode.REALESRGAN_2X:
            upscale = UpscaleMode.LANCZOS_2X
        elif strict and upscale == UpscaleMode.REALESRGAN_4X:
            upscale = UpscaleMode.LANCZOS_4X
        try: background = BackgroundMode(self.background_mode)
        except (TypeError, ValueError): background = BackgroundMode.AUTOMATIC
        try: overwrite = OverwritePolicy(self.overwrite)
        except (TypeError, ValueError): overwrite = OverwritePolicy.SKIP
        return replace(
            self,
            background_mode=background, strict=strict,
            edge_cleanup=clamp(self.edge_cleanup, 0, 25, 10), halo_removal=clamp(self.halo_removal, 0, 20, 5),
            artifact_reduction=clamp(self.artifact_reduction, 0, limits[0]), denoise=clamp(self.denoise, 0, limits[1]),
            sharpen=clamp(self.sharpen, 0, limits[2]), contrast=clamp(self.contrast, -limits[3], limits[3]),
            solid_color=solid, color_tolerance=clamp(self.color_tolerance, 0, 100, 24),
            upscale=upscale, suffix=suffix, overwrite=overwrite,
            recursive=self.recursive if type(self.recursive) is bool else False,
            preserve_structure=self.preserve_structure if type(self.preserve_structure) is bool else True,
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
