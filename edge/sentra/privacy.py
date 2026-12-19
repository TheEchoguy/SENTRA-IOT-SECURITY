"""On-device privacy masking, low-confidence withholding, and safe JPEG encoding.

Uses OpenCV YuNet (``cv2.FaceDetectorYN``) as the primary face detector inside
person crops (OpenCV 5 headless omits legacy Haar cascade XMLs). An independent
neural detector (UltraFace via ONNX Runtime) is used by ``bench/audit_faces.py``.

Raw/unmasked frames are never written to disk or logged.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

DEFAULT_MODE = "person_box"
DEFAULT_MAX_WIDTH = 480
DEFAULT_JPEG_QUALITY = 70
DEFAULT_MASK_COLOR = (20, 24, 30)  # Solid dark slate (BGR)
LOW_CONF_MIN = 0.25
LOW_CONF_MAX = 0.50

DEFAULT_YUNET_PATH = (
    Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx"
)

Point = tuple[float, float]
Polygon = list[Point]


class YuNetFaceDetector:
    """Thin wrapper around OpenCV's built-in ``cv2.FaceDetectorYN`` (YuNet)."""

    def __init__(
        self,
        model_path: str | Path = DEFAULT_YUNET_PATH,
        *,
        score_threshold: float = 0.6,
        nms_threshold: float = 0.3,
    ) -> None:
        self.model_path = Path(model_path)
        self.score_threshold = float(score_threshold)
        self.nms_threshold = float(nms_threshold)
        self._detector: Any = None
        if self.model_path.exists():
            self._detector = cv2.FaceDetectorYN.create(
                str(self.model_path),
                "",
                (320, 320),
                self.score_threshold,
                self.nms_threshold,
                5000,
            )

    def detect_faces(self, bgr_crop: np.ndarray) -> list[tuple[int, int, int, int]]:
        """Return list of ``(x1, y1, x2, y2)`` face boxes inside ``bgr_crop``."""
        if self._detector is None or bgr_crop.size == 0:
            return []
        h, w = bgr_crop.shape[:2]
        if h < 16 or w < 16:
            return []

        self._detector.setInputSize((w, h))
        _, faces = self._detector.detect(bgr_crop)
        if faces is None:
            return []

        boxes: list[tuple[int, int, int, int]] = []
        for row in faces:
            fx, fy, fw, fh = row[:4]
            x1 = max(0, int(round(fx)))
            y1 = max(0, int(round(fy)))
            x2 = min(w, int(round(fx + fw)))
            y2 = min(h, int(round(fy + fh)))
            if x2 > x1 and y2 > y1:
                boxes.append((x1, y1, x2, y2))
        return boxes


def _blur_and_pixelate(roi: np.ndarray, *, pixel_blocks: int = 8) -> np.ndarray:
    """Strongly anonymise an ROI using pixelation followed by scaled Gaussian blur."""
    h, w = roi.shape[:2]
    if h <= 1 or w <= 1:
        return roi

    # Pixelate down to coarse blocks so facial geometry cannot be recovered.
    small_w = max(1, min(w, max(2, pixel_blocks)))
    small_h = max(1, min(h, max(2, int(round(pixel_blocks * (h / max(1, w)))))))
    tiny = cv2.resize(roi, (small_w, small_h), interpolation=cv2.INTER_AREA)
    pixelated = cv2.resize(tiny, (w, h), interpolation=cv2.INTER_NEAREST)

    # Kernel scaled to box size, forced odd and >= 15.
    k = max(15, int(round(min(w, h) * 0.45)))
    if k % 2 == 0:
        k += 1
    k = min(k, 99)
    return cv2.GaussianBlur(pixelated, (k, k), 0)


def _apply_static_masks(
    image: np.ndarray,
    static_masks: Sequence[Sequence[Point] | Mapping[str, Any]],
    color: tuple[int, int, int] = DEFAULT_MASK_COLOR,
) -> None:
    """Fill static corridor privacy polygons with a solid dark colour in place."""
    h, w = image.shape[:2]
    for mask in static_masks:
        raw_pts = mask["polygon"] if isinstance(mask, Mapping) else mask
        if not raw_pts:
            continue
        is_norm = all(0.0 <= float(p[0]) <= 1.0 and 0.0 <= float(p[1]) <= 1.0 for p in raw_pts)
        pts = np.array(
            [
                [
                    int(round(float(p[0]) * w)) if is_norm else int(round(float(p[0]))),
                    int(round(float(p[1]) * h)) if is_norm else int(round(float(p[1]))),
                ]
                for p in raw_pts
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(image, [pts], color)


def _clip_box(box: Sequence[float], w: int, h: int) -> tuple[int, int, int, int] | None:
    x1 = max(0, min(w, int(round(float(box[0])))))
    y1 = max(0, min(h, int(round(float(box[1])))))
    x2 = max(0, min(w, int(round(float(box[2])))))
    y2 = max(0, min(h, int(round(float(box[3])))))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _extract_bbox(item: Sequence[float] | Mapping[str, Any]) -> Sequence[float]:
    return item["bbox"] if isinstance(item, Mapping) else item


def load_privacy_config(config_path: str | Path) -> dict[str, Any]:
    """Load privacy settings and static corridor masks from YAML configuration."""
    data = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    priv = data.get("privacy") or {}
    return {
        "mode": str(priv.get("mode", DEFAULT_MODE)),
        "max_width": int(priv.get("max_width", DEFAULT_MAX_WIDTH)),
        "jpeg_quality": int(priv.get("jpeg_quality", DEFAULT_JPEG_QUALITY)),
        "yunet_model_path": str(priv.get("yunet_model_path", DEFAULT_YUNET_PATH)),
        "static_masks": list(priv.get("static_masks") or []),
    }


def mask_snapshot(
    frame: np.ndarray,
    person_boxes: Sequence[Sequence[float] | Mapping[str, Any]],
    static_masks: Sequence[Sequence[Point] | Mapping[str, Any]] | None = None,
    mode: str = DEFAULT_MODE,
    *,
    face_detector: YuNetFaceDetector | Any | None = None,
) -> tuple[np.ndarray, int]:
    """Return ``(masked_frame, faces_found)`` without mutating the input frame.

    Modes:
    - ``"person_box"`` (default): pixelate + blur each full person bounding box.
    - ``"face_plus_head"``: blur detected faces; if no face is found in a person
      box, blur the top 30% of that box as a guaranteed fail-safe.
    - ``"face_only"``: blur detected faces inside each person box.
    """
    if mode not in {"person_box", "face_plus_head", "face_only"}:
        raise ValueError(f"Unsupported masking mode: {mode!r}")

    out = frame.copy()
    h, w = out.shape[:2]
    detector = face_detector if face_detector is not None else YuNetFaceDetector()
    faces_found = 0

    for item in person_boxes:
        clipped = _clip_box(_extract_bbox(item), w, h)
        if clipped is None:
            continue
        x1, y1, x2, y2 = clipped
        crop = frame[y1:y2, x1:x2]
        face_boxes = detector.detect_faces(crop)
        faces_found += len(face_boxes)

        if mode == "person_box":
            out[y1:y2, x1:x2] = _blur_and_pixelate(out[y1:y2, x1:x2], pixel_blocks=8)
        elif mode == "face_plus_head":
            if face_boxes:
                for fx1, fy1, fx2, fy2 in face_boxes:
                    roi = out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2]
                    out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2] = _blur_and_pixelate(
                        roi, pixel_blocks=6
                    )
            else:
                # Fail-safe: always obscure top 30% (head region) of person box.
                head_y2 = y1 + max(1, int(round((y2 - y1) * 0.30)))
                out[y1:head_y2, x1:x2] = _blur_and_pixelate(
                    out[y1:head_y2, x1:x2], pixel_blocks=6
                )
        else:  # face_only
            for fx1, fy1, fx2, fy2 in face_boxes:
                roi = out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2]
                out[y1 + fy1 : y1 + fy2, x1 + fx1 : x1 + fx2] = _blur_and_pixelate(
                    roi, pixel_blocks=6
                )

    if static_masks:
        _apply_static_masks(out, static_masks)

    return out, faces_found


def _resize_max_width(image: np.ndarray, max_width: int = DEFAULT_MAX_WIDTH) -> np.ndarray:
    h, w = image.shape[:2]
    if w <= max_width or w <= 0:
        return image
    scale = float(max_width) / float(w)
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(image, (int(max_width), new_h), interpolation=cv2.INTER_AREA)


def has_low_confidence_person(frame_detections: Sequence[Mapping[str, Any]]) -> bool:
    """Return True if any person detection falls in the ambiguous ``[0.25, 0.50)`` band."""
    for record in frame_detections:
        for det in record.get("detections") or []:
            if det.get("cls") == "person":
                conf = float(det.get("conf", 0.0))
                if LOW_CONF_MIN <= conf < LOW_CONF_MAX:
                    return True
    return False


def build_masked_snapshot(
    frames: Sequence[tuple[float, bytes]],
    frame_detections: Sequence[Mapping[str, Any]],
    *,
    static_masks: Sequence[Sequence[Point] | Mapping[str, Any]] | None = None,
    mode: str = DEFAULT_MODE,
    category: str = "",
    ultrasonic_ts: float | None = None,
    max_width: int = DEFAULT_MAX_WIDTH,
    jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    face_detector: YuNetFaceDetector | Any | None = None,
) -> tuple[bytes | None, dict[str, Any]]:
    """Select, mask, resize (<=480px), and JPEG-encode a privacy-safe snapshot.

    Returns ``(jpeg_bytes | None, masked_meta)`` where ``masked_meta`` has keys
    ``mode``, ``persons``, ``faces_found``, and ``snapshot_withheld``.
    """
    if has_low_confidence_person(frame_detections):
        total_persons = max(
            (
                sum(1 for d in (r.get("detections") or []) if d.get("cls") == "person")
                for r in frame_detections
            ),
            default=0,
        )
        return None, {
            "mode": mode,
            "persons": int(total_persons),
            "faces_found": 0,
            "snapshot_withheld": True,
        }

    # Select frame: ultrasonic-change frame for package_delivery if supplied,
    # otherwise the highest-confidence person frame.
    selected_record: Mapping[str, Any] | None = None
    if category == "package_delivery" and ultrasonic_ts is not None and frame_detections:
        selected_record = min(
            frame_detections,
            key=lambda r: abs(float(r.get("ts", 0.0)) - float(ultrasonic_ts)),
        )
    else:
        best_conf = -1.0
        for rec in frame_detections:
            persons = [d for d in (rec.get("detections") or []) if d.get("cls") == "person"]
            if persons:
                top = max(float(p.get("conf", 0.0)) for p in persons)
                if top > best_conf:
                    best_conf = top
                    selected_record = rec

    if selected_record is None and frame_detections:
        selected_record = frame_detections[0]

    if not frames or selected_record is None:
        return None, {
            "mode": mode,
            "persons": 0,
            "faces_found": 0,
            "snapshot_withheld": True,
        }

    target_ts = float(selected_record["ts"])
    _, jpeg_raw = min(frames, key=lambda pair: abs(pair[0] - target_ts))
    img = cv2.imdecode(np.frombuffer(jpeg_raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None, {
            "mode": mode,
            "persons": 0,
            "faces_found": 0,
            "snapshot_withheld": True,
        }

    person_boxes = [
        d for d in (selected_record.get("detections") or []) if d.get("cls") == "person"
    ]
    masked_img, faces_found = mask_snapshot(
        img,
        person_boxes,
        static_masks=static_masks,
        mode=mode,
        face_detector=face_detector,
    )
    resized = _resize_max_width(masked_img, max_width=max_width)
    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)])
    if not ok:
        raise RuntimeError("Failed to encode masked snapshot as JPEG")

    return buf.tobytes(), {
        "mode": mode,
        "persons": len(person_boxes),
        "faces_found": int(faces_found),
        "snapshot_withheld": False,
    }
