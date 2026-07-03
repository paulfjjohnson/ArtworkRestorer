import numpy as np
import pytest

from artwork_restorer.enhance import (
    UpscalerUnavailable,
    _kernel_for_control,
    clean_alpha,
    enhance_rgba,
    upscale_rgba,
)
from artwork_restorer.models import ProcessingSettings, UpscaleMode


def _rgba() -> np.ndarray:
    rgba = np.arange(6 * 8 * 4, dtype=np.uint8).reshape(6, 8, 4)
    rgba[:, :, 3] = np.where(np.indices((6, 8))[1] < 4, 255, 0)
    return rgba


def test_alpha_only_cleanup_does_not_change_rgb():
    rgba = _rgba()
    output = enhance_rgba(
        rgba,
        ProcessingSettings(edge_cleanup=15, halo_removal=5, artifact_reduction=0, sharpen=0),
    )
    assert np.array_equal(output[:, :, :3], rgba[:, :, :3])


def test_zero_alpha_controls_are_an_exact_noop():
    alpha = _rgba()[:, :, 3]
    assert np.array_equal(clean_alpha(alpha, 0, 0), alpha)


@pytest.mark.parametrize("control, expected", [(1, 3), (13, 5), (25, 7)])
def test_edge_cleanup_maps_validated_range_to_distinct_bounded_kernels(control, expected):
    assert _kernel_for_control(control, 25) == expected


@pytest.mark.parametrize("control, expected", [(1, 3), (10, 5), (20, 7)])
def test_halo_removal_maps_validated_range_to_distinct_bounded_kernels(control, expected):
    assert _kernel_for_control(control, 20) == expected


def test_lanczos_2x_doubles_dimensions():
    output = upscale_rgba(np.zeros((10, 20, 4), dtype=np.uint8), UpscaleMode.LANCZOS_2X)
    assert output.shape == (20, 40, 4)


def test_none_upscale_returns_equal_independent_array():
    rgba = _rgba()
    output = upscale_rgba(rgba, UpscaleMode.NONE)
    assert np.array_equal(output, rgba)
    assert output is not rgba


def test_realesrgan_requires_explicit_injected_engine():
    with pytest.raises(UpscalerUnavailable):
        upscale_rgba(np.zeros((2, 2, 4), dtype=np.uint8), UpscaleMode.REALESRGAN_2X)


@pytest.mark.parametrize("bad", [np.zeros((4, 4, 3), dtype=np.uint8), np.zeros((4, 4, 4))])
def test_rejects_invalid_rgba_input(bad):
    with pytest.raises(ValueError):
        enhance_rgba(bad, ProcessingSettings())


def test_learned_upscaler_output_is_validated():
    def wrong_size(rgba, scale):
        return np.zeros((3, 3, 4), dtype=np.uint8)

    with pytest.raises(ValueError, match="shape"):
        upscale_rgba(np.zeros((2, 2, 4), dtype=np.uint8), UpscaleMode.REALESRGAN_2X, wrong_size)
