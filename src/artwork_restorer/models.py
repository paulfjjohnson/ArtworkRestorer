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
