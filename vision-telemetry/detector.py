"""Latest-frame USB camera -> YOLO TensorRT -> JSON -> nanopb -> Pi."""
import argparse
import json
from pathlib import Path
import queue
import threading
import time
import urllib.request
import uuid

from codec import Codec


def count_classes(classes):
    values = list(map(int, classes))
    bicycles, motorcycles = values.count(1), values.count(3)
    return {"humans": values.count(0), "bicycles": bicycles,
            "motorcycles": motorcycles, "bikes": bicycles + motorcycles,
            "cars": values.count(2)}


class LatestCamera:
    def __init__(self, device):
        import cv2
        self.capture = cv2.VideoCapture(device, cv2.CAP_V4L2)
        if not self.capture.isOpened():
            raise RuntimeError("Cannot open webcam " + device)
        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.capture.set(cv2.CAP_PROP_FPS, 30)
        self.capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.condition = threading.Condition()
        self.latest = None
        self.error = None
        self.closed = False
        self.serial = 0
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        try:
            while not self.closed:
                ok, frame = self.capture.read()
                if not ok or frame is None:
                    raise RuntimeError("Webcam stopped delivering frames")
                with self.condition:
                    self.serial += 1
                    self.latest = (self.serial, int(time.time() * 1000), frame)
                    self.condition.notify_all()
        except Exception as exc:
            with self.condition:
                self.error = exc
                self.condition.notify_all()
        finally:
            self.capture.release()

    def get(self, previous):
        with self.condition:
            ready = self.condition.wait_for(
                lambda: self.error or (self.latest and self.latest[0] != previous), timeout=5)
            if self.error:
                raise self.error
            if not ready:
                raise RuntimeError("No fresh webcam frame for five seconds")
            return self.latest

    def close(self):
        self.closed = True
        self.thread.join(timeout=2)


class Publisher:
    """Keep the newest report during outages; inference never waits for network."""
    def __init__(self, url):
        self.url = url
        self.codec = Codec()
        self.queue = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.sent = 0
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def submit(self, text):
        payload = self.codec.encode_json(text)
        try:
            self.queue.get_nowait()
        except queue.Empty:
            pass
        self.queue.put_nowait(payload)

    def run(self):
        pending = None
        while not self.stop.is_set():
            try:
                pending = self.queue.get(timeout=0.25 if pending is None else 0)
            except queue.Empty:
                if pending is None:
                    continue
            request = urllib.request.Request(self.url, data=pending,
                                            headers={"Content-Type": "application/x-protobuf"})
            try:
                with urllib.request.urlopen(request, timeout=2) as response:
                    ack = json.load(response)
                if not ack.get("stored"):
                    raise RuntimeError("Pi did not acknowledge storage")
                self.sent += 1
                if self.sent == 1 or self.sent % 60 == 0:
                    print("Pi acknowledged sequence={} bytes={} reports={}".format(
                        ack["sequence"], len(pending), self.sent), flush=True)
                pending = None
            except Exception as exc:
                print("Pi delivery retry: {}".format(exc), flush=True)
                self.stop.wait(1)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", default="/dev/video0")
    parser.add_argument("--image", help="Validation image; explicitly marked non-live")
    parser.add_argument("--model", default="/models/yolov8n.engine")
    parser.add_argument("--url", default="http://100.64.10.1:8767/v1/counts")
    parser.add_argument("--threshold", type=float, default=0.35)
    parser.add_argument("--report-interval", type=float, default=0.5)
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--state-dir", type=Path, default=Path("state"))
    args = parser.parse_args()
    if not 0 < args.threshold < 1 or args.report_interval < 0.1 or args.max_frames < 0:
        parser.error("invalid threshold, report interval, or max frames")
    for name in ("ultralytics", "matplotlib"):
        (args.state_dir / name).mkdir(parents=True, exist_ok=True)
    import cv2
    from ultralytics import YOLO
    model = YOLO(args.model, task="detect")
    # Warm up before camera capture so startup does not publish old frames.
    import numpy as np
    for _ in range(3):
        model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=320,
                      device=0, conf=args.threshold, verbose=False)
    image = cv2.imread(args.image) if args.image else None
    if args.image and image is None:
        raise RuntimeError("Cannot read validation image")
    camera = None if args.image else LatestCamera(args.camera)
    publisher = Publisher(args.url)
    session = str(uuid.uuid4())
    frames = 0
    previous = 0
    next_report = 0
    start = time.monotonic()
    try:
        while not args.max_frames or frames < args.max_frames:
            if camera:
                previous, captured_at, frame = camera.get(previous)
            else:
                captured_at, frame = int(time.time() * 1000), image
            result = model.predict(frame, imgsz=320, device=0, conf=args.threshold,
                                   classes=[0, 1, 2, 3], verbose=False)[0]
            frames += 1
            now = time.monotonic()
            if now >= next_report:
                data = dict(schema_version=1, source_id="nano08", session_id=session,
                            sequence=frames, captured_at_ms=captured_at,
                            inference_ms=float(result.speed["inference"]),
                            processing_fps=frames / (now - start),
                            frame_width=int(frame.shape[1]), frame_height=int(frame.shape[0]),
                            model="yolov8n-tensorrt-fp16-320", source_kind="validation" if args.image else "webcam")
                data.update(count_classes(result.boxes.cls.cpu().tolist()))
                text = json.dumps(data, separators=(",", ":"))
                temp = args.state_dir / "latest.json.tmp"
                temp.write_text(text + "\n")
                temp.replace(args.state_dir / "latest.json")
                print(text, flush=True)
                publisher.submit(text)
                next_report = now + args.report_interval
        # A bounded check run must actually deliver at least one report.
        deadline = time.monotonic() + 5
        while publisher.sent == 0 and time.monotonic() < deadline:
            time.sleep(0.1)
        if not publisher.sent:
            raise RuntimeError("No report acknowledged by Pi")
    finally:
        publisher.close()
        if camera:
            camera.close()


if __name__ == "__main__":
    main()
