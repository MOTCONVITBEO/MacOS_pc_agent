"""Offline speech input and output for the desktop assistant."""

from __future__ import annotations

import hashlib
import importlib
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_VOICE_NAME = "vi_VN-vais1000-medium"
DEFAULT_WHISPER_MODEL = "base"
DEFAULT_WHISPER_LANGUAGE = "vi"
TTS_ENGINE_PIPER = "piper"
TTS_ENGINE_MACOS_SAY = "macos_say"
SUPPORTED_TTS_ENGINES = (TTS_ENGINE_PIPER, TTS_ENGINE_MACOS_SAY)
SUPPORTED_WHISPER_MODELS = ("tiny", "base", "small")
SUPPORTED_WHISPER_LANGUAGES = ("vi", "en", "auto")


def available_tts_engines() -> tuple[str, ...]:
    """Return TTS engines runnable on the current operating system."""
    if sys.platform == "darwin":
        return (TTS_ENGINE_PIPER, TTS_ENGINE_MACOS_SAY)
    return (TTS_ENGINE_PIPER,)
WHISPER_SAMPLE_RATE = 16_000
SILENCE_SECONDS = 2.0
SPEECH_RMS_THRESHOLD = 0.012
VOICE_DOWNLOAD_TIMEOUT = 60.0
MAX_VOICE_FILE_BYTES = 100_000_000
VOICE_REPOSITORY = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/"
    "0e65c26a78e9a841beb05f417d0240aca74d38cb/vi/vi_VN/vais1000/medium"
)
VOICE_FILES = {
    f"{DEFAULT_VOICE_NAME}.onnx": (
        f"{VOICE_REPOSITORY}/{DEFAULT_VOICE_NAME}.onnx",
        "0567643f67b8329a46b3f0b549befc58e1e7e21ef558677768068d23a41d8471",
    ),
    f"{DEFAULT_VOICE_NAME}.onnx.json": (
        f"{VOICE_REPOSITORY}/{DEFAULT_VOICE_NAME}.onnx.json",
        None,
    ),
}


def _resolve_macos_say_voice(command: str) -> str | None:
    """Select an explicit Vietnamese voice (Linh) for macOS say when available."""
    configured = os.getenv("MACOS_SAY_VOICE", "").strip()
    if configured:
        return configured
    try:
        result = subprocess.run(
            [command, "-v", "?"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    fallback_vi: str | None = None
    for line in result.stdout.splitlines():
        match = re.match(r"^\s*(.+?)\s+(vi[_-][A-Za-z]+)\b", line)
        if not match:
            continue
        voice_name = match.group(1).strip()
        if voice_name.casefold() == "linh":
            return voice_name
        if fallback_vi is None:
            fallback_vi = voice_name
    return fallback_vi


def _find_piper_command() -> str | None:
    command = shutil.which("piper")
    if command is not None:
        return command

    executable_name = "piper.exe" if os.name == "nt" else "piper"
    environment_bin = "Scripts" if os.name == "nt" else "bin"
    candidates = (
        Path(sys.executable).parent / executable_name,
        Path(sys.prefix) / environment_bin / executable_name,
        Path(sys.executable).resolve().parent / executable_name,
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


class VoiceInputUnavailable(RuntimeError):
    """Raised when microphone capture cannot be opened."""


class VoiceOutputUnavailable(RuntimeError):
    """Raised when offline speech output cannot be played."""


class VoiceEngine:
    """Record microphone input, transcribe it offline, and play Piper speech."""

    def __init__(
        self,
        on_transcription: Callable[[str], None],
        on_state: Callable[[str], None],
        on_input_error: Callable[[str], None],
        on_output_error: Callable[[str], None],
        voice_model_path: str | Path | None = None,
        whisper_model_name: str | None = None,
        whisper_language: str | None = None,
        tts_engine: str = TTS_ENGINE_PIPER,
        silence_seconds: float = SILENCE_SECONDS,
    ) -> None:
        if tts_engine not in SUPPORTED_TTS_ENGINES:
            raise ValueError(f"Unsupported TTS engine: {tts_engine}")
        if tts_engine == TTS_ENGINE_MACOS_SAY and sys.platform != "darwin":
            raise VoiceOutputUnavailable("macOS Say is available only on macOS.")
        self._on_transcription = on_transcription
        self._on_state = on_state
        self._on_input_error = on_input_error
        self._on_output_error = on_output_error
        configured_voice_path = voice_model_path or os.getenv("PIPER_MODEL", "").strip()
        self._configured_voice_path = (
            Path(configured_voice_path).expanduser()
            if configured_voice_path
            else None
        )
        self._voice_directory = PROJECT_ROOT / "voice_models"
        resolved_whisper_model = (
            (whisper_model_name or "").strip()
            or os.getenv("WHISPER_MODEL", "").strip()
            or DEFAULT_WHISPER_MODEL
        )
        if resolved_whisper_model not in SUPPORTED_WHISPER_MODELS:
            raise ValueError(f"Unsupported Whisper model: {resolved_whisper_model}")
        self._whisper_model_name = resolved_whisper_model
        resolved_whisper_language = (
            (whisper_language or "").strip().lower()
            or os.getenv("WHISPER_LANGUAGE", "").strip().lower()
            or DEFAULT_WHISPER_LANGUAGE
        )
        if resolved_whisper_language not in SUPPORTED_WHISPER_LANGUAGES:
            raise ValueError(f"Unsupported Whisper language: {resolved_whisper_language}")
        self._whisper_language = resolved_whisper_language
        self._tts_engine = tts_engine
        self._silence_seconds = max(0.5, float(silence_seconds))
        self._lock = threading.RLock()
        self._closed = False
        self._audio_modules: tuple[Any, Any, Any] | None = None

        self._stream: Any = None
        self._capture_stop_event = threading.Event()
        self._capture_stop_event.set()
        self._audio_chunks: list[Any] = []
        self._listening = False
        self._speech_started = False
        self._silence_started: float | None = None
        self._finalize_scheduled = False
        self._transcribing = False
        self._whisper_model: Any = None
        self._transcription_thread: threading.Thread | None = None

        self._tts_queue: queue.Queue[tuple[str, int] | None] = queue.Queue()
        self._tts_generation = 0
        self._speaking = False
        self._tts_process: subprocess.Popen[str] | None = None
        self._tts_thread = threading.Thread(
            target=self._tts_worker,
            name="offline-voice-output",
            daemon=True,
        )
        self._tts_thread.start()

    @property
    def is_listening(self) -> bool:
        with self._lock:
            return self._listening

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._speaking

    @property
    def tts_engine(self) -> str:
        with self._lock:
            return self._tts_engine

    @property
    def whisper_model_name(self) -> str:
        with self._lock:
            return self._whisper_model_name

    @property
    def whisper_language(self) -> str:
        with self._lock:
            return self._whisper_language

    def set_tts_engine(self, engine: str) -> None:
        if engine not in SUPPORTED_TTS_ENGINES:
            raise ValueError(f"Unsupported TTS engine: {engine}")
        if engine == TTS_ENGINE_MACOS_SAY and sys.platform != "darwin":
            raise VoiceOutputUnavailable("macOS Say is available only on macOS.")
        with self._lock:
            self._tts_engine = engine

    def set_whisper_model_name(self, model_name: str) -> None:
        if model_name not in SUPPORTED_WHISPER_MODELS:
            raise ValueError(f"Unsupported Whisper model: {model_name}")
        with self._lock:
            if self._whisper_model_name == model_name:
                return
            self._whisper_model_name = model_name
            self._whisper_model = None

    def set_whisper_language(self, language: str) -> None:
        normalized = language.strip().lower()
        if normalized not in SUPPORTED_WHISPER_LANGUAGES:
            raise ValueError(f"Unsupported Whisper language: {language}")
        with self._lock:
            self._whisper_language = normalized

    def start_listening(self) -> bool:
        """Start microphone capture, returning False if audio is currently busy."""
        with self._lock:
            if self._closed:
                raise VoiceInputUnavailable("Voice engine is closed.")
            if self._listening:
                return True
            if self._speaking or not self._tts_queue.empty() or self._transcribing:
                return False

        sounddevice, _, _ = self._load_audio_modules(input_mode=True)
        stream: Any = None
        try:
            device = sounddevice.query_devices(kind="input")
            if int(device.get("max_input_channels", 0)) < 1:
                raise VoiceInputUnavailable("No microphone input device is available.")
            stream = sounddevice.InputStream(
                samplerate=WHISPER_SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=1600,
                callback=self._audio_callback,
            )
            with self._lock:
                if self._closed:
                    raise VoiceInputUnavailable("Voice engine is closed.")
                self._stream = stream
                self._capture_stop_event.clear()
                self._audio_chunks = []
                self._listening = True
                self._speech_started = False
                self._silence_started = None
                self._finalize_scheduled = False
            stream.start()
        except VoiceInputUnavailable:
            if stream is not None:
                self._close_stream(stream)
            raise
        except (sounddevice.PortAudioError, PermissionError, OSError) as exc:
            with self._lock:
                self._listening = False
                self._stream = None
                self._audio_chunks = []
                self._capture_stop_event.set()
            if stream is not None:
                self._close_stream(stream)
            raise VoiceInputUnavailable(
                f"Microphone is unavailable or permission was denied: {exc}"
            ) from exc

        self._notify_state("listening")
        return True

    def stop_listening(self, transcribe: bool = True) -> bool:
        """Stop capture; optionally transcribe the captured speech in a worker."""
        with self._lock:
            if not self._listening:
                return False
            if self._finalize_scheduled:
                return True
            self._finalize_scheduled = True
        self._schedule_finalize(transcribe=transcribe)
        return True

    def speak(self, text: str) -> bool:
        """Queue text for offline speech output."""
        cleaned_text = text.strip()
        if not cleaned_text:
            return False
        with self._lock:
            if self._closed:
                return False
            self._tts_queue.put((cleaned_text, self._tts_generation))
            listening = self._listening
        if listening:
            self.stop_listening(transcribe=False)
        return True

    def stop_speaking(self) -> None:
        """Cancel current and queued speech immediately."""
        with self._lock:
            self._tts_generation += 1
            audio_modules = self._audio_modules
            process = self._tts_process
        while True:
            try:
                self._tts_queue.get_nowait()
            except queue.Empty:
                break

        if process is not None and process.poll() is None:
            process.terminate()
        if audio_modules is not None:
            try:
                audio_modules[0].stop()
            except (OSError, RuntimeError):
                pass

    def close(self) -> None:
        """Release hardware, stop playback, and shut down the voice worker."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            stream = self._stream
            self._stream = None
            self._listening = False
            self._capture_stop_event.set()
            self._audio_chunks.clear()
            process = self._tts_process
            audio_modules = self._audio_modules

        if stream is not None:
            self._close_stream(stream)
        self._capture_stop_event.set()
        if process is not None and process.poll() is None:
            process.terminate()
        if audio_modules is not None:
            try:
                audio_modules[0].stop()
            except (OSError, RuntimeError):
                pass
        self._tts_queue.put(None)
        self._tts_thread.join(timeout=3.0)
        transcription_thread = self._transcription_thread
        if transcription_thread is not None and transcription_thread.is_alive():
            transcription_thread.join(timeout=1.0)

    def _load_audio_modules(
        self,
        input_mode: bool,
    ) -> tuple[Any, Any, Any]:
        with self._lock:
            if self._audio_modules is not None:
                return self._audio_modules
        try:
            numpy = importlib.import_module("numpy")
            sounddevice = importlib.import_module("sounddevice")
            soundfile = importlib.import_module("soundfile")
        except (ImportError, OSError) as exc:
            error_type = VoiceInputUnavailable if input_mode else VoiceOutputUnavailable
            raise error_type(
                "Install numpy, sounddevice and soundfile to enable voice I/O."
            ) from exc
        modules = (sounddevice, soundfile, numpy)
        with self._lock:
            self._audio_modules = modules
        return modules

    def _audio_callback(
        self,
        input_data: Any,
        _frames: int,
        _time_info: Any,
        status: Any,
    ) -> None:
        if status:
            self._on_input_error(f"Microphone stream warning: {status}")
        try:
            _, _, numpy = self._load_audio_modules(input_mode=True)
            samples = numpy.asarray(input_data[:, 0], dtype=numpy.float32).copy()
            rms = float(numpy.sqrt(numpy.mean(numpy.square(samples))))
        except Exception as exc:
            self._on_input_error(f"Could not process microphone audio: {exc}")
            self.stop_listening(transcribe=False)
            return

        should_finalize = False
        with self._lock:
            if not self._listening:
                return
            self._audio_chunks.append(samples)
            now = time.monotonic()
            if rms >= SPEECH_RMS_THRESHOLD:
                self._speech_started = True
                self._silence_started = None
            elif self._speech_started:
                if self._silence_started is None:
                    self._silence_started = now
                elif now - self._silence_started >= self._silence_seconds:
                    self._finalize_scheduled = True
                    should_finalize = True
        if should_finalize:
            self._schedule_finalize(transcribe=True)

    def _schedule_finalize(self, transcribe: bool) -> None:
        threading.Thread(
            target=self._finish_capture,
            args=(transcribe,),
            name="offline-voice-capture-finish",
            daemon=True,
        ).start()

    def _finish_capture(self, transcribe: bool) -> None:
        with self._lock:
            if not self._listening:
                self._finalize_scheduled = False
                return
            self._listening = False
            stream = self._stream
            self._stream = None
            chunks = self._audio_chunks
            self._audio_chunks = []
            speech_started = self._speech_started
            self._speech_started = False
            self._silence_started = None
            self._finalize_scheduled = False
        if stream is not None:
            self._close_stream(stream)
        self._capture_stop_event.set()

        if not transcribe or not chunks or not speech_started:
            self._notify_state("idle")
            return
        try:
            _, _, numpy = self._load_audio_modules(input_mode=True)
            audio = numpy.concatenate(chunks).astype(numpy.float32, copy=False)
        except Exception as exc:
            self._notify_state("idle")
            self._on_input_error(f"Could not prepare microphone audio: {exc}")
            return

        with self._lock:
            if self._closed:
                return
            self._transcribing = True
        self._notify_state("transcribing")
        self._transcription_thread = threading.Thread(
            target=self._transcribe_audio,
            args=(audio,),
            name="offline-speech-recognition",
            daemon=True,
        )
        self._transcription_thread.start()

    def _transcribe_audio(self, audio: Any) -> None:
        try:
            with self._lock:
                whisper_language = self._whisper_language
            model = self._get_whisper_model()
            segments, _info = model.transcribe(
                audio,
                language=None if whisper_language == "auto" else whisper_language,
                beam_size=5,
                vad_filter=True,
            )
            transcript = " ".join(
                segment.text.strip()
                for segment in segments
                if segment.text.strip()
            ).strip()
            if transcript:
                self._on_transcription(transcript)
            else:
                self._on_input_error("Không nhận diện được giọng nói; hãy thử lại.")
        except Exception as exc:
            self._on_input_error(f"Speech recognition failed: {exc}")
        finally:
            with self._lock:
                self._transcribing = False
                still_busy = self._speaking or self._listening
                closed = self._closed
            if not closed and not still_busy:
                self._notify_state("idle")

    def _get_whisper_model(self) -> Any:
        with self._lock:
            if self._whisper_model is not None:
                return self._whisper_model
            model_name = self._whisper_model_name
        try:
            whisper = importlib.import_module("faster_whisper")
            model = whisper.WhisperModel(
                model_name,
                device="cpu",
                compute_type="int8",
            )
        except (ImportError, OSError, RuntimeError) as exc:
            raise RuntimeError(
                f"Could not load faster-whisper model '{model_name}': {exc}"
            ) from exc
        with self._lock:
            if self._whisper_model_name == model_name:
                self._whisper_model = model
        return model

    def _tts_worker(self) -> None:
        while True:
            task = self._tts_queue.get()
            if task is None:
                return
            text, generation = task
            with self._lock:
                if self._closed:
                    return
                if generation != self._tts_generation:
                    continue
                self._speaking = True
            self._notify_state("speaking")
            try:
                self._speak_one(text, generation)
            except Exception as exc:
                self._on_output_error(f"Offline speech output failed: {exc}")
            finally:
                with self._lock:
                    self._speaking = False
                    still_busy = self._listening or self._transcribing
                    closed = self._closed
                if not closed and not still_busy:
                    self._notify_state("idle")

    def _speak_one(self, text: str, generation: int) -> None:
        with self._lock:
            tts_engine = self._tts_engine
        if tts_engine == TTS_ENGINE_MACOS_SAY:
            self._speak_with_macos_say(text, generation)
            return

        sounddevice, soundfile, _numpy = self._load_audio_modules(input_mode=False)
        piper_command = _find_piper_command()
        if piper_command is None:
            raise VoiceOutputUnavailable(
                "Không tìm thấy lệnh piper trong PATH hoặc môi trường Python "
                f"đang chạy ({sys.prefix}); hãy cài piper-tts vào môi trường đó."
            )

        model_path = self._ensure_voice_model()
        with tempfile.TemporaryDirectory(prefix="pc-agent-tts-") as temp_dir:
            wav_path = Path(temp_dir) / "speech.wav"
            process = subprocess.Popen(
                [
                    piper_command,
                    "--model",
                    str(model_path),
                    "--output_file",
                    str(wav_path),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            with self._lock:
                self._tts_process = process
            try:
                _stdout, stderr = process.communicate(input=text, timeout=120)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                process.communicate()
                raise VoiceOutputUnavailable("Piper synthesis timed out.") from exc
            finally:
                with self._lock:
                    if self._tts_process is process:
                        self._tts_process = None
            if process.returncode != 0:
                raise VoiceOutputUnavailable(
                    stderr.strip() or "Piper could not synthesize the response."
                )

            with self._lock:
                if self._closed or generation != self._tts_generation:
                    return
            if not wav_path.is_file():
                raise VoiceOutputUnavailable("Piper did not create an audio file.")
            audio_data, sample_rate = soundfile.read(
                str(wav_path),
                dtype="float32",
            )
            if not self._capture_stop_event.wait(timeout=5.0):
                raise VoiceOutputUnavailable(
                    "Microphone stream did not stop before speech playback."
                )
            sounddevice.play(audio_data, sample_rate, blocking=False)
            sounddevice.wait()

    def _speak_with_macos_say(self, text: str, generation: int) -> None:
        if sys.platform != "darwin":
            raise VoiceOutputUnavailable("macOS Say is available only on macOS.")
        command = shutil.which("say") or "/usr/bin/say"
        if not Path(command).is_file():
            raise VoiceOutputUnavailable("Could not locate the macOS 'say' command.")
        if not self._capture_stop_event.wait(timeout=5.0):
            raise VoiceOutputUnavailable(
                "Microphone stream did not stop before speech playback."
            )

        say_args = [command]
        voice_name = _resolve_macos_say_voice(command)
        if voice_name:
            say_args.extend(["-v", voice_name])
        say_args.extend(["-f", "-"])

        process = subprocess.Popen(
            say_args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        with self._lock:
            self._tts_process = process
        try:
            _stdout, stderr = process.communicate(input=text, timeout=120)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.communicate()
            raise VoiceOutputUnavailable("macOS Say synthesis timed out.") from exc
        finally:
            with self._lock:
                if self._tts_process is process:
                    self._tts_process = None

        with self._lock:
            cancelled = self._closed or generation != self._tts_generation
        if cancelled:
            return
        if process.returncode != 0:
            raise VoiceOutputUnavailable(
                stderr.strip() or "macOS Say could not speak the response."
            )

    def _ensure_voice_model(self) -> Path:
        if self._configured_voice_path is not None:
            model_path = self._configured_voice_path
            if not model_path.is_absolute():
                model_path = PROJECT_ROOT / model_path
            if not model_path.is_file():
                raise VoiceOutputUnavailable(
                    f"PIPER_MODEL does not exist: {model_path}"
                )
            config_path = Path(f"{model_path}.json")
            if not config_path.is_file():
                raise VoiceOutputUnavailable(
                    f"Piper voice config does not exist: {config_path}"
                )
            return model_path

        self._voice_directory.mkdir(parents=True, exist_ok=True)
        model_path = self._voice_directory / f"{DEFAULT_VOICE_NAME}.onnx"
        for filename, (url, expected_sha256) in VOICE_FILES.items():
            target = self._voice_directory / filename
            if target.is_file():
                if expected_sha256 is not None:
                    self._verify_voice_file(target, expected_sha256)
                continue
            self._download_voice_file(url, target, expected_sha256)
        return model_path

    @staticmethod
    def _verify_voice_file(path: Path, expected_sha256: str) -> None:
        digest = hashlib.sha256()
        with path.open("rb") as model_file:
            for chunk in iter(lambda: model_file.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected_sha256:
            path.unlink(missing_ok=True)
            raise VoiceOutputUnavailable(
                f"Downloaded Piper voice failed SHA-256 validation: {path.name}"
            )

    @staticmethod
    def _download_voice_file(
        url: str,
        target: Path,
        expected_sha256: str | None,
    ) -> None:
        temporary_path = target.with_name(f"{target.name}.part")
        digest = hashlib.sha256()
        total_bytes = 0
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "PC-Desktop-Hybrid-AI-Agent/1.0"},
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=VOICE_DOWNLOAD_TIMEOUT,
            ) as response, temporary_path.open("wb") as output_file:
                declared_length = int(response.headers.get("Content-Length", "0"))
                if declared_length > MAX_VOICE_FILE_BYTES:
                    raise VoiceOutputUnavailable(
                        f"Piper voice file exceeds {MAX_VOICE_FILE_BYTES:,} bytes."
                    )
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_VOICE_FILE_BYTES:
                        raise VoiceOutputUnavailable(
                            f"Piper voice file exceeds {MAX_VOICE_FILE_BYTES:,} bytes."
                        )
                    digest.update(chunk)
                    output_file.write(chunk)
            if total_bytes == 0:
                raise VoiceOutputUnavailable("Downloaded Piper voice file is empty.")
            if expected_sha256 and digest.hexdigest() != expected_sha256:
                raise VoiceOutputUnavailable(
                    f"Downloaded Piper voice failed SHA-256 validation: {target.name}"
                )
            temporary_path.replace(target)
        except (OSError, TimeoutError, urllib.error.URLError) as exc:
            raise VoiceOutputUnavailable(
                f"Could not download Piper voice file {target.name}: {exc}"
            ) from exc
        finally:
            temporary_path.unlink(missing_ok=True)

    def _close_stream(self, stream: Any) -> None:
        try:
            stream.stop()
        except (OSError, RuntimeError):
            pass
        try:
            stream.close()
        except (OSError, RuntimeError):
            pass

    def _notify_state(self, state: str) -> None:
        self._on_state(state)
