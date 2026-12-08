"""Local owner verification, task habits, and weather context for the assistant."""

from __future__ import annotations

import getpass
import json
import os
import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parent
PROFILE_DIR = PROJECT_ROOT / "profile"
IDENTITY_PATH = PROFILE_DIR / "identity.json"
HABITS_PATH = PROFILE_DIR / "habits.json"
OWNER_FACE_PATH = PROFILE_DIR / "owner_face.jpg"
FACE_MATCH_THRESHOLD = 0.72
MAX_HABITS = 20


class IdentityDataError(RuntimeError):
    """Raised when local identity or habit data cannot be safely read or saved."""


@dataclass(frozen=True)
class IdentityVerification:
    username: str
    owner_username: str
    is_owner: bool
    camera_status: str
    detail: str


@dataclass(frozen=True)
class _CameraFace:
    status: str
    frame: Any = None
    histogram: Any = None
    detail: str = ""


def _ensure_profile_dir(profile_dir: str | Path = PROFILE_DIR) -> Path:
    directory = Path(profile_dir).expanduser().resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(directory, 0o700)
    return directory


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    _ensure_profile_dir(path.parent)
    temporary_path = path.with_name(f".{path.name}.tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if os.name == "posix":
            os.chmod(temporary_path, 0o600)
        temporary_path.replace(path)
        if os.name == "posix":
            os.chmod(path, 0o600)
    except OSError as exc:
        raise IdentityDataError(f"Could not save local profile data to {path}: {exc}") from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _load_identity_config(profile_dir: str | Path = PROFILE_DIR) -> dict[str, Any]:
    directory = _ensure_profile_dir(profile_dir)
    identity_path = directory / IDENTITY_PATH.name
    if not identity_path.exists():
        username = getpass.getuser().strip()
        if not username:
            raise IdentityDataError("The operating-system username is unavailable.")
        initial = {"owner_username": username, "auto_briefing": False}
        _write_json(identity_path, initial)
        return initial

    try:
        value = json.loads(identity_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IdentityDataError(f"Could not read local identity data: {exc}") from exc
    if not isinstance(value, dict):
        raise IdentityDataError("Local identity data must contain a JSON object.")
    owner_username = value.get("owner_username")
    if not isinstance(owner_username, str) or not owner_username.strip():
        raise IdentityDataError("Local identity data has no valid owner_username.")
    return value


def _load_cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:
        raise IdentityDataError(
            "OpenCV is unavailable; install opencv-python to use local face checks."
        ) from exc
    return cv2


def _load_face_cascade(cv2: Any) -> Any:
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(str(cascade_path))
    if cascade.empty():
        raise IdentityDataError(f"OpenCV face detector was not found at {cascade_path}.")
    return cascade


def _face_histogram(frame: Any, cascade: Any, cv2: Any) -> tuple[Any, int]:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    faces = cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(80, 80),
    )
    if len(faces) != 1:
        return None, len(faces)

    x, y, width, height = (int(value) for value in faces[0])
    face = frame[y:y + height, x:x + width]
    hsv = cv2.cvtColor(face, cv2.COLOR_BGR2HSV)
    histogram = cv2.calcHist(
        [hsv],
        [0, 1],
        None,
        [16, 16],
        [0, 180, 0, 256],
    )
    cv2.normalize(histogram, histogram, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
    return histogram, 1


def _capture_face(timeout_seconds: float) -> _CameraFace:
    try:
        cv2 = _load_cv2()
        cascade = _load_face_cascade(cv2)
    except IdentityDataError as exc:
        return _CameraFace("unavailable", detail=str(exc))

    result_queue: queue.Queue[_CameraFace] = queue.Queue(maxsize=1)
    camera_lock = threading.Lock()
    camera_ref: list[Any | None] = [None]
    cancel_event = threading.Event()
    deadline = time.monotonic() + max(0.1, timeout_seconds)

    def capture() -> None:
        camera = None
        try:
            camera = cv2.VideoCapture(0)
            with camera_lock:
                camera_ref[0] = camera
            if not camera.isOpened():
                result_queue.put(_CameraFace("unavailable", detail="Camera is unavailable or permission was denied."))
                return

            if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            while time.monotonic() < deadline and not cancel_event.is_set():
                ok, frame = camera.read()
                if not ok or frame is None:
                    time.sleep(0.03)
                    continue
                histogram, face_count = _face_histogram(frame, cascade, cv2)
                if face_count > 1:
                    result_queue.put(
                        _CameraFace("multiple_faces", detail="More than one face is visible.")
                    )
                    return
                if face_count == 1:
                    result_queue.put(_CameraFace("face", frame, histogram))
                    return

            result_queue.put(_CameraFace("no_face", detail="No face was detected before timeout."))
        except Exception as exc:
            result_queue.put(_CameraFace("unavailable", detail=f"Camera check failed: {exc}"))
        finally:
            if camera is not None:
                camera.release()
            with camera_lock:
                camera_ref[0] = None

    worker = threading.Thread(target=capture, name="local-face-check", daemon=True)
    worker.start()
    worker.join(timeout=max(0.1, timeout_seconds))
    if worker.is_alive():
        cancel_event.set()
        with camera_lock:
            camera = camera_ref[0]
        if camera is not None:
            camera.release()
        worker.join(timeout=0.1)
        return _CameraFace("timeout", detail="Camera verification exceeded its time limit.")

    try:
        return result_queue.get_nowait()
    except queue.Empty:
        return _CameraFace("unavailable", detail="Camera verification returned no result.")


def verify_user_identity(
    profile_dir: str | Path = PROFILE_DIR,
    camera_timeout_seconds: float = 2.0,
) -> IdentityVerification:
    """Verify the OS account, then optionally compare a local face sample within a short timeout."""
    username = getpass.getuser().strip()
    if not username:
        raise IdentityDataError("The operating-system username is unavailable.")

    config = _load_identity_config(profile_dir)
    owner_username = str(config["owner_username"]).strip()
    if username.casefold() != owner_username.casefold():
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=False,
            camera_status="not_checked",
            detail="The operating-system account does not match the local owner account.",
        )

    face_path = Path(profile_dir).expanduser().resolve() / OWNER_FACE_PATH.name
    if not face_path.is_file():
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=True,
            camera_status="not_enrolled",
            detail="Owner verified by operating-system account; no face sample is registered.",
        )

    try:
        cv2 = _load_cv2()
        cascade = _load_face_cascade(cv2)
        sample = cv2.imread(str(face_path))
        if sample is None:
            raise IdentityDataError(f"Could not read the local face sample at {face_path}.")
        sample_histogram, face_count = _face_histogram(sample, cascade, cv2)
        if face_count != 1:
            raise IdentityDataError("The registered image must contain exactly one detectable face.")
    except IdentityDataError as exc:
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=True,
            camera_status="unavailable",
            detail=f"Face verification was skipped; falling back to OS username: {exc}",
        )

    camera_face = _capture_face(camera_timeout_seconds)
    if camera_face.status == "multiple_faces":
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=False,
            camera_status="multiple_faces",
            detail="Multiple faces were detected; access is restricted.",
        )
    if camera_face.status != "face":
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=True,
            camera_status=camera_face.status,
            detail=f"Face verification was unavailable; falling back to OS username: {camera_face.detail}",
        )

    similarity = float(
        cv2.compareHist(sample_histogram, camera_face.histogram, cv2.HISTCMP_CORREL)
    )
    if similarity < FACE_MATCH_THRESHOLD:
        return IdentityVerification(
            username=username,
            owner_username=owner_username,
            is_owner=False,
            camera_status="mismatch",
            detail="The local face sample did not match; access is restricted.",
        )

    return IdentityVerification(
        username=username,
        owner_username=owner_username,
        is_owner=True,
        camera_status="matched",
        detail="Owner verified by OS username and local face comparison.",
    )


def register_owner_face(
    profile_dir: str | Path = PROFILE_DIR,
    timeout_seconds: float = 8.0,
) -> str:
    """Capture and save a single-face image locally after matching the owner OS account."""
    username = getpass.getuser().strip()
    config = _load_identity_config(profile_dir)
    owner_username = str(config["owner_username"]).strip()
    if username.casefold() != owner_username.casefold():
        raise IdentityDataError("Only the configured owner OS account can register a face.")

    directory = _ensure_profile_dir(profile_dir)
    face_path = directory / OWNER_FACE_PATH.name
    if face_path.is_file():
        existing_identity = verify_user_identity(profile_dir=profile_dir)
        if not existing_identity.is_owner:
            raise IdentityDataError(
                "The registered owner face must be verified before it can be replaced."
            )

    captured = _capture_face(timeout_seconds)
    if captured.status != "face" or captured.frame is None:
        raise IdentityDataError(
            f"Could not register a face ({captured.status}): {captured.detail}"
        )

    cv2 = _load_cv2()
    temporary_path = directory / "owner_face.tmp.jpg"
    try:
        if not cv2.imwrite(str(temporary_path), captured.frame):
            raise IdentityDataError("OpenCV could not write the captured face image.")
        if os.name == "posix":
            os.chmod(temporary_path, 0o600)
        temporary_path.replace(face_path)
        if os.name == "posix":
            os.chmod(face_path, 0o600)
        config["face_registered_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        _write_json(directory / IDENTITY_PATH.name, config)
    except OSError as exc:
        raise IdentityDataError(f"Could not save the local face sample: {exc}") from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    return f"Face sample saved locally at {face_path}."


def get_time_slot(now: datetime | None = None) -> str:
    current = now or datetime.now().astimezone()
    hour = current.hour
    if 5 <= hour < 11:
        return "Sáng"
    if 11 <= hour < 14:
        return "Trưa"
    if 14 <= hour < 18:
        return "Chiều"
    return "Tối"


def _habit_count(item: dict[str, Any]) -> int:
    try:
        count = int(item.get("count", 0))
    except (TypeError, ValueError) as exc:
        raise IdentityDataError("A local habit has an invalid count.") from exc
    if count < 0:
        raise IdentityDataError("A local habit count cannot be negative.")
    return count


def record_habit(
    task: str,
    now: datetime | None = None,
    profile_dir: str | Path = PROFILE_DIR,
) -> None:
    """Aggregate a local task request by time slot and keep only the 20 most recent habits."""
    cleaned_task = " ".join(task.split())[:240]
    if not cleaned_task:
        return

    directory = _ensure_profile_dir(profile_dir)
    habits_path = directory / HABITS_PATH.name
    if habits_path.exists():
        try:
            data = json.loads(habits_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise IdentityDataError(f"Could not read local habit history: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("habits"), list):
            raise IdentityDataError("Local habit history must contain a 'habits' list.")
        habits = data["habits"]
    else:
        habits = []

    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    slot = get_time_slot(current)
    task_key = cleaned_task.casefold()
    match = next(
        (
            item
            for item in habits
            if isinstance(item, dict)
            and item.get("time_slot") == slot
            and isinstance(item.get("task"), str)
            and item["task"].casefold() == task_key
        ),
        None,
    )
    timestamp = current.isoformat(timespec="seconds")
    if match is None:
        habits.append({
            "task": cleaned_task,
            "time_slot": slot,
            "count": 1,
            "last_seen": timestamp,
        })
    else:
        match["count"] = _habit_count(match) + 1
        match["last_seen"] = timestamp

    habits = [
        item for item in habits
        if isinstance(item, dict)
        and isinstance(item.get("task"), str)
        and isinstance(item.get("time_slot"), str)
    ]
    habits.sort(key=lambda item: str(item.get("last_seen", "")), reverse=True)
    _write_json(habits_path, {"habits": habits[:MAX_HABITS]})


def get_top_habits_for_slot(
    now: datetime | None = None,
    limit: int = 5,
    profile_dir: str | Path = PROFILE_DIR,
) -> list[dict[str, Any]]:
    """Return the most frequently requested tasks in the current time slot."""
    habits_path = Path(profile_dir).expanduser().resolve() / HABITS_PATH.name
    if not habits_path.exists():
        return []
    try:
        data = json.loads(habits_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IdentityDataError(f"Could not read local habit history: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("habits"), list):
        raise IdentityDataError("Local habit history must contain a 'habits' list.")

    slot = get_time_slot(now)
    matching = [
        dict(item)
        for item in data["habits"]
        if isinstance(item, dict)
        and item.get("time_slot") == slot
        and isinstance(item.get("task"), str)
    ]
    matching.sort(
        key=lambda item: (_habit_count(item), str(item.get("last_seen", ""))),
        reverse=True,
    )
    return matching[:max(0, limit)]


def get_auto_briefing_enabled(profile_dir: str | Path = PROFILE_DIR) -> bool:
    value = _load_identity_config(profile_dir).get("auto_briefing", False)
    if not isinstance(value, bool):
        raise IdentityDataError("The auto_briefing preference must be true or false.")
    return value


def set_auto_briefing_enabled(
    enabled: bool,
    profile_dir: str | Path = PROFILE_DIR,
) -> None:
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a bool.")
    directory = _ensure_profile_dir(profile_dir)
    config = _load_identity_config(directory)
    config["auto_briefing"] = enabled
    _write_json(directory / IDENTITY_PATH.name, config)


def get_realtime_weather(city: str = "Hanoi") -> str:
    """Fetch current weather from wttr.in with a three-second timeout."""
    cleaned_city = city.strip()
    if not cleaned_city:
        raise ValueError("city cannot be empty.")
    try:
        import requests
    except ImportError:
        return "Không có dữ liệu thời tiết (chưa cài thư viện requests)."

    url = f"https://wttr.in/{quote(cleaned_city, safe='')}?format=%C+%t"
    try:
        response = requests.get(url, timeout=3.0)
        response.raise_for_status()
    except requests.RequestException as exc:
        return f"Không lấy được thời tiết hiện tại: {exc}"
    weather = response.text.strip()
    return weather or "Wttr.in không trả về thông tin thời tiết."
