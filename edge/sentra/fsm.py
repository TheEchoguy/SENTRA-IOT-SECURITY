"""Threaded finite state machine orchestrating SENTRA's edge security pipeline."""

from __future__ import annotations

import base64
import enum
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sentra.buffer import RingBufferRecorder, Session
from sentra.crypto import encrypt_payload
from sentra.fusion import SensorFusion, TriggerEvent
from sentra.hw.gpio import SensorInterface
from sentra.metrics import JsonStageLogger, compute_timings_ms
from sentra.privacy import build_masked_snapshot
from sentra.transport import EdgeTransport
from sentra.vault import EventVault
from sentra.vision.rules import evaluate_rules


class EdgeState(str, enum.Enum):
    IDLE = "IDLE"
    CAPTURING = "CAPTURING"
    ANALYZING = "ANALYZING"
    PROCESSING = "PROCESSING"
    SENDING = "SENDING"
    COOLDOWN = "COOLDOWN"


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class EdgeFSM:
    """Synchronous, thread-safe edge pipeline FSM (no asyncio).

    State transitions:
        ``IDLE -> CAPTURING -> ANALYZING -> PROCESSING -> SENDING -> COOLDOWN -> IDLE``
    """

    def __init__(
        self,
        *,
        device_id: str,
        sensors: SensorInterface,
        fusion: SensorFusion,
        recorder: RingBufferRecorder,
        detector: Any,
        vault: EventVault,
        transport: EdgeTransport,
        enc_key: bytes,
        zones: list[Any] | None = None,
        static_masks: list[Any] | None = None,
        privacy_mode: str = "person_box",
        max_width: int = 480,
        jpeg_quality: int = 70,
        infer_fps: float = 3.0,
        post_s: float = 15.0,
        max_s: float = 60.0,
        loiter_s: float = 20.0,
        night_start: str = "22:00",
        night_end: str = "05:00",
        cooldown_s: float = 0.0,
        fake_time: str | None = None,
        logger: JsonStageLogger | None = None,
    ) -> None:
        self.device_id = device_id
        self.sensors = sensors
        self.fusion = fusion
        self.recorder = recorder
        self.detector = detector
        self.vault = vault
        self.transport = transport
        self.enc_key = enc_key

        self.zones = list(zones or [])
        self.static_masks = list(static_masks or [])
        self.privacy_mode = privacy_mode
        self.max_width = max_width
        self.jpeg_quality = jpeg_quality
        self.infer_fps = infer_fps
        self.post_s = float(post_s)
        self.max_s = float(max_s)
        self.loiter_s = float(loiter_s)
        self.night_start = night_start
        self.night_end = night_end
        self.cooldown_s = float(cooldown_s)
        self.fake_time = fake_time
        self.logger = logger if logger is not None else JsonStageLogger()

        self._state = EdgeState.IDLE
        self._lock = threading.Lock()
        self.last_envelope: dict[str, Any] | None = None
        self.emitted_count = 0

    @property
    def state(self) -> EdgeState:
        with self._lock:
            return self._state

    def _set_state(self, new_state: EdgeState, *, event_id: str | None = None) -> None:
        with self._lock:
            self._state = new_state
        self.logger.log("state_change", event_id=event_id, state=new_state.value)

    def poll_sensors_once(self) -> TriggerEvent | None:
        """Read current sensors and feed them into ``SensorFusion``."""
        return self.fusion.update(
            pir=self.sensors.read_pir(),
            radar=self.sensors.read_radar(),
            door_open=self.sensors.read_door_open(),
            distance_cm=self.sensors.read_distance_cm(),
        )

    def process_trigger(
        self,
        trigger: TriggerEvent,
        *,
        ultrasonic_drop_override: bool = False,
        session_override: Session | None = None,
    ) -> dict[str, Any] | None:
        """Execute one full triggered session through capture -> analyze -> mask -> vault -> send."""
        event_id = str(uuid.uuid4())
        trigger_mono = float(trigger.timestamp)
        temp_clip_path: Path | None = None

        try:
            # 1. CAPTURING
            self._set_state(EdgeState.CAPTURING, event_id=event_id)
            cap_t0 = time.perf_counter()
            if session_override is not None:
                session = session_override
            else:
                session = self.recorder.capture_session(
                    trigger.source,
                    trigger_mono,
                    post_s=self.post_s,
                    max_s=self.max_s,
                )
            temp_clip_path = session.clip_path
            freeze_mono = time.monotonic()
            self.logger.log(
                "capture_session",
                duration_ms=(time.perf_counter() - cap_t0) * 1000.0,
                event_id=event_id,
                state=self.state.value,
                extra={"trigger_source": trigger.source, "frames": len(session.frames)},
            )

            # 2. ANALYZING
            self._set_state(EdgeState.ANALYZING, event_id=event_id)
            infer_start_mono = time.monotonic()
            infer_t0 = time.perf_counter()
            frame_detections = self.detector.detect_session(session.frames, infer_fps=self.infer_fps)
            infer_ms = (time.perf_counter() - infer_t0) * 1000.0
            self.logger.log(
                "infer",
                duration_ms=infer_ms,
                event_id=event_id,
                state=self.state.value,
                extra={"sampled_frames": len(frame_detections)},
            )

            eval_time = self.fake_time if self.fake_time is not None else datetime.now().time()
            rule_cfg = {
                "zones": self.zones,
                "loiter_s": self.loiter_s,
                "night_start": self.night_start,
                "night_end": self.night_end,
                "ultrasonic_drop": ultrasonic_drop_override or (trigger.source == "ultrasonic"),
            }
            rule_match = evaluate_rules(frame_detections, trigger.source, eval_time, rule_cfg)
            if rule_match is None:
                session.clip_path.unlink(missing_ok=True)
                temp_clip_path = None
                self.logger.log(
                    "discard",
                    event_id=event_id,
                    state=self.state.value,
                    extra={"reason": "no_rule_match"},
                )
                self._enter_cooldown(event_id=event_id)
                return None

            # 3. PROCESSING (mask + vault)
            self._set_state(EdgeState.PROCESSING, event_id=event_id)
            mask_t0 = time.perf_counter()
            snap_bytes, masked_meta = build_masked_snapshot(
                session.frames,
                frame_detections,
                static_masks=self.static_masks,
                mode=self.privacy_mode,
                category=rule_match.category,
                ultrasonic_ts=trigger_mono if rule_match.category == "package_delivery" else None,
                max_width=self.max_width,
                jpeg_quality=self.jpeg_quality,
            )
            mask_ms = (time.perf_counter() - mask_t0) * 1000.0
            self.logger.log(
                "mask",
                duration_ms=mask_ms,
                event_id=event_id,
                state=self.state.value,
                extra={
                    "mode": masked_meta["mode"],
                    "persons": masked_meta["persons"],
                    "snapshot_withheld": masked_meta["snapshot_withheld"],
                },
            )

            created_at = _iso_utc_now()
            store_t0 = time.perf_counter()
            vault_entry = self.vault.append_event(
                event_id=event_id,
                device_id=self.device_id,
                created_at=created_at,
                category=rule_match.category,
                plaintext_clip_path=session.clip_path,
                secure_delete_source=True,
            )
            temp_clip_path = None
            store_ms = (time.perf_counter() - store_t0) * 1000.0
            self.logger.log(
                "store",
                duration_ms=store_ms,
                event_id=event_id,
                state=self.state.value,
                extra={"seq": vault_entry.seq, "clip_bytes": vault_entry.clip_bytes},
            )

            # 4. SENDING (encrypt + enqueue + attempt send)
            self._set_state(EdgeState.SENDING, event_id=event_id)
            enc_t0 = time.perf_counter()
            flat_dets = [
                det
                for frame in frame_detections
                for det in (frame.get("detections") or [])
            ]
            payload: dict[str, Any] = {
                "category": rule_match.category,
                "confidence": rule_match.confidence,
                "trigger_source": trigger.source,
                "rule_detail": rule_match.rule_detail,
                "detections": flat_dets[:50],
                "masked": {
                    "mode": masked_meta["mode"],
                    "persons": masked_meta["persons"],
                    "faces_found": masked_meta["faces_found"],
                },
                "snapshot_jpeg_b64": (
                    base64.b64encode(snap_bytes).decode("ascii") if snap_bytes is not None else None
                ),
                "snapshot_withheld": bool(masked_meta["snapshot_withheld"]),
                "clip": {
                    "sha256": vault_entry.clip_sha256,
                    "stored_bytes": vault_entry.clip_bytes,
                    "seconds": round(float(session.duration_s), 3),
                    "raw_bytes_equiv": int(session.raw_bytes_equiv),
                },
                "chain": {
                    "seq": vault_entry.seq,
                    "row_hash": vault_entry.row_hash,
                },
                "timings_ms": compute_timings_ms(
                    trigger_mono=trigger_mono,
                    freeze_mono=freeze_mono,
                    infer_start_mono=infer_start_mono,
                    infer_ms=infer_ms,
                    mask_ms=mask_ms,
                    store_ms=store_ms,
                    encrypt_ms=0.0,
                    send_ms=0.0,
                    done_mono=time.monotonic(),
                ),
            }
            envelope = encrypt_payload(
                self.enc_key,
                payload,
                event_id=event_id,
                device_id=self.device_id,
                created_at=created_at,
                seq=vault_entry.seq,
            )
            encrypt_ms = (time.perf_counter() - enc_t0) * 1000.0
            self.logger.log(
                "encrypt",
                duration_ms=encrypt_ms,
                event_id=event_id,
                state=self.state.value,
            )

            send_t0 = time.perf_counter()
            self.transport.enqueue_envelope(envelope)
            sent_n, _ = self.transport.drain_outbox_once()
            self.transport.drain_anchors_once()
            send_ms = (time.perf_counter() - send_t0) * 1000.0
            done_mono = time.monotonic()

            final_timings = compute_timings_ms(
                trigger_mono=trigger_mono,
                freeze_mono=freeze_mono,
                infer_start_mono=infer_start_mono,
                infer_ms=infer_ms,
                mask_ms=mask_ms,
                store_ms=store_ms,
                encrypt_ms=encrypt_ms,
                send_ms=send_ms,
                done_mono=done_mono,
            )
            self.logger.log(
                "send",
                duration_ms=send_ms,
                event_id=event_id,
                state=self.state.value,
                extra={"sent": sent_n, "timings_ms": final_timings},
            )

            self.last_envelope = envelope
            self.emitted_count += 1
            self._enter_cooldown(event_id=event_id)
            return envelope
        except Exception as exc:
            if temp_clip_path is not None:
                temp_clip_path.unlink(missing_ok=True)
            self.logger.log(
                "error",
                event_id=event_id,
                state=self.state.value,
                extra={"error": type(exc).__name__, "detail": str(exc)[:200]},
            )
            return None
        finally:
            if self.state != EdgeState.IDLE:
                self._set_state(EdgeState.IDLE, event_id=event_id)

    def _enter_cooldown(self, *, event_id: str | None = None) -> None:
        self._set_state(EdgeState.COOLDOWN, event_id=event_id)
        if self.cooldown_s > 0:
            time.sleep(self.cooldown_s)
        self._set_state(EdgeState.IDLE, event_id=event_id)
