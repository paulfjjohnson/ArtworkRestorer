"""Qt-safe worker boundary for previews and sequential batches."""

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot

from .batch import CancellationToken, run_batch
from .models import FileJob, ProcessingSettings
from .processor import render_preview


class PreviewWorker(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, source: Path, settings: ProcessingSettings, renderer: Callable = render_preview):
        super().__init__()
        self.source = Path(source)
        self.settings = settings.strict_safe()
        self.renderer = renderer

    @Slot()
    def run(self) -> None:
        try:
            self.succeeded.emit(self.renderer(self.source, self.settings))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            self.finished.emit()


class BatchWorker(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(object)
    finished = Signal()

    def __init__(self, jobs: Sequence[FileJob], settings: ProcessingSettings, runner: Callable = run_batch):
        super().__init__()
        self.jobs = tuple(jobs)
        self.settings = settings.strict_safe()
        self.runner = runner
        self.cancellation = CancellationToken()

    @Slot()
    def run(self) -> None:
        try:
            summary = self.runner(
                self.jobs,
                self.settings,
                cancellation=self.cancellation,
                on_progress=self.progress.emit,
            )
            self.succeeded.emit(summary)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            self.finished.emit()

    @Slot()
    def cancel(self) -> None:
        self.cancellation.cancel()


def start_worker_thread(worker: QObject) -> QThread:
    """Start a worker and arrange deterministic Qt object/thread cleanup."""
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread
