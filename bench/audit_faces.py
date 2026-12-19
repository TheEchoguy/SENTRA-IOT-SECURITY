"""Independent face-audit script using UltraFace (ONNX Runtime).

Runs a face detector completely independent from YuNet in ``edge/sentra/privacy.py``
across every JPEG in a directory, reports ``residual_faces_found / total_snapshots``
as JSON, and exits non-zero if any residual face is detected.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parent.parent / "edge" / "models" / "version-RFB-320.onnx"
)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thresh: float = 0.3) -> list[int]:
    if boxes.shape[0] == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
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
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[rest] - inter
        iou = np.where(union > 0.0, inter / union, 0.0)
        order = rest[iou <= iou_thresh]
    return keep


class UltraFaceAuditor:
    """UltraFace RFB-320 ONNX Runtime face detector for privacy compliance auditing."""

    def __init__(
        self,
        model_path: str | Path = DEFAULT_MODEL_PATH,
        *,
        score_threshold: float = 0.65,
        iou_threshold: float = 0.3,
    ) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise FileNotFoundError(f"UltraFace model not found: {self.model_path}")
        self.score_threshold = float(score_threshold)
        self.iou_threshold = float(iou_threshold)

        opts = ort.SessionOptions()
        opts.log_severity_level = 3  # Suppress benign initializer warnings
        self.session = ort.InferenceSession(
            str(self.model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

    def count_faces(self, bgr_image: np.ndarray) -> int:
        """Return the number of faces detected above ``score_threshold``."""
        rgb = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (320, 240), interpolation=cv2.INTER_LINEAR)
        blob = (resized.astype(np.float32) - 127.0) / 128.0
        blob = np.transpose(blob, (2, 0, 1))
        blob = np.expand_dims(blob, axis=0)

        confidences, boxes = self.session.run(None, {self.input_name: blob})
        probs = confidences[0, :, 1]
        mask = probs >= self.score_threshold
        if not np.any(mask):
            return 0

        kept = _nms(boxes[0, mask, :], probs[mask], iou_thresh=self.iou_threshold)
        return len(kept)


def audit_directory(
    target_dir: str | Path,
    *,
    model_path: str | Path = DEFAULT_MODEL_PATH,
    score_threshold: float = 0.65,
) -> dict[str, object]:
    """Audit all JPEG snapshots in ``target_dir`` and return structured JSON results."""
    directory = Path(target_dir)
    if not directory.is_dir():
        raise NotADirectoryError(f"Not a directory: {directory}")

    jpegs = sorted(p for p in directory.iterdir() if p.suffix.lower() in {".jpg", ".jpeg"})
    auditor = UltraFaceAuditor(model_path=model_path, score_threshold=score_threshold)

    residual_faces_found = 0
    flagged: list[dict[str, object]] = []

    for jpg_path in jpegs:
        img = cv2.imread(str(jpg_path), cv2.IMREAD_COLOR)
        if img is None:
            continue
        count = auditor.count_faces(img)
        if count > 0:
            residual_faces_found += count
            flagged.append({"file": jpg_path.name, "faces": count})

    total = len(jpegs)
    return {
        "auditor_model": "UltraFace-RFB-320 (ONNX Runtime)",
        "directory": str(directory),
        "total_snapshots": total,
        "residual_faces_found": residual_faces_found,
        "ratio": f"{residual_faces_found}/{total}",
        "compliant": residual_faces_found == 0,
        "flagged_files": flagged,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit masked JPEG snapshots for residual faces.")
    parser.add_argument("target_dir", type=Path, help="Directory containing masked JPEG snapshots.")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--threshold", type=float, default=0.65)
    args = parser.parse_args()

    result = audit_directory(args.target_dir, model_path=args.model, score_threshold=args.threshold)
    print(json.dumps(result, indent=2))
    return 0 if result["compliant"] else 1


if __name__ == "__main__":
    sys.exit(main())
