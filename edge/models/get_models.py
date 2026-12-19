"""Download (or optionally export) YOLOv8n ONNX models into edge/models/.

By default this script downloads a dynamic-axes ``yolov8n.onnx`` model so
``PersonDetector`` can run at 320x320, 416x416, or 640x640 without requiring
``ultralytics`` or PyTorch in the edge runtime environment.

Usage:
    python edge/models/get_models.py
    python edge/models/get_models.py --export-static 320 416
"""

from __future__ import annotations

import argparse
import shutil
import urllib.request
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent
DYNAMIC_MODEL_URLS = [
    "https://huggingface.co/unileon-robotics/YOLO8-ONNX/resolve/main/dynamic/yolov8n.onnx",
    "https://huggingface.co/SpotLab/YOLOv8Detection/resolve/3005c6751fb19cdeb6b10c066185908faf66a097/yolov8n.onnx",
]

AUX_MODELS = {
    "face_detection_yunet_2023mar.onnx": (
        "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx"
    ),
    "version-RFB-320.onnx": (
        "https://raw.githubusercontent.com/Linzaer/Ultra-Light-Fast-Generic-Face-Detector-1MB/master/models/onnx/version-RFB-320.onnx"
    ),
}


def download_file(url: str, dest: Path) -> None:
    """Stream-download a file to ``dest`` atomically."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    req = urllib.request.Request(url, headers={"User-Agent": "sentra-get-models/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        shutil.copyfileobj(resp, out)
    tmp.replace(dest)


def ensure_dynamic_model(out_path: Path, force: bool = False) -> Path:
    """Ensure ``yolov8n.onnx`` exists locally."""
    if out_path.exists() and out_path.stat().st_size > 1_000_000 and not force:
        print(f"Model already present: {out_path} ({out_path.stat().st_size:,} bytes)")
        return out_path

    last_err: Exception | None = None
    for url in DYNAMIC_MODEL_URLS:
        try:
            print(f"Downloading {url} -> {out_path}")
            download_file(url, out_path)
            size = out_path.stat().st_size
            print(f"Downloaded {out_path} ({size:,} bytes)")
            return out_path
        except Exception as exc:  # pragma: no cover - network fallback
            last_err = exc
            print(f"Failed from {url}: {exc}")

    raise RuntimeError(f"Could not download yolov8n.onnx from any source: {last_err}")


def export_static_variants(sizes: list[int]) -> None:
    """Optionally export static-shape ``yolov8n_<size>.onnx`` files using ultralytics."""
    try:
        from ultralytics import YOLO  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Static export requires 'ultralytics' installed in the export environment. "
            "Install it separately (never needed at runtime)."
        ) from exc

    model = YOLO("yolov8n.pt")
    for sz in sizes:
        exported = Path(model.export(format="onnx", imgsz=sz, simplify=True))
        target = MODELS_DIR / f"yolov8n_{sz}.onnx"
        shutil.move(str(exported), str(target))
        print(f"Exported static model: {target} ({target.stat().st_size:,} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch or export YOLOv8n ONNX models for SENTRA.")
    parser.add_argument(
        "--out",
        type=Path,
        default=MODELS_DIR / "yolov8n.onnx",
        help="Output path for the dynamic YOLOv8n ONNX model.",
    )
    parser.add_argument("--force", action="store_true", help="Re-download even if present.")
    parser.add_argument(
        "--export-static",
        type=int,
        nargs="+",
        metavar="SIZE",
        help="Optionally export static yolov8n_<SIZE>.onnx variants via ultralytics.",
    )
    args = parser.parse_args()

    ensure_dynamic_model(args.out, force=args.force)
    for name, url in AUX_MODELS.items():
        aux_path = MODELS_DIR / name
        if aux_path.exists() and aux_path.stat().st_size > 50_000 and not args.force:
            print(f"Model already present: {aux_path} ({aux_path.stat().st_size:,} bytes)")
        else:
            print(f"Downloading {url} -> {aux_path}")
            download_file(url, aux_path)
            print(f"Downloaded {aux_path} ({aux_path.stat().st_size:,} bytes)")
    if args.export_static:
        export_static_variants(args.export_static)


if __name__ == "__main__":
    main()
