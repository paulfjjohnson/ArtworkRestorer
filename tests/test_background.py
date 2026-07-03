from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from artwork_restorer.background import BackgroundModelUnavailable, create_alpha_mask
from artwork_restorer.models import BackgroundMode, ProcessingSettings


def test_white_mode_keeps_enclosed_white_artwork():
    rgba = np.zeros((9, 9, 4), dtype=np.uint8)
    rgba[:] = (255, 255, 255, 255)
    rgba[2:7, 2:7, :3] = (0, 0, 0)
    rgba[4, 4, :3] = (255, 255, 255)

    mask = create_alpha_mask(
        rgba, ProcessingSettings(background_mode=BackgroundMode.WHITE)
    )

    assert mask[0, 0] == 0
    assert mask[4, 4] == 255


def test_solid_mode_uses_configured_color_and_tolerance():
    rgba = np.full((5, 5, 4), (20, 30, 40, 255), dtype=np.uint8)
    rgba[2, 2, :3] = (80, 90, 100)
    settings = ProcessingSettings(
        background_mode=BackgroundMode.SOLID,
        solid_color=(22, 30, 40),
        color_tolerance=3,
    )

    mask = create_alpha_mask(rgba, settings)

    assert mask[0, 0] == 0
    assert mask[2, 2] == 255


def test_existing_alpha_returns_input_alpha_unchanged():
    rgba = np.zeros((2, 3, 4), dtype=np.uint8)
    rgba[..., 3] = ((0, 64, 128), (192, 240, 255))

    mask = create_alpha_mask(
        rgba, ProcessingSettings(background_mode=BackgroundMode.EXISTING_ALPHA)
    )

    assert mask.dtype == np.uint8
    np.testing.assert_array_equal(mask, rgba[..., 3])


def test_automatic_mode_uses_returned_alpha_but_not_returned_rgb():
    rgba = np.full((4, 4, 4), (10, 20, 30, 255), dtype=np.uint8)

    def fake_remove(source: bytes) -> bytes:
        with Image.open(BytesIO(source)) as image:
            assert image.convert("RGBA").getpixel((0, 0)) == (10, 20, 30, 255)
        result = Image.new("RGBA", (4, 4), (250, 0, 0, 123))
        stream = BytesIO()
        result.save(stream, "PNG")
        return stream.getvalue()

    mask = create_alpha_mask(rgba, ProcessingSettings(), fake_remove)

    assert np.all(mask == 123)


def test_automatic_mode_rejects_wrong_sized_result():
    rgba = np.zeros((4, 4, 4), dtype=np.uint8)

    def fake_remove(_: bytes) -> bytes:
        stream = BytesIO()
        Image.new("RGBA", (2, 2)).save(stream, "PNG")
        return stream.getvalue()

    with pytest.raises(BackgroundModelUnavailable, match="dimensions"):
        create_alpha_mask(rgba, ProcessingSettings(), fake_remove)
