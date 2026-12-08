"""Built-in Hybrid tools for macOS/Desktop: GUI automation, Vietnamese clipboard typing, and CLI execution."""

from __future__ import annotations

import io
import os
import platform
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable

import mss
import pyautogui
import pyperclip
from google.genai import types
from PIL import Image

# Emergency FailSafe: moving the mouse cursor to the top-left corner (0, 0)
# immediately raises pyautogui.FailSafeException and aborts automation.
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.2

NORMALIZED_MAX = 1000
DEFAULT_MAX_IMAGE_WIDTH = 1280
DEFAULT_JPEG_QUALITY = 75
CLI_TIMEOUT_SECONDS = 20
MAX_CLI_OUTPUT_CHARS = 2500
MAX_ACCESSIBILITY_TREE_ELEMENTS = 120
MAX_ACCESSIBILITY_TREE_CHARS = 18000
ACCESSIBILITY_TREE_TIMEOUT_SECONDS = 12

DANGEROUS_CLI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rm -rf", re.compile(r"\brm\s+-[^\n]*(?:rf|fr)\b", re.IGNORECASE)),
    ("mkfs", re.compile(r"\b(?:mkfs|newfs_apfs|newfs_hfs)\b", re.IGNORECASE)),
    ("format", re.compile(r"(^|\s|;|&|\|)format(\s+[a-zA-Z]:|\s+/)", re.IGNORECASE)),
    ("del /s", re.compile(r"\bdel\s+/s\b", re.IGNORECASE)),
    ("shutdown", re.compile(r"\bshutdown\b", re.IGNORECASE)),
    ("reboot", re.compile(r"\breboot\b", re.IGNORECASE)),
    ("curl/wget pipe", re.compile(r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sh|bash|zsh|python\d*|perl|ruby|osascript)\b", re.IGNORECASE)),
    ("diskutil erase", re.compile(r"\bdiskutil\s+(?:erase|partition|zero|random)\b", re.IGNORECASE)),
    ("dd if=", re.compile(r"\bdd\s+if=", re.IGNORECASE)),
)

KEY_ALIASES: dict[str, str] = {
    "cmd": "command",
    "super": "command",
    "win": "command",
    "meta": "command",
    "control": "ctrl",
    "opt": "option",
    "alt": "option",
    "enter": "return",
    "esc": "escape",
    "del": "delete",
    "backspace": "backspace",
    "spacebar": "space",
    "pgup": "pageup",
    "pgdn": "pagedown",
}


def get_logical_screen_size() -> tuple[int, int]:
    """Return the logical display dimensions (width, height) in points/pixels."""
    size = pyautogui.size()
    return int(size.width), int(size.height)


def normalized_to_pixel(x: float, y: float) -> tuple[int, int]:
    """Convert normalized [0..1000] coordinates to safe logical screen pixels."""
    screen_w, screen_h = get_logical_screen_size()

    clamped_x = max(0.0, min(float(NORMALIZED_MAX), float(x)))
    clamped_y = max(0.0, min(float(NORMALIZED_MAX), float(y)))

    px_x = round((clamped_x / NORMALIZED_MAX) * max(1, screen_w - 1))
    px_y = round((clamped_y / NORMALIZED_MAX) * max(1, screen_h - 1))

    # Avoid triggering PyAutoGUI's (0, 0) failsafe corner via AI-generated clicks;
    # the human user can still slam the physical mouse to (0, 0) to abort.
    if px_x == 0 and px_y == 0:
        px_x = 2
        px_y = 2

    px_x = max(0, min(screen_w - 1, px_x))
    px_y = max(0, min(screen_h - 1, px_y))
    return px_x, px_y


def take_screenshot(
    max_width: int = DEFAULT_MAX_IMAGE_WIDTH,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> dict[str, Any]:
    """Capture the primary display, downscale lightly to save tokens, and return JPEG bytes."""
    with mss.mss() as sct:
        monitor_index = 1 if len(sct.monitors) > 1 else 0
        raw_shot = sct.grab(sct.monitors[monitor_index])
        image = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

    return _screenshot_result(image, max_width, quality)


def take_active_window_screenshot(
    max_width: int = DEFAULT_MAX_IMAGE_WIDTH,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> dict[str, Any]:
    """Capture the frontmost external window on macOS; use the screen elsewhere."""
    if platform.system() != "Darwin":
        return take_screenshot(max_width=max_width, quality=quality)

    window_info = _frontmost_external_window_info()
    if window_info is None:
        raise RuntimeError(
            "Không tìm thấy cửa sổ đang hoạt động để chụp. "
            "Hãy mở cửa sổ Quiz rồi thử lại."
        )
    window_id, owner_name = window_info

    with tempfile.TemporaryDirectory(prefix="pc-agent-quiz-") as temp_dir:
        image_path = Path(temp_dir) / "active-window.png"
        result = subprocess.run(
            [
                "/usr/sbin/screencapture",
                "-x",
                f"-l{window_id}",
                str(image_path),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            detail = result.stderr.strip()
            raise RuntimeError(
                detail or f"macOS screencapture failed with exit code {result.returncode}."
            )
        if not image_path.is_file() or image_path.stat().st_size == 0:
            raise RuntimeError(
                "macOS screencapture did not create an image for the active window."
            )
        with Image.open(image_path) as captured:
            image = captured.convert("RGB")

    screenshot = _screenshot_result(image, max_width, quality)
    screenshot["window_id"] = window_id
    screenshot["window_owner"] = owner_name
    return screenshot


def _frontmost_external_window_id() -> int | None:
    window_info = _frontmost_external_window_info()
    return window_info[0] if window_info is not None else None


def _frontmost_external_window_info() -> tuple[int, str] | None:
    try:
        import Quartz
    except ImportError as exc:
        raise RuntimeError("Quartz is required to locate the active macOS window.") from exc

    options = (
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements
    )
    windows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID)
    if not windows:
        return None

    current_pid = os.getpid()
    for window in windows:
        try:
            owner_pid = int(window.get(Quartz.kCGWindowOwnerPID, -1))
            layer = int(window.get(Quartz.kCGWindowLayer, -1))
            alpha = float(window.get(Quartz.kCGWindowAlpha, 1.0))
            bounds = window.get(Quartz.kCGWindowBounds) or {}
            width = float(bounds.get("Width", 0))
            height = float(bounds.get("Height", 0))
            window_id = int(window.get(Quartz.kCGWindowNumber, 0))
        except (AttributeError, TypeError, ValueError):
            continue
        if owner_pid == current_pid or layer != 0 or alpha <= 0:
            continue
        if width <= 0 or height <= 0:
            continue
        if window_id > 0:
            owner_name_key = getattr(Quartz, "kCGWindowOwnerName", None)
            owner_name = str(window.get(owner_name_key, "")).strip() if owner_name_key else ""
            return window_id, owner_name or "Unknown application"
    return None


def _screenshot_result(
    image: Image.Image,
    max_width: int,
    quality: int,
) -> dict[str, Any]:
    original_w, original_h = image.size
    if original_w > max_width:
        scale = max_width / float(original_w)
        target_h = max(1, round(original_h * scale))
        image = image.resize((max_width, target_h), Image.Resampling.LANCZOS)

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    jpeg_bytes = buffer.getvalue()

    logical_w, logical_h = get_logical_screen_size()
    return {
        "status": "success",
        "image_bytes": jpeg_bytes,
        "mime_type": "image/jpeg",
        "image_width": image.width,
        "image_height": image.height,
        "logical_screen_width": logical_w,
        "logical_screen_height": logical_h,
        "byte_size": len(jpeg_bytes),
    }


def observe_screen() -> dict[str, Any]:
    """Capture the current desktop screen on demand for Gemini inspection."""
    return take_screenshot()


def read_accessibility_tree(application_name: str = "") -> dict[str, Any]:
    """Read accessible controls and bounds from a macOS app without interacting with it."""
    if platform.system() != "Darwin":
        return {
            "status": "error",
            "error": "Accessibility tree reading is currently supported only on macOS.",
        }
    if not isinstance(application_name, str) or len(application_name) > 120:
        return {
            "status": "error",
            "error": "application_name must be a string of at most 120 characters.",
        }

    script = f'''on run argv
    set targetName to item 1 of argv
    tell application "System Events"
        if targetName is "" then
            set targetProcess to first application process whose frontmost is true
        else
            try
                set targetProcess to first application process whose name is targetName
            on error
                return "ERROR: Application process not found: " & targetName
            end try
        end if
        if (count of windows of targetProcess) is 0 then
            return "ERROR: The selected application has no accessible window."
        end if

        set targetWindow to front window of targetProcess
        set appName to name of targetProcess as text
        set windowName to name of targetWindow as text
        set uiElements to entire contents of targetWindow
        set totalElements to count of uiElements
        set shownElements to totalElements
        if shownElements > {MAX_ACCESSIBILITY_TREE_ELEMENTS} then
            set shownElements to {MAX_ACCESSIBILITY_TREE_ELEMENTS}
        end if
        set outputText to "Application: " & appName & linefeed & "Window: " & windowName & linefeed & "Elements: " & shownElements & " of " & totalElements & linefeed

        repeat with elementIndex from 1 to shownElements
            set uiElement to item elementIndex of uiElements
            set roleText to ""
            set nameText to ""
            set titleText to ""
            set descriptionText to ""
            set positionText to ""
            set sizeText to ""
            set enabledText to ""
            try
                set roleText to (role of uiElement) as text
            end try
            try
                set nameText to (name of uiElement) as text
            end try
            try
                set titleText to (title of uiElement) as text
            end try
            try
                set descriptionText to (description of uiElement) as text
            end try
            try
                set positionText to (position of uiElement) as text
            end try
            try
                set sizeText to (size of uiElement) as text
            end try
            try
                set enabledText to (enabled of uiElement) as text
            end try
            set outputText to outputText & "- [" & roleText & "] name=" & nameText & " title=" & titleText & " description=" & descriptionText & " position=" & positionText & " size=" & sizeText & " enabled=" & enabledText & linefeed
        end repeat

        if totalElements > shownElements then
            set outputText to outputText & "NOTE: Tree truncated to the first {MAX_ACCESSIBILITY_TREE_ELEMENTS} elements."
        end if
        return outputText
    end tell
end run'''

    try:
        result = subprocess.run(
            ["osascript", "-e", script, application_name],
            capture_output=True,
            text=True,
            timeout=ACCESSIBILITY_TREE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "error": (
                "Reading the accessibility tree exceeded the "
                f"{ACCESSIBILITY_TREE_TIMEOUT_SECONDS}-second timeout."
            ),
        }
    except OSError as exc:
        return {"status": "error", "error": f"Could not run osascript: {exc}"}

    output = result.stdout.strip()
    if result.returncode != 0:
        return {
            "status": "error",
            "error": result.stderr.strip() or f"osascript exited with code {result.returncode}.",
        }
    if output.startswith("ERROR:"):
        return {"status": "error", "error": output.removeprefix("ERROR:").strip()}

    tree = output[:MAX_ACCESSIBILITY_TREE_CHARS]
    if len(output) > MAX_ACCESSIBILITY_TREE_CHARS:
        tree += "\nNOTE: Output truncated to fit the response limit."
    try:
        screen_width, screen_height = get_logical_screen_size()
        screen_size = {"width": screen_width, "height": screen_height}
    except Exception as exc:
        return {
            "status": "success",
            "tree": tree,
            "screen_size_error": f"Could not read logical screen size: {exc}",
        }

    return {
        "status": "success",
        "tree": tree,
        "screen_size": screen_size,
        "note": "Read-only tree; field values are intentionally omitted for privacy.",
    }


def mouse_click(
    x: float,
    y: float,
    button: str = "left",
    double: bool = False,
) -> dict[str, Any]:
    """Click at normalized (0..1000) coordinates mapped to actual screen pixels."""
    normalized_button = button.strip().lower()
    if normalized_button not in {"left", "right", "middle"}:
        return {
            "status": "error",
            "error": f"Unsupported mouse button '{button}'. Use 'left', 'right', or 'middle'.",
        }

    px_x, px_y = normalized_to_pixel(x, y)
    clicks = 2 if double else 1

    pyautogui.moveTo(px_x, px_y, duration=0.15)
    pyautogui.click(x=px_x, y=px_y, clicks=clicks, interval=0.1, button=normalized_button)

    return {
        "status": "success",
        "normalized": {"x": x, "y": y},
        "pixel": {"x": px_x, "y": px_y},
        "button": normalized_button,
        "double": bool(double),
    }


def type_text(text: str, press_enter: bool = False) -> dict[str, Any]:
    """Copy text (including accented Vietnamese) to clipboard via pyperclip and paste it."""
    if not text and not press_enter:
        return {"status": "error", "error": "Empty text provided and press_enter is False."}

    system_name = platform.system()
    paste_keys = ["command", "v"] if system_name == "Darwin" else ["ctrl", "v"]
    enter_key = "return" if system_name == "Darwin" else "enter"

    if text:
        previous_clipboard: str | None = None
        try:
            previous_clipboard = pyperclip.paste()
        except Exception:
            previous_clipboard = None

        pyperclip.copy(text)
        time.sleep(0.06)
        press_hotkey(paste_keys)
        time.sleep(0.18)

        if previous_clipboard is not None:
            try:
                pyperclip.copy(previous_clipboard)
            except Exception:
                pass

    if press_enter:
        time.sleep(0.05)
        pyautogui.press(enter_key)

    return {
        "status": "success",
        "typed_length": len(text),
        "press_enter": bool(press_enter),
        "method": "pyperclip_paste",
    }


def _normalize_key(key: str) -> str:
    """Normalize key names for PyAutoGUI compatibility."""
    cleaned = key.strip().lower()
    normalized = KEY_ALIASES.get(cleaned, cleaned)
    if platform.system() != "Darwin" and normalized == "option":
        return "alt"
    return normalized


def press_hotkey(keys: list[str]) -> dict[str, Any]:
    """Press a hotkey combination (e.g. ['command', 'c'] or ['ctrl', 'c'])."""
    if not keys or not isinstance(keys, list):
        return {"status": "error", "error": "keys must be a non-empty list of key names."}

    normalized_keys = [_normalize_key(str(k)) for k in keys if str(k).strip()]
    if not normalized_keys:
        return {"status": "error", "error": "No valid keys provided."}

    if len(normalized_keys) == 1:
        pyautogui.press(normalized_keys[0])
    else:
        modifiers = normalized_keys[:-1]
        trigger_key = normalized_keys[-1]
        for mod in modifiers:
            pyautogui.keyDown(mod)
            time.sleep(0.04)
        pyautogui.press(trigger_key)
        time.sleep(0.04)
        for mod in reversed(modifiers):
            pyautogui.keyUp(mod)
            time.sleep(0.02)

    return {
        "status": "success",
        "keys": normalized_keys,
    }


def detect_dangerous_command(command: str) -> str | None:
    """Return a matched dangerous pattern label if the shell command needs explicit user approval."""
    for label, pattern in DANGEROUS_CLI_PATTERNS:
        if pattern.search(command):
            return label
    return None


def _truncate_cli_output(text: str, limit: int = MAX_CLI_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... (đã cắt bớt {len(text) - limit} ký tự để tiết kiệm token)"


def _escape_applescript_string(text: str) -> str:
    """Escape backslashes and double quotes for AppleScript double-quoted string literals."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _build_macos_admin_applescript(command: str) -> str:
    """Strip leading sudo and wrap command in AppleScript administrator privileges (Touch ID/password)."""
    stripped_cmd = re.sub(r"^\s*sudo(?:\s+-[A-Za-z]+)*\s+", "", command).strip()
    escaped = _escape_applescript_string(stripped_cmd)
    return f'do shell script "{escaped}" with administrator privileges'


def _ask_dangerous_command_confirmation(
    command: str,
    matched_rule: str,
    confirm_callback: Callable[[str, str], bool] | None = None,
) -> bool:
    """Prompt the user via confirm_callback or tkinter.messagebox.askyesno on the main thread."""
    if confirm_callback is not None:
        return bool(confirm_callback(command, matched_rule))

    if threading.current_thread() is threading.main_thread():
        try:
            return bool(
                messagebox.askyesno(
                    title="Cảnh báo Safety Guard",
                    message=(
                        f"Lệnh CLI chứa mẫu nguy hiểm ({matched_rule}):\n\n"
                        f"{command}\n\n"
                        "Bạn có chắc chắn muốn cho phép chạy lệnh này không?"
                    ),
                )
            )
        except Exception:
            return False

    return False


def run_shell_command(
    command: str,
    require_admin: bool = False,
    confirm_callback: Callable[[str, str], bool] | None = None,
) -> dict[str, Any]:
    """Execute a shell command (zsh/bash on macOS/Linux, PowerShell on Windows) with Touch ID & Safety Guard."""
    cleaned = command.strip()
    if not cleaned:
        return {"status": "error", "error": "Empty command provided."}

    matched_danger = detect_dangerous_command(cleaned)
    if matched_danger is not None:
        approved = _ask_dangerous_command_confirmation(
            command=cleaned,
            matched_rule=matched_danger,
            confirm_callback=confirm_callback,
        )
        if not approved:
            return {
                "status": "denied",
                "command": cleaned,
                "error": (
                    f"Người dùng đã từ chối hoặc chưa xác nhận lệnh nguy hiểm '{matched_danger}'."
                ),
            }

    system_name = platform.system()
    work_dir = os.path.expanduser("~")
    env = dict(os.environ)
    starts_with_sudo = bool(re.match(r"^\s*sudo\s+", cleaned, re.IGNORECASE))
    use_macos_admin = system_name == "Darwin" and (require_admin or starts_with_sudo)

    if use_macos_admin:
        applescript = _build_macos_admin_applescript(cleaned)
        shell_cmd = ["osascript", "-e", applescript]
    elif system_name == "Windows":
        shell_cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", cleaned]
    else:
        local_node_bin = str(Path(__file__).resolve().parent / ".tools" / "node" / "bin")
        path_parts = [p for p in env.get("PATH", "").split(":") if p]
        for candidate in (local_node_bin, "/opt/homebrew/bin", "/usr/local/bin"):
            if os.path.isdir(candidate) and candidate not in path_parts:
                path_parts.insert(0, candidate)
        env["PATH"] = ":".join(path_parts)
        shell_bin = "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/bash"
        shell_cmd = [shell_bin, "-c", cleaned]

    try:
        proc = subprocess.run(
            shell_cmd,
            cwd=work_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=CLI_TIMEOUT_SECONDS,
        )
        return {
            "status": "success" if proc.returncode == 0 else "error",
            "exit_code": proc.returncode,
            "admin_prompted": use_macos_admin,
            "stdout": _truncate_cli_output(proc.stdout.strip()),
            "stderr": _truncate_cli_output(proc.stderr.strip()),
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "command": cleaned,
            "error": f"Lệnh vượt quá thời gian chờ {CLI_TIMEOUT_SECONDS} giây.",
        }
    except Exception as exc:
        return {
            "status": "error",
            "command": cleaned,
            "error": str(exc),
        }


GUI_ACTION_TOOLS = frozenset({
    "observe_screen",
    "take_screenshot",
    "mouse_click",
    "type_text",
    "press_hotkey",
})

BUILTIN_TOOL_NAMES = frozenset({
    "observe_screen",
    "take_screenshot",
    "read_accessibility_tree",
    "mouse_click",
    "type_text",
    "press_hotkey",
    "run_shell_command",
})

BUILTIN_DECLARATIONS: list[types.FunctionDeclaration] = [
    types.FunctionDeclaration(
        name="observe_screen",
        description=(
            "Capture a fresh screenshot of the current desktop screen on demand. "
            "Use this only when you need updated visual context (e.g. for closed apps without CLI)."
        ),
        parameters=None,
    ),
    types.FunctionDeclaration(
        name="read_accessibility_tree",
        description=(
            "Read the UI accessibility tree of a macOS application without clicking or typing. "
            "Returns accessible element roles, labels, descriptions, bounds, and enabled states; "
            "does not return input field values. Leave application_name empty for the frontmost "
            "application, or provide its process name. Use this to inspect readable controls "
            "before choosing a GUI action; macOS may require Accessibility permission."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "application_name": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "Optional exact macOS process name (for example, 'Safari'). "
                        "Empty string selects the frontmost application."
                    ),
                ),
            },
            required=[],
        ),
    ),
    types.FunctionDeclaration(
        name="mouse_click",
        description=(
            "Move the mouse and click at normalized screen coordinates (0 to 1000). "
            "(0, 0) is the top-left corner and (1000, 1000) is the bottom-right corner."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "x": types.Schema(
                    type=types.Type.INTEGER,
                    description="Normalized horizontal coordinate from 0 (left) to 1000 (right).",
                ),
                "y": types.Schema(
                    type=types.Type.INTEGER,
                    description="Normalized vertical coordinate from 0 (top) to 1000 (bottom).",
                ),
                "button": types.Schema(
                    type=types.Type.STRING,
                    enum=["left", "right", "middle"],
                    description="Mouse button to click. Defaults to 'left'.",
                ),
                "double": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Whether to perform a double-click. Defaults to false.",
                ),
            },
            required=["x", "y"],
        ),
    ),
    types.FunctionDeclaration(
        name="type_text",
        description=(
            "Type text (including accented Vietnamese and Unicode) into the focused input field "
            "using pyperclip clipboard paste (Cmd+V on macOS, Ctrl+V on Windows/Linux), optionally pressing Enter."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "text": types.Schema(
                    type=types.Type.STRING,
                    description="The text content to type.",
                ),
                "press_enter": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Whether to press Enter/Return after pasting. Defaults to false.",
                ),
            },
            required=["text"],
        ),
    ),
    types.FunctionDeclaration(
        name="press_hotkey",
        description=(
            "Press a keyboard shortcut or single key. On macOS, use 'command' for Cmd "
            "(e.g. ['command', 'space'] for Spotlight, ['command', 'c'] for Copy). "
            "Aliases like 'cmd', 'alt', 'enter', 'esc' are supported."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "keys": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(type=types.Type.STRING),
                    description="Ordered list of keys to press together, e.g. ['command', 'c'].",
                ),
            },
            required=["keys"],
        ),
    ),
    types.FunctionDeclaration(
        name="run_shell_command",
        description=(
            "Execute a shell command (zsh/bash on macOS/Linux, PowerShell on Windows, timeout 20s). "
            "On macOS, prefer `osascript -e '...'` (AppleScript), `open -a \"AppName\"`, `shortcuts run \"...\"`, "
            "`pbcopy`, or CLI commands for instant control. Set require_admin=true when administrator/Touch ID "
            "privileges are needed on macOS."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "command": types.Schema(
                    type=types.Type.STRING,
                    description="The shell command to execute.",
                ),
                "require_admin": types.Schema(
                    type=types.Type.BOOLEAN,
                    description=(
                        "Set true on macOS to prompt native Touch ID / administrator privileges "
                        "via AppleScript instead of hanging on sudo. Defaults to false."
                    ),
                ),
            },
            required=["command"],
        ),
    ),
]


def get_builtin_function_declarations() -> list[types.FunctionDeclaration]:
    """Return the built-in FunctionDeclaration list for Gemini."""
    return list(BUILTIN_DECLARATIONS)


def execute_builtin_tool(
    name: str,
    args: dict[str, Any] | None,
    confirm_danger_cb: Callable[[str, str], bool] | None = None,
) -> dict[str, Any]:
    """Dispatch a built-in GUI/CLI tool call by name and return a result dict."""
    safe_args = args or {}

    if name in ("observe_screen", "take_screenshot"):
        shot = observe_screen()
        return {
            "status": shot["status"],
            "image_bytes": shot["image_bytes"],
            "mime_type": shot["mime_type"],
            "metadata": {
                "image_width": shot["image_width"],
                "image_height": shot["image_height"],
                "logical_screen_width": shot["logical_screen_width"],
                "logical_screen_height": shot["logical_screen_height"],
                "byte_size": shot["byte_size"],
            },
        }

    if name == "read_accessibility_tree":
        return read_accessibility_tree(
            application_name=str(safe_args.get("application_name", ""))
        )

    if name == "mouse_click":
        if "x" not in safe_args or "y" not in safe_args:
            return {"status": "error", "error": "Both 'x' and 'y' arguments are required."}
        return mouse_click(
            x=float(safe_args["x"]),
            y=float(safe_args["y"]),
            button=str(safe_args.get("button", "left")),
            double=bool(safe_args.get("double", False)),
        )

    if name == "type_text":
        return type_text(
            text=str(safe_args.get("text", "")),
            press_enter=bool(safe_args.get("press_enter", False)),
        )

    if name == "press_hotkey":
        raw_keys = safe_args.get("keys", [])
        if not isinstance(raw_keys, list):
            return {"status": "error", "error": "'keys' must be a list of strings."}
        return press_hotkey([str(k) for k in raw_keys])

    if name == "run_shell_command":
        return run_shell_command(
            command=str(safe_args.get("command", "")),
            require_admin=bool(safe_args.get("require_admin", False)),
            confirm_callback=confirm_danger_cb,
        )

    return {"status": "error", "error": f"Unknown built-in tool: {name}"}
