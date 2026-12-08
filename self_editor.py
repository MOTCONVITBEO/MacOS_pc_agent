"""Guarded project-code editing with syntax validation, backups, and rollback."""

from __future__ import annotations

import ast
import difflib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
BACKUP_ROOT = PROJECT_ROOT / ".backups"
PENDING_CHANGE_PATH = BACKUP_ROOT / ".pending_restart.json"
_EDIT_LOCK = threading.RLock()
README_CHANGELOG_HEADING = "10. LỊCH SỬ CẬP NHẬT TỰ ĐỘNG"


def _resolve_project_file(filename: str) -> Path:
    """Resolve a relative project path and reject paths escaping the project root."""
    relative = Path(filename)
    if not filename.strip() or relative.is_absolute():
        raise ValueError("filename must be a non-empty relative path inside the project.")
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("filename must not contain empty, '.' or '..' path components.")

    root = PROJECT_ROOT.resolve()
    target = (root / relative).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError("filename resolves outside the project root.")
    if target == BACKUP_ROOT.resolve() or BACKUP_ROOT.resolve() in target.parents:
        raise ValueError("The .backups directory cannot be edited through project tools.")
    if target.suffix.lower() not in {".py", ".json"}:
        raise ValueError("Only .py and .json project files can be read or edited.")
    return target


def _backup_basename(relative: Path) -> str:
    return relative.as_posix().replace("/", "__")


def _ensure_backup_root() -> Path:
    root = PROJECT_ROOT.resolve()
    if BACKUP_ROOT.is_symlink():
        raise ValueError("The .backups directory must not be a symbolic link.")
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    backup_root = BACKUP_ROOT.resolve()
    if backup_root == root or not backup_root.is_relative_to(root):
        raise ValueError("The .backups directory must remain inside the project root.")
    return backup_root


def _backup_metadata_path(backup_path: Path) -> Path:
    return backup_path.with_name(f"{backup_path.name}.json")


def _write_backup_metadata(
    backup_path: Path,
    filename: str,
    timestamp: datetime,
    operation: str,
    reason: str,
) -> None:
    metadata = {
        "backup": backup_path.name,
        "filename": filename,
        "timestamp": timestamp.isoformat(),
        "operation": operation,
        "reason": reason.strip(),
    }
    _write_atomically(
        _backup_metadata_path(backup_path),
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
    )


def _create_code_backup(
    source_path: Path,
    relative: Path,
    timestamp: datetime,
    operation: str,
    reason: str,
) -> Path:
    backup_root = _ensure_backup_root()
    backup_name = (
        f"{_backup_basename(relative)}_"
        f"{timestamp.strftime('%Y%m%dT%H%M%S.%fZ')}.bak"
    )
    backup_path = backup_root / backup_name
    shutil.copy2(source_path, backup_path)
    _write_backup_metadata(
        backup_path,
        relative.as_posix(),
        timestamp,
        operation,
        reason,
    )
    return backup_path


def _backup_info(backup_path: Path) -> dict[str, str] | None:
    metadata_path = _backup_metadata_path(backup_path)
    if metadata_path.is_symlink():
        raise ValueError(f"Backup metadata must not be a symbolic link: {metadata_path}")
    if metadata_path.exists() and (
        not metadata_path.is_file()
        or metadata_path.resolve().parent != backup_path.parent
    ):
        raise ValueError(f"Invalid backup metadata path: {metadata_path}")
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid backup metadata {metadata_path}: {exc}") from exc
        if not isinstance(metadata, dict):
            raise ValueError(f"Invalid backup metadata {metadata_path}.")
        filename = metadata.get("filename")
        timestamp = metadata.get("timestamp")
        reason = metadata.get("reason", "")
        if (
            metadata.get("backup") != backup_path.name
            or not isinstance(filename, str)
            or not isinstance(timestamp, str)
            or not isinstance(reason, str)
        ):
            raise ValueError(f"Invalid backup metadata {metadata_path}.")
        relative = _resolve_project_file(filename).relative_to(
            PROJECT_ROOT.resolve()
        )
        return {
            "backup_name": backup_path.name,
            "filename": relative.as_posix(),
            "timestamp": timestamp,
            "reason": reason,
        }

    match = re.fullmatch(
        r"(?P<base>.+)_(?P<timestamp>\d{8}T\d{6}\.\d{6}Z)\.bak",
        backup_path.name,
    )
    if match is None:
        return None
    filename = match.group("base").replace("__", "/")
    try:
        relative = _resolve_project_file(filename).relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return None
    return {
        "backup_name": backup_path.name,
        "filename": relative.as_posix(),
        "timestamp": match.group("timestamp"),
        "reason": "Legacy backup (reason unavailable)",
    }


def _write_atomically(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        if mode is not None:
            os.chmod(temp_path, mode)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def _append_readme_change(
    filename: str,
    action: str,
    reason: str,
    timestamp: datetime,
) -> tuple[Path, Path | None, bool]:
    root = PROJECT_ROOT.resolve()
    readme_path = (root / "Readme.txt").resolve()
    if readme_path == root or not readme_path.is_relative_to(root):
        raise ValueError("Readme.txt must remain inside the project root.")
    if readme_path.exists() and not readme_path.is_file():
        raise ValueError("Readme.txt must be a regular file.")

    existed = readme_path.is_file()
    original = readme_path.read_text(encoding="utf-8") if existed else ""
    backup_path: Path | None = None
    if existed:
        backup_root = _ensure_backup_root()
        backup_name = f"Readme.txt_{timestamp.strftime('%Y%m%dT%H%M%S.%fZ')}.bak"
        backup_path = backup_root / backup_name
        shutil.copy2(readme_path, backup_path)

    entry_time = timestamp.isoformat(timespec="seconds").replace("+00:00", "Z")
    summary = " ".join(reason.split())
    entry = f"- {entry_time} | {action} {filename} | {summary}"
    if README_CHANGELOG_HEADING in original:
        updated = f"{original.rstrip()}\n{entry}\n"
    else:
        heading = (
            f"{README_CHANGELOG_HEADING}\n"
            "----------------------------------\n"
            "Các thay đổi mã nguồn do công cụ tự sửa được ghi tại đây.\n"
        )
        if original.strip():
            updated = f"{original.rstrip()}\n\n{heading}{entry}\n"
        else:
            updated = f"{heading}{entry}\n"

    mode = stat.S_IMODE(readme_path.stat().st_mode) if existed else None
    _write_atomically(readme_path, updated, mode)
    return readme_path, backup_path, existed


def _restore_readme_snapshot(snapshot: tuple[Path, Path | None, bool]) -> None:
    readme_path, backup_path, existed = snapshot
    if existed and backup_path is not None:
        shutil.copy2(backup_path, readme_path)
    else:
        readme_path.unlink(missing_ok=True)


def _pending_change() -> dict[str, str] | None:
    if not PENDING_CHANGE_PATH.exists():
        return None
    try:
        data = json.loads(PENDING_CHANGE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    filename = data.get("filename")
    backup = data.get("backup")
    changed_at = data.get("changed_at")
    if not all(isinstance(value, str) for value in (filename, backup, changed_at)):
        return None
    return {"filename": filename, "backup": backup, "changed_at": changed_at}


def _clear_pending_change() -> None:
    try:
        PENDING_CHANGE_PATH.unlink(missing_ok=True)
    except OSError as exc:
        raise OSError(f"Could not clear the pending restart marker: {exc}") from exc


def read_project_code(filename: str) -> str:
    """Read a project Python or JSON file with line numbers."""
    try:
        path = _resolve_project_file(filename)
        if not path.is_file():
            return f"Error: project file '{filename}' does not exist."
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError) as exc:
        return f"Error reading '{filename}': {exc}"

    lines = content.splitlines()
    if not lines:
        return f"{filename} is empty."
    width = len(str(len(lines)))
    return "\n".join(f"{line_number:>{width}} | {line}" for line_number, line in enumerate(lines, 1))


def patch_project_code(filename: str, new_content: str, reason: str) -> str:
    """Validate, back up, and atomically replace a project Python or JSON file."""
    if not reason.strip():
        return "Error: a non-empty change plan/reason is required."
    if not isinstance(new_content, str):
        return "Error: new_content must be a string."

    try:
        path = _resolve_project_file(filename)
        if not path.is_file():
            return f"Error: project file '{filename}' does not exist; refusing to create it."

        if path.suffix.lower() == ".py":
            try:
                ast.parse(new_content, filename=filename)
            except SyntaxError as exc:
                location = f"line {exc.lineno or '?'}"
                if exc.offset is not None:
                    location += f", column {exc.offset}"
                return f"SyntaxError in {filename} at {location}: {exc.msg}"
        else:
            try:
                json.loads(new_content)
            except json.JSONDecodeError as exc:
                return (
                    f"JSON syntax error in {filename} at line {exc.lineno}, "
                    f"column {exc.colno}: {exc.msg}"
                )

        with _EDIT_LOCK:
            original = path.read_text(encoding="utf-8")
            relative = path.relative_to(PROJECT_ROOT.resolve())
            changed_at = datetime.now(timezone.utc)
            backup_path = _create_code_backup(
                path,
                relative,
                changed_at,
                "patch",
                reason,
            )

            readme_snapshot: tuple[Path, Path | None, bool] | None = None
            try:
                _write_atomically(path, new_content, stat.S_IMODE(path.stat().st_mode))
                readme_snapshot = _append_readme_change(
                    relative.as_posix(),
                    "Cập nhật",
                    reason,
                    changed_at,
                )
                marker = {
                    "filename": relative.as_posix(),
                    "backup": backup_path.name,
                    "changed_at": changed_at.isoformat(),
                    "reason": reason.strip(),
                }
                _write_atomically(
                    PENDING_CHANGE_PATH,
                    json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
                )
            except (OSError, UnicodeError, ValueError) as exc:
                shutil.copy2(backup_path, path)
                if readme_snapshot is not None:
                    try:
                        _restore_readme_snapshot(readme_snapshot)
                    except OSError as rollback_exc:
                        raise OSError(
                            f"{exc}; restoring the README snapshot also failed: {rollback_exc}"
                        ) from rollback_exc
                raise

        diff = difflib.unified_diff(
            original.splitlines(),
            new_content.splitlines(),
            fromfile=f"a/{relative.as_posix()}",
            tofile=f"b/{relative.as_posix()}",
            lineterm="",
        )
        diff_text = "\n".join(diff)
        if len(diff_text) > 12000:
            diff_text = diff_text[:12000] + "\n... (diff truncated)"
        return (
            f"Success: updated {relative.as_posix()}.\n"
            f"Backup: .backups/{backup_path.name}\n"
            "Readme.txt: automatically updated and backed up.\n"
            f"Reason: {reason.strip()}\n"
            f"Unified diff:\n{diff_text or '(no content changes)'}"
        )
    except (OSError, UnicodeError, ValueError) as exc:
        return f"Error patching '{filename}': {exc}"


def rollback_last_change(filename: str) -> str:
    """Restore the newest saved backup for a project file."""
    try:
        path = _resolve_project_file(filename)
        relative = path.relative_to(PROJECT_ROOT.resolve())
        prefix = f"{_backup_basename(relative)}_"
        backup_root = _ensure_backup_root()
        backups = sorted(
            (
                backup for backup in backup_root.glob(f"{prefix}*.bak")
                if backup.is_file() and backup.resolve().parent == backup_root
            ),
            key=lambda backup: backup.name,
        )
        if not backups:
            return f"Error: no backup exists for '{relative.as_posix()}'."

        latest = backups[-1]
        with _EDIT_LOCK:
            existed_before = path.is_file()
            original_content = path.read_text(encoding="utf-8") if existed_before else None
            original_mode = stat.S_IMODE(path.stat().st_mode) if existed_before else None
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(latest, path)
            readme_snapshot: tuple[Path, Path | None, bool] | None = None
            try:
                readme_snapshot = _append_readme_change(
                    relative.as_posix(),
                    "Rollback",
                    f"Restored from .backups/{latest.name}",
                    datetime.now(timezone.utc),
                )
                pending = _pending_change()
                if pending and pending.get("filename") == relative.as_posix():
                    _clear_pending_change()
            except (OSError, UnicodeError, ValueError):
                if (
                    existed_before
                    and original_content is not None
                    and original_mode is not None
                ):
                    _write_atomically(path, original_content, original_mode)
                else:
                    path.unlink(missing_ok=True)
                if readme_snapshot is not None:
                    _restore_readme_snapshot(readme_snapshot)
                raise
        return (
            f"Success: restored {relative.as_posix()} from .backups/{latest.name}; "
            "Readme.txt was updated."
        )
    except (OSError, UnicodeError, ValueError) as exc:
        return f"Error rolling back '{filename}': {exc}"


def list_project_backups() -> list[dict[str, str]]:
    """List saved Python/JSON project-code backups newest first."""
    project_root = PROJECT_ROOT.resolve()
    if BACKUP_ROOT.is_symlink():
        raise ValueError("The .backups directory must not be a symbolic link.")
    backup_root = BACKUP_ROOT.resolve()
    if backup_root == project_root or not backup_root.is_relative_to(project_root):
        raise ValueError("The .backups directory must remain inside the project root.")
    if not backup_root.exists():
        return []

    pending = _recent_pending_change()
    protected_backup = pending.get("backup") if pending is not None else None
    records: list[dict[str, str]] = []
    with _EDIT_LOCK:
        for backup_path in backup_root.glob("*.bak"):
            if (
                backup_path.is_symlink()
                or not backup_path.is_file()
                or backup_path.resolve().parent != backup_root
            ):
                continue
            info = _backup_info(backup_path)
            if info is None:
                continue
            info["protected"] = "true" if backup_path.name == protected_backup else "false"
            records.append(info)

    def sort_key(record: dict[str, str]) -> float:
        try:
            timestamp = datetime.fromisoformat(record["timestamp"])
        except ValueError:
            try:
                timestamp = datetime.strptime(
                    record["timestamp"],
                    "%Y%m%dT%H%M%S.%fZ",
                ).replace(tzinfo=timezone.utc)
            except ValueError:
                return 0.0
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.timestamp()

    return sorted(records, key=sort_key, reverse=True)


def _resolve_backup_file(backup_name: str) -> Path:
    if (
        not backup_name
        or Path(backup_name).name != backup_name
        or not backup_name.endswith(".bak")
    ):
        raise ValueError("A backup filename (not a path) is required.")
    project_root = PROJECT_ROOT.resolve()
    if BACKUP_ROOT.is_symlink():
        raise ValueError("The .backups directory must not be a symbolic link.")
    backup_root = BACKUP_ROOT.resolve()
    if backup_root == project_root or not backup_root.is_relative_to(project_root):
        raise ValueError("The .backups directory must remain inside the project root.")
    backup_path = backup_root / backup_name
    if (
        backup_path.is_symlink()
        or not backup_path.is_file()
        or backup_path.resolve().parent != backup_root
    ):
        raise ValueError(f"Backup '{backup_name}' does not exist or is not a regular file.")
    return backup_path


def restore_project_backup(backup_name: str) -> str:
    """Restore a selected code backup while snapshotting the current file first."""
    try:
        with _EDIT_LOCK:
            backup_path = _resolve_backup_file(backup_name)
            info = _backup_info(backup_path)
            if info is None:
                return f"Error: '{backup_name}' is not a recognized code backup."
            target = _resolve_project_file(info["filename"])
            restored_content = backup_path.read_text(encoding="utf-8")
            if target.suffix.lower() == ".py":
                try:
                    ast.parse(restored_content, filename=info["filename"])
                except SyntaxError as exc:
                    return (
                        f"Error: backup has invalid Python syntax at line "
                        f"{exc.lineno or '?'}: {exc.msg}"
                    )
            else:
                try:
                    json.loads(restored_content)
                except json.JSONDecodeError as exc:
                    return (
                        f"Error: backup has invalid JSON at line {exc.lineno}, "
                        f"column {exc.colno}: {exc.msg}"
                    )

            changed_at = datetime.now(timezone.utc)
            original_exists = target.is_file()
            original_content = (
                target.read_text(encoding="utf-8") if original_exists else None
            )
            original_mode = (
                stat.S_IMODE(target.stat().st_mode) if original_exists else None
            )
            undo_backup = (
                _create_code_backup(
                    target,
                    target.relative_to(PROJECT_ROOT.resolve()),
                    changed_at,
                    "fallback-snapshot",
                    f"Before restoring .backups/{backup_path.name}",
                )
                if original_exists
                else backup_path
            )
            readme_snapshot: tuple[Path, Path | None, bool] | None = None
            try:
                backup_mode = stat.S_IMODE(backup_path.stat().st_mode)
                _write_atomically(target, restored_content, backup_mode)
                relative = target.relative_to(PROJECT_ROOT.resolve())
                readme_snapshot = _append_readme_change(
                    relative.as_posix(),
                    "Fallback restore",
                    f"Restored from .backups/{backup_path.name}",
                    changed_at,
                )
                marker = {
                    "filename": relative.as_posix(),
                    "backup": undo_backup.name,
                    "changed_at": changed_at.isoformat(),
                    "reason": f"Fallback restore from {backup_path.name}",
                }
                _write_atomically(
                    PENDING_CHANGE_PATH,
                    json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
                )
            except (OSError, UnicodeError, ValueError):
                if (
                    original_exists
                    and original_content is not None
                    and original_mode is not None
                ):
                    _write_atomically(target, original_content, original_mode)
                else:
                    target.unlink(missing_ok=True)
                if readme_snapshot is not None:
                    _restore_readme_snapshot(readme_snapshot)
                raise

        return (
            f"Success: restored {info['filename']} from .backups/{backup_path.name}. "
            f"Current version saved as .backups/{undo_backup.name}; restart required."
        )
    except (OSError, UnicodeError, ValueError) as exc:
        return f"Error restoring backup '{backup_name}': {exc}"


def delete_project_backup(backup_name: str) -> str:
    """Delete one selected code backup and its metadata."""
    try:
        with _EDIT_LOCK:
            backup_path = _resolve_backup_file(backup_name)
            info = _backup_info(backup_path)
            if info is None:
                return f"Error: '{backup_name}' is not a recognized code backup."
            pending = _recent_pending_change()
            if pending is not None and pending.get("backup") == backup_path.name:
                return (
                    "Error: this backup is temporarily protected while the watchdog "
                    "can still use it for crash recovery."
                )
            metadata_path = _backup_metadata_path(backup_path)
            if metadata_path.is_symlink():
                raise ValueError("Backup metadata must not be a symbolic link.")
            if metadata_path.exists() and (
                not metadata_path.is_file()
                or metadata_path.resolve().parent != backup_path.parent
            ):
                raise ValueError("Backup metadata must remain inside .backups.")
            backup_path.unlink()
            metadata_path.unlink(missing_ok=True)
        return f"Success: deleted backup .backups/{backup_name}."
    except (OSError, UnicodeError, ValueError) as exc:
        return f"Error deleting backup '{backup_name}': {exc}"


def _recent_pending_change() -> dict[str, str] | None:
    pending = _pending_change()
    if pending is None:
        return None
    try:
        changed_at = datetime.fromisoformat(pending["changed_at"])
    except ValueError:
        return None
    if changed_at.tzinfo is None:
        return None
    age = (datetime.now(changed_at.tzinfo) - changed_at).total_seconds()
    return pending if 0 <= age <= 5.0 else None


def get_pending_change() -> dict[str, str] | None:
    """Return the validated restart marker used by launcher.py."""
    with _EDIT_LOCK:
        return _pending_change()
