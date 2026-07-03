"""Deterministic, channel-safe artwork enhancement utilities."""

from collections.abc import Callable

import cv2
import numpy as np

from .models import ProcessingSettings, UpscaleMode


class UpscalerUnavailable(RuntimeError):
    """Raised when a learned upscale mode has no injected implementation."""


def _rgba_array(rgba: np.ndarray) -> None:
    if not isinstance(rgba, np.ndarray) or rgba.dtype != np.uint8 or rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("expected an HxWx4 uint8 RGBA array")


def _control(value: int) -> float:
    return min(max(float(value), 0.0), 100.0) / 100.0


def _kernel_for_control(value: int, validated_maximum: int, maximum_kernel: int = 7) -> int:
    """Map a validated control range onto bounded odd morphology kernels."""
    if value <= 0:
        return 1
    strength = min(float(value), float(validated_maximum)) / validated_maximum
    steps = (maximum_kernel - 3) // 2
    return 3 + 2 * min(int(strength * steps + 0.5), steps)


def clean_alpha(alpha: np.ndarray, edge_cleanup: int, halo_removal: int) -> np.ndarray:
    """Clean and lightly feather an alpha mask without touching color channels."""
    if not isinstance(alpha, np.ndarray) or alpha.dtype != np.uint8 or alpha.ndim != 2:
        raise ValueError("expected an HxW uint8 alpha array")
    if edge_cleanup <= 0 and halo_removal <= 0:
        return alpha.copy()

    cleaned = alpha.copy()
    if edge_cleanup > 0:
        size = _kernel_for_control(edge_cleanup, 25)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, kernel)
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)
    if halo_removal > 0:
        size = _kernel_for_control(halo_removal, 20)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        cleaned = cv2.erode(cleaned, kernel, iterations=1)
    return cv2.GaussianBlur(cleaned, (3, 3), 0.5)


def _unsharp(rgb: np.ndarray, amount: float) -> np.ndarray:
    blurred = cv2.GaussianBlur(rgb, (0, 0), 1.0)
    return np.clip(cv2.addWeighted(rgb, 1.0 + amount, blurred, -amount, 0), 0, 255).astype(np.uint8)


def enhance_rgba(rgba: np.ndarray, settings: ProcessingSettings) -> np.ndarray:
    """Apply explicitly enabled deterministic alpha and RGB operations."""
    _rgba_array(rgba)
    rgb = rgba[:, :, :3].copy()
    alpha = clean_alpha(rgba[:, :, 3], settings.edge_cleanup, settings.halo_removal)

    reduction = max(settings.artifact_reduction, settings.denoise)
    if reduction > 0:
        strength = 2.0 + 8.0 * _control(reduction)
        rgb = cv2.bilateralFilter(rgb, 5, strength, strength)
    if settings.sharpen > 0:
        rgb = _unsharp(rgb, 0.8 * _control(settings.sharpen))
    if settings.contrast != 0:
        amount = min(max(float(settings.contrast), -100.0), 100.0) / 100.0
        rgb = np.clip((rgb.astype(np.float32) - 127.5) * (1.0 + amount) + 127.5, 0, 255).astype(np.uint8)
    return np.dstack((rgb, alpha))


clean_and_enhance = enhance_rgba


def upscale_rgba(
    rgba: np.ndarray,
    mode: UpscaleMode,
    realesrgan: Callable[[np.ndarray, int], np.ndarray] | None = None,
) -> np.ndarray:
    """Upscale RGBA while keeping RGB and alpha interpolation independent."""
    _rgba_array(rgba)
    mode = UpscaleMode(mode)
    if mode == UpscaleMode.NONE:
        return rgba.copy()

    scale = 2 if mode in (UpscaleMode.LANCZOS_2X, UpscaleMode.REALESRGAN_2X) else 4
    expected = (rgba.shape[0] * scale, rgba.shape[1] * scale, 4)
    if mode in (UpscaleMode.REALESRGAN_2X, UpscaleMode.REALESRGAN_4X):
        if realesrgan is None:
            raise UpscalerUnavailable("Real-ESRGAN requires an explicitly injected engine")
        output = realesrgan(rgba.copy(), scale)
        if not isinstance(output, np.ndarray) or output.dtype != np.uint8 or output.shape != expected:
            raise ValueError(f"learned upscaler must return uint8 RGBA with shape {expected}")
        return output

    size = (expected[1], expected[0])
    rgb = cv2.resize(rgba[:, :, :3], size, interpolation=cv2.INTER_LANCZOS4)
    alpha = cv2.resize(rgba[:, :, 3], size, interpolation=cv2.INTER_LINEAR)
    return np.dstack((rgb, alpha)).astype(np.uint8, copy=False)
