from artwork_restorer.models import ProcessingSettings, UpscaleMode


def test_strict_settings_clamp_color_affecting_controls():
    settings = ProcessingSettings(
        strict=True, sharpen=90, denoise=80, contrast=30,
        artifact_reduction=70, upscale=UpscaleMode.REALESRGAN_2X,
    ).strict_safe()
    assert settings.sharpen == 20
    assert settings.denoise == 15
    assert settings.contrast == 10
    assert settings.artifact_reduction == 30
    assert settings.upscale == UpscaleMode.LANCZOS_2X


def test_non_strict_settings_are_not_clamped():
    settings = ProcessingSettings(strict=False, sharpen=70)
    assert settings.strict_safe().sharpen == 70
