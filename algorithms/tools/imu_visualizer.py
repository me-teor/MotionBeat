#!/usr/bin/env python3
"""MotionBeat IMU Visualizer (C7.4 Task A)

静态可视化工具，使用 Agg 后端保存图片。
如需交互模式 (不传 --output)，请设置 MPLBACKEND 为 GUI 后端。

用法:
    python imu_visualizer.py --imu <imu.csv> [--cues <cues.csv>] [options]
"""

import os
os.environ["MPLBACKEND"] = "Agg"

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np
import pandas as pd

CUE_COLORS = {
    "UP": "#FF6B6B",
    "DOWN": "#4ECDC4",
    "LEFT": "#FFE66D",
    "RIGHT": "#A8E6CF",
}

LABEL_COLORS = {
    "Up": "#E74C3C",
    "Down": "#3498DB",
    "Left": "#F39C12",
    "Right": "#2ECC71",
    "Unknown": "#95A5A6",
}


def load_imu(path):
    df = pd.read_csv(path)
    df["t_s"] = df["timestamp_ms"] / 1000.0
    df["accel_mag"] = np.sqrt(
        df["ax_g"] ** 2 + df["ay_g"] ** 2 + df["az_g"] ** 2
    )
    df["gyro_mag"] = np.sqrt(
        df["gx_dps"] ** 2 + df["gy_dps"] ** 2 + df["gz_dps"] ** 2
    )
    return df


def load_csv_safe(path):
    if path and Path(path).exists():
        return pd.read_csv(path)
    return None


def draw_cue_windows(ax, cues, t_min, t_max):
    if cues is None or cues.empty:
        return
    for _, row in cues.iterrows():
        label = str(row.get("cue_label", "")).upper()
        color = CUE_COLORS.get(label, "#DDDDDD")
        s = row["start_timestamp_ms"] / 1000.0
        e = row["end_timestamp_ms"] / 1000.0
        if e < t_min or s > t_max:
            continue
        ax.axvspan(s, e, alpha=0.15, color=color, zorder=0)


def draw_segments(axes, segments, events, t_min, t_max):
    if segments is None or segments.empty:
        return
    ev_map = {}
    if events is not None and not events.empty:
        for _, row in events.iterrows():
            sid = row.get("segment_id", 0)
            ev_map[sid] = row

    for idx, (_, seg) in enumerate(segments.iterrows()):
        s = seg["start_ms"] / 1000.0
        e = seg["end_ms"] / 1000.0
        peak = seg["peak_ms"] / 1000.0
        if e < t_min or s > t_max:
            continue

        ev = ev_map.get(idx + 1)
        status = ev.get("classify_status", "") if ev is not None else ""
        label = ev.get("label", "") if ev is not None else ""

        if status == "Accepted":
            lc = LABEL_COLORS.get(label, "#2ECC71")
            ls = "-"
        elif status == "RejectedUnknown":
            lc = "#E67E22"
            ls = "--"
        elif status == "RejectedAbnormal":
            lc = "#E74C3C"
            ls = ":"
        else:
            lc = "#BDC3C7"
            ls = "-"

        for ax in axes:
            ax.axvline(s, color=lc, linestyle=ls, alpha=0.5,
                       linewidth=0.8, zorder=1)
            ax.axvline(e, color=lc, linestyle=ls, alpha=0.5,
                       linewidth=0.8, zorder=1)

        top_ax = axes[0]
        y_text = top_ax.get_ylim()[1]
        if status == "Accepted" and label != "Unknown":
            top_ax.annotate(label[0], xy=(peak, y_text), fontsize=7,
                            color=lc, ha="center", va="top",
                            fontweight="bold", zorder=5)
        elif status == "RejectedUnknown":
            top_ax.annotate("?", xy=(peak, y_text), fontsize=7,
                            color=lc, ha="center", va="top", zorder=5)


def build_legend(fig, has_cues):
    handles = []
    labels = []
    handles.append(plt.Line2D([0], [0], color="#2ECC71", linewidth=1.5))
    labels.append("Accepted boundary")
    handles.append(plt.Line2D([0], [0], color="#E67E22", linewidth=1.5,
                              linestyle="--"))
    labels.append("RejectedUnknown boundary")
    handles.append(plt.Line2D([0], [0], color="#E74C3C", linewidth=1.5,
                              linestyle=":"))
    labels.append("RejectedAbnormal boundary")
    if has_cues:
        for cl, color in CUE_COLORS.items():
            handles.append(Patch(facecolor=color, alpha=0.3))
            labels.append(f"Cue {cl}")
    handles.append(plt.Line2D([0], [0], color="#1A1A1A", linewidth=0.5))
    labels.append("Sensor raw data")
    fig.legend(handles, labels, loc="lower center",
               ncol=min(len(handles), 6), fontsize=8,
               framealpha=0.9, bbox_to_anchor=(0.5, -0.02))


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat IMU Visualizer"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV file")
    parser.add_argument("--segments", default=None, help="segments.csv")
    parser.add_argument("--events", default=None, help="events.csv")
    parser.add_argument("--cues", default=None, help="cue windows CSV")
    parser.add_argument("--output", default=None, help="Save image to file")
    parser.add_argument("--start", type=float, default=None,
                        help="Start time (ms)")
    parser.add_argument("--end", type=float, default=None,
                        help="End time (ms)")
    args = parser.parse_args()

    imu = load_imu(args.imu)
    segments = load_csv_safe(args.segments)
    events = load_csv_safe(args.events)
    cues = load_csv_safe(args.cues)

    t_min = imu["t_s"].min()
    t_max = imu["t_s"].max()
    if args.start is not None:
        t_min = max(t_min, args.start / 1000.0)
    if args.end is not None:
        t_max = min(t_max, args.end / 1000.0)

    fig, axes = plt.subplots(4, 1, figsize=(16, 10), sharex=True)
    fig.suptitle(
        f"MotionBeat IMU - {Path(args.imu).stem}",
        fontsize=13, fontweight="bold",
    )

    t = imu["t_s"]
    mask = (t >= t_min) & (t <= t_max)
    t = t[mask]
    imu_f = imu[mask]

    ax1, ax2, ax3, ax4 = axes

    ax1.plot(t, imu_f["ax_g"], label="ax", color="#E74C3C", linewidth=0.5)
    ax1.plot(t, imu_f["ay_g"], label="ay", color="#3498DB", linewidth=0.5)
    ax1.plot(t, imu_f["az_g"], label="az", color="#2ECC71", linewidth=0.5)
    ax1.set_ylabel("Accel (g)")
    ax1.legend(loc="upper right", fontsize=8, ncol=3)
    ax1.set_title("3-axis Acceleration", fontsize=10)

    ax2.plot(t, imu_f["gx_dps"], label="gx", color="#E74C3C", linewidth=0.5)
    ax2.plot(t, imu_f["gy_dps"], label="gy", color="#3498DB", linewidth=0.5)
    ax2.plot(t, imu_f["gz_dps"], label="gz", color="#2ECC71", linewidth=0.5)
    ax2.set_ylabel("Gyro (dps)")
    ax2.legend(loc="upper right", fontsize=8, ncol=3)
    ax2.set_title("3-axis Angular Velocity", fontsize=10)

    ax3.plot(t, imu_f["accel_mag"], color="#1A1A1A", linewidth=0.6)
    ax3.axhline(1.0, color="#7F8C8D", linestyle="--", linewidth=0.5,
               alpha=0.5)
    ax3.set_ylabel("|a| (g)")
    ax3.set_title("Acceleration Magnitude", fontsize=10)

    ax4.plot(t, imu_f["gyro_mag"], color="#1A1A1A", linewidth=0.6)
    ax4.set_ylabel("|w| (dps)")
    ax4.set_title("Angular Velocity Magnitude", fontsize=10)
    ax4.set_xlabel("Time (s)")

    draw_cue_windows(ax1, cues, t_min, t_max)
    draw_segments(list(axes), segments, events, t_min, t_max)

    for ax in axes:
        ax.set_xlim(t_min, t_max)
        ax.grid(True, alpha=0.3)

    build_legend(fig, cues is not None)
    plt.tight_layout(rect=[0, 0.06, 1, 0.96])

    if args.output:
        fig.savefig(args.output, dpi=150, bbox_inches="tight")
        print(f"Image saved: {args.output}", flush=True)
    else:
        print("Interactive mode: use toolbar to zoom/pan, close window to exit", flush=True)
        plt.show()


if __name__ == "__main__":
    main()
