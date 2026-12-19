"""Monitored-zone polygon loading and bottom-centre point-in-polygon checks."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

Point = tuple[float, float]
Polygon = list[Point]


@dataclass(frozen=True)
class Zone:
    """Named monitored region defined in normalised [0..1, 0..1] coordinates."""

    name: str
    polygon: Polygon


def load_zones(config_path: str | Path) -> list[Zone]:
    """Load monitored-zone polygons from a YAML configuration file."""
    path = Path(config_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_zones = data.get("zones") or []
    zones: list[Zone] = []
    for entry in raw_zones:
        name = str(entry.get("name", "zone"))
        pts = [(float(p[0]), float(p[1])) for p in entry.get("polygon", [])]
        if len(pts) >= 3:
            zones.append(Zone(name=name, polygon=pts))
    return zones


def point_in_polygon(point: Point, polygon: Sequence[Point]) -> bool:
    """Return True if ``point`` lies inside ``polygon`` using ray casting."""
    if len(polygon) < 3:
        return False

    x, y = float(point[0]), float(point[1])
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) if (yj - yi) != 0 else 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def bbox_bottom_center(bbox: Sequence[float]) -> Point:
    """Return pixel-space bottom-centre point ``((x1 + x2)/2, y2)`` of a bbox."""
    x1, _y1, x2, y2 = bbox[:4]
    return ((float(x1) + float(x2)) / 2.0, float(y2))


def bbox_in_zone(
    bbox: Sequence[float],
    frame_width: int,
    frame_height: int,
    polygon: Sequence[Point],
) -> bool:
    """Check whether a detection bbox bottom-centre lies inside a normalised polygon."""
    if frame_width <= 0 or frame_height <= 0:
        return False
    bx, by = bbox_bottom_center(bbox)
    norm_point = (bx / float(frame_width), by / float(frame_height))
    return point_in_polygon(norm_point, polygon)


def bbox_in_any_zone(
    bbox: Sequence[float],
    frame_width: int,
    frame_height: int,
    zones: Sequence[Zone | Sequence[Point]],
) -> bool:
    """Return True if the bbox bottom-centre lies inside any configured zone."""
    for zone in zones:
        poly = zone.polygon if isinstance(zone, Zone) else zone
        if bbox_in_zone(bbox, frame_width, frame_height, poly):
            return True
    return False
