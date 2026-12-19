"""Camera capture abstractions supporting Pi camera, webcam, video files, and simulation."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import cv2
import numpy as np

DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
DEFAULT_CAPTURE_FPS = 8
DEFAULT_JPEG_QUALITY = 80


def _encode_jpeg(frame: np.ndarray, quality: int = DEFAULT_JPEG_QUALITY) -> bytes:
    """Encode a BGR numpy image to JPEG bytes."""
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError("Failed to encode frame as JPEG")
    return buf.tobytes()


def _ensure_size(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    """Resize a frame only when its dimensions differ from the target size."""
    h, w = frame.shape[:2]
    if w == width and h == height:
        return frame
    return cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)


class CameraSource(ABC):
    """Abstract camera source yielding timestamped JPEG frames."""

    @abstractmethod
    def read_jpeg(self) -> tuple[float, bytes]:
        """Capture one frame and return ``(monotonic_ts, jpeg_bytes)``."""

    @abstractmethod
    def close(self) -> None:
        """Release underlying camera resources."""


class PiCameraSource(CameraSource):
    """Raspberry Pi camera source backed by lazy-imported ``picamera2``."""

    def __init__(
        self,
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        fps: int = DEFAULT_CAPTURE_FPS,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        from picamera2 import Picamera2

        self.width = width
        self.height = height
        self.fps = fps
        self.jpeg_quality = jpeg_quality
        self._cam: Any = Picamera2()
        config = self._cam.create_video_configuration(
            main={"size": (width, height), "format": "RGB888"},
            controls={"FrameRate": fps},
        )
        self._cam.configure(config)
        self._cam.start()

    def read_jpeg(self) -> tuple[float, bytes]:
        frame_rgb = self._cam.capture_array()
        ts = time.monotonic()
        frame_bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
        frame_bgr = _ensure_size(frame_bgr, self.width, self.height)
        return ts, _encode_jpeg(frame_bgr, self.jpeg_quality)

    def close(self) -> None:
        self._cam.stop()
        self._cam.close()


class OpenCVCameraSource(CameraSource):
    """USB webcam source using ``cv2.VideoCapture``."""

    def __init__(
        self,
        device_index: int = 0,
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        fps: int = DEFAULT_CAPTURE_FPS,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self.jpeg_quality = jpeg_quality
        self._cap = cv2.VideoCapture(device_index)
        if not self._cap.isOpened():
            raise RuntimeError(f"Could not open webcam at index {device_index}")
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self._cap.set(cv2.CAP_PROP_FPS, fps)

    def read_jpeg(self) -> tuple[float, bytes]:
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise RuntimeError("Failed to read frame from webcam")
        ts = time.monotonic()
        frame = _ensure_size(frame, self.width, self.height)
        return ts, _encode_jpeg(frame, self.jpeg_quality)

    def close(self) -> None:
        self._cap.release()


class VideoFileCameraSource(CameraSource):
    """Video file source (MP4/AVI) that loops seamlessly at EOF."""

    def __init__(
        self,
        path: str | Path,
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        self.path = Path(path)
        self.width = width
        self.height = height
        self.jpeg_quality = jpeg_quality
        self._cap = cv2.VideoCapture(str(self.path))
        if not self._cap.isOpened():
            raise RuntimeError(f"Could not open video file: {self.path}")

    def read_jpeg(self) -> tuple[float, bytes]:
        ok, frame = self._cap.read()
        if not ok or frame is None:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self._cap.read()
            if not ok or frame is None:
                raise RuntimeError(f"Failed to loop video file: {self.path}")
        ts = time.monotonic()
        frame = _ensure_size(frame, self.width, self.height)
        return ts, _encode_jpeg(frame, self.jpeg_quality)

    def close(self) -> None:
        self._cap.release()


class SimulatedCameraSource(CameraSource):
    """Synthetic 640x480 camera generator with a moving shape and timestamp overlay."""

    def __init__(
        self,
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        self.width = width
        self.height = height
        self.jpeg_quality = jpeg_quality
        self._lock = threading.Lock()
        self._frame_idx = 0

    def read_jpeg(self) -> tuple[float, bytes]:
        with self._lock:
            idx = self._frame_idx
            self._frame_idx += 1

        ts = time.monotonic()
        frame = np.full((self.height, self.width, 3), (28, 34, 44), dtype=np.uint8)

        # Draw subtle doorway reference frame.
        cv2.rectangle(frame, (180, 70), (460, 440), (70, 82, 98), 2)

        # Moving circle representing motion across the entryway.
        cx = 80 + ((idx * 12) % max(1, self.width - 160))
        cy = 240 + int(60 * np.sin(idx * 0.2))
        cv2.circle(frame, (cx, cy), 34, (64, 180, 255), -1)

        # Timestamp and frame index overlay.
        label = f"SENTRA SIM  frame={idx:05d}  t={ts:.3f}s"
        cv2.putText(
            frame,
            label,
            (18, 36),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (235, 240, 248),
            2,
            cv2.LINE_AA,
        )
        return ts, _encode_jpeg(frame, self.jpeg_quality)

    def close(self) -> None:
        return None
