#!/usr/bin/env python3
"""MotionBeat 人工标注工具 (C7.4 任务 B)

基于提示窗口逐条人工确认动作标签和起止时间。
不自动从算法预测生成标签。

用法:
    python annotate.py --imu <imu.csv> --cues <cue_windows.csv> [options]

    交互式工具，需要 GUI matplotlib 后端 (TkAgg/Qt5Agg)。
    不要使用 Agg 后端 (MPLBACKEND=Agg)，否则键盘事件无法工作。

交互键:
    u / d / l / r    确认为 Up / Down / Left / Right
    n                放弃标注 (标记为 rejected)
    ?                标记为 unconfirmed
    [ / ]            起始时间 -20ms / +20ms
    , / .            结束时间 -20ms / +20ms
    Space / b        下一条 / 上一条
    s                保存
    q                退出 (不自动保存，请先按 s)
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

GUI_BACKENDS = ["TkAgg", "Qt5Agg", "QtAgg", "WXAgg"]

def _select_gui_backend():
    env = os.environ.get("MPLBACKEND", "")
    if env:
        if env.lower() == "agg":
            print("错误: Agg 是非交互后端，无法用于交互式标注。", flush=True)
            print("请设置 MPLBACKEND 为 GUI 后端 (如 TkAgg) 或不设置。", flush=True)
            sys.exit(1)
        return env
    for b in GUI_BACKENDS:
        try:
            matplotlib.use(b, force=True)
            return b
        except Exception:
            continue
    print("错误: 找不到可用的 GUI matplotlib 后端。", flush=True)
    print("请安装 tkinter (pip install tk) 或 PyQt5。", flush=True)
    sys.exit(1)

_selected_backend = _select_gui_backend()
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

matplotlib.rcParams["font.sans-serif"] = ["SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False

RICH_COLUMNS = [
    "annotation_id",
    "recording_id",
    "segment_id",
    "cue_id",
    "gesture_label",
    "start_timestamp_ms",
    "end_timestamp_ms",
    "annotator",
    "confidence",
    "review_status",
    "notes",
]

LABEL_MAP = {"u": "Up", "d": "Down", "l": "Left", "r": "Right"}
STEP_MS = 20
CONTEXT_MS = 2000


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


def load_cues(path):
    return pd.read_csv(path)


def load_segments(path):
    if not path or not Path(path).exists():
        return None
    return pd.read_csv(path)


def load_events(path):
    if not path or not Path(path).exists():
        return None
    return pd.read_csv(path)


def load_existing_rich(path):
    if not path or not Path(path).exists():
        return None
    return pd.read_csv(path)


def create_template(cues, recording_id, annotator="human"):
    rows = []
    for idx, (_, cue) in enumerate(cues.iterrows()):
        rows.append({
            "annotation_id": idx + 1,
            "recording_id": recording_id,
            "segment_id": 0,
            "cue_id": int(cue.get("cue_number", idx + 1)),
            "gesture_label": str(cue.get("cue_label", "Unknown")).capitalize(),
            "start_timestamp_ms": int(cue["start_timestamp_ms"]),
            "end_timestamp_ms": int(cue["end_timestamp_ms"]),
            "annotator": annotator,
            "confidence": 0.0,
            "review_status": "unconfirmed",
            "notes": "template from cue window, NOT auto-confirmed",
        })
    return pd.DataFrame(rows, columns=RICH_COLUMNS)


def find_segment_for_cue(segments, events, start_ms, end_ms):
    if segments is None or segments.empty:
        return None
    best = None
    best_overlap = 0
    for idx, (_, seg) in enumerate(segments.iterrows()):
        seg_start = seg["start_ms"]
        seg_end = seg["end_ms"]
        overlap = min(seg_end, end_ms) - max(seg_start, start_ms)
        if overlap > best_overlap:
            best_overlap = overlap
            best = idx + 1
    if best is None or best_overlap <= 0:
        return None
    ev_row = None
    if events is not None and not events.empty:
        matching = events[events.get("segment_id", 0) == best]
        if not matching.empty:
            ev_row = matching.iloc[0]
    return {"segment_id": best, "event": ev_row}


def export_cpp_compatible(rich_df, output_path):
    confirmed = rich_df[
        rich_df["review_status"].isin(["confirmed", "corrected"])
    ].copy()
    exported = confirmed[
        ["recording_id", "gesture_label",
         "start_timestamp_ms", "end_timestamp_ms"]
    ].copy()
    exported.to_csv(output_path, index=False)
    return len(exported)


class AnnotationSession:
    def __init__(self, imu, cues, segments, events, rich_df, recording_id,
                 annotator, rich_path, export_path):
        self.imu = imu
        self.cues = cues
        self.segments = segments
        self.events = events
        self.rich_df = rich_df
        self.recording_id = recording_id
        self.annotator = annotator
        self.rich_path = rich_path
        self.export_path = export_path
        self.current_idx = 0
        self.fig = None
        self.axes = None
        self.status_ax = None
        self.saved = False

    def current_row(self):
        return self.rich_df.iloc[self.current_idx]

    def set_label(self, label):
        row = self.current_row()
        old_label = row["gesture_label"]
        old_start = row["start_timestamp_ms"]
        old_end = row["end_timestamp_ms"]
        self.rich_df.loc[self.current_idx, "gesture_label"] = label
        if row["review_status"] == "unconfirmed":
            self.rich_df.loc[self.current_idx, "review_status"] = "confirmed"
        elif old_label != label or old_start != row["start_timestamp_ms"] \
                or old_end != row["end_timestamp_ms"]:
            self.rich_df.loc[self.current_idx, "review_status"] = "corrected"
        self.rich_df.loc[self.current_idx, "confidence"] = 1.0
        self.redraw()

    def reject(self):
        self.rich_df.loc[self.current_idx, "review_status"] = "rejected"
        self.rich_df.loc[self.current_idx, "confidence"] = 0.0
        self.rich_df.loc[self.current_idx, "gesture_label"] = "Unknown"
        self.redraw()

    def mark_unconfirmed(self):
        self.rich_df.loc[self.current_idx, "review_status"] = "unconfirmed"
        self.rich_df.loc[self.current_idx, "confidence"] = 0.0
        self.redraw()

    def adjust_start(self, delta_ms):
        row = self.current_row()
        new_start = int(row["start_timestamp_ms"]) + delta_ms
        if new_start < row["end_timestamp_ms"]:
            self.rich_df.loc[self.current_idx,
                             "start_timestamp_ms"] = new_start
            if row["review_status"] == "confirmed":
                self.rich_df.loc[self.current_idx,
                                 "review_status"] = "corrected"
            self.redraw()

    def adjust_end(self, delta_ms):
        row = self.current_row()
        new_end = int(row["end_timestamp_ms"]) + delta_ms
        if new_end > row["start_timestamp_ms"]:
            self.rich_df.loc[self.current_idx,
                             "end_timestamp_ms"] = new_end
            if row["review_status"] == "confirmed":
                self.rich_df.loc[self.current_idx,
                                 "review_status"] = "corrected"
            self.redraw()

    def next_item(self):
        if self.current_idx < len(self.rich_df) - 1:
            self.current_idx += 1
            self.redraw()

    def prev_item(self):
        if self.current_idx > 0:
            self.current_idx -= 1
            self.redraw()

    def save(self):
        self.rich_df.to_csv(self.rich_path, index=False)
        n_exported = export_cpp_compatible(self.rich_df, self.export_path)
        self.saved = True
        stats = self.rich_df["review_status"].value_counts().to_dict()
        print(f"\n已保存: {self.rich_path}")
        print(f"已导出: {self.export_path} ({n_exported} 条确认标注)")
        print(f"状态统计: {stats}")
        self.redraw()

    def on_key(self, event):
        if event.key is None:
            return
        key = event.key.lower()
        if key in LABEL_MAP:
            self.set_label(LABEL_MAP[key])
        elif key == "n":
            self.reject()
        elif key == "?":
            self.mark_unconfirmed()
        elif key == "[":
            self.adjust_start(-STEP_MS)
        elif key == "]":
            self.adjust_start(STEP_MS)
        elif key == ",":
            self.adjust_end(-STEP_MS)
        elif key == ".":
            self.adjust_end(STEP_MS)
        elif key == " ":
            self.next_item()
        elif key == "b":
            self.prev_item()
        elif key == "s":
            self.save()
        elif key == "q":
            plt.close(self.fig)

    def redraw(self):
        if self.fig is None:
            return
        for ax in self.axes:
            ax.clear()
        self.status_ax.clear()

        row = self.current_row()
        cue_start = row["start_timestamp_ms"]
        cue_end = row["end_timestamp_ms"]
        cue_label = row["gesture_label"]
        cue_id = int(row["cue_id"])
        status = row["review_status"]

        ctx_start = cue_start - CONTEXT_MS
        ctx_end = cue_end + CONTEXT_MS
        mask = (self.imu["timestamp_ms"] >= ctx_start) & \
               (self.imu["timestamp_ms"] <= ctx_end)
        imu_ctx = self.imu[mask]

        t = imu_ctx["t_s"]
        ax1, ax2, ax3, ax4 = self.axes

        ax1.plot(t, imu_ctx["ax_g"], color="#E74C3C", linewidth=0.8,
                 label="ax")
        ax1.plot(t, imu_ctx["ay_g"], color="#3498DB", linewidth=0.8,
                 label="ay")
        ax1.plot(t, imu_ctx["az_g"], color="#2ECC71", linewidth=0.8,
                 label="az")
        ax1.set_ylabel("加速度 (g)")
        ax1.legend(loc="upper right", fontsize=7, ncol=3)
        ax1.set_title("三轴加速度", fontsize=9)

        ax2.plot(t, imu_ctx["gx_dps"], color="#E74C3C", linewidth=0.8,
                 label="gx")
        ax2.plot(t, imu_ctx["gy_dps"], color="#3498DB", linewidth=0.8,
                 label="gy")
        ax2.plot(t, imu_ctx["gz_dps"], color="#2ECC71", linewidth=0.8,
                 label="gz")
        ax2.set_ylabel("角速度 (dps)")
        ax2.legend(loc="upper right", fontsize=7, ncol=3)
        ax2.set_title("三轴角速度", fontsize=9)

        ax3.plot(t, imu_ctx["accel_mag"], color="#1A1A1A", linewidth=0.8)
        ax3.axhline(1.0, color="#7F8C8D", linestyle="--", linewidth=0.5)
        ax3.set_ylabel("模长 (g)")
        ax3.set_title("加速度模长", fontsize=9)

        ax4.plot(t, imu_ctx["gyro_mag"], color="#1A1A1A", linewidth=0.8)
        ax4.set_ylabel("模长 (dps)")
        ax4.set_title("角速度模长", fontsize=9)
        ax4.set_xlabel("时间 (秒)")

        cue_start_s = cue_start / 1000.0
        cue_end_s = cue_end / 1000.0
        for ax in self.axes:
            ax.axvspan(cue_start_s, cue_end_s, alpha=0.2, color="#FFE66D",
                       zorder=0)
            ax.axvline(cue_start_s, color="#E67E22", linestyle="--",
                       linewidth=1, alpha=0.7)
            ax.axvline(cue_end_s, color="#E67E22", linestyle="--",
                       linewidth=1, alpha=0.7)
            ax.grid(True, alpha=0.3)

        seg_info = find_segment_for_cue(
            self.segments, self.events, cue_start, cue_end
        )
        pred_text = "无匹配片段"
        if seg_info and seg_info["event"] is not None:
            ev = seg_info["event"]
            pred_label = ev.get("label", "?")
            pred_status = ev.get("classify_status", "?")
            pred_conf = ev.get("confidence", 0)
            pred_text = f"算法预测: {pred_label} ({pred_status}, conf={pred_conf:.2f})"
        elif seg_info:
            pred_text = f"片段 {seg_info['segment_id']}: 无分类事件"

        status_colors = {
            "confirmed": "#2ECC71",
            "corrected": "#3498DB",
            "rejected": "#E74C3C",
            "unconfirmed": "#F39C12",
        }
        status_color = status_colors.get(status, "#95A5A6")

        self.status_ax.axis("off")
        save_indicator = " [已保存]" if self.saved else ""
        status_text = (
            f"  [{self.current_idx + 1}/{len(self.rich_df)}]  "
            f"cue_id={cue_id}  "
            f"标签={cue_label}  "
            f"时间={cue_start}–{cue_end} ms  "
            f"状态={status}  "
            f"标注者={self.annotator}"
            f"{save_indicator}\n"
            f"  {pred_text}\n"
            f"  u/d/l/r=确认方向  n=放弃  ?=未确认  [/]=起止±  ,/.=结束±  "
            f"Space=下一条  b=上一条  s=保存  q=退出"
        )
        self.status_ax.text(
            0.01, 0.95, status_text,
            transform=self.status_ax.transAxes,
            fontsize=9, verticalalignment="top",
            fontfamily="monospace",
            bbox=dict(boxstyle="round", facecolor=status_color,
                      alpha=0.15),
        )

        self.fig.canvas.draw()

    def run(self):
        self.fig, axes = plt.subplots(4, 1, figsize=(14, 9),
                                      sharex=True)
        self.axes = list(axes)
        self.fig.subplots_adjust(bottom=0.18)
        self.status_ax = self.fig.add_axes([0.05, 0.02, 0.9, 0.12])
        self.fig.suptitle(
            f"MotionBeat 人工标注 — {self.recording_id}",
            fontsize=12, fontweight="bold",
        )
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.redraw()
        plt.show()


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 人工标注工具"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV 文件")
    parser.add_argument("--cues", required=True, help="提示窗口 CSV")
    parser.add_argument("--segments", default=None, help="segments.csv")
    parser.add_argument("--events", default=None, help="events.csv")
    parser.add_argument("--rich", default=None, help="已有 rich 标注文件")
    parser.add_argument("--annotator", default="pending",
                        help="标注者标识")
    parser.add_argument("--output-dir", default=None,
                        help="输出目录 (默认: annotations/<recording_id>)")
    args = parser.parse_args()

    imu = load_imu(args.imu)
    cues = load_cues(args.cues)
    segments = load_segments(args.segments)
    events = load_events(args.events)

    recording_id = str(cues.iloc[0]["recording_id"])
    stem = recording_id

    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        out_dir = Path("algorithms/data/annotations") / stem
    out_dir.mkdir(parents=True, exist_ok=True)

    rich_path = out_dir / "annotations_rich.csv"
    export_path = out_dir / "annotations.csv"

    if args.rich and Path(args.rich).exists():
        rich_df = load_existing_rich(args.rich)
        print(f"加载已有标注: {args.rich} ({len(rich_df)} 条)")
    elif rich_path.exists():
        rich_df = load_existing_rich(str(rich_path))
        print(f"加载已有标注: {rich_path} ({len(rich_df)} 条)")
    else:
        rich_df = create_template(cues, recording_id, args.annotator)
        print(f"创建新标注模板: {len(rich_df)} 条 (全部 unconfirmed)")

    session = AnnotationSession(
        imu, cues, segments, events, rich_df,
        recording_id, args.annotator,
        str(rich_path), str(export_path),
    )
    session.run()


if __name__ == "__main__":
    main()
