from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from artwork_restorer.gui import MainWindow, UiState
from artwork_restorer.models import ProcessingSettings
from artwork_restorer.processor import PreviewResult


def _preview_result():
    return PreviewResult(b"not-an-image", b"not-an-image", (10, 10), (20, 20))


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
