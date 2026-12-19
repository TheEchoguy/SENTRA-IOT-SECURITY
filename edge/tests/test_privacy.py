"""Unit tests for privacy masking, withholding fail-safe, resizing, and demo figure."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from sentra.privacy import (
    DEFAULT_MASK_COLOR,
    build_masked_snapshot,
    load_privacy_config,
    mask_snapshot,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = REPO_ROOT / "edge" / "config.yaml"
DEMO_FIG_PATH = REPO_ROOT / "docs" / "figs" / "mask_example.png"


def _make_synthetic_entryway_frame(width: int = 800, height: int = 600) -> tuple[np.ndarray, list[float]]:
    """Draw a synthetic entryway scene with high-contrast patterns inside a person box."""
    frame = np.full((height, width, 3), (52, 62, 74), dtype=np.uint8)

    # Background corridor door (inside default static mask [0..0.18, 0..0.65]).
    cv2.rectangle(frame, (20, 40), (130, 380), (140, 120, 95), -1)
    cv2.circle(frame, (112, 220), 6, (220, 200, 140), -1)

    # Doorframe & floor.
    cv2.rectangle(frame, (220, 40), (620, 560), (88, 98, 112), 4)
    cv2.rectangle(frame, (0, 500), (width, height), (38, 44, 52), -1)

    # Synthetic person figure with sharp features/stripes so blurring is visually clear.
    person_box = [330.0, 120.0, 510.0, 510.0]
    # Torso
    cv2.rectangle(frame, (355, 230), (485, 440), (70, 140, 210), -1)
    for y in range(250, 430, 24):
        cv2.line(frame, (355, y), (485, y), (240, 240, 240), 4)
    # Legs
    cv2.rectangle(frame, (370, 440), (412, 505), (45, 55, 90), -1)
    cv2.rectangle(frame, (428, 440), (470, 505), (45, 55, 90), -1)
    # Head + crisp facial marks
    cv2.circle(frame, (420, 178), 44, (205, 190, 175), -1)
    cv2.circle(frame, (404, 168), 6, (30, 30, 30), -1)
    cv2.circle(frame, (436, 168), 6, (30, 30, 30), -1)
    cv2.ellipse(frame, (420, 196), (16, 7), 0, 0, 180, (40, 40, 160), 3)

    return frame, person_box


def test_person_box_blurs_person_and_fills_static_mask() -> None:
    cfg = load_privacy_config(CONFIG_PATH)
    frame, person_box = _make_synthetic_entryway_frame(640, 480)
    scaled_box = [
        person_box[0] * (640 / 800),
        person_box[1] * (480 / 600),
        person_box[2] * (640 / 800),
        person_box[3] * (480 / 600),
    ]
    orig_copy = frame.copy()

    masked, faces_found = mask_snapshot(
        frame,
        [scaled_box],
        static_masks=cfg["static_masks"],
        mode="person_box",
    )

    assert np.array_equal(frame, orig_copy)  # Input frame must never be mutated
    assert isinstance(faces_found, int) and faces_found >= 0

    # Static corridor mask region must be filled solid dark.
    patch = masked[40:120, 20:80]
    assert np.all(patch == np.array(DEFAULT_MASK_COLOR, dtype=np.uint8))

    # Person region must be strongly altered / reduced in high-frequency edge energy.
    x1, y1, x2, y2 = [int(v) for v in scaled_box]
    orig_lap = cv2.Laplacian(cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
    mask_lap = cv2.Laplacian(cv2.cvtColor(masked[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
    assert mask_lap < orig_lap * 0.35


def test_face_plus_head_fallback_blurs_top_30_percent() -> None:
    class EmptyFaceDetector:
        def detect_faces(self, _crop: np.ndarray) -> list[tuple[int, int, int, int]]:
            return []

    frame, person_box = _make_synthetic_entryway_frame(640, 480)
    box = [260, 100, 420, 420]
    masked, faces_found = mask_snapshot(
        frame,
        [box],
        static_masks=[],
        mode="face_plus_head",
        face_detector=EmptyFaceDetector(),
    )
    assert faces_found == 0
    head_y2 = 100 + int(round((420 - 100) * 0.30))
    assert not np.array_equal(masked[100:head_y2, 260:420], frame[100:head_y2, 260:420])
    # Lower torso remains untouched in face_plus_head fallback mode.
    assert np.array_equal(masked[head_y2 + 20 : 420, 260:420], frame[head_y2 + 20 : 420, 260:420])


def test_low_confidence_withholds_snapshot() -> None:
    frame, person_box = _make_synthetic_entryway_frame(640, 480)
    ok, jpeg = cv2.imencode(".jpg", frame)
    assert ok

    frames = [(1.0, jpeg.tobytes())]
    dets = [
        {
            "ts": 1.0,
            "detections": [{"cls": "person", "conf": 0.38, "bbox": person_box}],
            "frame_size": (640, 480),
        }
    ]

    snap_bytes, meta = build_masked_snapshot(frames, dets, mode="person_box")
    assert snap_bytes is None
    assert meta["snapshot_withheld"] is True
    assert meta["persons"] == 1
    assert meta["mode"] == "person_box"


def test_snapshot_resize_and_jpeg_encoding_and_demo_figure() -> None:
    cfg = load_privacy_config(CONFIG_PATH)
    frame, person_box = _make_synthetic_entryway_frame(800, 600)
    ok, jpeg = cv2.imencode(".jpg", frame)
    assert ok

    frames = [(1.0, jpeg.tobytes())]
    dets = [
        {
            "ts": 1.0,
            "detections": [{"cls": "person", "conf": 0.91, "bbox": person_box}],
            "frame_size": (800, 600),
        }
    ]

    snap_bytes, meta = build_masked_snapshot(
        frames,
        dets,
        static_masks=cfg["static_masks"],
        mode="person_box",
        max_width=480,
        jpeg_quality=70,
    )
    assert snap_bytes is not None
    assert meta["snapshot_withheld"] is False
    assert meta["persons"] == 1
    assert meta["mode"] == "person_box"

    decoded = cv2.imdecode(np.frombuffer(snap_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    assert decoded.shape[1] == 480
    assert decoded.shape[0] == 360  # Preserves 4:3 aspect ratio

    # Save side-by-side before/after demonstration figure to docs/figs/mask_example.png.
    before_resized = cv2.resize(frame, (480, 360), interpolation=cv2.INTER_AREA)
    cv2.putText(before_resized, "BEFORE (raw, edge only)", (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    after_labeled = decoded.copy()
    cv2.putText(after_labeled, "AFTER (person_box + corridor mask)", (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (120, 255, 160), 2)

    divider = np.full((360, 6, 3), (255, 255, 255), dtype=np.uint8)
    combined = np.hstack([before_resized, divider, after_labeled])
    DEMO_FIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(DEMO_FIG_PATH), combined)
    assert DEMO_FIG_PATH.exists() and DEMO_FIG_PATH.stat().st_size > 0
