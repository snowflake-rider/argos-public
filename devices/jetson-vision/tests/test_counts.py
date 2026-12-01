import json
from pathlib import Path
import sys
import time
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codec import Codec
from detector import count_classes


def sample():
    return dict(schema_version=1, source_id="nano08", session_id=str(uuid.uuid4()),
                sequence=1, captured_at_ms=int(time.time() * 1000), humans=2,
                bicycles=1, motorcycles=2, bikes=3, cars=4, inference_ms=15.5,
                processing_fps=20.0, frame_width=640, frame_height=480,
                model="yolov8n-tensorrt-fp16-320", source_kind="webcam")


class PipelineTest(unittest.TestCase):
    def test_coco_counts_and_zero(self):
        self.assertEqual(count_classes([0, 0, 1, 2, 3, 3, 5]),
                         dict(humans=2, bicycles=1, motorcycles=2, bikes=3, cars=1))
        self.assertEqual(sum(count_classes([]).values()), 0)

    def test_nanopb_roundtrip_and_rejection(self):
        codec = Codec()
        data = sample()
        encoded = codec.encode_json(json.dumps(data))
        self.assertEqual(codec.decode(encoded), data)
        self.assertLess(len(encoded), len(json.dumps(data)))
        for payload in (b"", b"garbage", encoded[:-1], b"x" * 1025):
            with self.assertRaises(ValueError):
                codec.decode(payload)
        for key, value in (("humans", -1), ("cars", 2**32), ("bikes", 99),
                           ("model", "x" * 64), ("processing_fps", float("nan"))):
            invalid = dict(data, **{key: value})
            with self.assertRaises(ValueError):
                codec.encode_json(json.dumps(invalid))


if __name__ == "__main__":
    unittest.main()
