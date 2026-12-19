"""Pure, testable event classification rules for SENTRA."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time as dt_time
from typing import Any

from sentra.vision.zones import Zone, bbox_in_any_zone


@dataclass(frozen=True)
class RuleMatch:
    """Result returned by ``evaluate_rules`` when one or more rules trigger."""

    category: str
    confidence: float
    rule_detail: str
    matched_rules: list[str]


def _parse_hhmm(value: str | dt_time | datetime) -> dt_time:
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, dt_time):
        return value
    parts = value.strip().split(":")
    if len(parts) < 2:
        raise ValueError(f"Expected HH:MM time string, got {value!r}")
    return dt_time(hour=int(parts[0]), minute=int(parts[1]))


def is_night_time(
    current_time: str | dt_time | datetime,
    night_start: str | dt_time = "22:00",
    night_end: str | dt_time = "05:00",
) -> bool:
    """Return True if ``current_time`` falls inside ``[night_start, night_end)``."""
    now_t = _parse_hhmm(current_time)
    start_t = _parse_hhmm(night_start)
    end_t = _parse_hhmm(night_end)

    now_m = now_t.hour * 60 + now_t.minute
    start_m = start_t.hour * 60 + start_t.minute
    end_m = end_t.hour * 60 + end_t.minute

    if start_m <= end_m:
        return start_m <= now_m < end_m
    # Midnight wrap (e.g. 22:00 -> 05:00).
    return now_m >= start_m or now_m < end_m


def _cfg_get(config: Mapping[str, Any], key: str, default: Any) -> Any:
    if key in config:
        return config[key]
    upper = key.upper()
    if upper in config:
        return config[upper]
    return default


def _person_detections(frame: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    dets = frame.get("detections") or []
    return [d for d in dets if d.get("cls") == "person"]


def _best_in_zone_conf(
    frame: Mapping[str, Any],
    zones: Sequence[Zone | Sequence[tuple[float, float]]],
    default_frame_size: tuple[int, int],
) -> float | None:
    persons = _person_detections(frame)
    if not persons:
        return None

    fw, fh = frame.get("frame_size", default_frame_size)
    matching_confs: list[float] = []
    for det in persons:
        if "in_zone" in det:
            in_zone = bool(det["in_zone"])
        elif zones:
            in_zone = bbox_in_any_zone(det["bbox"], int(fw), int(fh), zones)
        else:
            in_zone = True
        if in_zone:
            matching_confs.append(float(det.get("conf", 0.0)))

    return max(matching_confs) if matching_confs else None


def evaluate_rules(
    frame_detections: Sequence[Mapping[str, Any]],
    trigger_source: str,
    current_time: str | dt_time | datetime,
    config: Mapping[str, Any] | None = None,
) -> RuleMatch | None:
    """Evaluate SENTRA classification rules against sampled session detections.

    Priority order when multiple rules match:
        ``package_delivery`` > ``doorstep_loitering`` > ``night_presence``.

    Returns ``None`` if no rule matches (caller discards the session).
    """
    cfg = config or {}
    night_start = _cfg_get(cfg, "night_start", "22:00")
    night_end = _cfg_get(cfg, "night_end", "05:00")
    loiter_s = float(_cfg_get(cfg, "loiter_s", 20.0))
    ultrasonic_drop = bool(_cfg_get(cfg, "ultrasonic_drop", False))
    zones = _cfg_get(cfg, "zones", [])
    default_frame_size = tuple(_cfg_get(cfg, "frame_size", (640, 480)))

    max_person_conf = 0.0
    any_person = False

    # Consecutive-frame tracking for night_presence.
    consec_person = 0
    consec_confs: list[float] = []
    best_night_conf: float | None = None

    # Continuous in-zone duration tracking for doorstep_loitering.
    zone_start_ts: float | None = None
    zone_confs: list[float] = []
    best_loiter_s = 0.0
    best_loiter_conf = 0.0

    for frame in frame_detections:
        ts = float(frame["ts"])
        persons = _person_detections(frame)

        if persons:
            any_person = True
            frame_max_conf = max(float(p.get("conf", 0.0)) for p in persons)
            max_person_conf = max(max_person_conf, frame_max_conf)
            consec_person += 1
            consec_confs.append(frame_max_conf)
            if consec_person >= 2:
                pair_avg = sum(consec_confs[-2:]) / 2.0
                if best_night_conf is None or pair_avg > best_night_conf:
                    best_night_conf = pair_avg
        else:
            consec_person = 0
            consec_confs = []

        zone_conf = _best_in_zone_conf(frame, zones, default_frame_size)
        if zone_conf is not None:
            if zone_start_ts is None:
                zone_start_ts = ts
                zone_confs = [zone_conf]
            else:
                zone_confs.append(zone_conf)
            duration = ts - zone_start_ts
            if duration >= loiter_s and duration >= best_loiter_s:
                best_loiter_s = duration
                best_loiter_conf = sum(zone_confs) / len(zone_confs)
        else:
            zone_start_ts = None
            zone_confs = []

    matched: list[tuple[str, float, str]] = []

    # Rule 1 (highest priority): package_delivery.
    if any_person and (trigger_source == "ultrasonic" or ultrasonic_drop):
        conf = min(0.99, round(0.55 * max_person_conf + 0.45, 4))
        matched.append(("package_delivery", conf, f"package_delivery (trigger={trigger_source})"))

    # Rule 2: doorstep_loitering.
    if best_loiter_s >= loiter_s:
        conf = round(best_loiter_conf, 4)
        matched.append(("doorstep_loitering", conf, f"doorstep_loitering ({best_loiter_s:.1f}s in zone)"))

    # Rule 3: night_presence.
    if is_night_time(current_time, night_start, night_end) and best_night_conf is not None:
        conf = round(best_night_conf, 4)
        matched.append(("night_presence", conf, "night_presence (>=2 consecutive frames)"))

    if not matched:
        return None

    top_category, top_conf, _ = matched[0]
    return RuleMatch(
        category=top_category,
        confidence=top_conf,
        rule_detail="; ".join(item[2] for item in matched),
        matched_rules=[item[0] for item in matched],
    )
