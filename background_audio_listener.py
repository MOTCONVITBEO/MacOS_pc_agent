"""Background system/window audio listener with offline Whisper STT to a .txt transcript file."""

from __future__ import annotations

import importlib
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent
TRANSCRIPTS_DIR = PROJECT_ROOT / "transcripts"
AUDIO_TAP_DIR = PROJECT_ROOT / ".tools" / "audio_tap"
AUDIO_TAP_SRC = AUDIO_TAP_DIR / "SystemAudioTap.m"
AUDIO_TAP_BINARY = AUDIO_TAP_DIR / "SystemAudioTap"

SAMPLE_RATE = 16_000
MIN_SPEECH_SECONDS = 0.45
SILENCE_FLUSH_SECONDS = 1.2
MAX_SEGMENT_SECONDS = 15.0
DEFAULT_RMS_THRESHOLD = 0.008

SYSTEM_AUDIO_TAP_OBJC = r"""#import <AVFoundation/AVFoundation.h>
#import <CoreMedia/CoreMedia.h>
#import <Foundation/Foundation.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>

static volatile sig_atomic_t g_should_stop = 0;

static void handle_signal(int sig) {
    (void)sig;
    g_should_stop = 1;
}

@interface AudioTapDelegate : NSObject <SCStreamOutput, SCStreamDelegate>
@property (nonatomic, strong) AVAudioFormat *outputFormat;
@property (nonatomic, strong) AVAudioConverter *converter;
@end

@implementation AudioTapDelegate

- (instancetype)init {
    self = [super init];
    if (self) {
        _outputFormat = [[AVAudioFormat alloc] initWithCommonFormat:AVAudioPCMFormatFloat32
                                                         sampleRate:16000.0
                                                           channels:1
                                                        interleaved:NO];
    }
    return self;
}

- (void)stream:(SCStream *)stream
didOutputSampleBuffer:(CMSampleBufferRef)sampleBuffer
        ofType:(SCStreamOutputType)type {
    (void)stream;
    if (type != SCStreamOutputTypeAudio) return;
    if (!CMSampleBufferDataIsReady(sampleBuffer)) return;

    CMFormatDescriptionRef formatDesc = CMSampleBufferGetFormatDescription(sampleBuffer);
    if (!formatDesc) return;
    const AudioStreamBasicDescription *asbd = CMAudioFormatDescriptionGetStreamBasicDescription(formatDesc);
    if (!asbd) return;

    AVAudioFormat *srcFormat = [[AVAudioFormat alloc] initWithStreamDescription:asbd];
    if (!srcFormat) return;

    AVAudioFrameCount frameCount = (AVAudioFrameCount)CMSampleBufferGetNumSamples(sampleBuffer);
    if (frameCount == 0) return;

    AVAudioPCMBuffer *srcBuffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:srcFormat frameCapacity:frameCount];
    if (!srcBuffer) return;
    srcBuffer.frameLength = frameCount;

    OSStatus status = CMSampleBufferCopyPCMDataIntoAudioBufferList(
        sampleBuffer,
        0,
        (int32_t)frameCount,
        srcBuffer.mutableAudioBufferList
    );
    if (status != noErr) return;

    if (!self.converter || ![self.converter.inputFormat isEqual:srcFormat]) {
        self.converter = [[AVAudioConverter alloc] initFromFormat:srcFormat toFormat:self.outputFormat];
    }
    if (!self.converter) return;

    double ratio = 16000.0 / srcFormat.sampleRate;
    AVAudioFrameCount outCapacity = (AVAudioFrameCount)(frameCount * ratio) + 64;
    AVAudioPCMBuffer *outBuffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:self.outputFormat frameCapacity:outCapacity];
    if (!outBuffer) return;

    __block BOOL consumed = NO;
    NSError *convError = nil;
    [self.converter convertToBuffer:outBuffer
                              error:&convError
                 withInputFromBlock:^AVAudioBuffer * _Nullable(AVAudioPacketCount inNumberOfPackets,
                                                               AVAudioConverterInputStatus *outStatus) {
        (void)inNumberOfPackets;
        if (consumed) {
            *outStatus = AVAudioConverterInputStatus_NoDataNow;
            return nil;
        }
        consumed = YES;
        *outStatus = AVAudioConverterInputStatus_HaveData;
        return srcBuffer;
    }];

    if (convError != nil) return;
    AVAudioFrameCount outFrames = outBuffer.frameLength;
    if (outFrames == 0 || !outBuffer.floatChannelData || !outBuffer.floatChannelData[0]) return;

    fwrite(outBuffer.floatChannelData[0], sizeof(float), (size_t)outFrames, stdout);
    fflush(stdout);
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    (void)stream;
    fprintf(stderr, "SCStream stopped: %s\n", error.localizedDescription.UTF8String);
    fflush(stderr);
    g_should_stop = 1;
}

@end

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        pid_t excludePid = -1;
        NSString *appFilter = @"";
        for (int i = 1; i < argc; i++) {
            if (strcmp(argv[i], "--exclude-pid") == 0 && i + 1 < argc) {
                excludePid = (pid_t)atoi(argv[i + 1]);
                i++;
            } else if (strcmp(argv[i], "--app") == 0 && i + 1 < argc) {
                appFilter = [[NSString stringWithUTF8String:argv[i + 1]] lowercaseString];
                i++;
            }
        }

        signal(SIGINT, handle_signal);
        signal(SIGTERM, handle_signal);

        dispatch_semaphore_t sem = dispatch_semaphore_create(0);
        __block SCShareableContent *contentResult = nil;
        __block NSError *contentError = nil;

        [SCShareableContent getShareableContentExcludingDesktopWindows:NO
                                                  onScreenWindowsOnly:NO
                                                    completionHandler:^(SCShareableContent *content, NSError *error) {
            contentResult = content;
            contentError = error;
            dispatch_semaphore_signal(sem);
        }];
        dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);

        if (contentError != nil || contentResult == nil) {
            fprintf(stderr, "ScreenCaptureKit error: %s\n",
                    contentError ? contentError.localizedDescription.UTF8String : "Unknown");
            return 1;
        }

        SCDisplay *display = contentResult.displays.firstObject;
        if (!display) {
            fprintf(stderr, "No display found for ScreenCaptureKit audio.\n");
            return 1;
        }

        SCContentFilter *filter = nil;
        if (appFilter.length > 0) {
            NSMutableArray<SCRunningApplication *> *matching = [NSMutableArray array];
            for (SCRunningApplication *app in contentResult.applications) {
                NSString *name = app.applicationName ? app.applicationName.lowercaseString : @"";
                NSString *bundle = app.bundleIdentifier ? app.bundleIdentifier.lowercaseString : @"";
                if ([name containsString:appFilter] || [bundle containsString:appFilter]) {
                    [matching addObject:app];
                }
            }
            if (matching.count == 0) {
                fprintf(stderr, "No running application matching '%s'.\n", appFilter.UTF8String);
                return 1;
            }
            filter = [[SCContentFilter alloc] initWithDisplay:display
                                        includingApplications:matching
                                             exceptingWindows:@[]];
        } else {
            NSMutableArray<SCRunningApplication *> *excluded = [NSMutableArray array];
            for (SCRunningApplication *app in contentResult.applications) {
                if (app.processID == excludePid) {
                    [excluded addObject:app];
                }
            }
            filter = [[SCContentFilter alloc] initWithDisplay:display
                                        excludingApplications:excluded
                                             exceptingWindows:@[]];
        }

        SCStreamConfiguration *config = [[SCStreamConfiguration alloc] init];
        config.capturesAudio = YES;
        config.excludesCurrentProcessAudio = YES;
        config.sampleRate = 48000;
        config.channelCount = 2;
        config.width = 2;
        config.height = 2;
        config.minimumFrameInterval = CMTimeMake(1, 2);

        AudioTapDelegate *delegate = [[AudioTapDelegate alloc] init];
        SCStream *stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:delegate];
        dispatch_queue_t queue = dispatch_queue_create("system.audio.tap", DISPATCH_QUEUE_SERIAL);
        NSError *addErr = nil;
        if (![stream addStreamOutput:delegate type:SCStreamOutputTypeAudio sampleHandlerQueue:queue error:&addErr]) {
            fprintf(stderr, "Failed to add audio output: %s\n",
                    addErr ? addErr.localizedDescription.UTF8String : "Unknown");
            return 1;
        }

        dispatch_semaphore_t startSem = dispatch_semaphore_create(0);
        __block NSError *startErr = nil;
        [stream startCaptureWithCompletionHandler:^(NSError *error) {
            startErr = error;
            dispatch_semaphore_signal(startSem);
        }];
        dispatch_semaphore_wait(startSem, DISPATCH_TIME_FOREVER);

        if (startErr != nil) {
            fprintf(stderr, "Failed to start audio capture: %s\n", startErr.localizedDescription.UTF8String);
            return 1;
        }

        while (!g_should_stop) {
            usleep(200000);
        }

        dispatch_semaphore_t stopSem = dispatch_semaphore_create(0);
        [stream stopCaptureWithCompletionHandler:^(NSError *error) {
            (void)error;
            dispatch_semaphore_signal(stopSem);
        }];
        dispatch_semaphore_wait(stopSem, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(2 * NSEC_PER_SEC)));
        return 0;
    }
}
"""


def compile_system_audio_tap(
    src_path: Path = AUDIO_TAP_SRC,
    binary_path: Path = AUDIO_TAP_BINARY,
) -> Path:
    """Compile the macOS ScreenCaptureKit audio tap binary if missing or outdated."""
    clang = shutil.which("clang")
    if clang is None:
        raise RuntimeError("Không tìm thấy clang để biên dịch bộ thu âm hệ thống macOS.")

    src_path.parent.mkdir(parents=True, exist_ok=True)
    existing = src_path.read_text(encoding="utf-8") if src_path.exists() else None
    if existing != SYSTEM_AUDIO_TAP_OBJC:
        src_path.write_text(SYSTEM_AUDIO_TAP_OBJC, encoding="utf-8")

    needs_compile = (
        not binary_path.exists()
        or binary_path.stat().st_mtime < src_path.stat().st_mtime
    )
    if needs_compile:
        result = subprocess.run(
            [
                clang,
                "-fobjc-arc",
                "-O2",
                str(src_path),
                "-framework",
                "ScreenCaptureKit",
                "-framework",
                "AVFoundation",
                "-framework",
                "CoreMedia",
                "-framework",
                "Foundation",
                "-o",
                str(binary_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"Biên dịch SystemAudioTap thất bại: {detail}")
    return binary_path


def find_loopback_input_device(sd_module: Any) -> int | None:
    """Return index of a virtual loopback input device (BlackHole, Soundflower, etc.) if present."""
    keywords = ("blackhole", "soundflower", "loopback", "vb-cable", "stereo mix")
    try:
        devices = sd_module.query_devices()
    except Exception:
        return None
    for idx, dev in enumerate(devices):
        if int(dev.get("max_input_channels", 0)) <= 0:
            continue
        name = str(dev.get("name", "")).casefold()
        if any(kw in name for kw in keywords):
            return idx
    return None


class BackgroundAudioListener:
    """Continuously captures audio from other windows/apps and writes Whisper STT lines to a .txt file."""

    def __init__(
        self,
        *,
        on_transcript_line: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        whisper_model: str = "base",
        whisper_language: str = "vi",
        transcripts_dir: str | Path = TRANSCRIPTS_DIR,
    ) -> None:
        self._on_transcript_line = on_transcript_line
        self._on_status = on_status
        self._on_error = on_error
        self._whisper_model_name = whisper_model
        self._whisper_language = whisper_language
        self._transcripts_dir = Path(transcripts_dir)

        self._lock = threading.Lock()
        self._file_lock = threading.Lock()
        self._running = False
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue[Any] = queue.Queue()
        self._capture_process: subprocess.Popen[bytes] | None = None
        self._sd_stream: Any = None
        self._capture_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._whisper_model: Any = None
        self._transcript_path: Path | None = None
        self._app_filter: str = ""

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def transcript_path(self) -> Path | None:
        with self._lock:
            return self._transcript_path

    def set_whisper_options(self, *, model: str | None = None, language: str | None = None) -> None:
        with self._lock:
            if model and model != self._whisper_model_name:
                self._whisper_model_name = model
                self._whisper_model = None
            if language:
                self._whisper_language = language

    def _emit_status(self, message: str) -> None:
        if self._on_status is not None:
            self._on_status(message)

    def _emit_error(self, message: str) -> None:
        if self._on_error is not None:
            self._on_error(message)

    def _load_whisper_model(self) -> Any:
        if self._whisper_model is not None:
            return self._whisper_model
        faster_whisper = importlib.import_module("faster_whisper")
        self._whisper_model = faster_whisper.WhisperModel(
            self._whisper_model_name,
            device="cpu",
            compute_type="int8",
        )
        return self._whisper_model

    def _create_transcript_file(self, output_path: Path | None = None) -> Path:
        if output_path is not None:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            self._transcripts_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            path = self._transcripts_dir / f"transcript_{stamp}.txt"
        if not path.exists():
            header = (
                f"# Transcript nghe nền ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})\n"
                f"# Nguồn: {'Ứng dụng: ' + self._app_filter if self._app_filter else 'Âm thanh các cửa sổ khác'}\n\n"
            )
            path.write_text(header, encoding="utf-8")
        return path

    def _append_transcript_line(self, text: str) -> str | None:
        cleaned = " ".join(str(text).split()).strip()
        if not cleaned:
            return None
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {cleaned}"
        with self._file_lock:
            path = self._transcript_path
            if path is not None:
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
                    fh.flush()
        if self._on_transcript_line is not None:
            self._on_transcript_line(line)
        return line

    def start(
        self,
        *,
        app_filter: str = "",
        output_path: Path | None = None,
    ) -> Path:
        with self._lock:
            if self._running:
                assert self._transcript_path is not None
                return self._transcript_path
            self._app_filter = app_filter.strip()
            self._stop_event.clear()
            while not self._audio_queue.empty():
                try:
                    self._audio_queue.get_nowait()
                except queue.Empty:
                    break
            self._transcript_path = self._create_transcript_file(output_path)
            self._running = True

        self._worker_thread = threading.Thread(
            target=self._stt_worker_loop,
            name="bg-audio-stt-worker",
            daemon=True,
        )
        self._worker_thread.start()

        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            name="bg-audio-capture",
            daemon=True,
        )
        self._capture_thread.start()
        return self._transcript_path

    def stop(self) -> Path | None:
        with self._lock:
            if not self._running:
                return self._transcript_path
            self._running = False
            self._stop_event.set()
            proc = self._capture_process
            self._capture_process = None
            stream = self._sd_stream
            self._sd_stream = None
            path = self._transcript_path

        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self._audio_queue.put(None)
        for thread in (self._capture_thread, self._worker_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=3.0)
        self._capture_thread = None
        self._worker_thread = None
        return path

    def _capture_loop(self) -> None:
        if sys.platform == "darwin" and shutil.which("clang") is not None:
            try:
                binary = compile_system_audio_tap()
                cmd = [str(binary), "--exclude-pid", str(os.getpid())]
                if self._app_filter:
                    cmd.extend(["--app", self._app_filter])
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                with self._lock:
                    if not self._running:
                        proc.terminate()
                        return
                    self._capture_process = proc

                self._emit_status("Đang thu âm thanh hệ thống (ScreenCaptureKit)...")
                np = importlib.import_module("numpy")
                chunk_bytes = int(SAMPLE_RATE * 0.25) * 4  # 0.25s float32 mono
                assert proc.stdout is not None
                while not self._stop_event.is_set():
                    raw = proc.stdout.read(chunk_bytes)
                    if not raw:
                        break
                    usable = len(raw) - (len(raw) % 4)
                    if usable > 0:
                        samples = np.frombuffer(raw[:usable], dtype=np.float32).copy()
                        self._audio_queue.put(samples)

                rc = proc.poll()
                if not self._stop_event.is_set() and rc not in (0, None):
                    stderr_text = ""
                    if proc.stderr is not None:
                        stderr_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
                    self._emit_error(
                        "Không thể thu âm thanh cửa sổ khác qua ScreenCaptureKit"
                        + (f": {stderr_text}" if stderr_text else "")
                        + ". Hãy kiểm tra quyền Screen & System Audio Recording trong System Settings."
                    )
                return
            except Exception as exc:
                self._emit_status(f"ScreenCaptureKit không khả dụng ({exc}); thử thiết bị loopback...")

        # Fallback: sounddevice loopback device
        try:
            sd = importlib.import_module("sounddevice")
            np = importlib.import_module("numpy")
            device_idx = find_loopback_input_device(sd)
            if device_idx is None:
                self._emit_error(
                    "Không tìm thấy thiết bị loopback (như BlackHole) và ScreenCaptureKit không khả dụng."
                )
                return

            def _callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
                if not self._stop_event.is_set():
                    self._audio_queue.put(np.array(indata[:, 0], dtype=np.float32, copy=True))

            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                device=device_idx,
                blocksize=int(SAMPLE_RATE * 0.25),
                callback=_callback,
            )
            with self._lock:
                self._sd_stream = stream
            stream.start()
            self._emit_status("Đang thu âm thanh qua thiết bị loopback...")
            while not self._stop_event.is_set():
                time.sleep(0.2)
        except Exception as exc:
            if not self._stop_event.is_set():
                self._emit_error(f"Lỗi thu âm nền: {exc}")

    def _transcribe_buffer(self, audio_array: Any) -> str:
        model = self._load_whisper_model()
        language = None if self._whisper_language == "auto" else self._whisper_language
        segments, _info = model.transcribe(
            audio_array,
            language=language,
            vad_filter=True,
        )
        return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

    def _stt_worker_loop(self) -> None:
        try:
            np = importlib.import_module("numpy")
        except Exception as exc:
            self._emit_error(f"Thiếu numpy cho STT nền: {exc}")
            return

        buffered: list[Any] = []
        buffered_samples = 0
        speech_active = False
        silence_samples = 0
        min_samples = int(SAMPLE_RATE * MIN_SPEECH_SECONDS)
        silence_limit = int(SAMPLE_RATE * SILENCE_FLUSH_SECONDS)
        max_samples = int(SAMPLE_RATE * MAX_SEGMENT_SECONDS)

        def _flush() -> None:
            nonlocal buffered, buffered_samples, speech_active, silence_samples
            if buffered_samples < min_samples or not buffered:
                buffered.clear()
                buffered_samples = 0
                speech_active = False
                silence_samples = 0
                return
            combined = np.concatenate(buffered)
            buffered.clear()
            buffered_samples = 0
            speech_active = False
            silence_samples = 0
            try:
                text = self._transcribe_buffer(combined)
                if text:
                    self._append_transcript_line(text)
            except Exception as exc:
                self._emit_error(f"Lỗi Whisper STT nghe nền: {exc}")

        while True:
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                if self._stop_event.is_set():
                    break
                continue
            if chunk is None:
                break
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if len(chunk) > 0 else 0.0
            if rms >= DEFAULT_RMS_THRESHOLD:
                speech_active = True
                silence_samples = 0
                buffered.append(chunk)
                buffered_samples += len(chunk)
            elif speech_active:
                silence_samples += len(chunk)
                buffered.append(chunk)
                buffered_samples += len(chunk)

            if speech_active and (silence_samples >= silence_limit or buffered_samples >= max_samples):
                _flush()

        _flush()
