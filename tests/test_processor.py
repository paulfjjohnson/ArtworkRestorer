from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import numpy as np
from PIL import Image

from artwork_restorer.models import (
    BackgroundMode,
    FileJob,
    Outcome,
    OverwritePolicy,
    ProcessingSettings,
)
from artwork_restorer.processor import process_file, render_preview


def _write_image(path: Path, size=(16, 12), color=(40, 80, 120)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


def _automatic(alpha: np.ndarray):
    def remove(source: bytes) -> bytes:
        with Image.open(BytesIO(source)) as image:
            result = image.convert("RGBA")
        result.putalpha(Image.fromarray(alpha.astype(np.uint8)))
        output = BytesIO()
        result.save(output, "PNG")
        return output.getvalue()
    return remove


def test_process_file_writes_rgba_png_atomically(tmp_path):
    source = _write_image(tmp_path / "source.jpg")
    destination = tmp_path / "out" / "source_restored.png"
    result = process_file(
        FileJob(source, destination, Path("source.jpg")),
        ProcessingSettings(background_mode=BackgroundMode.WHITE),
    )

    with Image.open(destination) as output:
        assert output.mode == "RGBA"
        assert output.size == (16, 12)
    assert result.outcome == Outcome.SUCCESS
    assert not destination.with_suffix(".png.tmp").exists()


def test_failed_encode_does_not_replace_existing_output(tmp_path, monkeypatch):
    source = _write_image(tmp_path / "source.jpg")
    destination = tmp_path / "restored.png"
    destination.write_bytes(b"original")
    monkeypatch.setattr(
        "artwork_restorer.processor._save_png", Mock(side_effect=OSError("disk full"))
    )

    result = process_file(
        FileJob(source, destination, Path("source.jpg")),
        ProcessingSettings(
            background_mode=BackgroundMode.EXISTING_ALPHA,
            overwrite=OverwritePolicy.OVERWRITE,
        ),
    )

    assert result.outcome == Outcome.FAILED
    assert result.error == "OSError: disk full"
    assert destination.read_bytes() == b"original"


def test_skip_existing_happens_before_source_is_loaded(tmp_path):
    destination = tmp_path / "restored.png"
    destination.write_bytes(b"existing")
    job = FileJob(tmp_path / "missing.jpg", destination, Path("missing.jpg"))

    result = process_file(job, ProcessingSettings(overwrite=OverwritePolicy.SKIP))

    assert result.outcome == Outcome.SKIPPED
    assert result.error is None


def test_preview_returns_png_without_writing_and_preserves_dimensions(tmp_path):
    source = _write_image(tmp_path / "source.jpg", size=(9, 7))
    result = render_preview(
        source, ProcessingSettings(background_mode=BackgroundMode.EXISTING_ALPHA)
    )

    with Image.open(BytesIO(result.png_bytes)) as image:
        assert image.mode == "RGBA"
        assert image.size == (9, 7)
    assert result.source_size == (9, 7)
    assert result.output_size == (9, 7)


def test_default_strict_processing_preserves_retained_rgb_byte_for_byte(tmp_path):
    source = tmp_path / "source.png"
    rgb = np.arange(12 * 16 * 3, dtype=np.uint8).reshape(12, 16, 3)
    Image.fromarray(rgb, "RGB").save(source)
    result = render_preview(source, ProcessingSettings(), _automatic(np.full((12, 16), 255, np.uint8)))
    with Image.open(BytesIO(result.png_bytes)) as output:
        actual = np.asarray(output.convert("RGBA"))
    assert np.array_equal(actual[..., :3][actual[..., 3] > 0], rgb[actual[..., 3] > 0])


def test_warns_when_retained_foreground_is_under_one_percent(tmp_path):
    source = _write_image(tmp_path / "source.png", size=(100, 100))
    alpha = np.zeros((100, 100), dtype=np.uint8)
    alpha[:5, :5] = 255

    result = render_preview(source, ProcessingSettings(edge_cleanup=0, halo_removal=0), _automatic(alpha))

    assert any("under 1%" in warning for warning in result.warnings)


def test_warns_when_over_98_percent_of_opaque_source_is_removed(tmp_path):
    source = _write_image(tmp_path / "source.png", size=(100, 100))
    alpha = np.zeros((100, 100), dtype=np.uint8)
    alpha[:10, :10] = 255

    result = render_preview(source, ProcessingSettings(edge_cleanup=0, halo_removal=0), _automatic(alpha))

    assert any("over 98%" in warning for warning in result.warnings)


def test_warns_when_removal_adds_under_point_one_percent_transparency(tmp_path):
    source = _write_image(tmp_path / "source.png", size=(100, 100))
    alpha = np.full((100, 100), 255, dtype=np.uint8)
    alpha[0, 0] = 0

    result = render_preview(source, ProcessingSettings(edge_cleanup=0, halo_removal=0), _automatic(alpha))

    assert any("under 0.1%" in warning for warning in result.warnings)
