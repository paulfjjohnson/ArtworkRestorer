from pathlib import Path
from io import BytesIO

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PIL import Image

from artwork_restorer.gui import MainWindow, UiState
from artwork_restorer.workers import PreviewWorker, start_worker_thread
from artwork_restorer.config import save_config
from artwork_restorer.models import (BatchSummary, FileJob, Outcome, ProcessingResult,
                                     ProcessingSettings, UpscaleMode)
from artwork_restorer.processor import PreviewResult


def _preview_result():
    def png(color):
        stream = BytesIO()
        Image.new("RGBA", (16, 12), color).save(stream, "PNG")
        return stream.getvalue()
    return PreviewResult(png((255, 0, 0, 0)), png((0, 0, 255, 128)), (16, 12), (16, 12))


@pytest.fixture
def window(qtbot, tmp_path):
    value = MainWindow(config_path=tmp_path / "config.json", presets_path=tmp_path / "presets.json")
    qtbot.addWidget(value)
    return value


@pytest.fixture
def approved_window(qtbot, window):
    window.set_discovered_files([Path("sample.png")])
    window.accept_preview(_preview_result())
    qtbot.mouseClick(window.approve_button, Qt.MouseButton.LeftButton)
    return window


def test_start_requires_approved_preflight(qtbot, window):
    window.set_discovered_files([Path("sample.png")])
    assert window.state is UiState.READY_TO_PREFLIGHT
    assert not window.start_button.isEnabled()
    window.accept_preview(_preview_result())
    assert window.state is UiState.READY_TO_APPROVE
    assert not window.start_button.isEnabled()
    qtbot.mouseClick(window.approve_button, Qt.MouseButton.LeftButton)
    assert window.state is UiState.APPROVED
    assert window.start_button.isEnabled()


def test_setting_change_invalidates_approval(approved_window):
    approved_window.sharpen_slider.setValue(approved_window.sharpen_slider.value() + 1)
    assert approved_window.state is UiState.READY_TO_PREFLIGHT
    assert not approved_window.start_button.isEnabled()


def test_representative_change_invalidates_approval(approved_window):
    approved_window.set_discovered_files([Path("sample.png"), Path("other.png")])
    approved_window.representative_combo.setCurrentIndex(1)
    assert not approved_window.start_button.isEnabled()


def test_strict_mode_clamps_displayed_values(window):
    window.strict_checkbox.setChecked(False)
    window.sharpen_slider.setValue(80)
    window.strict_checkbox.setChecked(True)
    assert window.sharpen_slider.value() == ProcessingSettings.strict_safe(
        ProcessingSettings(sharpen=80)
    ).sharpen


def test_primary_buttons_have_accessible_minimum_height(window):
    assert window.preflight_button.minimumHeight() >= 44
    assert window.approve_button.minimumHeight() >= 44
    assert window.start_button.minimumHeight() >= 44


def test_stale_preflight_result_is_rejected_when_settings_change(window):
    window.set_discovered_files([Path("sample.png")])
    window.state = UiState.PREFLIGHT_RUNNING
    window._preflight_fingerprint = window._fingerprint()
    window.sharpen_slider.setValue(window.sharpen_slider.value() + 1)
    window.accept_preview(_preview_result())
    assert window.state is UiState.READY_TO_PREFLIGHT
    assert window.preview_result is None
    assert "stale" in window.log_view.toPlainText().lower()


def test_initial_strict_config_clamps_displayed_learned_upscale(qtbot, tmp_path):
    config = tmp_path / "config.json"
    save_config(config, ProcessingSettings(strict=True, upscale=UpscaleMode.REALESRGAN_4X))
    value = MainWindow(config_path=config, presets_path=tmp_path / "presets.json")
    qtbot.addWidget(value)
    assert value.upscale_combo.currentData() == UpscaleMode.LANCZOS_4X
    for index in range(value.upscale_combo.count()):
        if value.upscale_combo.itemData(index) in (UpscaleMode.REALESRGAN_2X, UpscaleMode.REALESRGAN_4X):
            assert not value.upscale_combo.model().item(index).isEnabled()


def test_preview_checkerboard_and_zoom_are_rendered(window):
    window.accept_preview(_preview_result())
    first = window.source_preview.rendered_image.pixelColor(0, 0)
    second = window.source_preview.rendered_image.pixelColor(8, 0)
    assert first != second
    window.source_preview.actual_size()
    initial = window.source_preview.pixmap().size()
    window.zoom_slider.setValue(200)
    assert window.source_preview.pixmap().width() > initial.width()


def test_comparison_mode_changes_observable_preview_layout(window):
    window.accept_preview(_preview_result())
    assert window.source_preview.isVisibleTo(window)
    window.comparison_combo.setCurrentText("Split comparison")
    assert window.comparison_mode == "split"
    assert window.source_preview.isHidden()
    assert window.result_preview.has_split_comparison
    window.comparison_combo.setCurrentText("Side by side")
    assert not window.source_preview.isHidden()


def test_batch_summary_updates_counts_and_log(window):
    job = FileJob(Path("a.png"), Path("out.png"), Path("a.png"))
    summary = BatchSummary((
        ProcessingResult(job, Outcome.SUCCESS, 0.1, warnings=("review",)),
        ProcessingResult(job, Outcome.FAILED, 0.1, error="bad"),
        ProcessingResult(job, Outcome.SKIPPED, 0.0),
        ProcessingResult(job, Outcome.CANCELLED, 0.0),
    ))
    window._batch_complete(summary)
    assert "Succeeded 1" in window.outcome_label.text()
    assert "Failed 1" in window.outcome_label.text()
    assert "Skipped 1" in window.outcome_label.text()
    assert "Cancelled 1" in window.outcome_label.text()
    assert "Flagged 1" in window.outcome_label.text()
    assert "review" in window.log_view.toPlainText()


def test_open_output_starts_disabled_and_uses_windows_startfile(window, tmp_path, monkeypatch):
    assert not window.open_output_button.isEnabled()
    window.output_edit.setText(str(tmp_path))
    window._apply_state()
    opened = []
    monkeypatch.setattr("artwork_restorer.gui.os.startfile", lambda path: opened.append(path))
    window.open_output_folder()
    assert opened == [str(tmp_path.resolve())]


def test_builtin_preset_cannot_be_deleted(window, monkeypatch):
    warned = []
    monkeypatch.setattr("artwork_restorer.gui.QMessageBox.warning", lambda *args: warned.append(args))
    window.preset_combo.setCurrentText("Strict Production")
    window.delete_preset()
    assert "Strict Production" in [window.preset_combo.itemText(i) for i in range(window.preset_combo.count())]
    assert warned


def test_user_preset_round_trip(window, monkeypatch):
    monkeypatch.setattr("artwork_restorer.gui.QInputDialog.getText", lambda *args: ("My Cleanup", True))
    window.strict_checkbox.setChecked(False)
    window.sharpen_slider.setValue(37)
    window.save_preset()
    window.sharpen_slider.setValue(2)
    window.preset_combo.setCurrentText("Gentle Cleanup")
    window.preset_combo.setCurrentText("My Cleanup")
    assert window.sharpen_slider.value() == 37


def test_completion_dialog_and_log_filter(window, monkeypatch):
    job = FileJob(Path("a.png"), Path("out.png"), Path("a.png"))
    window._batch_complete(BatchSummary((
        ProcessingResult(job, Outcome.SUCCESS, 0, warnings=("review",)),
        ProcessingResult(job, Outcome.FAILED, 0, error="bad"),
        ProcessingResult(job, Outcome.SKIPPED, 0),
        ProcessingResult(job, Outcome.CANCELLED, 0),
    )))
    assert window.completion_dialog.isVisible()
    assert all(word in window.completion_dialog.text() for word in ("Succeeded 1", "Failed 1", "Skipped 1", "Cancelled 1", "Flagged 1"))
    window.log_filter_combo.setCurrentText("Errors")
    assert "bad" in window.log_view.toPlainText() and "review" not in window.log_view.toPlainText()


def test_recursion_change_rescans_current_input(window, tmp_path):
    top = tmp_path / "top.png"; top.write_bytes(b"x")
    nested = tmp_path / "nested"; nested.mkdir(); child = nested / "child.png"; child.write_bytes(b"x")
    window.input_edit.setText(str(tmp_path)); window.set_discovered_files([top])
    window.recursive_checkbox.setChecked(True)
    assert window.discovered_files == [child, top] or window.discovered_files == [top, child]


def test_gui_progress_is_logged_live_and_closed_on_completion(window, tmp_path):
    window.output_edit.setText(str(tmp_path / "out")); window._start_session_logger()
    job = FileJob(tmp_path / "a.png", tmp_path / "out" / "a.png", Path("a.png"))
    result = ProcessingResult(job, Outcome.SUCCESS, 0)
    from artwork_restorer.batch import ProgressUpdate
    window._batch_progress(ProgressUpdate(1, 1, "a.png", 0, 0, result))
    window._batch_complete(BatchSummary((result,)))
    import json
    records = [json.loads(line) for line in (tmp_path / "out" / "processing.log").read_text().splitlines()]
    assert sum(record["type"] == "result" for record in records) == 1
    assert window._session_logger is None


def test_close_during_active_batch_cancels_and_waits(window):
    class Worker:
        cancelled = False
        def cancel(self): self.cancelled = True
    class Thread:
        def isRunning(self): return True
        def quit(self): raise AssertionError("must not forcibly quit running worker")
        def wait(self, timeout): self.timeout = timeout; return True
    class Event:
        accepted = False
        def accept(self): self.accepted = True
    worker, thread, event = Worker(), Thread(), Event()
    window._worker, window._thread, window.state = worker, thread, UiState.BATCH_RUNNING
    window.closeEvent(event)
    assert worker.cancelled and event.accepted and thread.timeout > 0


def test_completed_real_thread_clears_references_before_window_close(qtbot, window, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGBA", (2, 2), "red").save(source)
    worker = PreviewWorker(source, ProcessingSettings(), renderer=lambda *_: _preview_result())
    thread = start_worker_thread(worker)
    window._track_worker_thread(worker, thread)
    # The tiny real worker may finish before waitSignal can subscribe, so poll
    # the observable cleanup outcome while processing Qt's deferred events.
    qtbot.waitUntil(lambda: window._thread is None and window._worker is None, timeout=2000)
    window.close()  # Deleted QObject wrappers must never be dereferenced here.


def test_output_choice_rescans_and_excludes_nested_outputs(qtbot, window, tmp_path, monkeypatch):
    source = tmp_path / "source.png"; source.write_bytes(b"x")
    output = tmp_path / "restored"; output.mkdir(); restored = output / "source_restored.png"; restored.write_bytes(b"x")
    window.input_edit.setText(str(tmp_path))
    window.recursive_checkbox.setChecked(True)
    assert set(window.discovered_files) == {source, restored}
    window.accept_preview(_preview_result()); window.approve_preview()
    monkeypatch.setattr("artwork_restorer.gui.QFileDialog.getExistingDirectory", lambda *_: str(output))
    qtbot.mouseClick(window.output_button, Qt.MouseButton.LeftButton)
    assert window.discovered_files == [source]
    assert window.state is UiState.READY_TO_PREFLIGHT


def test_folder_line_edits_are_read_only_but_programmatic_updates_work(qtbot, window, tmp_path):
    assert window.input_edit.isReadOnly() and window.output_edit.isReadOnly()
    window.input_edit.setText(str(tmp_path))
    window.input_edit.setFocus(); qtbot.keyClicks(window.input_edit, "user-change")
    assert window.input_edit.text() == str(tmp_path)


def test_input_choice_refreshes_discovery_and_invalidates_approval(qtbot, window, tmp_path, monkeypatch):
    source = tmp_path / "new.png"; source.write_bytes(b"x")
    window.set_discovered_files([Path("old.png")]); window.accept_preview(_preview_result()); window.approve_preview()
    monkeypatch.setattr("artwork_restorer.gui.QFileDialog.getExistingDirectory", lambda *_: str(tmp_path))
    qtbot.mouseClick(window.input_button, Qt.MouseButton.LeftButton)
    assert window.discovered_files == [source]
    assert window.state is UiState.READY_TO_PREFLIGHT


def test_old_thread_completion_cannot_clear_newer_job(window):
    old_worker, old_thread, new_worker, new_thread = object(), object(), object(), object()
    window._worker, window._thread = new_worker, new_thread
    window._clear_completed_worker(old_worker, old_thread)
    assert window._worker is new_worker and window._thread is new_thread
    window._worker = window._thread = None


def test_folder_drop_refreshes_discovery_and_invalidates_approval(window, tmp_path):
    source = tmp_path / "dropped.png"; source.write_bytes(b"x")
    window.set_discovered_files([Path("old.png")]); window.accept_preview(_preview_result()); window.approve_preview()
    class Url:
        def toLocalFile(self): return str(tmp_path)
    class Mime:
        def urls(self): return [Url()]
    class Event:
        def mimeData(self): return Mime()
    window.dropEvent(Event())
    assert window.discovered_files == [source]
    assert window.state is UiState.READY_TO_PREFLIGHT


def test_run_defining_controls_lock_during_preflight_and_batch(qtbot, window, tmp_path):
    source = tmp_path / "source.png"; source.write_bytes(b"x")
    other = tmp_path / "other"; other.mkdir(); (other / "other.png").write_bytes(b"x")
    window.input_edit.setText(str(tmp_path)); window.set_discovered_files([source])
    controls = window._run_defining_controls()
    original_recursive = window.recursive_checkbox.isChecked()
    original_input = window.input_edit.text()

    class Url:
        def toLocalFile(self): return str(other)
    class Mime:
        def urls(self): return [Url()]
    class Event:
        ignored = False
        def mimeData(self): return Mime()
        def ignore(self): self.ignored = True

    for active_state in (UiState.PREFLIGHT_RUNNING, UiState.BATCH_RUNNING):
        window.state = active_state; window._apply_state()
        assert controls and all(not control.isEnabled() for control in controls)
        qtbot.mouseClick(window.recursive_checkbox, Qt.MouseButton.LeftButton)
        event = Event(); window.dropEvent(event)
        assert window.recursive_checkbox.isChecked() == original_recursive
        assert window.input_edit.text() == original_input
        assert event.ignored
        assert window.cancel_button.isEnabled() is (active_state is UiState.BATCH_RUNNING)

    window.state = UiState.READY_TO_PREFLIGHT; window._apply_state()
    assert all(control.isEnabled() for control in controls)
