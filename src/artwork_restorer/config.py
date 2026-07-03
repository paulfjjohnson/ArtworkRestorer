"""Validated, atomic persistence for settings and named presets."""

from dataclasses import fields
from enum import Enum
import json
from pathlib import Path
from typing import Any

from .models import BackgroundMode, OverwritePolicy, ProcessingSettings, UpscaleMode


_ENUM_FIELDS = {
    "background_mode": BackgroundMode,
    "upscale": UpscaleMode,
    "overwrite": OverwritePolicy,
}
_BOOL_FIELDS = {"strict", "recursive", "preserve_structure"}
_INT_FIELDS = {
    "edge_cleanup", "halo_removal", "artifact_reduction", "denoise",
    "sharpen", "contrast", "color_tolerance",
}
_FORBIDDEN_SUFFIX_CHARACTERS = frozenset('<>:"/\\|?*')


def valid_suffix(value: object) -> bool:
    return (
        isinstance(value, str)
        and ".." not in value
        and not any(character in _FORBIDDEN_SUFFIX_CHARACTERS for character in value)
        and not any(ord(character) < 32 for character in value)
    )


def settings_to_dict(settings: ProcessingSettings) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in fields(settings):
        value = getattr(settings, field.name)
        if isinstance(value, Enum):
            value = value.value
        elif isinstance(value, tuple):
            value = list(value)
        result[field.name] = value
    return result


def _settings_from_mapping(payload: object) -> ProcessingSettings:
    defaults = ProcessingSettings()
    if not isinstance(payload, dict):
        return defaults
    values: dict[str, Any] = {}
    for field in fields(defaults):
        name = field.name
        if name not in payload:
            continue
        candidate = payload[name]
        try:
            if name in _ENUM_FIELDS:
                candidate = _ENUM_FIELDS[name](candidate)
            elif name in _BOOL_FIELDS:
                if type(candidate) is not bool:
                    continue
            elif name in _INT_FIELDS:
                if type(candidate) is not int:
                    continue
            elif name == "solid_color":
                if not (
                    isinstance(candidate, (list, tuple))
                    and len(candidate) == 3
                    and all(type(channel) is int and 0 <= channel <= 255 for channel in candidate)
                ):
                    continue
                candidate = tuple(candidate)
            elif name == "suffix":
                if not valid_suffix(candidate):
                    continue
            values[name] = candidate
        except (TypeError, ValueError):
            continue
    return ProcessingSettings(**values).strict_safe()


def load_config(path: Path) -> ProcessingSettings:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ProcessingSettings()
    return _settings_from_mapping(payload)


def save_config(path: Path, settings: ProcessingSettings) -> None:
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(json.dumps(settings_to_dict(settings), indent=2), encoding="utf-8")
    temporary.replace(path)


class PresetStore:
    """Persistent user presets layered over immutable built-in presets."""

    BUILTINS = {
        "Strict Production": ProcessingSettings(),
        "Gentle Cleanup": ProcessingSettings(
            edge_cleanup=5, halo_removal=3, artifact_reduction=5, sharpen=5
        ),
    }

    def __init__(self, path: Path):
        self.path = Path(path)
        self._users = self._load_users()

    def _load_users(self) -> dict[str, ProcessingSettings]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}
        if not isinstance(payload, dict):
            return {}
        return {
            name: _settings_from_mapping(value)
            for name, value in payload.items()
            if isinstance(name, str) and name.strip() and name not in self.BUILTINS
        }

    def _persist(self) -> None:
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.parent.mkdir(parents=True, exist_ok=True)
        payload = {name: settings_to_dict(value) for name, value in self._users.items()}
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def names(self) -> tuple[str, ...]:
        return tuple(self.BUILTINS) + tuple(sorted(self._users, key=str.casefold))

    def get(self, name: str) -> ProcessingSettings:
        if name in self.BUILTINS:
            return self.BUILTINS[name]
        return self._users[name]

    def save(self, name: str, settings: ProcessingSettings) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Preset name cannot be empty")
        if name in self.BUILTINS:
            raise ValueError(f"Built-in preset is read-only: {name}")
        self._users[name] = settings.strict_safe()
        self._persist()

    def delete(self, name: str) -> None:
        if name in self.BUILTINS:
            raise ValueError(f"Built-in preset is read-only: {name}")
        del self._users[name]
        self._persist()
