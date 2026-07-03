"""Crash-resilient JSON-lines session logging."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from .models import ProcessingResult, ProcessingSettings


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_line(value: str | None) -> str | None:
    if value is None:
        return None
    return " ".join(value.splitlines())


class SessionLogger:
    """Append one independently parseable JSON object for each session event."""

    def __init__(self, output_folder: Path, settings: ProcessingSettings) -> None:
        output_folder = Path(output_folder)
        output_folder.mkdir(parents=True, exist_ok=True)
        self.path = output_folder / "processing.log"
        self._file: TextIO = self.path.open("a", encoding="utf-8", newline="\n")
        self._write({"type": "settings", "timestamp": _timestamp(), "settings": asdict(settings)})

    def _write(self, record: dict[str, object]) -> None:
        json.dump(record, self._file, ensure_ascii=False, default=str)
        self._file.write("\n")
        self._file.flush()

    def log_result(self, result: ProcessingResult) -> None:
        self._write(
            {
                "type": "result",
                "timestamp": _timestamp(),
                "source": str(result.job.source),
                "destination": str(result.job.destination),
                "outcome": result.outcome.value,
                "elapsed_seconds": result.elapsed_seconds,
                "warnings": [_one_line(warning) for warning in result.warnings],
                "error": _one_line(result.error),
            }
        )

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()

    def __enter__(self) -> "SessionLogger":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
