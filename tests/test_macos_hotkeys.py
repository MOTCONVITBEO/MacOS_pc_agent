import sys
import types
import unittest
from unittest.mock import Mock, patch

from macos_hotkeys import MacGlobalHotKeys


COMMAND = 1 << 20
CONTROL = 1 << 18
SHIFT = 1 << 17


class MacGlobalHotKeysTests(unittest.TestCase):
    def test_quiz_shortcut_requires_control_and_shift(self) -> None:
        calls: list[str] = []
        listener = MacGlobalHotKeys(
            {
                MacGlobalHotKeys.KEYCODE_Q: (
                    True,
                    lambda: calls.append("quiz"),
                    MacGlobalHotKeys.MODIFIER_CONTROL,
                )
            }
        )

        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_Q, COMMAND | SHIFT, True, COMMAND, SHIFT, CONTROL
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_Q, CONTROL, True, COMMAND, SHIFT, CONTROL
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_Q, CONTROL | SHIFT, False, COMMAND, SHIFT, CONTROL
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_Q, CONTROL | SHIFT, True, COMMAND, SHIFT, CONTROL
        )

        self.assertEqual(calls, ["quiz"])

    def test_shortcut_repeats_once_per_key_press_and_rearms_after_keyup(self) -> None:
        calls: list[str] = []
        listener = MacGlobalHotKeys(
            {MacGlobalHotKeys.KEYCODE_L: (False, lambda: calls.append("speaker"))}
        )

        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_L, COMMAND, True, COMMAND, SHIFT
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_L, COMMAND, True, COMMAND, SHIFT
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_L, 0, False, COMMAND, SHIFT
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_L, COMMAND, True, COMMAND, SHIFT
        )

        self.assertEqual(calls, ["speaker", "speaker"])

    def test_microphone_shortcut_requires_command_but_not_shift(self) -> None:
        calls: list[str] = []
        listener = MacGlobalHotKeys(
            {
                MacGlobalHotKeys.KEYCODE_T: (
                    False,
                    lambda: calls.append("microphone"),
                )
            }
        )

        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_T, 0, True, COMMAND, SHIFT
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_T, 0, False, COMMAND, SHIFT
        )
        listener._process_key_event(
            MacGlobalHotKeys.KEYCODE_T, COMMAND, True, COMMAND, SHIFT
        )

        self.assertEqual(calls, ["microphone"])

    def test_listener_continues_after_event_tap_handles_a_source(self) -> None:
        quartz = types.ModuleType("Quartz")
        quartz.CFMachPortCreateRunLoopSource = Mock(return_value=object())
        quartz.CFRunLoopAddSource = Mock()
        quartz.CFRunLoopGetCurrent = Mock(return_value=object())
        quartz.CFRunLoopRemoveSource = Mock()
        quartz.CFRunLoopRunInMode = Mock(side_effect=[4, 1])
        quartz.CFRunLoopStop = Mock()
        quartz.CGEventGetFlags = Mock(return_value=0)
        quartz.CGEventGetIntegerValueField = Mock(return_value=0)
        quartz.CGEventMaskBit = lambda _event: 1
        quartz.CGEventTapCreate = Mock(return_value=object())
        quartz.CGEventTapEnable = Mock()
        quartz.kCFRunLoopDefaultMode = object()
        quartz.kCFRunLoopRunFinished = 1
        quartz.kCFRunLoopRunStopped = 2
        quartz.kCGEventFlagMaskCommand = COMMAND
        quartz.kCGEventFlagMaskControl = CONTROL
        quartz.kCGEventFlagMaskShift = SHIFT
        quartz.kCGEventKeyDown = 10
        quartz.kCGEventKeyUp = 11
        quartz.kCGEventTapOptionListenOnly = 12
        quartz.kCGHeadInsertEventTap = 13
        quartz.kCGKeyboardEventKeycode = 14
        quartz.kCGSessionEventTap = 15
        listener = MacGlobalHotKeys({})

        with patch.dict(sys.modules, {"Quartz": quartz}):
            listener._run()

        self.assertEqual(quartz.CFRunLoopRunInMode.call_count, 2)
        self.assertIsNone(listener._error)
