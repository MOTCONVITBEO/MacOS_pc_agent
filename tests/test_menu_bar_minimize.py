import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from assistant_identity import IdentityVerification
from llm_router import ModelConfig
from main import (
    BACKGROUND_MODE_APPLESCRIPT,
    BACKGROUND_MODE_OFF,
    DesktopAgentApp,
    ShortcutTooltip,
    _tool_tier_label,
    run_react_agent,
)


class MenuBarMinimizeTests(unittest.TestCase):
    def test_minimize_shows_indicator_and_hides_main_window(self) -> None:
        indicator = Mock()
        app = SimpleNamespace(_status_indicator=indicator, withdraw=Mock())

        DesktopAgentApp._minimize_to_menu_bar(app)

        indicator.show.assert_called_once_with()
        app.withdraw.assert_called_once_with()

    def test_restore_shows_main_window_and_hides_indicator(self) -> None:
        indicator = Mock()
        app = SimpleNamespace(
            _is_closing=False,
            _status_indicator=indicator,
            deiconify=Mock(),
            lift=Mock(),
            focus_force=Mock(),
        )

        DesktopAgentApp._restore_main_window(app)

        app.deiconify.assert_called_once_with()
        app.lift.assert_called_once_with()
        app.focus_force.assert_called_once_with()
        indicator.hide.assert_called_once_with()
        indicator.show.assert_not_called()

    def test_shutdown_waits_for_global_hotkey_monitor_before_completing(self) -> None:
        events: list[str] = []
        hotkey_monitor = Mock(join=Mock(side_effect=lambda: events.append("joined")))
        close_event = Mock(set=Mock(side_effect=lambda: events.append("closed")))
        app = SimpleNamespace(
            _agent_thread=None,
            _planning_thread=None,
            _briefing_thread=None,
            _silent_quiz_thread=None,
            _global_hotkey_monitor=hotkey_monitor,
            _mcp_threads=[],
            _close_browser_brain=Mock(),
            _mcp_bridge=SimpleNamespace(close=Mock()),
            _close_complete_event=close_event,
        )

        DesktopAgentApp._finish_shutdown_in_background(app)

        hotkey_monitor.join.assert_called_once_with()
        self.assertEqual(events, ["joined", "closed"])

    def test_shortcut_tooltip_includes_action_and_shortcut(self) -> None:
        tooltip = ShortcutTooltip(
            Mock(),
            "Cmd+O",
            "Đính kèm tài liệu hoặc ảnh làm ngữ cảnh.",
        )

        self.assertEqual(
            tooltip.text,
            "Đính kèm tài liệu hoặc ảnh làm ngữ cảnh.\nPhím tắt: Cmd+O",
        )

    def test_tooltip_passes_text_to_visible_tk_label(self) -> None:
        tooltip = ShortcutTooltip(
            Mock(),
            "Cmd+O",
            "Đính kèm tài liệu hoặc ảnh làm ngữ cảnh.",
        )
        window = Mock()
        label = Mock()

        with (
            patch("main.tk.Toplevel", return_value=window),
            patch("main.tk.Label", return_value=label) as label_factory,
        ):
            tooltip._show(SimpleNamespace(x_root=10, y_root=20))

        self.assertEqual(label_factory.call_args.kwargs["text"], tooltip.text)
        window.update_idletasks.assert_called_once_with()
        window.geometry.assert_called_once_with("+22+38")


class PlanningAndBackgroundFlowTests(unittest.TestCase):
    def _make_submit_app(
        self,
        *,
        background_mode: str = BACKGROUND_MODE_OFF,
        minimized_to_menu_bar: bool = False,
        window_state: str = "normal",
    ) -> SimpleNamespace:
        model_config = ModelConfig(
            provider_name="Gemini",
            model_id="gemini-3.6-flash",
            base_url="",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        app = SimpleNamespace(
            _is_running=False,
            _planning_running=False,
            _briefing_running=False,
            _face_registration_running=False,
            _silent_quiz_running=False,
            _minimized_to_menu_bar=minimized_to_menu_bar,
            _mcp_declarations=[],
            _model_configs=[model_config],
            _reference_attachments=[],
            background_mode_menu=Mock(get=Mock(return_value=background_mode)),
            model_combo=Mock(get=Mock(return_value=model_config.selection_label)),
            confirm_cli_var=Mock(get=Mock(return_value=False)),
            prompt_box=Mock(),
            state=Mock(return_value=window_state),
            enqueue_log=Mock(),
            _start_history_session=Mock(),
            _start_agent_execution=Mock(),
            _begin_plan_request=Mock(),
        )
        app._is_in_menu_bar = lambda: DesktopAgentApp._is_in_menu_bar(app)
        return app

    def test_submit_skips_plan_when_minimized_to_menu_bar(self) -> None:
        app = self._make_submit_app(minimized_to_menu_bar=True, window_state="withdrawn")

        with patch("main.load_dotenv"), patch("main.load_gemini_api_keys", return_value=["k"]):
            DesktopAgentApp._submit_prompt(app, input_text="Mở Safari")

        app._begin_plan_request.assert_not_called()
        app._start_agent_execution.assert_called_once()
        request = app._start_agent_execution.call_args.args[0]
        self.assertTrue(request["plan_bypassed"])
        self.assertFalse(request["allow_plan_bypass"])

    def test_submit_skips_plan_when_background_mode_is_active(self) -> None:
        app = self._make_submit_app(background_mode=BACKGROUND_MODE_APPLESCRIPT)

        with (
            patch("main.sys.platform", "darwin"),
            patch("main.load_dotenv"),
            patch("main.load_gemini_api_keys", return_value=["k"]),
        ):
            DesktopAgentApp._submit_prompt(app, input_text="Đóng thông báo")

        app._begin_plan_request.assert_not_called()
        app._start_agent_execution.assert_called_once()
        request = app._start_agent_execution.call_args.args[0]
        self.assertTrue(request["plan_bypassed"])
        self.assertFalse(request["allow_plan_bypass"])

    def test_submit_runs_plan_when_foreground_and_no_background_mode(self) -> None:
        app = self._make_submit_app()

        with patch("main.load_dotenv"), patch("main.load_gemini_api_keys", return_value=["k"]):
            DesktopAgentApp._submit_prompt(app, input_text="Tạo ghi chú mới")

        app._start_agent_execution.assert_not_called()
        app._begin_plan_request.assert_called_once()

    def test_generate_execution_plan_does_not_take_screenshot(self) -> None:
        model_config = ModelConfig(
            provider_name="Gemini",
            model_id="gemini-3.6-flash",
            base_url="",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        identity = IdentityVerification(
            username="owner",
            owner_username="owner",
            is_owner=True,
            camera_status="not_enrolled",
            detail="OK",
        )
        app = SimpleNamespace(
            _mcp_declarations=[],
            _stop_event=Mock(is_set=Mock(return_value=False)),
            enqueue_log=Mock(),
        )
        request = {
            "goal": "Kiểm tra thư mục Desktop",
            "brain_mode": "provider",
            "model_config": model_config,
            "background_mode": BACKGROUND_MODE_OFF,
            "api_keys": ["k"],
            "reference_images": [],
            "reference_context": "",
        }
        fake_response = SimpleNamespace(text="1. Dùng tool filesystem kiểm tra Desktop.")

        with (
            patch("main.take_screenshot") as screenshot_mock,
            patch("main.GeminiKeyRotator"),
            patch("main.generate_with_retry", return_value=fake_response) as gen_mock,
        ):
            plan = DesktopAgentApp._generate_execution_plan(app, request, identity, None)

        screenshot_mock.assert_not_called()
        self.assertIn("1. Dùng tool filesystem", plan)
        contents = gen_mock.call_args.kwargs["contents"]
        self.assertEqual(len(contents[0].parts), 1)

    def test_bind_shortcuts_maps_only_ctrl_shift_m_to_menu_bar(self) -> None:
        bound_all: dict[str, object] = {}
        app = SimpleNamespace(
            _shortcut_tooltips=[],
            bind_all=lambda seq, fn: bound_all.__setitem__(seq, fn),
            _minimize_to_menu_bar=Mock(),
            _on_morning_briefing=Mock(),
            _on_start=Mock(),
            _on_stop=Mock(),
            _on_read_plan_shortcut=Mock(),
            _open_ai_config=Mock(),
            _reload_mcp=Mock(),
            _toggle_topmost=Mock(),
            _toggle_cli_confirmation=Mock(),
            _save_auto_briefing_preference=Mock(),
            _add_reference_files=Mock(),
            _capture_reference_window=Mock(),
            _clear_reference_files=Mock(),
            _on_self_heal=Mock(),
            _open_fallback=Mock(),
            _on_register_owner_face=Mock(),
            _approve_pending_plan=Mock(),
            _cancel_pending_plan=Mock(),
            _show_readme=Mock(),
            _open_history=Mock(),
            _open_project_folder=Mock(),
            _clear_log=Mock(),
            _select_background_mode=Mock(),
            _run_quick_action_by_index=Mock(),
            _run_quick_action_shortcut=Mock(),
            topmost_var=Mock(),
            auto_briefing_var=Mock(),
        )
        for attr in (
            "start_btn",
            "stop_btn",
            "hotkey_quiz_btn",
            "speaker_mode_checkbox",
            "tts_engine_menu",
            "stt_model_menu",
            "stt_language_menu",
            "hotkey_microphone_btn",
            "hotkey_read_plan_btn",
            "configure_ai_btn",
            "reload_mcp_btn",
            "minimize_to_menu_bar_btn",
            "topmost_switch",
            "confirm_cli_checkbox",
            "auto_briefing_checkbox",
            "background_mode_menu",
            "add_reference_btn",
            "capture_reference_btn",
            "clear_references_btn",
            "self_heal_btn",
            "fallback_btn",
            "morning_briefing_btn",
            "register_face_btn",
            "approve_plan_btn",
            "cancel_plan_btn",
            "readme_btn",
            "history_btn",
            "open_project_folder_btn",
            "clear_log_btn",
            "prompt_box",
        ):
            setattr(app, attr, Mock())

        with patch("main.sys.platform", "darwin"):
            DesktopAgentApp._bind_shortcuts(app)

        event = SimpleNamespace(widget=SimpleNamespace(winfo_toplevel=lambda: app))
        bound_all["<Control-Shift-m>"](event)
        bound_all["<Control-Shift-M>"](event)
        self.assertEqual(app._minimize_to_menu_bar.call_count, 2)
        self.assertNotIn("<Command-Shift-b>", bound_all)
        self.assertNotIn("<Command-Option-m>", bound_all)

        bound_all["<Command-Shift-m>"](event)
        app._on_morning_briefing.assert_called_once_with()

    def test_schedule_on_main_thread_uses_ui_queue_from_worker_thread(self) -> None:
        import threading

        dispatched = []
        app = SimpleNamespace(
            after=Mock(side_effect=AssertionError("after() must not run on worker thread")),
            _dispatch_to_ui=lambda cb: dispatched.append(cb),
        )
        callback = Mock()

        def worker() -> None:
            DesktopAgentApp._schedule_on_main_thread(app, callback)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()

        self.assertEqual(dispatched, [callback])
        app.after.assert_not_called()

    def test_run_react_agent_does_not_auto_capture_screenshot_without_initial_shot(self) -> None:
        import threading

        model_config = ModelConfig(
            provider_name="Gemini",
            model_id="gemini-3.6-flash",
            base_url="",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        fake_response = SimpleNamespace(text="Đã xong.", function_calls=[], candidates=[])
        mcp_bridge = Mock()

        with (
            patch("main.take_screenshot") as screenshot_mock,
            patch("main.GeminiKeyRotator"),
            patch("main.generate_with_retry", return_value=fake_response),
        ):
            run_react_agent(
                goal="Trả lời nhanh 1+1=?",
                api_keys=["k"],
                model_name=model_config.model_id,
                mcp_bridge=mcp_bridge,
                mcp_declarations=[],
                stop_event=threading.Event(),
                log_fn=Mock(),
                model_config=model_config,
                is_owner=True,
                plan_bypassed=True,
            )

        screenshot_mock.assert_not_called()

    def test_on_stop_immediately_cancels_planning_and_running_states(self) -> None:
        import threading

        stop_event = threading.Event()
        app = SimpleNamespace(
            _planning_running=True,
            _is_running=False,
            _silent_quiz_running=False,
            _stop_event=stop_event,
            _run_generation=1,
            _activity_state="planning",
            enqueue_log=Mock(),
            _finish_plan_cancelled=Mock(),
            _set_running_ui=Mock(),
        )
        DesktopAgentApp._on_stop(app)
        self.assertTrue(stop_event.is_set())
        self.assertEqual(app._run_generation, 2)
        app._finish_plan_cancelled.assert_called_once_with()

        stop_event_2 = threading.Event()
        app_running = SimpleNamespace(
            _planning_running=False,
            _is_running=True,
            _silent_quiz_running=False,
            _stop_event=stop_event_2,
            _run_generation=3,
            _activity_state="running",
            enqueue_log=Mock(),
            _finish_plan_cancelled=Mock(),
            _set_running_ui=Mock(),
        )
        DesktopAgentApp._on_stop(app_running)
        self.assertTrue(stop_event_2.is_set())
        self.assertEqual(app_running._run_generation, 4)
        self.assertEqual(app_running._activity_state, "cancelled")
        app_running._set_running_ui.assert_called_once_with(False)

    def test_tool_tier_label_identifies_all_four_modes(self) -> None:
        mcp_bridge = Mock()
        mcp_bridge.has_tool.side_effect = lambda name: name in {
            "browser_click",
            "read_file",
        }

        self.assertEqual(_tool_tier_label("browser_click", mcp_bridge), "[Tầng 1: Playwright MCP]")
        self.assertEqual(_tool_tier_label("read_file", mcp_bridge), "[Tầng 1: MCP]")
        self.assertEqual(_tool_tier_label("run_shell_command", mcp_bridge), "[Tầng 2: CLI / AppleScript]")
        self.assertEqual(_tool_tier_label("read_accessibility_tree", mcp_bridge), "[Tầng 3: Accessibility Tree]")
        self.assertEqual(_tool_tier_label("mouse_click", mcp_bridge), "[Tầng 4: GUI Vision]")

    def test_run_react_agent_enforces_playwright_for_web_when_connected(self) -> None:
        import threading
        from google.genai import types

        model_config = ModelConfig(
            provider_name="Gemini",
            model_id="gemini-3.6-flash",
            base_url="",
            api_key_env="GEMINI_API_KEY",
            supports_vision=True,
        )
        fake_response = SimpleNamespace(text="Đã xong.", function_calls=[], candidates=[])
        playwright_decl = types.FunctionDeclaration(
            name="browser_navigate",
            description="Navigate to URL",
            parameters=None,
        )
        captured_configs = []

        def fake_generate(**kwargs):
            captured_configs.append(kwargs["config"])
            return fake_response

        with (
            patch("main.GeminiKeyRotator"),
            patch("main.generate_with_retry", side_effect=fake_generate),
        ):
            run_react_agent(
                goal="Mở trang example.com",
                api_keys=["k"],
                model_name=model_config.model_id,
                mcp_bridge=Mock(),
                mcp_declarations=[playwright_decl],
                stop_event=threading.Event(),
                log_fn=Mock(),
                model_config=model_config,
                is_owner=True,
                plan_bypassed=True,
            )

        self.assertIn("WEB / BROWSER RULE", captured_configs[0].system_instruction)
        self.assertIn("Playwright/browser MCP", captured_configs[0].system_instruction)

    def test_active_tier_badge_updates_automatically_for_each_mode(self) -> None:
        from main import _tool_tier_badge

        mcp_bridge = Mock()
        mcp_bridge.has_tool.side_effect = lambda name: name == "browser_navigate"
        label = Mock()
        app = SimpleNamespace(
            _mcp_bridge=mcp_bridge,
            active_tier_label=label,
            _schedule_on_main_thread=lambda cb: cb(),
        )
        app._set_active_tier_badge = lambda t, c: DesktopAgentApp._set_active_tier_badge(app, t, c)

        DesktopAgentApp._set_active_tier_for_tool(app, "browser_navigate")
        expected_text, expected_color = _tool_tier_badge("browser_navigate", mcp_bridge)
        label.configure.assert_called_with(
            text=f"Chế độ thao tác: {expected_text}",
            text_color=expected_color,
        )

        DesktopAgentApp._set_active_tier_for_tool(app, "run_shell_command")
        expected_cli_text, expected_cli_color = _tool_tier_badge("run_shell_command", mcp_bridge)
        label.configure.assert_called_with(
            text=f"Chế độ thao tác: {expected_cli_text}",
            text_color=expected_cli_color,
        )

    def test_playwright_extension_toggle_and_missing_detection(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        from main import (
            PLAYWRIGHT_EXTENSION_ID,
            _is_playwright_extension_installed,
            _is_playwright_extension_missing_result,
            _read_playwright_extension_setting,
            _update_playwright_extension_setting,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cfg = root / "mcp_servers.json"
            cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "playwright": {
                                "command": "npx",
                                "args": ["-y", "@playwright/mcp@latest", "--extension", "--background"],
                                "enabled": True,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.assertTrue(_read_playwright_extension_setting(cfg))
            self.assertTrue(_update_playwright_extension_setting(False, cfg))
            self.assertFalse(_read_playwright_extension_setting(cfg))
            self.assertTrue(_update_playwright_extension_setting(True, cfg))
            self.assertTrue(_read_playwright_extension_setting(cfg))

            chrome_dir = root / "Chrome"
            self.assertFalse(_is_playwright_extension_installed(chrome_dir))
            ext_dir = chrome_dir / "Default" / "Extensions" / PLAYWRIGHT_EXTENSION_ID
            ext_dir.mkdir(parents=True)
            self.assertTrue(_is_playwright_extension_installed(chrome_dir))

        self.assertTrue(
            _is_playwright_extension_missing_result(
                {"status": "success", "output": "### Error\nError: Playwright Extension not found in Chrome"}
            )
        )
        self.assertFalse(
            _is_playwright_extension_missing_result({"status": "success", "output": "OK"})
        )

    def test_menu_bar_status_text_visibility_toggle(self) -> None:
        from macos_menu_bar import MacMenuBarStatus

        fake_button = Mock()
        fake_menu_item = Mock()
        fake_root = SimpleNamespace(after=lambda _ms, fn: fn())
        menu = SimpleNamespace(
            _root=fake_root,
            _destroyed=False,
            _state="thinking",
            _status_text="Đang xử lý",
            _show_status_text=True,
            _button=fake_button,
            _status_menu_item=fake_menu_item,
            STATUS_GLYPHS=MacMenuBarStatus.STATUS_GLYPHS,
        )
        menu.set_status = lambda state, text: MacMenuBarStatus.set_status(menu, state, text)

        MacMenuBarStatus.set_show_status_text(menu, False)
        fake_button.setTitle_.assert_called_with("Ⓜ️ 🟢")

        MacMenuBarStatus.set_show_status_text(menu, True)
        fake_button.setTitle_.assert_called_with("Ⓜ️ 🟢 Đang xử lý")


if __name__ == "__main__":
    unittest.main()
