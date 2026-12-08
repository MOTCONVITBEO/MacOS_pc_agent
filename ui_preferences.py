"""Persistent local preferences for desktop UI controls."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from assistant_identity import PROFILE_DIR
from voice_engine import (
    DEFAULT_WHISPER_LANGUAGE,
    DEFAULT_WHISPER_MODEL,
    SUPPORTED_TTS_ENGINES,
    SUPPORTED_WHISPER_LANGUAGES,
    SUPPORTED_WHISPER_MODELS,
    TTS_ENGINE_PIPER,
)

PREFERENCES_PATH = PROFILE_DIR / "ui_preferences.json"


class UIPreferencesError(RuntimeError):
    """Raised when local UI preferences cannot be read or written."""


@dataclass(frozen=True)
class UIPreferences:
    always_on_top: bool = True
    confirm_cli: bool = False
    speaker_mode: bool = False
    playwright_use_extension: bool = True
    show_menu_status_text: bool = True
    tts_engine: str = TTS_ENGINE_PIPER
    whisper_model: str = DEFAULT_WHISPER_MODEL
    whisper_language: str = DEFAULT_WHISPER_LANGUAGE


def _validate_preferences(preferences: UIPreferences) -> None:
    for field_name in (
        "always_on_top",
        "confirm_cli",
        "speaker_mode",
        "playwright_use_extension",
        "show_menu_status_text",
    ):
        if not isinstance(getattr(preferences, field_name), bool):
            raise UIPreferencesError(f"UI preference {field_name!r} must be true or false.")
    if (
        not isinstance(preferences.tts_engine, str)
        or preferences.tts_engine not in SUPPORTED_TTS_ENGINES
    ):
        raise UIPreferencesError(
            f"UI preference 'tts_engine' must be one of {SUPPORTED_TTS_ENGINES}."
        )
    if (
        not isinstance(preferences.whisper_model, str)
        or preferences.whisper_model not in SUPPORTED_WHISPER_MODELS
    ):
        raise UIPreferencesError(
            f"UI preference 'whisper_model' must be one of {SUPPORTED_WHISPER_MODELS}."
        )
    if (
        not isinstance(preferences.whisper_language, str)
        or preferences.whisper_language not in SUPPORTED_WHISPER_LANGUAGES
    ):
        raise UIPreferencesError(
            f"UI preference 'whisper_language' must be one of {SUPPORTED_WHISPER_LANGUAGES}."
        )


def load_ui_preferences(path: str | Path = PREFERENCES_PATH) -> UIPreferences:
    preferences_path = Path(path).expanduser()
    if not preferences_path.exists():
        return UIPreferences()

    try:
        value: Any = json.loads(preferences_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UIPreferencesError(
            f"Could not read UI preferences from {preferences_path}: {exc}"
        ) from exc
    if not isinstance(value, dict):
        raise UIPreferencesError("UI preferences must be a JSON object.")

    defaults = asdict(UIPreferences())
    parsed: dict[str, Any] = {}
    for name, default in defaults.items():
        parsed[name] = value.get(name, default)
    preferences = UIPreferences(**parsed)
    _validate_preferences(preferences)
    return preferences


def save_ui_preferences(
    preferences: UIPreferences,
    path: str | Path = PREFERENCES_PATH,
) -> None:
    if not isinstance(preferences, UIPreferences):
        raise TypeError("preferences must be a UIPreferences instance.")
    _validate_preferences(preferences)

    preferences_path = Path(path).expanduser()
    temporary_path = preferences_path.with_name(f".{preferences_path.name}.tmp")
    try:
        preferences_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary_path.write_text(
            json.dumps(asdict(preferences), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if os.name == "posix":
            os.chmod(temporary_path, 0o600)
        temporary_path.replace(preferences_path)
        if os.name == "posix":
            os.chmod(preferences_path, 0o600)
    except OSError as exc:
        raise UIPreferencesError(
            f"Could not save UI preferences to {preferences_path}: {exc}"
        ) from exc
    finally:
        if temporary_path.exists():
            try:
                temporary_path.unlink()
            except OSError as exc:
                raise UIPreferencesError(
                    f"Could not remove temporary UI preferences file "
                    f"{temporary_path}: {exc}"
                ) from exc
