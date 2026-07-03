from pathlib import Path

from PIL import Image

from artwork_restorer.models import ProcessingSettings
from artwork_restorer.processor import PreviewResult
from artwork_restorer.workers import BatchWorker, PreviewWorker


def _source_image(tmp_path: Path) -> Path:
    path = tmp_path / "source.png"
    Image.new("RGBA", (10, 10), (1, 2, 3, 255)).save(path)
    return path


def _fake_preview(_source, _settings):
    return PreviewResult(b"source", b"output", (10, 10), (20, 20))


def test_preview_worker_emits_result(qtbot, tmp_path):
    worker = PreviewWorker(_source_image(tmp_path), ProcessingSettings(), renderer=_fake_preview)
    with qtbot.waitSignal(worker.succeeded, timeout=1000) as signal:
        worker.run()
    assert signal.args[0].output_size == (20, 20)


def test_preview_worker_emits_failure_and_always_finishes(qtbot, tmp_path):
    def fail(_source, _settings):
        raise RuntimeError("preview failed")

    worker = PreviewWorker(_source_image(tmp_path), ProcessingSettings(), renderer=fail)
    with qtbot.waitSignal(worker.finished), qtbot.waitSignal(worker.failed) as failure:
        worker.run()
    assert "preview failed" in failure.args[0]


def test_batch_worker_cancel_sets_token():
    worker = BatchWorker([], ProcessingSettings())
    worker.cancel()
    assert worker.cancellation.cancelled


def test_batch_worker_forwards_progress_and_summary(qtbot):
    marker = object()

    def runner(_jobs, _settings, cancellation, on_progress):
        assert not cancellation.cancelled
        on_progress(marker)
        return "summary"

    worker = BatchWorker([], ProcessingSettings(), runner=runner)
    progress = []
    worker.progress.connect(progress.append)
    with qtbot.waitSignal(worker.succeeded) as signal:
        worker.run()
    assert progress == [marker]
    assert signal.args == ["summary"]
