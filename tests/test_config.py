import json

import pytest

from artwork_restorer.config import PresetStore, load_config, save_config
from artwork_restorer.models import (
    BackgroundMode,
    OverwritePolicy,
    ProcessingSettings,
    UpscaleMode,
)


def test_invalid_config_fields_fall_back_individually(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"strict": false, "sharpen": "bad", "suffix": "_clean"}')
    loaded = load_config(path)
    assert loaded.strict is False
    assert loaded.sharpen == 0
    assert loaded.suffix == "_clean"


def test_missing_or_malformed_config_returns_defaults(tmp_path):
    assert load_config(tmp_path / "missing.json") == ProcessingSettings()
    path = tmp_path / "broken.json"
    path.write_text("not json", encoding="utf-8")
    assert load_config(path) == ProcessingSettings()


def test_config_converts_enums_color_and_applies_strict_clamps(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "background_mode": "solid", "solid_color": [1, 2, 3],
        "upscale": "realesrgan_4x", "overwrite": "append_number",
        "sharpen": 999,
    }), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.background_mode is BackgroundMode.SOLID
    assert loaded.solid_color == (1, 2, 3)
    assert loaded.upscale is UpscaleMode.LANCZOS_4X
    assert loaded.overwrite is OverwritePolicy.APPEND_NUMBER
    assert loaded.sharpen == 20


def test_config_clamps_extreme_tolerance_and_color_channels(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"color_tolerance": 999999, "solid_color": [-10, 999, 20]}))
    loaded = load_config(path)
    assert loaded.color_tolerance == 100
    assert loaded.solid_color == (0, 255, 20)


@pytest.mark.parametrize("suffix", ["../escape", r"bad\\name", "bad/name"])
def test_invalid_suffix_filename_fragments_fall_back(tmp_path, suffix):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"suffix": suffix}), encoding="utf-8")
    assert load_config(path).suffix == "_restored"


def test_save_config_is_atomic(tmp_path):
    path = tmp_path / "config.json"
    save_config(path, ProcessingSettings())
    assert path.exists()
    assert not path.with_suffix(".json.tmp").exists()
    assert json.loads(path.read_text(encoding="utf-8"))["background_mode"] == "automatic"


def test_preset_store_protects_builtins_and_persists_user_presets(tmp_path):
    store = PresetStore(tmp_path / "presets.json")
    assert {"Strict Production", "Gentle Cleanup"} <= set(store.names())
    with pytest.raises(ValueError):
        store.save("Strict Production", ProcessingSettings(strict=False))
    store.save("My Cleanup", ProcessingSettings(strict=False, suffix="_mine"))
    reloaded = PresetStore(tmp_path / "presets.json")
    assert reloaded.get("My Cleanup").suffix == "_mine"
    assert reloaded.get("My Cleanup").strict is False
    with pytest.raises(ValueError):
        reloaded.delete("Gentle Cleanup")
    reloaded.delete("My Cleanup")
    assert "My Cleanup" not in reloaded.names()


def test_all_builtin_presets_default_rgb_controls_off(tmp_path):
    store = PresetStore(tmp_path / "presets.json")
    for name in ("Strict Production", "Gentle Cleanup"):
        value = store.get(name)
        assert (value.artifact_reduction, value.denoise, value.sharpen, value.contrast) == (0, 0, 0, 0)
