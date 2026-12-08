import json
import tempfile
import unittest
from pathlib import Path

from ui_preferences import (
    UIPreferences,
    UIPreferencesError,
    load_ui_preferences,
    save_ui_preferences,
)


class UIPreferencesTests(unittest.TestCase):
    def test_missing_file_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "ui_preferences.json"
            self.assertEqual(load_ui_preferences(path), UIPreferences())

    def test_preferences_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "profile" / "ui_preferences.json"
            expected = UIPreferences(
                always_on_top=False,
                confirm_cli=True,
                speaker_mode=True,
                playwright_use_extension=False,
                show_menu_status_text=False,
                tts_engine="macos_say",
                whisper_model="small",
                whisper_language="en",
            )

            save_ui_preferences(expected, path)

            self.assertEqual(load_ui_preferences(path), expected)
            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                {
                    "always_on_top": False,
                    "confirm_cli": True,
                    "speaker_mode": True,
                    "playwright_use_extension": False,
                    "show_menu_status_text": False,
                    "tts_engine": "macos_say",
                    "whisper_model": "small",
                    "whisper_language": "en",
                },
            )

    def test_legacy_file_without_voice_fields_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "ui_preferences.json"
            path.write_text(
                '{"always_on_top": false, "confirm_cli": true, "speaker_mode": true}',
                encoding="utf-8",
            )

            self.assertEqual(
                load_ui_preferences(path),
                UIPreferences(
                    always_on_top=False,
                    confirm_cli=True,
                    speaker_mode=True,
                    tts_engine="piper",
                    whisper_model="base",
                    whisper_language="vi",
                ),
            )

    def test_invalid_preference_value_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "ui_preferences.json"
            path.write_text('{"confirm_cli": "yes"}', encoding="utf-8")

            with self.assertRaises(UIPreferencesError):
                load_ui_preferences(path)

    def test_invalid_voice_preferences_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "ui_preferences.json"
            path.write_text('{"tts_engine": "unknown"}', encoding="utf-8")
            with self.assertRaises(UIPreferencesError):
                load_ui_preferences(path)

            path.write_text('{"whisper_model": "large-v3"}', encoding="utf-8")
            with self.assertRaises(UIPreferencesError):
                load_ui_preferences(path)

            path.write_text('{"whisper_language": "zh"}', encoding="utf-8")
            with self.assertRaises(UIPreferencesError):
                load_ui_preferences(path)

            with self.assertRaises(UIPreferencesError):
                save_ui_preferences(UIPreferences(whisper_model="invalid"), path)


if __name__ == "__main__":
    unittest.main()
