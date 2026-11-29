"""Run inside the Jetson container while the live service is stopped."""
import json
from pathlib import Path
import time
import urllib.request
import uuid

import cv2
from ultralytics import YOLO
from codec import Codec
from detector import count_classes

model = YOLO("/models/yolov8n.engine", task="detect")
codec = Codec()
session = str(uuid.uuid4())
reports = []
for sequence, path in enumerate(("/models/bus.jpg", "/app/state/validation/dog.jpg"), 1):
    frame = cv2.imread(path)
    if frame is None:
        raise RuntimeError("Missing fixture " + path)
    result = model.predict(frame, imgsz=320, device=0, conf=0.35,
                           classes=[0, 1, 2, 3], verbose=False)[0]
    data = dict(schema_version=1, source_id="nano08", session_id=session,
                sequence=sequence, captured_at_ms=int(time.time() * 1000),
                inference_ms=float(result.speed["inference"]), processing_fps=0.0,
                frame_width=frame.shape[1], frame_height=frame.shape[0],
                model="yolov8n-tensorrt-fp16-320", source_kind="validation")
    data.update(count_classes(result.boxes.cls.cpu().tolist()))
    payload = codec.encode_json(json.dumps(data))
    request = urllib.request.Request("http://100.64.10.1:8767/v1/counts", data=payload,
                                    headers={"Content-Type": "application/x-protobuf"})
    with urllib.request.urlopen(request, timeout=5) as response:
        assert json.load(response)["stored"]
    reports.append({"fixture": path, "counts": data, "wire_bytes": len(payload)})
    print(json.dumps(reports[-1]), flush=True)
Path("state/validation/result.json").write_text(json.dumps(reports, indent=2) + "\n")
assert reports[0]["counts"]["humans"] >= 1, "Sample people were not detected"
assert reports[1]["counts"]["bikes"] >= 1, "Sample bicycle was not detected"
assert reports[1]["counts"]["cars"] >= 1, "Sample car was not detected"
print("Positive model detections and Pi acknowledgements: PASS", flush=True)
