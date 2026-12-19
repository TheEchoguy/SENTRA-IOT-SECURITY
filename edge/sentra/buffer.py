"""Thread-safe rolling JPEG ring buffer, session MP4 recorder, and idle resource sampler."""

from __future__ import annotations

import os
import statistics
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import psutil

from sentra.hw.camera import DEFAULT_CAPTURE_FPS, CameraSource


@dataclass
class Session:
    """Captured entryway event session with pre-roll + post-roll frames and MP4 clip."""

    frames: list[tuple[float, bytes]]
    trigger_source: str
    trigger_ts: float
    clip_path: Path
    duration_s: float
    measured_fps: float
    raw_bytes_equiv: int


class RingBufferRecorder:
    """Continuously buffers timestamped JPEGs at standby FPS and records trigger sessions."""

    def __init__(
        self,
        camera: CameraSource,
        *,
        pre_s: float = 5.0,
        fps: float = DEFAULT_CAPTURE_FPS,
        output_dir: str | Path | None = None,
    ) -> None:
        if fps <= 0:
            raise ValueError("fps must be positive")
        if pre_s < 0:
            raise ValueError("pre_s must be non-negative")

        self.camera = camera
        self.pre_s = float(pre_s)
        self.fps = float(fps)
        self._maxlen = max(1, int(round(self.pre_s * self.fps)))
        self._output_dir = Path(output_dir) if output_dir is not None else None

        self._buffer: deque[tuple[float, bytes]] = deque(maxlen=self._maxlen)
        self._latest_seq = 0
        self._cond = threading.Condition()

        self._stop_event = threading.Event()
        self._in_session = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._stats_thread: threading.Thread | None = None

        self._stats_lock = threading.Lock()
        self._cpu_samples: list[float] = []
        self._rss_samples_mb: list[float] = []

    def start(self) -> None:
        """Start background frame capture and idle resource sampling threads."""
        if self._capture_thread is not None and self._capture_thread.is_alive():
            return
        self._stop_event.clear()
        self._capture_thread = threading.Thread(
            target=self._capture_loop, name="sentra-capture", daemon=True
        )
        self._stats_thread = threading.Thread(
            target=self._idle_stats_loop, name="sentra-idle-stats", daemon=True
        )
        self._capture_thread.start()
        self._stats_thread.start()

    def stop(self) -> None:
        """Stop background capture and sampling threads cleanly."""
        self._stop_event.set()
        with self._cond:
            self._cond.notify_all()
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=5.0)
        if self._stats_thread is not None:
            self._stats_thread.join(timeout=5.0)

    def __enter__(self) -> RingBufferRecorder:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def buffered_count(self) -> int:
        """Return the current number of frames stored in the ring buffer."""
        with self._cond:
            return len(self._buffer)

    def _capture_loop(self) -> None:
        period = 1.0 / self.fps
        next_tick = time.monotonic()
        while not self._stop_event.is_set():
            ts, jpeg = self.camera.read_jpeg()
            with self._cond:
                self._buffer.append((ts, jpeg))
                self._latest_seq += 1
                self._cond.notify_all()

            next_tick += period
            delay = next_tick - time.monotonic()
            if delay > 0:
                self._stop_event.wait(delay)
            else:
                next_tick = time.monotonic()

    def _idle_stats_loop(self) -> None:
        proc = psutil.Process(os.getpid())
        # Prime psutil's non-blocking CPU percentage counter.
        proc.cpu_percent(interval=None)
        while not self._stop_event.wait(1.0):
            if self._in_session.is_set():
                continue
            cpu = float(proc.cpu_percent(interval=None))
            rss_mb = float(proc.memory_info().rss) / (1024.0 * 1024.0)
            with self._stats_lock:
                self._cpu_samples.append(cpu)
                self._rss_samples_mb.append(rss_mb)

    def get_idle_stats(self) -> dict[str, Any]:
        """Return summary statistics of process CPU% and RSS (MB) collected while idle."""
        proc = psutil.Process(os.getpid())
        current_rss_mb = float(proc.memory_info().rss) / (1024.0 * 1024.0)
        with self._stats_lock:
            cpu_samples = list(self._cpu_samples)
            rss_samples = list(self._rss_samples_mb)
        with self._cond:
            buffered = len(self._buffer)

        if not cpu_samples:
            return {
                "samples": 0,
                "cpu_percent_mean": 0.0,
                "cpu_percent_max": 0.0,
                "rss_mb_mean": current_rss_mb,
                "rss_mb_max": current_rss_mb,
                "rss_mb_last": current_rss_mb,
                "buffered_frames": buffered,
            }

        return {
            "samples": len(cpu_samples),
            "cpu_percent_mean": float(statistics.mean(cpu_samples)),
            "cpu_percent_max": float(max(cpu_samples)),
            "rss_mb_mean": float(statistics.mean(rss_samples)),
            "rss_mb_max": float(max(rss_samples)),
            "rss_mb_last": float(rss_samples[-1]),
            "buffered_frames": buffered,
        }

    def _write_mp4(
        self, frames: list[tuple[float, bytes]], target_fps: float, trigger_source: str
    ) -> tuple[Path, int]:
        if not frames:
            raise RuntimeError("Cannot write MP4 from an empty frame list")

        if self._output_dir is not None:
            self._output_dir.mkdir(parents=True, exist_ok=True)
            out_dir = self._output_dir
        else:
            out_dir = Path(tempfile.mkdtemp(prefix="sentra_session_"))

        safe_src = trigger_source.replace("+", "_")
        clip_path = out_dir / f"session_{safe_src}_{int(time.time() * 1000)}.mp4"

        first_img = cv2.imdecode(np.frombuffer(frames[0][1], dtype=np.uint8), cv2.IMREAD_COLOR)
        if first_img is None:
            raise RuntimeError("Failed to decode first JPEG frame")
        height, width = first_img.shape[:2]

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(clip_path), fourcc, max(1.0, float(target_fps)), (width, height))
        if not writer.isOpened():
            raise RuntimeError(f"Failed to open VideoWriter for {clip_path}")

        try:
            writer.write(first_img)
            for _, jpeg in frames[1:]:
                img = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    continue
                if img.shape[1] != width or img.shape[0] != height:
                    img = cv2.resize(img, (width, height))
                writer.write(img)
        finally:
            writer.release()

        raw_bytes_equiv = width * height * 3 * len(frames)
        return clip_path, raw_bytes_equiv

    def capture_session(
        self,
        trigger_source: str,
        trigger_ts: float,
        post_s: float = 15.0,
        max_s: float = 60.0,
        extend_fn: Callable[[], bool] | None = None,
    ) -> Session:
        """Freeze pre-roll frames, record post-roll, write MP4, and return a ``Session``."""
        if self._capture_thread is None or not self._capture_thread.is_alive():
            raise RuntimeError("RingBufferRecorder must be started before capture_session")

        self._in_session.set()
        try:
            with self._cond:
                pre_frames = list(self._buffer)
                last_seen_seq = self._latest_seq

            post_frames: list[tuple[float, bytes]] = []
            start_mono = time.monotonic()

            while not self._stop_event.is_set():
                elapsed = time.monotonic() - start_mono
                if elapsed >= max_s:
                    break
                if elapsed >= post_s:
                    if extend_fn is None or not extend_fn():
                        break

                remaining = max(0.01, min(0.2, max_s - elapsed))
                with self._cond:
                    prev_seq = self._latest_seq
                    if prev_seq == last_seen_seq:
                        self._cond.wait(timeout=remaining)
                    if self._latest_seq > last_seen_seq and self._buffer:
                        delta = min(self._latest_seq - last_seen_seq, len(self._buffer))
                        buf_list = list(self._buffer)
                        post_frames.extend(buf_list[-delta:])
                        last_seen_seq = self._latest_seq

            all_frames = pre_frames + post_frames
            if len(all_frames) >= 2:
                duration_s = max(0.0, all_frames[-1][0] - all_frames[0][0])
                measured_fps = (len(all_frames) - 1) / duration_s if duration_s > 0 else self.fps
            else:
                duration_s = 0.0
                measured_fps = self.fps

            clip_path, raw_bytes_equiv = self._write_mp4(all_frames, measured_fps, trigger_source)
            return Session(
                frames=all_frames,
                trigger_source=trigger_source,
                trigger_ts=trigger_ts,
                clip_path=clip_path,
                duration_s=duration_s,
                measured_fps=measured_fps,
                raw_bytes_equiv=raw_bytes_equiv,
            )
        finally:
            self._in_session.clear()
