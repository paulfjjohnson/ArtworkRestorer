"""Sequential, resilient orchestration for restoration jobs."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import perf_counter

from .models import BatchSummary, FileJob, Outcome, ProcessingResult, ProcessingSettings


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True, slots=True)
class ProgressUpdate:
    current: int
    total: int
    filename: str
    elapsed_seconds: float
    eta_seconds: float
    result: ProcessingResult


def run_batch(
    jobs: Sequence[FileJob],
    settings: ProcessingSettings,
    processor: Callable[[FileJob, ProcessingSettings], ProcessingResult] | None = None,
    cancellation: CancellationToken | None = None,
    on_progress: Callable[[ProgressUpdate], None] | None = None,
) -> BatchSummary:
    """Process jobs in order, converting failures and cancellation into results."""
    if processor is None:
        from .processor import process_file

        processor = process_file
    jobs = tuple(jobs)
    token = cancellation or CancellationToken()
    results: list[ProcessingResult] = []
    started = perf_counter()

    for job in jobs:
        if token.cancelled:
            result = ProcessingResult(job, Outcome.CANCELLED, 0.0)
        else:
            file_started = perf_counter()
            try:
                result = processor(job, settings)
            except Exception as exc:
                result = ProcessingResult(
                    job,
                    Outcome.FAILED,
                    perf_counter() - file_started,
                    error=f"{type(exc).__name__}: {exc}",
                )

        results.append(result)
        elapsed = perf_counter() - started
        current = len(results)
        eta = max(0.0, elapsed / current * (len(jobs) - current))
        if on_progress is not None:
            on_progress(
                ProgressUpdate(
                    current,
                    len(jobs),
                    job.source.name,
                    elapsed,
                    eta,
                    result,
                )
            )

    return BatchSummary(tuple(results))
