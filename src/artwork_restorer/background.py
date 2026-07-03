from __future__ import annotations

from collections.abc import Callable
from io import BytesIO

import cv2
import numpy as np
from PIL import Image

from .models import BackgroundMode, ProcessingSettings


class BackgroundModelUnavailable(RuntimeError):
    """Raised when automatic background removal cannot produce a usable mask."""


def _edge_connected(candidate: np.ndarray) -> np.ndarray:
    _, labels = cv2.connectedComponents(candidate.astype(np.uint8), connectivity=8)
    border_labels = np.unique(
        np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))
    )
    return np.isin(labels, border_labels[border_labels != 0])


def _deterministic_mask(
    rgba: np.ndarray, color: tuple[int, int, int], tolerance: int
) -> np.ndarray:
    difference = rgba[..., :3].astype(np.int16) - np.asarray(color, dtype=np.int16)
    distance = np.sqrt(np.sum(difference.astype(np.int32) ** 2, axis=2))
    removed = _edge_connected(distance <= tolerance)
    mask = rgba[..., 3].copy()
    mask[removed] = 0
    return mask


def _automatic_mask(
    rgba: np.ndarray, automatic_remove: Callable[[bytes], bytes] | None
) -> np.ndarray:
    if automatic_remove is None:
        try:
            from rembg import remove as automatic_remove
        except Exception as exc:
            raise BackgroundModelUnavailable(
                "Automatic background removal is unavailable; install rembg and its model "
                "dependencies, or choose white, solid, or existing-alpha mode."
            ) from exc

    try:
        source = BytesIO()
        Image.fromarray(rgba, "RGBA").save(source, "PNG")
        result = automatic_remove(source.getvalue())
        with Image.open(BytesIO(result)) as image:
            output = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    except BackgroundModelUnavailable:
        raise
    except Exception as exc:
        raise BackgroundModelUnavailable(
            "Automatic background removal failed; verify the rembg model installation "
            "or choose another background mode."
        ) from exc

    if output.shape[:2] != rgba.shape[:2]:
        raise BackgroundModelUnavailable(
            "Automatic background removal returned dimensions that do not match the source."
        )
    return output[..., 3].copy()


def create_alpha_mask(
    rgba: np.ndarray,
    settings: ProcessingSettings,
    automatic_remove: Callable[[bytes], bytes] | None = None,
) -> np.ndarray:
    """Create an alpha-only mask without replacing any source RGB pixels."""
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8:
        raise ValueError("rgba must be an HxWx4 uint8 array")

    if settings.background_mode == BackgroundMode.EXISTING_ALPHA:
        return rgba[..., 3].copy()
    if settings.background_mode == BackgroundMode.WHITE:
        return _deterministic_mask(rgba, (255, 255, 255), settings.color_tolerance)
    if settings.background_mode == BackgroundMode.SOLID:
        return _deterministic_mask(
            rgba, settings.solid_color, settings.color_tolerance
        )
    if settings.background_mode == BackgroundMode.AUTOMATIC:
        return _automatic_mask(rgba, automatic_remove)
    raise ValueError(f"Unsupported background mode: {settings.background_mode}")
