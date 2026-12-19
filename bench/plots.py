"""Render high-DPI (300 DPI) KPI figures into docs/figs/ from docs/kpi_results.json."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_PATH = REPO_ROOT / "docs" / "kpi_results.json"
FIGS_DIR = REPO_ROOT / "docs" / "figs"

# Single emerald/slate palette matching the SENTRA dashboard.
EMERALD = "#10b981"
SLATE_DARK = "#1e293b"
SLATE_MID = "#475569"
SLATE_LIGHT = "#94a3b8"


def _style_ax(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(SLATE_LIGHT)
    ax.spines["bottom"].set_color(SLATE_LIGHT)
    ax.grid(axis="y", color="#e2e8f0", linewidth=0.8)
    ax.set_axisbelow(True)


def plot_latency_breakdown(data: dict, out_path: Path) -> None:
    stages = ["infer", "mask", "store", "encrypt", "send"]
    means = [data["kpi1_latency_ms"][s]["mean"] for s in stages]
    p95s = [data["kpi1_latency_ms"][s]["p95"] for s in stages]

    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=300)
    x = range(len(stages))
    width = 0.36
    b1 = ax.bar([i - width / 2 for i in x], means, width, label="Mean", color=EMERALD)
    b2 = ax.bar([i + width / 2 for i in x], p95s, width, label="P95", color=SLATE_DARK)

    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 0.5, f"{h:.1f}", ha="center", va="bottom", fontsize=7.5)

    ax.set_xticks(list(x))
    ax.set_xticklabels(stages, fontsize=10)
    ax.set_ylabel("Latency (ms)", fontsize=10)
    ax.set_title("SENTRA Edge Pipeline Latency Breakdown (20 runs, simulated laptop)", fontsize=11, fontweight="bold")
    ax.legend(frameon=False)
    _style_ax(ax)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def plot_bandwidth_comparison(data: dict, out_path: Path) -> None:
    bw = data["bonus_kpi4_bandwidth"]
    labels = ["SENTRA Encrypted\nEnvelope", "1080p 2 Mbps\nStream (20s)*", "Raw 640×480 BGR\nClip Equiv (20s)"]
    sizes_kb = [
        bw["mean_envelope_bytes"] / 1024.0,
        bw["continuous_1080p_2mbps_20s_bytes"] / 1024.0,
        bw["raw_20s_clip_equiv_bytes"] / 1024.0,
    ]
    colors = [EMERALD, SLATE_MID, SLATE_DARK]

    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=300)
    bars = ax.bar(labels, sizes_kb, color=colors, width=0.52)
    ax.set_yscale("log")
    for bar, kb in zip(bars, sizes_kb):
        text = f"{kb:.1f} KB" if kb < 1024 else f"{kb / 1024.0:.1f} MB"
        ax.text(bar.get_x() + bar.get_width() / 2, kb * 1.25, text, ha="center", va="bottom", fontsize=9, fontweight="bold")

    ax.set_ylabel("Payload Size (KB, log scale)", fontsize=10)
    ax.set_title("Bandwidth Comparison per 20s Event (*stream assumption: 2 Mbps)", fontsize=11, fontweight="bold")
    _style_ax(ax)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def plot_idle_vs_always_on(data: dict, out_path: Path) -> None:
    idle = data["bonus_kpi5_idle_cost"]
    standby = idle["standby"]
    always_on = idle["always_on_5fps"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.0, 4.0), dpi=300)
    modes = ["Standby\nRing Buffer", "Always-On\n5 FPS Detector"]

    cpu_vals = [standby["cpu_pct_mean"], always_on["cpu_pct_mean"]]
    bars1 = ax1.bar(modes, cpu_vals, color=[EMERALD, SLATE_DARK], width=0.5)
    for b, v in zip(bars1, cpu_vals):
        ax1.text(b.get_x() + b.get_width() / 2, v + 0.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax1.set_ylabel("Mean CPU (%)", fontsize=10)
    ax1.set_title("CPU Usage (15s window)", fontsize=10.5, fontweight="bold")
    _style_ax(ax1)

    ram_vals = [standby["rss_mb_mean"], always_on["rss_mb_mean"]]
    bars2 = ax2.bar(modes, ram_vals, color=[EMERALD, SLATE_DARK], width=0.5)
    for b, v in zip(bars2, ram_vals):
        ax2.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f} MB", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax2.set_ylabel("Mean RSS (MB)", fontsize=10)
    ax2.set_title("Memory Footprint (15s window)", fontsize=10.5, fontweight="bold")
    _style_ax(ax2)

    fig.suptitle("SENTRA Standby vs Always-On 5 FPS Baseline", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def main() -> None:
    data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    FIGS_DIR.mkdir(parents=True, exist_ok=True)

    p1 = FIGS_DIR / "latency_breakdown.png"
    p2 = FIGS_DIR / "bandwidth_comparison.png"
    p3 = FIGS_DIR / "idle_vs_always_on.png"
    plot_latency_breakdown(data, p1)
    plot_bandwidth_comparison(data, p2)
    plot_idle_vs_always_on(data, p3)
    print(f"Generated {p1}")
    print(f"Generated {p2}")
    print(f"Generated {p3}")


if __name__ == "__main__":
    main()
