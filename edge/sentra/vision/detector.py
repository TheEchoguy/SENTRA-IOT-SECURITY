"""Pure NumPy + ONNX Runtime YOLOv8n person detector (COCO class 0 only)."""

from __future__ import annotations

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort

PERSON_CLASS_ID = 0
DEFAULT_INFER_FPS = 3.0


def letterbox(
    image: np.ndarray,
    new_size: int = 320,
    color: tuple[int, int, int] = (114, 114, 114),
) -> tuple[np.ndarray, float, tuple[float, float]]:
    """Resize and pad an image to a square ``new_size x new_size`` preserving aspect ratio."""
    h, w = image.shape[:2]
    ratio = min(float(new_size) / float(h), float(new_size) / float(w))
    new_w = int(round(w * ratio))
    new_h = int(round(h * ratio))

    if (w, h) != (new_w, new_h):
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    else:
        resized = image

    dw = (new_size - new_w) / 2.0
    dh = (new_size - new_h) / 2.0

    top = int(round(dh - 0.1))
    bottom = int(round(dh + 0.1))
    left = int(round(dw - 0.1))
    right = int(round(dw + 0.1))

    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color
    )
    return padded, ratio, (float(left), float(top))


def nms_numpy(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float = 0.45) -> list[int]:
    """Perform greedy Non-Maximum Suppression in pure NumPy."""
    if boxes.shape[0] == 0:
        return []

    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]

    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break

        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])

        inter_w = np.maximum(0.0, xx2 - xx1)
        inter_h = np.maximum(0.0, yy2 - yy1)
        inter = inter_w * inter_h
        union = areas[i] + areas[rest] - inter
        iou = np.where(union > 0.0, inter / union, 0.0)

        order = rest[iou <= iou_threshold]

    return keep


def decode_yolov8_persons(
    raw_output: np.ndarray,
    *,
    conf_threshold: float,
    iou_threshold: float,
    ratio: float,
    pad: tuple[float, float],
    orig_shape: tuple[int, int],
) -> list[dict[str, Any]]:
    """Decode raw YOLOv8 output tensor keeping COCO class 0 (``person``) detections only."""
    arr = np.squeeze(raw_output)
    if arr.ndim != 2:
        raise ValueError(f"Unexpected YOLOv8 output shape: {raw_output.shape}")

    # Standard YOLOv8 export is (84, N); transpose to (N, 84).
    if arr.shape[0] == 84 or (arr.shape[0] >= 5 and arr.shape[1] < 5):
        preds = arr.T
    elif arr.shape[1] == 84 or arr.shape[1] >= 5:
        preds = arr
    else:
        raise ValueError(f"Unexpected YOLOv8 output shape: {raw_output.shape}")

    person_scores = preds[:, 4 + PERSON_CLASS_ID]
    mask = person_scores >= conf_threshold
    if not np.any(mask):
        return []

    filtered = preds[mask]
    scores = person_scores[mask].astype(np.float32)

    cx = filtered[:, 0]
    cy = filtered[:, 1]
    bw = filtered[:, 2]
    bh = filtered[:, 3]

    x1 = (cx - bw / 2.0 - pad[0]) / ratio
    y1 = (cy - bh / 2.0 - pad[1]) / ratio
    x2 = (cx + bw / 2.0 - pad[0]) / ratio
    y2 = (cy + bh / 2.0 - pad[1]) / ratio

    orig_h, orig_w = orig_shape
    x1 = np.clip(x1, 0.0, float(orig_w))
    y1 = np.clip(y1, 0.0, float(orig_h))
    x2 = np.clip(x2, 0.0, float(orig_w))
    y2 = np.clip(y2, 0.0, float(orig_h))

    boxes = np.stack([x1, y1, x2, y2], axis=1).astype(np.float32)
    keep = nms_numpy(boxes, scores, iou_threshold=iou_threshold)

    return [
        {
            "cls": "person",
            "conf": float(scores[idx]),
            "bbox": [
                float(boxes[idx, 0]),
                float(boxes[idx, 1]),
                float(boxes[idx, 2]),
                float(boxes[idx, 3]),
            ],
        }
        for idx in keep
    ]


def sample_session_frames(
    frames: Sequence[tuple[float, bytes]],
    *,
    infer_fps: float = DEFAULT_INFER_FPS,
) -> list[tuple[float, bytes]]:
    """Subsample timestamped session frames down to approximately ``infer_fps``."""
    if not frames or infer_fps <= 0:
        return []

    min_interval = 1.0 / float(infer_fps)
    sampled: list[tuple[float, bytes]] = []
    last_ts: float | None = None
    for ts, jpeg in frames:
        if last_ts is None or (ts - last_ts) >= (min_interval - 1e-6):
            sampled.append((ts, jpeg))
            last_ts = ts
    return sampled


class PersonDetector:
    """YOLOv8n ONNX Runtime CPU detector returning COCO ``person`` detections only."""

    def __init__(
        self,
        model_path: str | Path,
        *,
        input_size: int = 320,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.45,
        providers: Sequence[str] | None = None,
    ) -> None:
        self.model_path = Path(model_path)
        self.input_size = int(input_size)
        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)

        self.session = ort.InferenceSession(
            str(self.model_path),
            providers=list(providers) if providers is not None else ["CPUExecutionProvider"],
        )
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        self.input_shape = inp.shape

    def detect(self, frame_bgr: np.ndarray) -> tuple[list[dict[str, Any]], float]:
        """Run person detection on a BGR frame and return ``(detections, infer_ms)``."""
        orig_h, orig_w = frame_bgr.shape[:2]
        padded, ratio, pad = letterbox(frame_bgr, new_size=self.input_size)
        rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        blob = np.transpose(rgb, (2, 0, 1)).astype(np.float32) / 255.0
        blob = np.expand_dims(blob, axis=0)

        t0 = time.perf_counter()
        outputs = self.session.run(None, {self.input_name: blob})
        infer_ms = (time.perf_counter() - t0) * 1000.0

        detections = decode_yolov8_persons(
            outputs[0],
            conf_threshold=self.conf_threshold,
            iou_threshold=self.iou_threshold,
            ratio=ratio,
            pad=pad,
            orig_shape=(orig_h, orig_w),
        )
        return detections, infer_ms

    def detect_jpeg(self, jpeg_bytes: bytes) -> tuple[list[dict[str, Any]], float, tuple[int, int]]:
        """Decode JPEG bytes and run person detection."""
        img = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("Failed to decode JPEG frame for inference")
        h, w = img.shape[:2]
        detections, infer_ms = self.detect(img)
        return detections, infer_ms, (w, h)

    def detect_session(
        self,
        frames: Sequence[tuple[float, bytes]],
        *,
        infer_fps: float = DEFAULT_INFER_FPS,
    ) -> list[dict[str, Any]]:
        """Sample session frames at ``infer_fps`` and return per-frame detection records."""
        sampled = sample_session_frames(frames, infer_fps=infer_fps)
        results: list[dict[str, Any]] = []
        for ts, jpeg in sampled:
            detections, infer_ms, (w, h) = self.detect_jpeg(jpeg)
            results.append(
                {
                    "ts": ts,
                    "detections": detections,
                    "infer_ms": infer_ms,
                    "frame_size": (w, h),
                }
            )
        return results
