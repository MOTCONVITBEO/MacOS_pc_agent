"""Restart supervisor for the desktop agent, with rollback after an early crash."""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from self_editor import get_pending_change, rollback_last_change

APP_DIR = Path(__file__).resolve().parent
MAIN_PATH = APP_DIR / "main.py"
RESTART_EXIT_CODE = 42
EARLY_CRASH_WINDOW_SECONDS = 5.0


def _change_is_recent(change: dict[str, str] | None) -> bool:
    if change is None:
        return False
    try:
        changed_at = datetime.fromisoformat(change["changed_at"])
    except (KeyError, ValueError):
        return False
    if changed_at.tzinfo is None:
        return False
    age = (datetime.now(changed_at.tzinfo) - changed_at).total_seconds()
    return 0 <= age <= EARLY_CRASH_WINDOW_SECONDS


def main() -> int:
    """Run main.py until it exits normally or an unrecoverable crash occurs."""
    restart_change: dict[str, str] | None = None
    launch_args = list(sys.argv[1:])
    attempt = 0
    while True:
        attempt += 1
        print(
            f"[Watchdog] Đang khởi chạy main.py (lần {attempt})...",
            file=sys.stderr,
            flush=True,
        )
        process = subprocess.run(
            [sys.executable, str(MAIN_PATH), *launch_args],
            cwd=APP_DIR,
            check=False,
        )
        exit_code = process.returncode

        if exit_code == RESTART_EXIT_CODE:
            restart_change = get_pending_change()
            change_info = (
                f" ({restart_change['filename']})"
                if isinstance(restart_change, dict) and restart_change.get("filename")
                else ""
            )
            print(
                f"[Watchdog] main.py thoát với mã {exit_code}{change_info} — đang khởi động lại...",
                file=sys.stderr,
                flush=True,
            )
            if "--cli" in launch_args:
                print(
                    "[Watchdog] Restarting in desktop mode to avoid repeating the completed CLI task.",
                    file=sys.stderr,
                    flush=True,
                )
                launch_args = []
            continue

        if exit_code != 0:
            print(
                f"[Watchdog] main.py thoát lỗi với mã {exit_code}.",
                file=sys.stderr,
                flush=True,
            )
            change = get_pending_change()
            if (
                change is not None
                and change == restart_change
                and _change_is_recent(change)
            ):
                print(
                    "[Watchdog] App crashed shortly after a code change. "
                    f"Rolling back {change['filename']} and restarting.",
                    file=sys.stderr,
                    flush=True,
                )
                result = rollback_last_change(change["filename"])
                print(f"[Watchdog] {result}", file=sys.stderr, flush=True)
                if result.startswith("Success:"):
                    restart_change = None
                    continue
            return exit_code

        print(
            "[Watchdog] main.py đã thoát bình thường (mã 0).",
            file=sys.stderr,
            flush=True,
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
