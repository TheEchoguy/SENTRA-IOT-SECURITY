"""Tests for SimulatedCameraSource and RingBufferRecorder."""

from __future__ import annotations

import time
from pathlib import Path

import cv2

from sentra.buffer import RingBufferRecorder
from sentra.hw.camera import SimulatedCameraSource


def test_ring_buffer_preroll_mp4_and_idle_stats(tmp_path: Path) -> None:
    cam = SimulatedCameraSource()
    recorder = RingBufferRecorder(cam, pre_s=2.0, fps=8.0, output_dir=tmp_path)

    with recorder:
        # Let buffer accumulate pre-roll and collect >= 1 idle stats sample.
        time.sleep(1.3)
        idle = recorder.get_idle_stats()
        assert idle["samples"] >= 1
        assert isinstance(idle["cpu_percent_mean"], float)
        assert idle["cpu_percent_mean"] >= 0.0
        assert isinstance(idle["rss_mb_mean"], float)
        assert idle["rss_mb_mean"] > 0.0
        assert recorder.buffered_count() >= 5

        trigger_ts = time.monotonic()
        session = recorder.capture_session("pir+radar", trigger_ts, post_s=1.0, max_s=3.0)

    assert session.trigger_source == "pir+radar"
    assert session.trigger_ts == trigger_ts
    assert any(ts < trigger_ts for ts, _ in session.frames)
    assert session.duration_s >= 1.5
    assert session.measured_fps > 0.0
    assert session.raw_bytes_equiv == 640 * 480 * 3 * len(session.frames)

    assert session.clip_path.exists()
    assert session.clip_path.stat().st_size > 0

    cap = cv2.VideoCapture(str(session.clip_path))
    assert cap.isOpened()
    read_count = 0
    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        read_count += 1
        assert frame.shape == (480, 640, 3)
    cap.release()
    assert read_count == len(session.frames)


def test_capture_session_extend_fn_respects_max_s(tmp_path: Path) -> None:
    cam = SimulatedCameraSource()
    recorder = RingBufferRecorder(cam, pre_s=1.0, fps=8.0, output_dir=tmp_path)

    with recorder:
        time.sleep(0.5)
        trigger_ts = time.monotonic()
        t0 = time.monotonic()
        # Always request extension; max_s=1.2 must cap capture duration.
        session = recorder.capture_session(
            "door",
            trigger_ts,
            post_s=0.4,
            max_s=1.2,
            extend_fn=lambda: True,
        )
        elapsed = time.monotonic() - t0

    assert elapsed >= 1.15
    assert elapsed < 2.2
    assert session.clip_path.exists()
    assert session.clip_path.stat().st_size > 0
