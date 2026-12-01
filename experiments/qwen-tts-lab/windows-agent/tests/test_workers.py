"""CPU-only checks of the worker boundaries; these do not prove CUDA inference."""

import json
import importlib.util
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workers.common import MAX_ASR_SECONDS, cuda_device, inspect_wav, read_text, write_audio, write_json


class WorkerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)

    def wav(self, *, seconds=1, rate=16000, channels=1, width=2):
        path = self.folder / "input.wav"
        with wave.open(str(path), "wb") as output:
            output.setnchannels(channels)
            output.setsampwidth(width)
            output.setframerate(rate)
            output.writeframes(b"\0" * int(seconds * rate * channels * width))
        return path

    def test_accepts_bounded_pcm16_mono(self):
        details = inspect_wav(self.wav(seconds=30), sample_rate=16000)
        self.assertEqual(details["seconds"], 30)
        self.assertEqual(details["frames"], 480000)
        self.assertEqual(len(details["sha256"]), 64)

    def test_asr_accepts_aac_padding_but_rejects_one_frame_over_tolerance(self):
        details = inspect_wav(self.wav(seconds=30.1), sample_rate=16000, max_seconds=MAX_ASR_SECONDS)
        self.assertEqual(details["frames"], 481600)
        with self.assertRaisesRegex(ValueError, "duration"):
            inspect_wav(self.wav(seconds=481601 / 16000), sample_rate=16000, max_seconds=MAX_ASR_SECONDS)

    def test_rejects_oversized_or_wrong_format_audio(self):
        for options in ({"seconds": 30.1}, {"seconds": 0.1}, {"rate": 24000},
                        {"channels": 2}, {"width": 1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                inspect_wav(self.wav(**options), sample_rate=16000)

    def test_rejects_truncated_pcm_payload(self):
        path = self.wav()
        path.write_bytes(path.read_bytes()[:-2])
        with self.assertRaisesRegex(ValueError, "truncated"):
            inspect_wav(path, sample_rate=16000)

    def test_rejects_unbounded_wav_header_before_read(self):
        path = self.wav()
        payload = bytearray(path.read_bytes())
        struct.pack_into("<I", payload, 40, 0x7FFFFFF0)
        path.write_bytes(payload)
        with self.assertRaisesRegex(ValueError, "duration"):
            inspect_wav(path, sample_rate=16000)

    def test_text_keeps_korean_and_enforces_limit(self):
        path = self.folder / "reply.txt"
        path.write_text("  근처 식당 다섯 곳을 찾았어요.\n", encoding="utf-8")
        self.assertEqual(read_text(path, max_characters=600), "근처 식당 다섯 곳을 찾았어요.")
        for text in (" ", "안" * 601, "a\0b"):
            path.write_text(text, encoding="utf-8")
            with self.subTest(text_length=len(text)), self.assertRaises(ValueError):
                read_text(path, max_characters=600)

    def test_workers_require_cuda_device(self):
        self.assertEqual(cuda_device("cuda"), "cuda:0")
        self.assertEqual(cuda_device("cuda:1"), "cuda:1")
        for device in ("cpu", "mps", "cuda:-1", "cuda:0;echo x"):
            with self.subTest(device=device), self.assertRaises(ValueError):
                cuda_device(device)

    def test_result_file_is_valid_utf8_json_without_temporary_files(self):
        path = self.folder / "job" / "asr.json"
        write_json(path, {"text": "식당을 찾아 줘", "language": "Korean"})
        self.assertEqual(json.loads(path.read_text())["text"], "식당을 찾아 줘")
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_bad_upload_fails_before_loading_torch(self):
        path = self.wav(rate=24000)
        result = subprocess.run(
            [sys.executable, str(ROOT / "workers" / "asr.py"), "--input", str(path),
             "--output", str(self.folder / "result.json")],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("16000 Hz", result.stderr)
        self.assertFalse((self.folder / "result.json").exists())

    def test_tts_refuses_to_overwrite_reference_before_loading_torch(self):
        reference = self.wav(rate=24000)
        text = self.folder / "text.txt"
        text.write_text("안녕!", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(ROOT / "workers" / "tts.py"), "--text-file", str(text),
             "--output", str(reference), "--reference", str(reference), "--reference-text", str(text)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("must not overwrite", result.stderr)
        self.assertEqual(inspect_wav(reference, sample_rate=24000)["seconds"], 1)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is not installed")
    def test_tts_export_is_pcm16_mono_24k_and_does_not_boost_gain(self):
        import numpy as np

        path = self.folder / "reply.wav"
        samples = 0.2 * np.sin(2 * np.pi * 440 * np.arange(24000) / 24000)
        result = write_audio(path, samples, 24000)
        with wave.open(str(path), "rb") as output:
            self.assertEqual((output.getnchannels(), output.getsampwidth(),
                              output.getframerate(), output.getnframes()), (1, 2, 24000, 24000))
        self.assertEqual(result["gain"], 1.0)
        self.assertEqual(list(self.folder.iterdir()), [path])

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is not installed")
    def test_bad_tts_audio_cannot_replace_a_previous_output(self):
        import numpy as np

        path = self.folder / "reply.wav"
        original = b"existing output must survive validation failure"
        path.write_bytes(original)
        for samples in (np.zeros(24000), np.full(24000, float("nan")),
                        np.full(24000, float("inf")), np.zeros((24000, 2))):
            with self.subTest(shape=samples.shape), self.assertRaises(ValueError):
                write_audio(path, samples, 24000)
            self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
