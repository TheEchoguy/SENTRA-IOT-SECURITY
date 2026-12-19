"""Ensure edge package root is importable when running pytest from repo root."""

import sys
from pathlib import Path

EDGE_ROOT = Path(__file__).resolve().parent.parent
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))
