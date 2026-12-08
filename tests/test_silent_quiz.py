import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from main import DesktopAgentApp, run_react_agent


class SilentQuizTests(unittest.TestCase):
    def test_start_logs_progress_before_worker_runs(self) -> None:
        model = SimpleNamespace(
            selection_label="Gemini test model",
            provider_key="gemini",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        app = SimpleNamespace(
            _is_closing=False,
            _silent_quiz_running=False,
            _is_running=False,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _pending_approval=None,
            model_combo=Mock(get=Mock(return_value=model.selection_label)),
            _model_configs=[model],
            enqueue_log=Mock(),
            _start_history_session=Mock(),
            _stop_event=Mock(),
            _silent_quiz_had_error=False,
            _get_silent_quiz_model_config=Mock(return_value=model),
            _set_activity_state=Mock(),
            _set_running_ui=Mock(),
            _silent_quiz_worker=Mock(),
            state=Mock(return_value="normal"),
            _minimize_to_menu_bar=Mock(),
        )
        worker = Mock()

        with (
            patch("main.load_gemini_api_keys", return_value=["test-key"]),
            patch("main.threading.Thread", return_value=worker),
        ):
            result = DesktopAgentApp._start_silent_quiz(app)

        self.assertEqual(result, "break")
        app.enqueue_log.assert_called_once_with(
            "[Silent Quiz] Đang chuyển ứng dụng vào Menu Bar, xác minh người dùng "
            "và chuẩn bị chụp toàn màn hình."
        )
        app._minimize_to_menu_bar.assert_called_once_with()
        worker.start.assert_called_once_with()

    def test_busy_start_explains_why_quiz_did_not_start(self) -> None:
        app = SimpleNamespace(
            _is_closing=False,
            _silent_quiz_running=False,
            _is_running=True,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _pending_approval=None,
            enqueue_log=Mock(),
        )

        result = DesktopAgentApp._start_silent_quiz(app)

        self.assertEqual(result, "break")
        app.enqueue_log.assert_called_once()
        self.assertIn("tác vụ khác đang hoạt động", app.enqueue_log.call_args.args[0])

    def test_worker_errors_are_written_to_visible_log(self) -> None:
        app = SimpleNamespace(
            _silent_quiz_had_error=False,
            enqueue_log=Mock(),
            _record_error=Mock(),
            _dispatch_to_ui=Mock(),
            _finish_silent_quiz=Mock(),
        )

        with patch(
            "main.verify_user_identity",
            return_value=SimpleNamespace(is_owner=False),
        ):
            DesktopAgentApp._silent_quiz_worker(app, SimpleNamespace(), ["test-key"])

        app.enqueue_log.assert_called_once_with(
            "[Silent Quiz error] Silent Quiz bị khóa vì chưa xác minh được chủ nhân."
        )
        app._record_error.assert_called_once()
        app._dispatch_to_ui.assert_called_once()

    def test_worker_sends_one_full_screen_capture_to_agent_for_all_questions(self) -> None:
        app = SimpleNamespace(
            _stop_event=Mock(),
            _mcp_bridge=Mock(),
            _silent_quiz_had_error=False,
            enqueue_log=Mock(),
            _record_error=Mock(),
            _dispatch_to_ui=Mock(),
            _finish_silent_quiz=Mock(),
        )
        screenshot = {
            "image_bytes": b"image",
            "image_width": 1920,
            "image_height": 1080,
            "byte_size": 1024,
        }
        config = SimpleNamespace(
            base_url="",
            model_id="test-model",
            supports_vision=True,
        )

        with (
            patch(
                "main.verify_user_identity",
                return_value=SimpleNamespace(is_owner=True),
            ),
            patch("main.time.sleep"),
            patch("main.take_screenshot", return_value=screenshot) as capture,
            patch("main.generate_with_retry") as direct_model_call,
            patch("main.run_react_agent") as run_agent,
        ):
            DesktopAgentApp._silent_quiz_worker(
                app,
                config,
                ["test-key"],
            )

        capture.assert_called_once_with()
        direct_model_call.assert_not_called()
        run_agent.assert_called_once()
        self.assertIs(run_agent.call_args.kwargs["initial_screenshot"], screenshot)
        self.assertIn("tất cả câu hỏi", run_agent.call_args.kwargs["goal"])
        self.assertTrue(
            any(
                "Đã chụp toàn màn hình" in call.args[0]
                for call in app.enqueue_log.call_args_list
            )
        )
        app._dispatch_to_ui.assert_called_once()

    def test_worker_rejects_models_without_vision_before_capture(self) -> None:
        app = SimpleNamespace(
            _silent_quiz_had_error=False,
            enqueue_log=Mock(),
            _record_error=Mock(),
            _dispatch_to_ui=Mock(),
            _finish_silent_quiz=Mock(),
        )
        with (
            patch(
                "main.verify_user_identity",
                return_value=SimpleNamespace(is_owner=True),
            ),
            patch("main.take_screenshot") as capture,
        ):
            DesktopAgentApp._silent_quiz_worker(
                app,
                SimpleNamespace(supports_vision=False),
                ["test-key"],
            )

        capture.assert_not_called()
        app._record_error.assert_called_once_with(
            "Model Gemini đang chọn không hỗ trợ ảnh; hãy chọn model có Vision."
        )
        app._dispatch_to_ui.assert_called_once()

    def test_agent_uses_supplied_screenshot_without_capturing_again(self) -> None:
        screenshot = {
            "image_bytes": b"whole-display",
            "image_width": 1920,
            "image_height": 1080,
            "byte_size": 1200,
        }
        router = Mock()
        router.provider_prefix = "gemini"
        router.supports_vision = True
        router.normalize_google_response.return_value = SimpleNamespace(
            text="",
            tool_calls=[],
        )
        captured_contents = []
        model_config = SimpleNamespace(
            provider_name="Gemini",
            model_id="test-model",
            base_url="",
            supports_vision=True,
        )

        def capture_request(**kwargs):
            captured_contents.extend(kwargs["contents"])
            return SimpleNamespace(candidates=[])

        with (
            patch("main.LLMRouter", return_value=router),
            patch("main.GeminiKeyRotator"),
            patch("main.take_screenshot") as capture,
            patch("main.generate_with_retry", side_effect=capture_request),
        ):
            run_react_agent(
                goal="Handle every question in the screenshot",
                api_keys=["test-key"],
                model_name="test-model",
                mcp_bridge=Mock(),
                mcp_declarations=[],
                stop_event=Mock(is_set=Mock(return_value=False)),
                log_fn=Mock(),
                model_config=model_config,
                is_owner=True,
                initial_screenshot=screenshot,
            )

        capture.assert_not_called()
        image_part = captured_contents[0].parts[1]
        self.assertEqual(image_part.inline_data.data, screenshot["image_bytes"])

    def test_finish_restores_window_if_it_was_visible_before_quiz(self) -> None:
        app = SimpleNamespace(
            _silent_quiz_restore_window=True,
            _silent_quiz_running=True,
            _set_running_ui=Mock(),
            _set_activity_state=Mock(),
            _end_history_session=Mock(),
            _restore_main_window=Mock(),
        )

        DesktopAgentApp._finish_silent_quiz(app)

        self.assertFalse(app._silent_quiz_restore_window)
        self.assertFalse(app._silent_quiz_running)
        app._restore_main_window.assert_called_once_with()

    def test_silent_quiz_button_requires_vision_model_and_api_key(self) -> None:
        model = SimpleNamespace(
            selection_label="Gemini vision",
            provider_key="gemini",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        app = SimpleNamespace(
            hotkey_quiz_btn=Mock(),
            _is_closing=False,
            _is_running=False,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _silent_quiz_running=False,
            _pending_approval=None,
            _identity_result=None,
            _get_silent_quiz_model_config=Mock(return_value=model),
            model_combo=Mock(get=Mock(return_value="Gemini vision")),
            _model_configs=[model],
        )

        with patch("main.load_gemini_api_keys", return_value=[]):
            DesktopAgentApp._refresh_silent_quiz_button(app)

        app.hotkey_quiz_btn.configure.assert_called_once_with(state="disabled")

        app.hotkey_quiz_btn.reset_mock()
        with patch("main.load_gemini_api_keys", return_value=["test-key"]):
            DesktopAgentApp._refresh_silent_quiz_button(app)

        app.hotkey_quiz_btn.configure.assert_called_once_with(state="normal")

    def test_silent_quiz_button_is_disabled_while_a_task_is_active(self) -> None:
        app = SimpleNamespace(
            hotkey_quiz_btn=Mock(),
            _is_closing=False,
            _is_running=True,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _silent_quiz_running=False,
            _pending_approval=None,
            _identity_result=None,
        )

        with patch("main.load_gemini_api_keys") as load_keys:
            DesktopAgentApp._refresh_silent_quiz_button(app)

        load_keys.assert_not_called()
        app.hotkey_quiz_btn.configure.assert_called_once_with(state="disabled")


if __name__ == "__main__":
    unittest.main()
