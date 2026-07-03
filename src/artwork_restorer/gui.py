"""Preflight-first PySide6 desktop interface."""

from __future__ import annotations

from dataclasses import fields
from enum import Enum, auto
import os
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QInputDialog, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider,
    QSplitter, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from .config import load_config, PresetStore, settings_to_dict
from .models import BackgroundMode, Outcome, OverwritePolicy, ProcessingSettings, UpscaleMode
from .logging_utils import SessionLogger
from .scanner import discover_images, plan_jobs
from .workers import BatchWorker, PreviewWorker, start_worker_thread


class UiState(Enum):
    EMPTY = auto()
    READY_TO_PREFLIGHT = auto()
    PREFLIGHT_RUNNING = auto()
    READY_TO_APPROVE = auto()
    APPROVED = auto()
    BATCH_RUNNING = auto()
    COMPLETE = auto()


class PreviewPane(QLabel):
    """Image pane with a CSS checkerboard fallback and fit/zoom support."""

    def __init__(self, title: str):
        super().__init__(title)
        self.setObjectName("previewPane")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(280, 260)
        self.setScaledContents(False)
        self._pixmap = QPixmap()
        self.rendered_image = QImage()
        self.zoom_percent = 0
        self.has_split_comparison = False

    @staticmethod
    def _checkerboard(width: int, height: int) -> QImage:
        image = QImage(width, height, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        colors = (QColor("#D2D2D2"), QColor("#FFFFFF"))
        tile = 8
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                painter.fillRect(x, y, tile, tile, colors[(x // tile + y // tile) % 2])
        painter.end()
        return image

    @classmethod
    def _composite_transparency(cls, pixmap: QPixmap) -> QImage:
        result = cls._checkerboard(pixmap.width(), pixmap.height())
        painter = QPainter(result); painter.drawPixmap(0, 0, pixmap); painter.end()
        return result

    def set_png(self, data: bytes) -> bool:
        pixmap = QPixmap()
        loaded = pixmap.loadFromData(QByteArray(data), "PNG")
        if loaded:
            self.rendered_image = self._composite_transparency(pixmap)
            self._pixmap = QPixmap.fromImage(self.rendered_image)
            self.has_split_comparison = False
            self.fit()
        return loaded

    def set_split(self, source: QImage, result: QImage) -> None:
        if source.isNull() or result.isNull():
            return
        width, height = min(source.width(), result.width()), min(source.height(), result.height())
        composite = QImage(width, height, QImage.Format.Format_RGB32)
        painter = QPainter(composite)
        painter.drawImage(0, 0, source, 0, 0, width // 2, height)
        painter.drawImage(width // 2, 0, result, width // 2, 0, width - width // 2, height)
        painter.setPen(QColor("#D8A85F")); painter.drawLine(width // 2, 0, width // 2, height); painter.end()
        self.rendered_image = composite; self._pixmap = QPixmap.fromImage(composite)
        self.has_split_comparison = True; self.fit()

    def fit(self) -> None:
        if not self._pixmap.isNull():
            self.setPixmap(self._pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))

    def actual_size(self) -> None:
        if not self._pixmap.isNull():
            self.setPixmap(self._pixmap)

    def zoom(self, percent: int) -> None:
        if self._pixmap.isNull(): return
        self.zoom_percent = percent
        self.setPixmap(self._pixmap.scaled(max(1, self._pixmap.width() * percent // 100),
                                            max(1, self._pixmap.height() * percent // 100),
                                            Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))


class MainWindow(QMainWindow):
    def __init__(self, config_path: Path | None = None, presets_path: Path | None = None):
        super().__init__()
        self.config_path = Path(config_path or "config.json")
        self.presets_path = Path(presets_path or "presets.json")
        self.state = UiState.EMPTY
        self.discovered_files: list[Path] = []
        self.preview_result = None
        self.approved_fingerprint = None
        self._preflight_fingerprint = None
        self.comparison_mode = "side_by_side"
        self._thread = None
        self._worker = None
        self._session_logger = None
        self._updating_controls = False
        self._log_entries = []
        self.preset_store = PresetStore(self.presets_path)
        self.setWindowTitle("ArtworkRestorer")
        self.resize(1280, 820)
        self.setAcceptDrops(True)
        self._build_ui()
        self._load_stylesheet()
        self.set_settings(load_config(self.config_path).strict_safe())
        self._connect_processing_controls()
        self._strict_changed(self.strict_checkbox.isChecked())
        self._apply_state()

    def _build_ui(self) -> None:
        root = QWidget(); layout = QHBoxLayout(root)
        settings = QWidget(); form = QFormLayout(settings)
        self.input_edit = QLineEdit(); self.output_edit = QLineEdit()
        self.input_edit.setReadOnly(True); self.output_edit.setReadOnly(True)
        self.input_button = QPushButton("Choose input folder")
        self.output_button = QPushButton("Choose output folder")
        form.addRow("Input folder", self._row(self.input_edit, self.input_button))
        form.addRow("Output folder", self._row(self.output_edit, self.output_button))
        self.recursive_checkbox = QCheckBox("Include subfolders")
        self.preserve_structure_checkbox = QCheckBox("Preserve folder structure")
        form.addRow(self.recursive_checkbox); form.addRow(self.preserve_structure_checkbox)
        self.representative_combo = QComboBox(); form.addRow("Representative file", self.representative_combo)
        self.background_combo = QComboBox()
        for mode in BackgroundMode: self.background_combo.addItem(mode.value.replace("_", " ").title(), mode)
        form.addRow("Background removal", self.background_combo)
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(QLabel("Automatic subject mask (model loads only during preview)"))
        white = QWidget(); QVBoxLayout(white).addWidget(QLabel("Edge-connected near-white removal")); self.mode_stack.addWidget(white)
        solid = QWidget(); solid_form = QFormLayout(solid)
        self.solid_color_edit = QLineEdit("#FFFFFF"); self.tolerance_slider = self._slider(0, 100)
        solid_form.addRow("Background color", self.solid_color_edit); solid_form.addRow("Tolerance", self.tolerance_slider)
        self.mode_stack.addWidget(solid); self.mode_stack.addWidget(QLabel("Use the source alpha channel"))
        form.addRow(self.mode_stack)
        self.strict_checkbox = QCheckBox("Strict Artwork Preservation")
        form.addRow(self.strict_checkbox)
        self.edge_cleanup_slider = self._slider(); self.halo_removal_slider = self._slider()
        self.artifact_reduction_slider = self._slider(); self.denoise_slider = self._slider()
        self.sharpen_slider = self._slider(); self.contrast_slider = self._slider(-100, 100)
        for label, widget in (("Edge cleanup", self.edge_cleanup_slider), ("Halo removal", self.halo_removal_slider),
                              ("Artifact reduction", self.artifact_reduction_slider), ("Noise reduction", self.denoise_slider),
                              ("Sharpen", self.sharpen_slider), ("Contrast", self.contrast_slider)):
            form.addRow(label, widget)
        self.upscale_combo = QComboBox()
        for mode in UpscaleMode: self.upscale_combo.addItem(mode.value.replace("_", " ").title(), mode)
        self.suffix_edit = QLineEdit(); self.overwrite_combo = QComboBox()
        for policy in OverwritePolicy: self.overwrite_combo.addItem(policy.value.replace("_", " ").title(), policy)
        form.addRow("Upscale", self.upscale_combo); form.addRow("Output suffix", self.suffix_edit)
        form.addRow("Existing output", self.overwrite_combo)
        self.preset_combo = QComboBox(); self.preset_combo.addItems(self.preset_store.names())
        self.save_preset_button = QPushButton("Save preset"); self.delete_preset_button = QPushButton("Delete preset")
        form.addRow("Preset", self.preset_combo); form.addRow(self._row(self.save_preset_button, self.delete_preset_button))
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(settings); scroll.setMinimumWidth(390)

        right = QWidget(); right_layout = QVBoxLayout(right)
        self.preview_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.source_preview = PreviewPane("Original preview")
        self.result_preview = PreviewPane("Restored preview")
        self.preview_splitter.addWidget(self.source_preview); self.preview_splitter.addWidget(self.result_preview)
        right_layout.addWidget(self.preview_splitter, 1)
        controls = QHBoxLayout()
        self.fit_button = QPushButton("Fit"); self.actual_button = QPushButton("100%")
        self.zoom_slider = self._slider(25, 400); self.zoom_slider.setValue(100); self.zoom_slider.setToolTip("Preview zoom percent")
        self.comparison_combo = QComboBox(); self.comparison_combo.addItems(["Side by side", "Split comparison"])
        controls.addWidget(self.fit_button); controls.addWidget(self.actual_button); controls.addWidget(QLabel("Zoom")); controls.addWidget(self.zoom_slider); controls.addWidget(self.comparison_combo); controls.addStretch()
        right_layout.addLayout(controls)
        self.metadata_label = QLabel("No representative image selected")
        self.progress_bar = QProgressBar(); self.current_file_label = QLabel("Idle")
        self.timing_label = QLabel("Elapsed: --  Remaining: --")
        self.outcome_label = QLabel("Succeeded 0  Failed 0  Skipped 0  Cancelled 0  Flagged 0")
        right_layout.addWidget(self.metadata_label); right_layout.addWidget(self.progress_bar)
        right_layout.addWidget(self.current_file_label); right_layout.addWidget(self.timing_label); right_layout.addWidget(self.outcome_label)
        self.log_filter_combo = QComboBox(); self.log_filter_combo.addItems(["All messages", "Warnings", "Errors"])
        self.log_view = QTextEdit(); self.log_view.setReadOnly(True); self.log_view.setMaximumHeight(150)
        right_layout.addWidget(self.log_filter_combo); right_layout.addWidget(self.log_view)
        actions = QHBoxLayout()
        self.preflight_button = QPushButton("Generate Preflight"); self.approve_button = QPushButton("Approve Settings")
        self.start_button = QPushButton("Start Batch"); self.cancel_button = QPushButton("Cancel")
        self.open_output_button = QPushButton("Open Output Folder")
        for button in (self.preflight_button, self.approve_button, self.start_button, self.cancel_button, self.open_output_button):
            button.setMinimumHeight(44); actions.addWidget(button)
        right_layout.addLayout(actions)
        layout.addWidget(scroll); layout.addWidget(right, 1); self.setCentralWidget(root)
        self.input_button.clicked.connect(self._choose_input); self.output_button.clicked.connect(self._choose_output)
        self.preflight_button.clicked.connect(self.start_preflight); self.approve_button.clicked.connect(self.approve_preview)
        self.start_button.clicked.connect(self.start_batch); self.cancel_button.clicked.connect(self.cancel_batch)
        self.fit_button.clicked.connect(self._fit_previews); self.actual_button.clicked.connect(self._actual_previews)
        self.zoom_slider.valueChanged.connect(self._zoom_previews)
        self.comparison_combo.currentIndexChanged.connect(self._comparison_changed)
        self.preset_combo.currentTextChanged.connect(self.load_preset)
        self.save_preset_button.clicked.connect(self.save_preset); self.delete_preset_button.clicked.connect(self.delete_preset)
        self.log_filter_combo.currentTextChanged.connect(self._filter_log)
        self.open_output_button.clicked.connect(self.open_output_folder); self.output_edit.textChanged.connect(self._output_changed)

    @staticmethod
    def _row(*widgets):
        result = QWidget(); layout = QHBoxLayout(result); layout.setContentsMargins(0, 0, 0, 0)
        for widget in widgets: layout.addWidget(widget)
        return result

    @staticmethod
    def _slider(minimum=0, maximum=100):
        slider = QSlider(Qt.Orientation.Horizontal); slider.setRange(minimum, maximum); slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return slider

    def _connect_processing_controls(self):
        controls = [self.recursive_checkbox, self.preserve_structure_checkbox, self.representative_combo,
                    self.background_combo, self.strict_checkbox, self.solid_color_edit, self.tolerance_slider,
                    self.edge_cleanup_slider, self.halo_removal_slider, self.artifact_reduction_slider,
                    self.denoise_slider, self.sharpen_slider, self.contrast_slider, self.upscale_combo,
                    self.suffix_edit, self.overwrite_combo]
        for control in controls:
            if isinstance(control, (QCheckBox,)): control.toggled.connect(self.invalidate_approval)
            elif isinstance(control, QSlider): control.valueChanged.connect(self.invalidate_approval)
            elif isinstance(control, QComboBox): control.currentIndexChanged.connect(self.invalidate_approval)
            else: control.textChanged.connect(self.invalidate_approval)
        self.strict_checkbox.toggled.connect(self._strict_changed)
        self.recursive_checkbox.toggled.connect(self._recursion_changed)
        self.background_combo.currentIndexChanged.connect(self.mode_stack.setCurrentIndex)

    def settings(self) -> ProcessingSettings:
        color = self.solid_color_edit.text().lstrip("#")
        try: solid = tuple(bytes.fromhex(color)) if len(color) == 6 else (255, 255, 255)
        except ValueError: solid = (255, 255, 255)
        return ProcessingSettings(background_mode=self.background_combo.currentData(), strict=self.strict_checkbox.isChecked(),
            edge_cleanup=self.edge_cleanup_slider.value(), halo_removal=self.halo_removal_slider.value(),
            artifact_reduction=self.artifact_reduction_slider.value(), denoise=self.denoise_slider.value(),
            sharpen=self.sharpen_slider.value(), contrast=self.contrast_slider.value(), solid_color=solid,
            color_tolerance=self.tolerance_slider.value(), upscale=self.upscale_combo.currentData(), suffix=self.suffix_edit.text(),
            overwrite=self.overwrite_combo.currentData(), recursive=self.recursive_checkbox.isChecked(),
            preserve_structure=self.preserve_structure_checkbox.isChecked()).strict_safe()

    def set_settings(self, value: ProcessingSettings) -> None:
        self._updating_controls = True
        self.background_combo.setCurrentIndex(self.background_combo.findData(value.background_mode)); self.strict_checkbox.setChecked(value.strict)
        for widget, number in ((self.edge_cleanup_slider, value.edge_cleanup), (self.halo_removal_slider, value.halo_removal),
                               (self.artifact_reduction_slider, value.artifact_reduction), (self.denoise_slider, value.denoise),
                               (self.sharpen_slider, value.sharpen), (self.contrast_slider, value.contrast),
                               (self.tolerance_slider, value.color_tolerance)): widget.setValue(number)
        self.solid_color_edit.setText("#%02X%02X%02X" % value.solid_color)
        self.upscale_combo.setCurrentIndex(self.upscale_combo.findData(value.upscale)); self.suffix_edit.setText(value.suffix)
        self.overwrite_combo.setCurrentIndex(self.overwrite_combo.findData(value.overwrite)); self.recursive_checkbox.setChecked(value.recursive)
        self.preserve_structure_checkbox.setChecked(value.preserve_structure); self._updating_controls = False

    def _strict_changed(self, checked: bool) -> None:
        if checked:
            self.set_settings(self.settings().strict_safe())
        learned = {UpscaleMode.REALESRGAN_2X, UpscaleMode.REALESRGAN_4X}
        for index in range(self.upscale_combo.count()):
            item = self.upscale_combo.model().item(index)
            if item is not None: item.setEnabled(not checked or self.upscale_combo.itemData(index) not in learned)

    def _fingerprint(self):
        path = self.representative_combo.currentData()
        return (tuple(sorted(settings_to_dict(self.settings()).items())), str(path) if path else "")

    def invalidate_approval(self, *_):
        if self._updating_controls or self.state in (UiState.PREFLIGHT_RUNNING, UiState.BATCH_RUNNING): return
        self.preview_result = None; self.approved_fingerprint = None
        self.state = UiState.READY_TO_PREFLIGHT if self.discovered_files else UiState.EMPTY; self._apply_state()

    def set_discovered_files(self, files: list[Path]) -> None:
        self.discovered_files = list(files); self._updating_controls = True; self.representative_combo.clear()
        for path in files: self.representative_combo.addItem(path.name, path)
        self._updating_controls = False; self.invalidate_approval()

    def accept_preview(self, result) -> None:
        if self._preflight_fingerprint is not None and self._preflight_fingerprint != self._fingerprint():
            self.preview_result = None; self._preflight_fingerprint = None
            self.log_view.append("Preflight result was stale because settings changed; generate it again.")
            self.state = UiState.READY_TO_PREFLIGHT; self._apply_state(); return
        self.preview_result = result; self.source_preview.set_png(result.source_png_bytes); self.result_preview.set_png(result.png_bytes)
        self.metadata_label.setText(f"Source {result.source_size[0]}×{result.source_size[1]}  Output {result.output_size[0]}×{result.output_size[1]}")
        self._preflight_fingerprint = None; self.state = UiState.READY_TO_APPROVE; self._apply_state()

    def approve_preview(self) -> None:
        if self.state is UiState.READY_TO_APPROVE:
            self.approved_fingerprint = self._fingerprint(); self.state = UiState.APPROVED; self._apply_state()

    def start_preflight(self) -> None:
        source = self.representative_combo.currentData()
        if not source: return
        self._preflight_fingerprint = self._fingerprint(); self.state = UiState.PREFLIGHT_RUNNING; self._apply_state()
        worker = PreviewWorker(source, self.settings()); worker.succeeded.connect(self.accept_preview); worker.failed.connect(self._worker_failed)
        self._track_worker_thread(worker, start_worker_thread(worker))

    def start_batch(self) -> None:
        if self.state is not UiState.APPROVED or self.approved_fingerprint != self._fingerprint():
            self.invalidate_approval(); return
        try:
            jobs = plan_jobs(Path(self.input_edit.text()), Path(self.output_edit.text()), self.discovered_files, self.settings())
        except Exception as exc: self._worker_failed(str(exc)); return
        try:
            self._start_session_logger()
        except OSError as exc:
            self._worker_failed(f"Could not create processing log: {exc}"); return
        self.state = UiState.BATCH_RUNNING; self._apply_state(); self.progress_bar.setRange(0, len(jobs))
        worker = BatchWorker(jobs, self.settings()); worker.progress.connect(self._batch_progress); worker.succeeded.connect(self._batch_complete)
        worker.failed.connect(self._worker_failed); self._track_worker_thread(worker, start_worker_thread(worker))

    def cancel_batch(self):
        if isinstance(self._worker, BatchWorker): self._worker.cancel(); self.cancel_button.setEnabled(False)

    def _batch_progress(self, update):
        if self._session_logger is not None: self._session_logger.log_result(update.result)
        self.progress_bar.setValue(update.current); self.current_file_label.setText(update.filename)
        self.timing_label.setText(f"Elapsed: {update.elapsed_seconds:.1f}s  Remaining: {update.eta_seconds:.1f}s")

    def _batch_complete(self, summary):
        self._close_session_logger()
        counts = {outcome: summary.count(outcome) for outcome in Outcome}
        self.outcome_label.setText(
            f"Succeeded {counts[Outcome.SUCCESS]}  Failed {counts[Outcome.FAILED]}  "
            f"Skipped {counts[Outcome.SKIPPED]}  Cancelled {counts[Outcome.CANCELLED]}  Flagged {summary.flagged}"
        )
        self._log_entries.clear()
        for result in summary.results:
            detail = result.error or "; ".join(result.warnings)
            message = f"{result.outcome.value.title()}: {result.job.source.name}" + (f" — {detail}" if detail else "")
            level = "error" if result.outcome is Outcome.FAILED else "warning" if result.warnings else "info"
            self._log_entries.append((level, message))
        self._filter_log()
        self.state = UiState.COMPLETE; self._apply_state()
        self.completion_dialog = QMessageBox(QMessageBox.Icon.Information, "Batch Complete", self.outcome_label.text(), parent=self)
        self.completion_dialog.show()
    def _worker_failed(self, message): self._close_session_logger(); self.log_view.append(f"Error: {message}"); self.state = UiState.READY_TO_PREFLIGHT if self.discovered_files else UiState.EMPTY; self._apply_state()

    def _run_defining_controls(self):
        return (
            self.input_edit, self.input_button, self.output_edit, self.output_button,
            self.preset_combo, self.save_preset_button, self.delete_preset_button,
            self.representative_combo, self.recursive_checkbox, self.preserve_structure_checkbox,
            self.background_combo, self.solid_color_edit, self.tolerance_slider,
            self.strict_checkbox, self.edge_cleanup_slider, self.halo_removal_slider,
            self.artifact_reduction_slider, self.denoise_slider, self.sharpen_slider,
            self.contrast_slider, self.upscale_combo, self.suffix_edit, self.overwrite_combo,
        )

    def _start_session_logger(self):
        self._close_session_logger()
        self._session_logger = SessionLogger(Path(self.output_edit.text()), self.settings())

    def _close_session_logger(self):
        if self._session_logger is not None:
            self._session_logger.close(); self._session_logger = None

    def _recursion_changed(self, checked):
        if self._updating_controls: return
        root = Path(self.input_edit.text())
        if root.is_dir():
            output = Path(self.output_edit.text()) if self.output_edit.text() else None
            self.set_discovered_files(discover_images(root, checked, excluded_subtree=output))

    def _output_changed(self, *_):
        root = Path(self.input_edit.text())
        if root.is_dir():
            output = Path(self.output_edit.text()) if self.output_edit.text() else None
            self.set_discovered_files(discover_images(root, self.recursive_checkbox.isChecked(), excluded_subtree=output))
        else:
            self.invalidate_approval()
        self._apply_state()

    def _track_worker_thread(self, worker, thread):
        self._worker, self._thread = worker, thread
        thread.finished.connect(lambda: self._clear_completed_worker(worker, thread))
        try:
            if not thread.isRunning():
                self._clear_completed_worker(worker, thread)
        except RuntimeError:
            self._clear_completed_worker(worker, thread)

    def _clear_completed_worker(self, worker, thread):
        if self._worker is worker and self._thread is thread:
            self._worker = None; self._thread = None

    def closeEvent(self, event):
        thread = self._thread
        try:
            running = thread is not None and thread.isRunning()
        except RuntimeError:  # Qt may already have deleted the underlying QObject.
            if self._thread is thread: self._thread = None; self._worker = None
            running = False
        if running:
            if self.state is UiState.BATCH_RUNNING and hasattr(self._worker, "cancel"):
                self._worker.cancel()
            try:
                stopped = thread.wait(10000)
            except RuntimeError:
                stopped = True
            if not stopped:
                event.ignore(); return
        self._close_session_logger(); event.accept()

    def _apply_state(self):
        state = self.state
        running = state in (UiState.PREFLIGHT_RUNNING, UiState.BATCH_RUNNING)
        for control in self._run_defining_controls(): control.setEnabled(not running)
        self.preflight_button.setEnabled(state in (UiState.READY_TO_PREFLIGHT, UiState.READY_TO_APPROVE, UiState.APPROVED, UiState.COMPLETE))
        self.approve_button.setEnabled(state is UiState.READY_TO_APPROVE); self.start_button.setEnabled(state is UiState.APPROVED)
        self.cancel_button.setEnabled(state is UiState.BATCH_RUNNING); self.open_output_button.setEnabled(bool(self.output_edit.text()) and Path(self.output_edit.text()).is_dir())

    def _choose_input(self):
        path = QFileDialog.getExistingDirectory(self, "Choose input folder")
        if path: self.input_edit.setText(path); self.set_discovered_files(discover_images(Path(path), self.recursive_checkbox.isChecked(), excluded_subtree=Path(self.output_edit.text()) if self.output_edit.text() else None))
    def _choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose output folder")
        if path: self.output_edit.setText(path); self._apply_state()
    def save_preset(self):
        name, accepted = QInputDialog.getText(self, "Save Preset", "Preset name")
        if not accepted: return
        try: self.preset_store.save(name, self.settings())
        except ValueError as exc: QMessageBox.warning(self, "Preset", str(exc)); return
        name = name.strip()
        if self.preset_combo.findText(name) < 0: self.preset_combo.addItem(name)
        self.preset_combo.setCurrentText(name)
    def load_preset(self, name):
        if not name: return
        try: value = self.preset_store.get(name)
        except KeyError: return
        self.set_settings(value); self.invalidate_approval()
    def delete_preset(self):
        name = self.preset_combo.currentText()
        if name in self.preset_store.BUILTINS:
            QMessageBox.warning(self, "Preset", "Built-in presets cannot be deleted."); return
        if QMessageBox.question(self, "Delete Preset", f"Delete '{name}'?") != QMessageBox.StandardButton.Yes: return
        try: self.preset_store.delete(name)
        except (KeyError, ValueError) as exc: QMessageBox.warning(self, "Preset", str(exc)); return
        self.preset_combo.removeItem(self.preset_combo.findText(name))
    def _filter_log(self, *_):
        selected = self.log_filter_combo.currentText()
        allowed = {"Warnings": {"warning"}, "Errors": {"error"}}.get(selected, {"info", "warning", "error"})
        self.log_view.setPlainText("\n".join(message for level, message in self._log_entries if level in allowed))
    def open_output_folder(self):
        path = Path(self.output_edit.text()).expanduser().resolve()
        if path.is_dir(): os.startfile(str(path))
    def _fit_previews(self): self.source_preview.fit(); self.result_preview.fit()
    def _actual_previews(self): self.source_preview.actual_size(); self.result_preview.actual_size()
    def _zoom_previews(self, percent): self.source_preview.zoom(percent); self.result_preview.zoom(percent)
    def _comparison_changed(self, index):
        if index == 1 and self.preview_result is not None:
            self.comparison_mode = "split"; self.source_preview.hide()
            self.result_preview.set_split(self.source_preview.rendered_image, self.result_preview.rendered_image)
        else:
            self.comparison_mode = "side_by_side"; self.source_preview.show()
            if self.preview_result is not None: self.result_preview.set_png(self.preview_result.png_bytes)
    def dragEnterEvent(self, event: QDragEnterEvent):
        if self.state in (UiState.PREFLIGHT_RUNNING, UiState.BATCH_RUNNING):
            event.ignore(); return
        if event.mimeData().hasUrls() and any(Path(url.toLocalFile()).is_dir() for url in event.mimeData().urls()): event.acceptProposedAction()
    def dropEvent(self, event: QDropEvent):
        if self.state in (UiState.PREFLIGHT_RUNNING, UiState.BATCH_RUNNING):
            event.ignore(); return
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_dir(): self.input_edit.setText(str(path)); self.set_discovered_files(discover_images(path, self.recursive_checkbox.isChecked(), excluded_subtree=Path(self.output_edit.text()) if self.output_edit.text() else None)); break
    def _load_stylesheet(self):
        path = Path(__file__).with_name("styles.qss")
        if path.exists(): self.setStyleSheet(path.read_text(encoding="utf-8"))
