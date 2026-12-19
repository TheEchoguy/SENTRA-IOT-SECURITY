"""Structured JSON logging and per-stage latency helpers for SENTRA."""

from __future__ import annotations

import json
import sys
import time
from typing import Any, TextIO


class JsonStageLogger:
    """Emits one compact JSON line per pipeline stage or FSM state transition."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self.records: list[dict[str, Any]] = []

    def log(
        self,
        stage: str,
        *,
        duration_ms: float = 0.0,
        event_id: str | None = None,
        state: str = "IDLE",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "stage": stage,
            "duration_ms": round(max(0.0, float(duration_ms)), 3),
            "event_id": event_id,
            "state": state,
        }
        if extra:
            record.update(extra)
        self.records.append(record)
        self._stream.write(json.dumps(record, separators=(",", ":")) + "\n")
        self._stream.flush()
        return record


def compute_timings_ms(
    *,
    trigger_mono: float,
    freeze_mono: float,
    infer_start_mono: float,
    infer_ms: float,
    mask_ms: float,
    store_ms: float,
    encrypt_ms: float,
    send_ms: float,
    done_mono: float,
) -> dict[str, float]:
    """Compute ``timings_ms`` strictly matching ``contracts/payload.schema.json``.

    - ``processing_total``: session frozen -> send/enqueue complete (ms).
    - ``time_to_alert``: trigger -> send/enqueue complete (ms).
    """
    freeze_to_infer = max(0.0, (infer_start_mono - freeze_mono) * 1000.0)
    processing_total = max(0.0, (done_mono - freeze_mono) * 1000.0)
    time_to_alert = max(0.0, (done_mono - trigger_mono) * 1000.0)

    return {
        "freeze_to_infer": round(freeze_to_infer, 3),
        "infer": round(max(0.0, float(infer_ms)), 3),
        "mask": round(max(0.0, float(mask_ms)), 3),
        "store": round(max(0.0, float(store_ms)), 3),
        "encrypt": round(max(0.0, float(encrypt_ms)), 3),
        "send": round(max(0.0, float(send_ms)), 3),
        "processing_total": round(processing_total, 3),
        "time_to_alert": round(time_to_alert, 3),
    }
