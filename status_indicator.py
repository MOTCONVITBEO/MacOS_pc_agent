"""Small floating status widget for the desktop assistant."""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from typing import Any, Callable

import customtkinter as ctk


class StatusIndicator:
    """Display status and restore controls in the platform's background area."""

    COLORS = {
        "idle": "#FF3B30",
        "thinking": "#34C759",
        "error": "#FFCC00",
    }

    def __init__(
        self,
        root: ctk.CTk,
        on_restore: Callable[[], None],
        on_quit: Callable[[], None],
        on_error: Callable[[str], None] | None = None,
        show_status_text: bool = True,
    ) -> None:
        self._root = root
        self._on_restore = on_restore
        self._error_timer: str | None = None
        self._destroyed = False
        self._menu_bar: Any = None
        self._window: ctk.CTkToplevel | None = None
        self._show_status_text = bool(show_status_text)

        if sys.platform == "darwin":
            try:
                from macos_menu_bar import MacMenuBarStatus

                self._menu_bar = MacMenuBarStatus(
                    root,
                    on_restore,
                    on_quit,
                    show_status_text=self._show_status_text,
                )
            except Exception as exc:
                if on_error is not None:
                    on_error(f"[Menu Bar] Không tạo được biểu tượng macOS: {exc}")

        if self._menu_bar is not None:
            self.set_status("idle", "Sẵn sàng")
            self.hide()
            return

        self._window = ctk.CTkToplevel(root)
        self._window.title("Hybrid AI Agent status")
        self._window.geometry("224x46+24+24")
        self._window.resizable(False, False)
        self._window.overrideredirect(True)
        self._window.attributes("-topmost", True)
        self._window.grid_columnconfigure(0, weight=1)
        self._window.grid_rowconfigure(0, weight=1)

        self._frame = ctk.CTkFrame(
            self._window,
            corner_radius=14,
            border_width=1,
            border_color="#4A5568",
        )
        self._frame.grid(row=0, column=0, sticky="nsew")
        self._frame.grid_columnconfigure(2, weight=1)
        self._frame.grid_rowconfigure(0, weight=1)

        self._robot_label = ctk.CTkLabel(
            self._frame,
            text="🤖",
            width=34,
            font=ctk.CTkFont(size=19),
        )
        self._robot_label.grid(row=0, column=0, padx=(8, 2), sticky="w")
        self._dot_label = ctk.CTkLabel(
            self._frame,
            text="●",
            width=18,
            font=ctk.CTkFont(size=16),
            text_color=self.COLORS["idle"],
        )
        self._dot_label.grid(row=0, column=1, padx=(0, 3), sticky="w")
        self._status_label = ctk.CTkLabel(
            self._frame,
            text="Sẵn sàng",
            font=ctk.CTkFont(size=11, weight="bold"),
            anchor="w",
        )
        self._status_label.grid(row=0, column=2, padx=(0, 10), sticky="ew")

        for widget in (
            self._window,
            self._frame,
            self._robot_label,
            self._dot_label,
            self._status_label,
        ):
            widget.bind("<Button-1>", self._restore)
        self.set_show_status_text(self._show_status_text)
        self.set_status("idle", "Sẵn sàng")
        self.hide()

    def set_show_status_text(self, show: bool) -> None:
        if self._destroyed:
            return
        self._show_status_text = bool(show)
        if self._menu_bar is not None:
            self._menu_bar.set_show_status_text(self._show_status_text)
            return
        if self._window is not None:
            if self._show_status_text:
                self._status_label.grid()
                self._window.geometry("224x46+24+24")
            else:
                self._status_label.grid_remove()
                self._window.geometry("76x46+24+24")

    def set_status(self, state: str, text: str | None = None) -> None:
        if self._destroyed:
            return
        normalized_state = state if state in self.COLORS else "idle"
        color = self.COLORS[normalized_state]
        status_text = text or {
            "idle": "Sẵn sàng",
            "thinking": "Đang xử lý",
            "error": "Có lỗi",
        }[normalized_state]
        if self._menu_bar is not None:
            self._menu_bar.set_status(normalized_state, status_text)
        else:
            self._dot_label.configure(text_color=color)
            self._status_label.configure(text=status_text[:28])

        if self._error_timer is not None:
            try:
                self._root.after_cancel(self._error_timer)
            except tk.TclError:
                pass
            self._error_timer = None
        if normalized_state == "error" and threading.current_thread() is threading.main_thread():
            try:
                self._error_timer = self._root.after(
                    5000,
                    lambda: self.set_status("idle", "Sẵn sàng"),
                )
            except tk.TclError:
                self._error_timer = None

    def show(self) -> None:
        if self._destroyed:
            return
        if self._menu_bar is not None:
            self._menu_bar.show()
        elif self._window is not None:
            self._window.deiconify()
            self._window.attributes("-topmost", True)

    def hide(self) -> None:
        if self._destroyed:
            return
        if self._menu_bar is not None:
            self._menu_bar.hide()
        elif self._window is not None:
            self._window.withdraw()

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        if self._error_timer is not None:
            try:
                self._root.after_cancel(self._error_timer)
            except tk.TclError:
                pass
            self._error_timer = None
        if self._menu_bar is not None:
            self._menu_bar.destroy()
        elif self._window is not None:
            try:
                self._window.destroy()
            except tk.TclError:
                pass

    def _restore(self, _event: Any = None) -> str:
        if not self._destroyed:
            self._on_restore()
        return "break"
