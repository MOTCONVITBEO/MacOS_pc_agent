"""macOS global hotkeys using CoreGraphics without pynput's Carbon key translation."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


class MacGlobalHotKeys:
    """Listen for a small set of global shortcuts using raw Quartz keycodes."""

    KEYCODE_B = 11
    KEYCODE_L = 37
    KEYCODE_Q = 12
    KEYCODE_T = 17
    MODIFIER_COMMAND = "command"
    MODIFIER_CONTROL = "control"

    def __init__(
        self,
        shortcuts: dict[
            int,
            tuple[bool, Callable[[], None]]
            | tuple[bool, Callable[[], None], str],
        ],
    ) -> None:
        self._shortcuts = shortcuts
        self._pressed_keys: set[int] = set()
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="macos-global-hotkeys",
            daemon=True,
        )
        self._run_loop: Any = None
        self._stop_run_loop: Callable[[Any], None] | None = None
        self._error: Exception | None = None
        self._started = False

    def start(self) -> None:
        if self._started:
            raise RuntimeError("The macOS global hotkey listener can only be started once.")
        self._started = True
        self._thread.start()
        if not self._ready_event.wait(timeout=5.0):
            self.stop()
            raise TimeoutError("Timed out while starting the macOS global hotkey listener.")
        if self._error is not None:
            raise RuntimeError(
                f"Could not start the macOS global hotkey listener: {self._error}"
            ) from self._error

    def stop(self) -> None:
        self._stop_event.set()
        run_loop = self._run_loop
        stop_run_loop = self._stop_run_loop
        if run_loop is not None and stop_run_loop is not None:
            try:
                stop_run_loop(run_loop)
            except Exception as exc:
                self._error = self._error or exc

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)
        if not self._thread.is_alive() and self._error is not None:
            raise self._error

    def _process_key_event(
        self,
        keycode: int,
        flags: int,
        is_key_down: bool,
        command_flag: int,
        shift_flag: int,
        control_flag: int = 0,
    ) -> None:
        if not is_key_down:
            self._pressed_keys.discard(keycode)
            return
        if keycode in self._pressed_keys:
            return
        self._pressed_keys.add(keycode)

        shortcut = self._shortcuts.get(keycode)
        if shortcut is None:
            return
        if len(shortcut) == 3:
            requires_shift, callback, modifier = shortcut
        else:
            requires_shift, callback = shortcut
            modifier = self.MODIFIER_COMMAND
        required_flag = control_flag if modifier == self.MODIFIER_CONTROL else command_flag
        if not required_flag or not (flags & required_flag):
            return
        if requires_shift and not (flags & shift_flag):
            return

        try:
            callback()
        except Exception as exc:
            self._error = exc
            self._stop_event.set()

    def _run(self) -> None:
        tap = None
        source = None
        run_loop = None
        remove_source = None
        stop_run_loop = None
        enable_tap = None
        default_mode = None
        try:
            from Quartz import (
                CFMachPortCreateRunLoopSource,
                CFRunLoopAddSource,
                CFRunLoopGetCurrent,
                CFRunLoopRemoveSource,
                CFRunLoopRunInMode,
                CFRunLoopStop,
                CGEventGetFlags,
                CGEventGetIntegerValueField,
                CGEventMaskBit,
                CGEventTapCreate,
                CGEventTapEnable,
                kCFRunLoopDefaultMode,
                kCFRunLoopRunFinished,
                kCFRunLoopRunStopped,
                kCGEventFlagMaskCommand,
                kCGEventFlagMaskControl,
                kCGEventFlagMaskShift,
                kCGEventKeyDown,
                kCGEventKeyUp,
                kCGEventTapOptionListenOnly,
                kCGHeadInsertEventTap,
                kCGKeyboardEventKeycode,
                kCGSessionEventTap,
            )

            remove_source = CFRunLoopRemoveSource
            stop_run_loop = CFRunLoopStop
            enable_tap = CGEventTapEnable
            default_mode = kCFRunLoopDefaultMode
            event_mask = CGEventMaskBit(kCGEventKeyDown) | CGEventMaskBit(kCGEventKeyUp)

            def handle_event(
                _proxy: Any,
                event_type: int,
                event: Any,
                _refcon: Any,
            ) -> Any:
                if event_type in {kCGEventKeyDown, kCGEventKeyUp}:
                    keycode = int(
                        CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode)
                    )
                    flags = int(CGEventGetFlags(event))
                    self._process_key_event(
                        keycode,
                        flags,
                        event_type == kCGEventKeyDown,
                        kCGEventFlagMaskCommand,
                        kCGEventFlagMaskShift,
                        kCGEventFlagMaskControl,
                    )
                return event

            tap = CGEventTapCreate(
                kCGSessionEventTap,
                kCGHeadInsertEventTap,
                kCGEventTapOptionListenOnly,
                event_mask,
                handle_event,
                None,
            )
            if tap is None:
                raise RuntimeError(
                    "macOS did not create an event tap; grant Input Monitoring/"
                    "Accessibility permission and restart the app."
                )

            source = CFMachPortCreateRunLoopSource(None, tap, 0)
            if source is None:
                raise RuntimeError("Could not create the macOS event-tap run-loop source.")
            run_loop = CFRunLoopGetCurrent()
            self._run_loop = run_loop
            self._stop_run_loop = stop_run_loop
            CFRunLoopAddSource(run_loop, source, kCFRunLoopDefaultMode)
            CGEventTapEnable(tap, True)
            self._ready_event.set()

            while not self._stop_event.is_set():
                result = CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.5, False)
                if result in {kCFRunLoopRunFinished, kCFRunLoopRunStopped}:
                    break
        except Exception as exc:
            self._error = exc
        finally:
            self._ready_event.set()
            if run_loop is not None and source is not None:
                try:
                    if remove_source is not None and default_mode is not None:
                        remove_source(run_loop, source, default_mode)
                except Exception as exc:
                    self._error = self._error or exc
            if run_loop is not None and stop_run_loop is not None:
                try:
                    stop_run_loop(run_loop)
                except Exception as exc:
                    self._error = self._error or exc
            if tap is not None and enable_tap is not None:
                try:
                    enable_tap(tap, False)
                except Exception as exc:
                    self._error = self._error or exc
            self._run_loop = None
            self._stop_run_loop = None
