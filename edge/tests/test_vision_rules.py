"""Unit tests for zones, YOLOv8 person decoding, frame sampling, and rule engine."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from sentra.vision.detector import decode_yolov8_persons, sample_session_frames
from sentra.vision.rules import evaluate_rules, is_night_time
from sentra.vision.zones import bbox_in_zone, load_zones, point_in_polygon

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"
DOORSTEP_ZONE = [(0.2, 0.3), (0.8, 0.3), (0.8, 0.95), (0.2, 0.95)]


def _person(conf: float = 0.85, bbox: list[float] | None = None) -> dict:
    # Default bottom-centre is (320, 400) -> (0.5, 0.833) in 640x480 -> inside DOORSTEP_ZONE.
    return {"cls": "person", "conf": conf, "bbox": bbox or [260.0, 150.0, 380.0, 400.0]}


def _outside_person(conf: float = 0.85) -> dict:
    # Bottom-centre is (50, 400) -> (0.078, 0.833) in 640x480 -> outside DOORSTEP_ZONE.
    return {"cls": "person", "conf": conf, "bbox": [20.0, 180.0, 80.0, 400.0]}


def _frame(ts: float, detections: list[dict]) -> dict:
    return {"ts": ts, "detections": detections, "frame_size": (640, 480)}


def test_load_zones_from_config_and_bottom_center_check() -> None:
    zones = load_zones(CONFIG_PATH)
    assert len(zones) >= 1
    assert zones[0].name == "doorstep"
    assert point_in_polygon((0.5, 0.7), zones[0].polygon) is True
    assert point_in_polygon((0.05, 0.1), zones[0].polygon) is False
    assert bbox_in_zone([260, 100, 380, 400], 640, 480, zones[0].polygon) is True
    assert bbox_in_zone([10, 100, 70, 400], 640, 480, zones[0].polygon) is False


def test_decode_yolov8_persons_keeps_class_zero_only() -> None:
    # Synthetic (1, 84, 2) tensor: anchor 0 is class 0 (person), anchor 1 is class 16 (dog).
    raw = np.zeros((1, 84, 2), dtype=np.float32)
    raw[0, 0:4, 0] = [160.0, 160.0, 80.0, 160.0]
    raw[0, 4, 0] = 0.90  # person (class 0)
    raw[0, 0:4, 1] = [80.0, 200.0, 60.0, 60.0]
    raw[0, 4 + 16, 1] = 0.95  # dog (class 16) — must be ignored

    dets = decode_yolov8_persons(
        raw,
        conf_threshold=0.35,
        iou_threshold=0.45,
        ratio=0.5,
        pad=(0.0, 40.0),
        orig_shape=(480, 640),
    )
    assert len(dets) == 1
    assert dets[0]["cls"] == "person"
    assert round(dets[0]["conf"], 2) == 0.90


def test_sample_session_frames_rate() -> None:
    # 16 frames over 2s (8 fps) sampled at 3 fps -> ~6 frames.
    frames = [(i * 0.125, b"jpeg") for i in range(16)]
    sampled = sample_session_frames(frames, infer_fps=3.0)
    assert 5 <= len(sampled) <= 7


def test_package_delivery_positive() -> None:
    frames = [_frame(0.0, []), _frame(0.4, [_person(0.8)])]
    match = evaluate_rules(frames, trigger_source="ultrasonic", current_time="14:00")
    assert match is not None
    assert match.category == "package_delivery"
    assert match.confidence > 0.8


def test_package_delivery_via_ultrasonic_drop_flag() -> None:
    frames = [_frame(0.0, [_person(0.75)])]
    match = evaluate_rules(
        frames,
        trigger_source="pir+radar",
        current_time="15:00",
        config={"ultrasonic_drop": True},
    )
    assert match is not None
    assert match.category == "package_delivery"


def test_night_presence_midnight_wrap_positive() -> None:
    assert is_night_time("23:30", "22:00", "05:00") is True
    assert is_night_time("03:15", "22:00", "05:00") is True
    assert is_night_time("12:00", "22:00", "05:00") is False

    frames = [_frame(0.0, [_person(0.7)]), _frame(0.5, [_person(0.8)])]
    match = evaluate_rules(frames, trigger_source="pir+radar", current_time="23:45")
    assert match is not None
    assert match.category == "night_presence"

    match_early = evaluate_rules(frames, trigger_source="pir+radar", current_time="02:10")
    assert match_early is not None
    assert match_early.category == "night_presence"


def test_doorstep_loitering_positive() -> None:
    # 21 seconds continuously in zone with default loiter_s=20.0.
    frames = [_frame(float(t), [_person(0.9)]) for t in range(22)]
    match = evaluate_rules(
        frames,
        trigger_source="pir+radar",
        current_time="13:00",
        config={"zones": [DOORSTEP_ZONE], "loiter_s": 20.0},
    )
    assert match is not None
    assert match.category == "doorstep_loitering"

    # Configurable demo threshold (8s).
    short_frames = [_frame(float(t), [_person(0.88)]) for t in range(9)]
    demo_match = evaluate_rules(
        short_frames,
        trigger_source="pir+radar",
        current_time="13:00",
        config={"zones": [DOORSTEP_ZONE], "loiter_s": 8.0},
    )
    assert demo_match is not None
    assert demo_match.category == "doorstep_loitering"


def test_negative_cases() -> None:
    cfg = {"zones": [DOORSTEP_ZONE], "loiter_s": 20.0}

    # Empty frames
    assert evaluate_rules([], "ultrasonic", "23:30", cfg) is None

    # Single-frame flicker at night
    assert evaluate_rules([_frame(0.0, [_person()]), _frame(0.5, [])], "pir+radar", "23:30", cfg) is None

    # Person outside monitored zone during daytime for 25s
    outside_frames = [_frame(float(t), [_outside_person()]) for t in range(26)]
    assert evaluate_rules(outside_frames, "pir+radar", "14:00", cfg) is None

    # Loitering shorter than LOITER_S (19s < 20s) during daytime
    too_short = [_frame(float(t), [_person()]) for t in range(20)]
    assert evaluate_rules(too_short, "pir+radar", "14:00", cfg) is None

    # Pet-like false positive (non-person class / no person detections)
    pet_frames = [_frame(float(t), [{"cls": "dog", "conf": 0.92, "bbox": [260, 300, 360, 400]}]) for t in range(25)]
    assert evaluate_rules(pet_frames, "ultrasonic", "23:30", cfg) is None


def test_multi_rule_priority_and_detail() -> None:
    # Matches all three rules simultaneously: ultrasonic + 22s in zone + night time.
    frames = [_frame(float(t), [_person(0.85)]) for t in range(23)]
    match = evaluate_rules(
        frames,
        trigger_source="ultrasonic",
        current_time="23:15",
        config={"zones": [DOORSTEP_ZONE], "loiter_s": 20.0},
    )
    assert match is not None
    assert match.category == "package_delivery"
    assert match.matched_rules == ["package_delivery", "doorstep_loitering", "night_presence"]
    assert "package_delivery" in match.rule_detail
    assert "doorstep_loitering" in match.rule_detail
    assert "night_presence" in match.rule_detail

    # Without ultrasonic trigger, doorstep_loitering beats night_presence.
    match_no_us = evaluate_rules(
        frames,
        trigger_source="pir+radar",
        current_time="23:15",
        config={"zones": [DOORSTEP_ZONE], "loiter_s": 20.0},
    )
    assert match_no_us is not None
    assert match_no_us.category == "doorstep_loitering"
    assert match_no_us.matched_rules == ["doorstep_loitering", "night_presence"]
