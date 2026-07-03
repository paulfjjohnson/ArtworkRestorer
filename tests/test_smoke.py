from pathlib import Path

from artwork_restorer.config import load_config
from artwork_restorer.models import OverwritePolicy


def test_package_imports_without_optional_realesrgan():
    import artwork_restorer.cli  # noqa: F401
    import artwork_restorer.main  # noqa: F401


def test_default_config_is_strict():
    settings = load_config(Path("config.json"))

    assert settings.strict is True
    assert settings.overwrite == OverwritePolicy.SKIP
