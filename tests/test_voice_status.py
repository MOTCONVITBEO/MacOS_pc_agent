import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from main import (
    BACKGROUND_MODE_APPLESCRIPT,
    BACKGROUND_MODE_OFF,
    DesktopAgentApp,
    _extract_voice_goal_text,
    _prepare_spoken_text,
)


class VoiceStatusTests(unittest.TestCase):
    def test_listening_state_is_shown_in_status_indicator(self) -> None:
        indicator = Mock()
        app = SimpleNamespace()
        app._dispatch_to_ui = lambda callback: callback()
        app._voice_state = "idle"
        app.is_listening = False
        app._is_running = False
        app._planning_running = False
        app._briefing_running = False
        app._silent_quiz_running = False
        app._face_registration_running = False
        app._activity_state = "idle"
        app._status_error_active = False
        app._status_indicator = indicator
        app._mcp_bridge = Mock(get_server_count=Mock(return_value=0))
        app._mcp_declarations = []
        app._identity_result = None
        app._refresh_silent_quiz_button = Mock()
        app.status_label = Mock()
        app.after = lambda _delay, callback: callback()
        app._set_activity_state = lambda state: DesktopAgentApp._set_activity_state(
            app, state
        )
        app._update_status_badge = lambda: DesktopAgentApp._update_status_badge(app)

        DesktopAgentApp._on_voice_state(app, "listening")

        self.assertTrue(app.is_listening)
        self.assertEqual(indicator.set_status.call_args.args, ("thinking", "Lắng nghe"))

    def _make_voice_queue_app(
        self,
        *,
        minimized_to_menu_bar: bool = False,
        silent_quiz_running: bool = False,
        background_mode: str = BACKGROUND_MODE_OFF,
    ) -> SimpleNamespace:
        speaker_var = SimpleNamespace(value=False)
        speaker_var.get = lambda: speaker_var.value
        speaker_var.set = lambda val: setattr(speaker_var, "value", bool(val))

        app = SimpleNamespace(
            _is_closing=False,
            _is_running=False,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _silent_quiz_running=silent_quiz_running,
            _minimized_to_menu_bar=minimized_to_menu_bar,
            _voice_background_context=False,
            _pending_approval=None,
            _input_queue=queue.Queue(),
            _input_queue_scheduled=False,
            _dispatch_to_ui=lambda callback: callback(),
            _set_activity_state=Mock(),
            _restore_main_window=Mock(),
            _save_ui_preferences=Mock(),
            _submit_prompt=Mock(),
            _schedule_input_queue_drain=Mock(),
            enqueue_log=Mock(),
            is_listening=False,
            voice_output_enabled=False,
            speaker_mode_var=speaker_var,
            prompt_box=Mock(),
            background_mode_menu=Mock(get=Mock(return_value=background_mode)),
            state=Mock(return_value="withdrawn" if minimized_to_menu_bar else "normal"),
        )
        app._is_in_menu_bar = lambda: DesktopAgentApp._is_in_menu_bar(app)
        app._is_background_voice_context = (
            lambda: DesktopAgentApp._is_background_voice_context(app)
        )
        app._enable_speaker_for_voice_response = (
            lambda: DesktopAgentApp._enable_speaker_for_voice_response(app)
        )
        app._enqueue_user_input = lambda *args, **kwargs: (
            DesktopAgentApp._enqueue_user_input(app, *args, **kwargs)
        )
        return app

    def test_voice_in_menu_bar_skips_restore_skips_plan_and_enables_speaker(self) -> None:
        app = self._make_voice_queue_app(minimized_to_menu_bar=True)

        DesktopAgentApp._on_voice_transcription(app, "Mở ghi chú")
        DesktopAgentApp._drain_input_queue(app)

        app._restore_main_window.assert_not_called()
        self.assertTrue(app.voice_output_enabled)
        self.assertTrue(app.speaker_mode_var.get())
        app._save_ui_preferences.assert_called_once_with()
        app._submit_prompt.assert_called_once_with(
            force_skip_plan=False,
            quiz_mode=False,
            input_text="Mở ghi chú",
            skip_plan_only=True,
        )

    def test_voice_in_background_mode_skips_restore_skips_plan_and_enables_speaker(self) -> None:
        app = self._make_voice_queue_app(background_mode=BACKGROUND_MODE_APPLESCRIPT)

        DesktopAgentApp._on_voice_transcription(app, "Kiểm tra email")
        DesktopAgentApp._drain_input_queue(app)

        app._restore_main_window.assert_not_called()
        self.assertTrue(app.voice_output_enabled)
        self.assertTrue(app.speaker_mode_var.get())
        app._submit_prompt.assert_called_once_with(
            force_skip_plan=False,
            quiz_mode=False,
            input_text="Kiểm tra email",
            skip_plan_only=True,
        )

    def test_voice_triggered_during_silent_quiz_stays_hidden_and_enables_speaker(self) -> None:
        app = self._make_voice_queue_app(silent_quiz_running=True)
        app._voice_background_context = True
        DesktopAgentApp._on_voice_transcription(app, "Đọc kết quả")
        app._silent_quiz_running = False

        DesktopAgentApp._drain_input_queue(app)

        app._restore_main_window.assert_not_called()
        self.assertTrue(app.voice_output_enabled)
        app._submit_prompt.assert_called_once_with(
            force_skip_plan=False,
            quiz_mode=False,
            input_text="Đọc kết quả",
            skip_plan_only=True,
        )

    def test_voice_in_foreground_restores_window_and_keeps_plan(self) -> None:
        app = self._make_voice_queue_app()

        DesktopAgentApp._on_voice_transcription(app, "Mở Safari")
        DesktopAgentApp._drain_input_queue(app)

        app._restore_main_window.assert_called_once_with()
        self.assertFalse(app.voice_output_enabled)
        app._submit_prompt.assert_called_once_with(
            force_skip_plan=False,
            quiz_mode=False,
            input_text="Mở Safari",
            skip_plan_only=False,
        )

    def test_voice_transcription_extracts_and_fills_goal_box_immediately(self) -> None:
        app = self._make_voice_queue_app(background_mode=BACKGROUND_MODE_APPLESCRIPT)
        app.prompt_box.cget = Mock(return_value="normal")

        DesktopAgentApp._on_voice_transcription(app, '  "Mở   Safari giúp tôi"  ')

        app.prompt_box.delete.assert_called_with("1.0", "end")
        app.prompt_box.insert.assert_called_with("1.0", "Mở Safari giúp tôi")
        self.assertEqual(
            _extract_voice_goal_text('  "Mở   Safari giúp tôi"  '),
            "Mở Safari giúp tôi",
        )

    def test_prepare_spoken_text_extracts_readable_text_and_strips_tool_json(self) -> None:
        raw = (
            "## Kết quả\n"
            "- Đã mở [Google](https://google.com) thành công.\n"
            "```json\n"
            '{"tool": "playwright_navigate", "args": {"url": "https://google.com"}}\n'
            "```\n"
            '{"tool": "observe_screen", "args": {}}'
        )
        self.assertEqual(
            _prepare_spoken_text(raw),
            "Kết quả Đã mở Google thành công.",
        )
        self.assertEqual(
            _prepare_spoken_text('```json\n{"tool": "mouse_click", "args": {"x": 10}}\n```'),
            "",
        )

    def test_enqueue_log_speaks_extracted_ai_text_in_background_menu_and_silent_quiz(self) -> None:
        for mode_kwargs in (
            {"minimized_to_menu_bar": True, "silent_quiz_running": False, "background_mode": BACKGROUND_MODE_OFF},
            {"minimized_to_menu_bar": False, "silent_quiz_running": False, "background_mode": BACKGROUND_MODE_APPLESCRIPT},
            {"minimized_to_menu_bar": False, "silent_quiz_running": True, "background_mode": BACKGROUND_MODE_OFF},
        ):
            voice_engine = Mock()
            app = SimpleNamespace(
                _log_queue=queue.Queue(),
                _silent_quiz_running=mode_kwargs["silent_quiz_running"],
                _minimized_to_menu_bar=mode_kwargs["minimized_to_menu_bar"],
                background_mode_menu=Mock(get=Mock(return_value=mode_kwargs["background_mode"])),
                state=Mock(return_value="withdrawn" if mode_kwargs["minimized_to_menu_bar"] else "normal"),
                voice_output_enabled=False,
                _voice_engine=voice_engine,
                _append_history_log=Mock(),
                _record_error=Mock(),
            )
            app._is_in_menu_bar = lambda: DesktopAgentApp._is_in_menu_bar(app)
            app._is_background_voice_context = (
                lambda: DesktopAgentApp._is_background_voice_context(app)
            )

            DesktopAgentApp.enqueue_log(
                app,
                "[AI] **Câu 1**: Đáp án đúng là **B**. Xem [tài liệu](https://example.com)",
            )
            voice_engine.speak.assert_called_once_with(
                "Câu 1: Đáp án đúng là B. Xem tài liệu"
            )


if __name__ == "__main__":
    unittest.main()
