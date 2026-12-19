"""Measure standby ring-buffer CPU% & RSS vs an always-on 5 FPS PersonDetector baseline."""

from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil

REPO_ROOT = Path(__file__).resolve().parent.parent
EDGE_ROOT = REPO_ROOT / "edge"
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.buffer import RingBufferRecorder  # noqa: E402
from sentra.hw.camera import SimulatedCameraSource  # noqa: E402
from sentra.vision.detector import PersonDetector  # noqa: E402


def _measure_standby(duration_s: float) -> dict[str, Any]:
    out_dir = Path(tempfile.mkdtemp(prefix="sentra_idle_"))
    cam = SimulatedCameraSource()
    rec = RingBufferRecorder(cam, pre_s=5.0, fps=8.0, output_dir=out_dir)
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)
    cpu_samples: list[float] = []
    rss_samples: list[float] = []

    with rec:
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            time.sleep(1.0)
            cpu_samples.append(float(proc.cpu_percent(interval=None)))
            rss_samples.append(float(proc.memory_info().rss) / (1024.0 * 1024.0))
    cam.close()

    return {
        "duration_s": duration_s,
        "samples": len(cpu_samples),
        "cpu_pct_mean": round(statistics.mean(cpu_samples), 2),
        "cpu_pct_max": round(max(cpu_samples), 2),
        "rss_mb_mean": round(statistics.mean(rss_samples), 2),
        "rss_mb_max": round(max(rss_samples), 2),
    }


def _measure_always_on(
    duration_s: float,
    *,
    fps: float = 5.0,
    model_path: Path | None = None,
    input_size: int = 320,
) -> dict[str, Any]:
    model = model_path or (EDGE_ROOT / "models" / "yolov8n.onnx")
    detector = PersonDetector(model, input_size=input_size)
    cam = SimulatedCameraSource()

    # Warm up once before timing.
    _, warm_jpg = cam.read_jpeg()
    detector.detect_jpeg(warm_jpg)

    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)
    cpu_samples: list[float] = []
    rss_samples: list[float] = []
    frames_inferred = 0

    period = 1.0 / fps
    start = time.monotonic()
    next_frame = start
    next_sample = start + 1.0
    deadline = start + duration_s

    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_frame:
            _, jpg = cam.read_jpeg()
            detector.detect_jpeg(jpg)
            frames_inferred += 1
            next_frame += period
            if next_frame < time.monotonic():
                next_frame = time.monotonic()
        if time.monotonic() >= next_sample:
            cpu_samples.append(float(proc.cpu_percent(interval=None)))
            rss_samples.append(float(proc.memory_info().rss) / (1024.0 * 1024.0))
            next_sample += 1.0
        sleep_for = min(next_frame, next_sample, deadline) - time.monotonic()
        if sleep_for > 0:
            time.sleep(sleep_for)

    cam.close()
    return {
        "duration_s": duration_s,
        "target_fps": fps,
        "frames_inferred": frames_inferred,
        "samples": len(cpu_samples),
        "cpu_pct_mean": round(statistics.mean(cpu_samples), 2) if cpu_samples else 0.0,
        "cpu_pct_max": round(max(cpu_samples), 2) if cpu_samples else 0.0,
        "rss_mb_mean": round(statistics.mean(rss_samples), 2) if rss_samples else 0.0,
        "rss_mb_max": round(max(rss_samples), 2) if rss_samples else 0.0,
    }


def benchmark_idle_vs_always_on(
    *,
    duration_s: float = 15.0,
    always_on_fps: float = 5.0,
    input_size: int = 320,
) -> dict[str, Any]:
    """Run both standby and always-on benchmarks and return structured results."""
    standby = _measure_standby(duration_s)
    always_on = _measure_always_on(duration_s, fps=always_on_fps, input_size=input_size)
    return {"standby": standby, "always_on_5fps": always_on}


def main() -> None:
    print(json.dumps(benchmark_idle_vs_always_on(), indent=2))


if __name__ == "__main__":
    main()
