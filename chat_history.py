"""Local JSONL persistence for user prompts and assistant logs."""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class ChatHistoryError(RuntimeError):
    """Raised when local chat history cannot be read or written."""


@dataclass(frozen=True)
class ChatHistoryRecord:
    timestamp: str
    kind: str
    content: str


@dataclass(frozen=True)
class ChatHistorySession:
    session_id: str
    started_at: str
    title: str
    records: tuple[ChatHistoryRecord, ...]


class ChatHistoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def start_session(self, prompt: str) -> str:
        session_id = uuid.uuid4().hex
        self._append(session_id, "user", prompt)
        return session_id

    def append_user(self, session_id: str, message: str) -> None:
        self._append(session_id, "user", message)

    def append_log(self, session_id: str, message: str) -> None:
        self._append(session_id, "log", message)

    def list_sessions(self) -> list[ChatHistorySession]:
        grouped: dict[str, list[ChatHistoryRecord]] = {}
        try:
            with self._lock:
                if not self.path.exists():
                    return []
                with self.path.open("r", encoding="utf-8") as history_file:
                    for line_number, line in enumerate(history_file, start=1):
                        if not line.strip():
                            continue
                        try:
                            value: Any = json.loads(line)
                        except json.JSONDecodeError as exc:
                            raise ChatHistoryError(
                                f"{self.path} contains invalid JSON on line {line_number}: {exc}"
                            ) from exc
                        if not isinstance(value, dict):
                            raise ChatHistoryError(
                                f"{self.path} line {line_number} is not a JSON object."
                            )
                        session_id = value.get("session_id")
                        timestamp = value.get("timestamp")
                        kind = value.get("kind")
                        content = value.get("content")
                        invalid_fields = (
                            not all(
                                isinstance(item, str) and item
                                for item in (session_id, timestamp, kind)
                            )
                            or not isinstance(content, str)
                            or kind not in {"user", "log"}
                        )
                        if invalid_fields:
                            raise ChatHistoryError(
                                f"{self.path} line {line_number} has invalid history fields."
                            )
                        grouped.setdefault(session_id, []).append(
                            ChatHistoryRecord(
                                timestamp=timestamp,
                                kind=kind,
                                content=content,
                            )
                        )
        except OSError as exc:
            raise ChatHistoryError(f"Could not read {self.path}: {exc}") from exc

        sessions: list[ChatHistorySession] = []
        for session_id, records in grouped.items():
            first_user = next(
                (record.content for record in records if record.kind == "user"),
                "Untitled session",
            )
            sessions.append(
                ChatHistorySession(
                    session_id=session_id,
                    started_at=records[0].timestamp,
                    title=first_user,
                    records=tuple(records),
                )
            )
        return sorted(sessions, key=lambda session: session.started_at, reverse=True)

    def get_session(self, session_id: str) -> ChatHistorySession:
        for session in self.list_sessions():
            if session.session_id == session_id:
                return session
        raise KeyError(f"Chat session '{session_id}' was not found.")

    def _append(self, session_id: str, kind: str, content: str) -> None:
        if not session_id:
            raise ValueError("A chat session ID is required.")
        if kind not in {"user", "log"}:
            raise ValueError(f"Unsupported history record kind: {kind}")
        record = {
            "session_id": session_id,
            "timestamp": datetime.now().astimezone().isoformat(timespec="microseconds"),
            "kind": kind,
            "content": content,
        }
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as history_file:
                    history_file.write(
                        json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                        + "\n"
                    )
                    history_file.flush()
        except OSError as exc:
            raise ChatHistoryError(f"Could not write {self.path}: {exc}") from exc
