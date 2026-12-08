import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from background_audio_listener import (
    BackgroundAudioListener,
    find_loopback_input_device,
)


class BackgroundAudioListenerTests(unittest.TestCase):
    def test_find_loopback_input_device_detects_virtual_audio(self) -> None:
        fake_sd = type(
            "FakeSD",
            (),
            {
                "query_devices": staticmethod(
                    lambda: [
                        {"name": "MacBook Pro Microphone", "max_input_channels": 1},
                        {"name": "BlackHole 2ch", "max_input_channels": 2},
                    ]
                )
            },
        )()
        self.assertEqual(find_loopback_input_device(fake_sd), 1)

    def test_stt_worker_writes_transcript_lines_to_txt_file(self) -> None:
        lines: list[str] = []
        with tempfile.TemporaryDirectory() as tmpdir:
            listener = BackgroundAudioListener(
                on_transcript_line=lines.append,
                whisper_model="base",
                whisper_language="vi",
                transcripts_dir=Path(tmpdir),
            )
            transcript_path = listener._create_transcript_file()
            listener._transcript_path = transcript_path

            with patch.object(
                listener,
                "_transcribe_buffer",
                return_value="Xin chào từ cửa sổ khác",
            ):
                speech_chunk = np.full(16000, 0.05, dtype=np.float32)
                silence_chunk = np.zeros(24000, dtype=np.float32)
                listener._audio_queue.put(speech_chunk)
                listener._audio_queue.put(silence_chunk)
                listener._audio_queue.put(None)
                listener._stt_worker_loop()

            content = transcript_path.read_text(encoding="utf-8")
            self.assertIn("Xin chào từ cửa sổ khác", content)
            self.assertEqual(len(lines), 1)
            self.assertIn("Xin chào từ cửa sổ khác", lines[0])


if __name__ == "__main__":
    unittest.main()
