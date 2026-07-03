from artwork_restorer.models import BackgroundMode, ProcessingSettings, UpscaleMode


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


def test_all_direct_settings_are_validated_to_safe_limits():
    value = ProcessingSettings(
        edge_cleanup=-99, halo_removal=999, artifact_reduction=999,
        denoise=-3, sharpen=999, contrast=-999, color_tolerance=999,
        solid_color=(-20, 300, 1), suffix="../escape",
    ).strict_safe()
    assert value.edge_cleanup == 0 and value.halo_removal == 20
    assert value.artifact_reduction == 30 and value.denoise == 0
    assert value.sharpen == 20 and value.contrast == -10
    assert value.color_tolerance == 100
    assert value.solid_color == (0, 255, 1)
    assert value.suffix == "_restored"


def test_default_strict_rgb_controls_are_disabled():
    value = ProcessingSettings()
    assert (value.artifact_reduction, value.denoise, value.sharpen, value.contrast) == (0, 0, 0, 0)
