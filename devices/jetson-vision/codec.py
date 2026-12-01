"""JSON <-> real nanopb C codec. No Python protobuf dependency at runtime."""
import ctypes as C
import json
import math
from pathlib import Path

U64 = ("sequence", "captured_at_ms")
U32 = ("schema_version", "humans", "bicycles", "motorcycles", "cars", "bikes",
       "frame_width", "frame_height")
FLOATS = ("inference_ms", "processing_fps")
STRINGS = (("source_id", 32), ("session_id", 40), ("model", 64), ("source_kind", 16))


class Counts(C.Structure):
    _fields_ = ([(k, C.c_uint64) for k in U64] + [(k, C.c_uint32) for k in U32]
                + [(k, C.c_float) for k in FLOATS]
                + [(k, C.c_char * n) for k, n in STRINGS])


def validate(data):
    for names, limit in ((U64, 2**64), (U32, 2**32)):
        for key in names:
            value = data[key]
            if type(value) is not int or not 0 <= value < limit:
                raise ValueError("invalid " + key)
    for key in FLOATS:
        if not isinstance(data[key], (int, float)) or not math.isfinite(data[key]) or not 0 <= data[key] < 1e9:
            raise ValueError("invalid " + key)
    for key, size in STRINGS:
        value = data[key]
        if not isinstance(value, str) or not value or len(value.encode("ascii")) >= size or "\0" in value:
            raise ValueError("invalid " + key)
    if data["schema_version"] != 1 or data["bikes"] != data["bicycles"] + data["motorcycles"]:
        raise ValueError("unsupported schema or inconsistent bike count")
    if data["source_kind"] not in ("webcam", "validation"):
        raise ValueError("invalid source_kind")
    if not data["frame_width"] or not data["frame_height"] or not data["captured_at_ms"]:
        raise ValueError("missing frame dimensions or timestamp")
    return data


class Codec:
    def __init__(self):
        self.lib = C.CDLL(str(Path(__file__).resolve().parent / "build/libcounts.so"))
        self.lib.counts_encode.argtypes = [C.POINTER(Counts), C.c_void_p, C.c_size_t]
        self.lib.counts_encode.restype = C.c_size_t
        self.lib.counts_decode.argtypes = [C.c_void_p, C.c_size_t, C.POINTER(Counts)]
        self.lib.counts_decode.restype = C.c_int

    def encode_json(self, text):
        data = validate(json.loads(text))
        msg = Counts()
        for key in U64 + U32 + FLOATS:
            setattr(msg, key, data[key])
        for key, _ in STRINGS:
            setattr(msg, key, data[key].encode("ascii"))
        buffer = C.create_string_buffer(1024)
        size = self.lib.counts_encode(C.byref(msg), buffer, len(buffer))
        if not size:
            raise ValueError("nanopb encode failed")
        return buffer.raw[:size]

    def decode(self, payload):
        if not 0 < len(payload) <= 1024:
            raise ValueError("invalid protobuf size")
        msg = Counts()
        if not self.lib.counts_decode(payload, len(payload), C.byref(msg)):
            raise ValueError("nanopb decode failed")
        data = {key: getattr(msg, key) for key in U64 + U32 + FLOATS}
        data.update({key: getattr(msg, key).decode("ascii") for key, _ in STRINGS})
        return validate(data)
