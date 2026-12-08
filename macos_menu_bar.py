"""Native macOS Menu Bar status item for the desktop assistant."""

from __future__ import annotations

from collections.abc import Callable
import threading
import tkinter as tk
from typing import Any

import objc
from AppKit import (
    NSApplication,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import NSObject


class _MenuBarActions(NSObject):
    def initWithRestoreCallback_quitCallback_(
        self,
        on_restore: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        self = objc.super(_MenuBarActions, self).init()
        if self is None:
            return None
        self._on_restore = on_restore
        self._on_quit = on_quit
        return self

    def clearCallbacks(self) -> None:
        self._on_restore = None
        self._on_quit = None

    @objc.IBAction
    def restoreWindow_(self, _sender: Any) -> None:
        callback = self._on_restore
        if callback is not None:
            callback()

    @objc.IBAction
    def quitApplication_(self, _sender: Any) -> None:
        callback = self._on_quit
        if callback is not None:
            callback()


class MacMenuBarStatus:
    """Manage a Menu Bar icon and its restore/quit menu."""

    STATUS_GLYPHS = {
        "idle": "🔴",
        "thinking": "🟢",
        "error": "🟡",
    }

    def __init__(
        self,
        root: Any,
        on_restore: Callable[[], None],
        on_quit: Callable[[], None],
        show_status_text: bool = True,
    ) -> None:
        self._root = root
        self._destroyed = False
        self._state = "idle"
        self._status_text = "Sẵn sàng"
        self._show_status_text = bool(show_status_text)
        NSApplication.sharedApplication()
        self._status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        if self._status_item is None:
            raise RuntimeError("macOS could not create a Menu Bar status item.")
        self._status_item.setVisible_(False)
        self._button = self._status_item.button()
        self._button.setTitle_("Ⓜ️ 🔴 Sẵn sàng" if self._show_status_text else "Ⓜ️ 🔴")
        self._button.setToolTip_("PC Desktop Hybrid AI Agent")

        self._menu = NSMenu.alloc().initWithTitle_("PC Desktop Hybrid AI Agent")
        self._status_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "🔴 Sẵn sàng",
            None,
            "",
        )
        self._status_menu_item.setEnabled_(False)
        self._menu.addItem_(self._status_menu_item)
        self._menu.addItem_(NSMenuItem.separatorItem())

        self._actions = _MenuBarActions.alloc().initWithRestoreCallback_quitCallback_(
            lambda: self._queue_callback(on_restore),
            lambda: self._queue_callback(on_quit),
        )
        restore_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Mở cửa sổ",
            "restoreWindow:",
            "",
        )
        restore_item.setTarget_(self._actions)
        self._menu.addItem_(restore_item)
        quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Thoát",
            "quitApplication:",
            "",
        )
        quit_item.setTarget_(self._actions)
        self._menu.addItem_(quit_item)
        self._status_item.setMenu_(self._menu)

    def _queue_callback(self, callback: Callable[[], None]) -> None:
        if self._destroyed:
            return
        dispatch = getattr(self._root, "_dispatch_to_ui", None)
        if callable(dispatch):
            dispatch(callback)
            return
        try:
            # Let AppKit finish dispatching before Tk starts shutting down.
            self._root.after_idle(callback)
        except tk.TclError:
            return

    def set_status(self, state: str, text: str) -> None:
        if self._destroyed:
            return
        normalized_state = state if state in self.STATUS_GLYPHS else "idle"

        def update_status() -> None:
            if self._destroyed:
                return
            self._state = normalized_state
            self._status_text = text
            glyph = self.STATUS_GLYPHS[normalized_state]
            title = (
                f"Ⓜ️ {glyph} {text[:24]}"
                if self._show_status_text
                else f"Ⓜ️ {glyph}"
            )
            self._button.setTitle_(title)
            self._button.setToolTip_(f"PC Desktop Hybrid AI Agent — {text}")
            self._status_menu_item.setTitle_(f"{glyph} {text}")

        if threading.current_thread() is not threading.main_thread():
            dispatch = getattr(self._root, "_dispatch_to_ui", None)
            if callable(dispatch):
                dispatch(update_status)
                return
        try:
            self._root.after(0, update_status)
        except tk.TclError:
            return

    def set_show_status_text(self, show: bool) -> None:
        if self._destroyed:
            return
        self._show_status_text = bool(show)
        self.set_status(self._state, self._status_text)

    def show(self) -> None:
        if not self._destroyed:
            self._status_item.setVisible_(True)

    def hide(self) -> None:
        if not self._destroyed:
            self._status_item.setVisible_(False)

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._status_item.setVisible_(False)
        self._actions.clearCallbacks()
        self._status_item.setMenu_(None)
        self._menu.removeAllItems()
        NSStatusBar.systemStatusBar().removeStatusItem_(self._status_item)
        self._status_item = None
        self._button = None
        self._menu = None
        self._status_menu_item = None
        self._actions = None
