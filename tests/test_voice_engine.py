import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from main import (
    DesktopAgentApp,
    STT_LANGUAGE_LABELS,
    STT_MODEL_LABELS,
    TTS_ENGINE_LABELS,
)
from voice_engine import (
    TTS_ENGINE_MACOS_SAY,
    TTS_ENGINE_PIPER,
    VoiceEngine,
    VoiceOutputUnavailable,
    _find_piper_command,
    _resolve_macos_say_voice,
    available_tts_engines,
)


class PiperCommandLookupTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "This regression test uses a POSIX symlink.")
    def test_finds_piper_in_virtualenv_when_python_is_a_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            virtualenv = root / ".venv"
            virtualenv_bin = virtualenv / "bin"
            resolved_bin = root / ".tools" / "python" / "bin"
            virtualenv_bin.mkdir(parents=True)
            resolved_bin.mkdir(parents=True)

            real_python = resolved_bin / "python3"
            real_python.touch()
            python_link = virtualenv_bin / "python"
            python_link.symlink_to(real_python)
            piper_command = virtualenv_bin / "piper"
            piper_command.touch()

            with (
                patch("voice_engine.shutil.which", return_value=None),
                patch("voice_engine.sys.executable", str(python_link)),
                patch("voice_engine.sys.prefix", str(virtualenv)),
            ):
                self.assertEqual(_find_piper_command(), str(piper_command))


class VoiceEngineOptionTests(unittest.TestCase):
    def _make_engine(self, **kwargs) -> VoiceEngine:
        return VoiceEngine(
            on_transcription=lambda _text: None,
            on_state=lambda _state: None,
            on_input_error=lambda _err: None,
            on_output_error=lambda _err: None,
            **kwargs,
        )

    def test_rejects_invalid_whisper_model_on_init_and_setter(self) -> None:
        with self.assertRaises(ValueError):
            self._make_engine(whisper_model_name="invalid")
        with self.assertRaises(ValueError):
            self._make_engine(whisper_language="fr")

        engine = self._make_engine()
        try:
            self.assertEqual(engine.whisper_language, "vi")
            with self.assertRaises(ValueError):
                engine.set_whisper_model_name("invalid")
            with self.assertRaises(ValueError):
                engine.set_whisper_language("fr")
        finally:
            engine.close()

    def test_transcribe_passes_configured_language_instead_of_auto_guessing_chinese(self) -> None:
        engine = self._make_engine()
        try:
            fake_model = Mock()
            fake_model.transcribe.return_value = ([SimpleNamespace(text="mở lịch")], None)
            with patch.object(engine, "_get_whisper_model", return_value=fake_model):
                engine._transcribe_audio([0.1, 0.2])
            self.assertEqual(fake_model.transcribe.call_args.kwargs["language"], "vi")

            engine.set_whisper_language("auto")
            with patch.object(engine, "_get_whisper_model", return_value=fake_model):
                engine._transcribe_audio([0.1, 0.2])
            self.assertIsNone(fake_model.transcribe.call_args.kwargs["language"])
        finally:
            engine.close()

    def test_switch_whisper_model_resets_cached_model(self) -> None:
        engine = self._make_engine(whisper_model_name="tiny")
        try:
            engine._whisper_model = object()
            engine.set_whisper_model_name("small")
            self.assertEqual(engine.whisper_model_name, "small")
            self.assertIsNone(engine._whisper_model)
        finally:
            engine.close()

    def test_available_tts_engines_matches_platform(self) -> None:
        with patch("voice_engine.sys.platform", "darwin"):
            self.assertEqual(
                available_tts_engines(),
                (TTS_ENGINE_PIPER, TTS_ENGINE_MACOS_SAY),
            )
        with patch("voice_engine.sys.platform", "linux"):
            self.assertEqual(available_tts_engines(), (TTS_ENGINE_PIPER,))

    def test_macos_say_speaks_via_stdin_without_flag_injection(self) -> None:
        engine = self._make_engine(tts_engine=TTS_ENGINE_PIPER)
        try:
            mock_proc = Mock()
            mock_proc.communicate.return_value = ("", "")
            mock_proc.returncode = 0
            mock_proc.poll.return_value = 0

            with (
                patch("voice_engine.sys.platform", "darwin"),
                patch("voice_engine.shutil.which", return_value="/usr/bin/say"),
                patch("voice_engine._resolve_macos_say_voice", return_value="Linh"),
                patch("voice_engine.subprocess.Popen", return_value=mock_proc) as popen_mock,
            ):
                engine.set_tts_engine(TTS_ENGINE_MACOS_SAY)
                engine._speak_one("-xin chao", engine._tts_generation)

            popen_mock.assert_called_once()
            self.assertEqual(
                popen_mock.call_args.args[0],
                ["/usr/bin/say", "-v", "Linh", "-f", "-"],
            )
            mock_proc.communicate.assert_called_once_with(input="-xin chao", timeout=120)
        finally:
            engine.close()

    def test_resolve_macos_say_voice_prefers_linh_for_vietnamese(self) -> None:
        listed = (
            "Albert              en_US    # Hello\n"
            "Linh                vi_VN    # Hi my name is Linh\n"
            "Tingting            zh_CN    # Hi\n"
        )
        with (
            patch.dict(os.environ, {"MACOS_SAY_VOICE": ""}, clear=False),
            patch(
                "voice_engine.subprocess.run",
                return_value=SimpleNamespace(returncode=0, stdout=listed),
            ),
        ):
            self.assertEqual(_resolve_macos_say_voice("/usr/bin/say"), "Linh")

    def test_macos_say_rejected_outside_macos(self) -> None:
        engine = self._make_engine(tts_engine=TTS_ENGINE_PIPER)
        try:
            with patch("voice_engine.sys.platform", "win32"):
                with self.assertRaises(VoiceOutputUnavailable):
                    engine.set_tts_engine(TTS_ENGINE_MACOS_SAY)
        finally:
            engine.close()

    def test_main_ui_handlers_update_voice_engine_and_save_preferences(self) -> None:
        voice_engine = Mock()
        app = SimpleNamespace(
            _voice_engine=voice_engine,
            _selected_tts_engine=TTS_ENGINE_PIPER,
            _selected_whisper_model="base",
            _selected_whisper_language="vi",
            tts_engine_menu=Mock(),
            stt_model_menu=Mock(),
            stt_language_menu=Mock(),
            _save_ui_preferences=Mock(),
            enqueue_log=Mock(),
        )

        DesktopAgentApp._on_tts_engine_changed(app, TTS_ENGINE_LABELS[TTS_ENGINE_MACOS_SAY])
        voice_engine.set_tts_engine.assert_called_once_with(TTS_ENGINE_MACOS_SAY)
        self.assertEqual(app._selected_tts_engine, TTS_ENGINE_MACOS_SAY)
        app._save_ui_preferences.assert_called_once()

        DesktopAgentApp._on_stt_model_changed(app, STT_MODEL_LABELS["small"])
        voice_engine.set_whisper_model_name.assert_called_once_with("small")
        self.assertEqual(app._selected_whisper_model, "small")
        self.assertEqual(app._save_ui_preferences.call_count, 2)

        DesktopAgentApp._on_stt_language_changed(app, STT_LANGUAGE_LABELS["en"])
        voice_engine.set_whisper_language.assert_called_once_with("en")
        self.assertEqual(app._selected_whisper_language, "en")
        self.assertEqual(app._save_ui_preferences.call_count, 3)


if __name__ == "__main__":
    unittest.main()
