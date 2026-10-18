#!/usr/bin/env python3
"""MotionBeat 人工标注工具 (C7.4.6 升级)

支持 C7.4.4 定义的 target Ground Truth Schema:
  - action_start_ms / action_end_ms / action_peak_ms (真实动作边界)
  - cue_start_ms / cue_end_ms (Cue 窗口，仅参考)
同时保留 current 格式 (start_timestamp_ms / end_timestamp_ms) 向后兼容。

不自动从算法预测生成标签。
不将 Cue 时间自动作为真实动作边界。

用法:
    python annotate.py --imu <imu.csv> --cues <cue_windows.csv> [options]

    交互式工具，需要 GUI matplotlib 后端 (TkAgg/Qt5Agg)。
    不要使用 Agg 后端 (MPLBACKEND=Agg)，否则键盘事件无法工作。

交互键:
    u / d / l / r    确认为 Up / Down / Left / Right (需先设动作时间)
    n                放弃标注 (标记为 rejected)
    ?                标记为 unconfirmed
    [ / ]            动作起始时间 -20ms / +20ms
    , / .            动作结束时间 -20ms / +20ms
    p                自动设置动作峰值时间为窗口中点
    Space / b        下一条 / 上一条
    s                保存 (target + C++ 兼容)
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

from matplotlib import font_manager
from matplotlib.ft2font import FT2Font


def _select_chinese_font():
    """Find an installed CJK font *file* and verify that it has Chinese glyphs.

    Specifying FontProperties(fname=...) avoids family fallback to DejaVu Sans
    Mono in the annotation status panel.
    """
    preferred = ("Microsoft YaHei", "SimHei", "DengXian", "SimSun")
    required_glyphs = "标注时间状态确认方向"
    installed = font_manager.fontManager.ttflist

    for family in preferred:
        for item in installed:
            if item.name.lower() != family.lower():
                continue
            font_path = Path(item.fname)
            if not font_path.is_file():
                continue
            try:
                face = FT2Font(str(font_path))
                if not all(face.get_char_index(ord(ch)) for ch in required_glyphs):
                    continue
            except Exception:
                continue
            chosen = font_manager.FontProperties(fname=str(font_path))
            matplotlib.rcParams["font.family"] = [item.name]
            matplotlib.rcParams["font.sans-serif"] = [item.name, "DejaVu Sans"]
            matplotlib.rcParams["font.monospace"] = [item.name, "DejaVu Sans Mono"]
            matplotlib.rcParams["axes.unicode_minus"] = False
            print(f"中文字体: {item.name} ({font_path})", flush=True)
            return chosen

    print("警告: 未找到可验证支持中文的字体文件；请检查 Windows 字体安装及 Matplotlib 缓存。", flush=True)
    matplotlib.rcParams["axes.unicode_minus"] = False
    return None


CHINESE_FONT = _select_chinese_font()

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

TARGET_COLUMNS = [
    "annotation_id",
    "recording_id",
    "segment_id",
    "cue_id",
    "gesture_label",
    "action_start_ms",
    "action_end_ms",
    "action_peak_ms",
    "cue_start_ms",
    "cue_end_ms",
    "annotator_id",
    "annotator_confidence",
    "review_status",
    "reviewer_id",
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


def create_target_template(cues, recording_id, annotator_id="human"):
    """Create template in target format with separate cue/action times.

    action_start_ms / action_end_ms / action_peak_ms are left as NaN
    to force human annotation of real action boundaries.
    """
    rows = []
    for idx, (_, cue) in enumerate(cues.iterrows()):
        cue_s = int(cue["start_timestamp_ms"])
        cue_e = int(cue["end_timestamp_ms"])
        rows.append({
            "annotation_id": idx + 1,
            "recording_id": recording_id,
            "segment_id": 0,
            "cue_id": int(cue.get("cue_number", idx + 1)),
            "gesture_label": str(cue.get("cue_label", "Unknown")).capitalize(),
            "action_start_ms": pd.NA,
            "action_end_ms": pd.NA,
            "action_peak_ms": pd.NA,
            "cue_start_ms": cue_s,
            "cue_end_ms": cue_e,
            "annotator_id": annotator_id,
            "annotator_confidence": 0.0,
            "review_status": "unconfirmed",
            "reviewer_id": "",
            "notes": "template from cue window, action times NOT set",
        })
    return pd.DataFrame(rows, columns=TARGET_COLUMNS)


def is_target_format(df):
    return all(c in df.columns for c in TARGET_COLUMNS[:8])


def migrate_to_target(rich_df, cues=None):
    """Migrate current-format rich_df to target format.

    cue_start_ms / cue_end_ms are filled from start_timestamp_ms / end_timestamp_ms.
    action_* columns are left as NaN — human must set real action boundaries.
    """
    if is_target_format(rich_df):
        return rich_df

    df = rich_df.copy()
    df["action_start_ms"] = pd.NA
    df["action_end_ms"] = pd.NA
    df["action_peak_ms"] = pd.NA
    df["cue_start_ms"] = df["start_timestamp_ms"]
    df["cue_end_ms"] = df["end_timestamp_ms"]
    if "annotator" in df.columns:
        df["annotator_id"] = df["annotator"]
    else:
        df["annotator_id"] = "unknown"
    if "confidence" in df.columns:
        df["annotator_confidence"] = df["confidence"]
    else:
        df["annotator_confidence"] = 0.0
    df["reviewer_id"] = ""

    for col in TARGET_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[TARGET_COLUMNS]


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

    if is_target_format(confirmed):
        has_action = confirmed["action_start_ms"].notna() & \
                     confirmed["action_end_ms"].notna()
        exportable = confirmed[has_action].copy()
        exported = exportable[
            ["recording_id", "gesture_label",
             "action_start_ms", "action_end_ms"]
        ].copy()
        exported = exported.rename(columns={
            "action_start_ms": "start_timestamp_ms",
            "action_end_ms": "end_timestamp_ms",
        })
    else:
        exported = confirmed[
            ["recording_id", "gesture_label",
             "start_timestamp_ms", "end_timestamp_ms"]
        ].copy()

    exported.to_csv(output_path, index=False)
    return len(exported)


def export_target_format(target_df, output_path):
    """Export target format CSV with all C7.4.4 columns."""
    target_df.to_csv(output_path, index=False)
    return len(target_df)


class AnnotationSession:
    def __init__(self, imu, cues, segments, events, rich_df, recording_id,
                 annotator, rich_path, export_path, target_path=None):
        self.imu = imu
        self.cues = cues
        self.segments = segments
        self.events = events
        self.rich_df = rich_df
        self.recording_id = recording_id
        self.annotator = annotator
        self.rich_path = rich_path
        self.export_path = export_path
        self.target_path = target_path
        self.target_mode = is_target_format(rich_df)
        self.current_idx = 0
        self.fig = None
        self.axes = None
        self.status_ax = None
        self.saved = False

    def current_row(self):
        return self.rich_df.iloc[self.current_idx]

    def _has_action_time(self):
        row = self.current_row()
        if self.target_mode:
            return pd.notna(row.get("action_start_ms")) and \
                   pd.notna(row.get("action_end_ms"))
        return True

    def set_label(self, label):
        row = self.current_row()
        if self.target_mode and not self._has_action_time():
            print("\a请先设置动作起止时间 ([/] 和 ,/.），再确认方向")
            self.redraw()
            return

        old_label = row["gesture_label"]
        self.rich_df.loc[self.current_idx, "gesture_label"] = label

        if self.target_mode:
            old_start = row.get("action_start_ms")
            old_end = row.get("action_end_ms")
            if row["review_status"] == "unconfirmed":
                self.rich_df.loc[self.current_idx, "review_status"] = "confirmed"
            elif old_label != label or \
                    (pd.notna(old_start) and old_start != row.get("action_start_ms")) or \
                    (pd.notna(old_end) and old_end != row.get("action_end_ms")):
                self.rich_df.loc[self.current_idx, "review_status"] = "corrected"
            self.rich_df.loc[self.current_idx, "annotator_confidence"] = 1.0
        else:
            old_start = row["start_timestamp_ms"]
            old_end = row["end_timestamp_ms"]
            if row["review_status"] == "unconfirmed":
                self.rich_df.loc[self.current_idx, "review_status"] = "confirmed"
            elif old_label != label or old_start != row["start_timestamp_ms"] \
                    or old_end != row["end_timestamp_ms"]:
                self.rich_df.loc[self.current_idx, "review_status"] = "corrected"
            self.rich_df.loc[self.current_idx, "confidence"] = 1.0
        self.redraw()

    def reject(self):
        self.rich_df.loc[self.current_idx, "review_status"] = "rejected"
        if self.target_mode:
            self.rich_df.loc[self.current_idx, "annotator_confidence"] = 0.0
        else:
            self.rich_df.loc[self.current_idx, "confidence"] = 0.0
        self.rich_df.loc[self.current_idx, "gesture_label"] = "Unknown"
        self.redraw()

    def mark_unconfirmed(self):
        self.rich_df.loc[self.current_idx, "review_status"] = "unconfirmed"
        if self.target_mode:
            self.rich_df.loc[self.current_idx, "annotator_confidence"] = 0.0
        else:
            self.rich_df.loc[self.current_idx, "confidence"] = 0.0
        self.redraw()

    def adjust_start(self, delta_ms):
        row = self.current_row()
        if self.target_mode:
            cur = row.get("action_start_ms")
            cue_s = int(row.get("cue_start_ms", 0))
            cue_e = int(row.get("cue_end_ms", 0))
            base = int(cur) if pd.notna(cur) else (cue_s + cue_e) // 2
            new_start = base + delta_ms
            end_val = row.get("action_end_ms")
            if pd.notna(end_val) and new_start >= int(end_val):
                return
            self.rich_df.loc[self.current_idx, "action_start_ms"] = new_start
            if row["review_status"] == "confirmed":
                self.rich_df.loc[self.current_idx, "review_status"] = "corrected"
            self.redraw()
        else:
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
        if self.target_mode:
            cur = row.get("action_end_ms")
            cue_s = int(row.get("cue_start_ms", 0))
            cue_e = int(row.get("cue_end_ms", 0))
            base = int(cur) if pd.notna(cur) else (cue_s + cue_e) // 2
            new_end = base + delta_ms
            start_val = row.get("action_start_ms")
            if pd.notna(start_val) and new_end <= int(start_val):
                return
            self.rich_df.loc[self.current_idx, "action_end_ms"] = new_end
            if row["review_status"] == "confirmed":
                self.rich_df.loc[self.current_idx, "review_status"] = "corrected"
            self.redraw()
        else:
            new_end = int(row["end_timestamp_ms"]) + delta_ms
            if new_end > row["start_timestamp_ms"]:
                self.rich_df.loc[self.current_idx,
                                 "end_timestamp_ms"] = new_end
                if row["review_status"] == "confirmed":
                    self.rich_df.loc[self.current_idx,
                                     "review_status"] = "corrected"
                self.redraw()

    def set_peak_midpoint(self):
        if not self.target_mode:
            return
        row = self.current_row()
        s = row.get("action_start_ms")
        e = row.get("action_end_ms")
        if pd.notna(s) and pd.notna(e):
            peak = (int(s) + int(e)) // 2
            self.rich_df.loc[self.current_idx, "action_peak_ms"] = peak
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
        if self.target_path:
            export_target_format(self.rich_df, self.target_path)
        self.saved = True
        stats = self.rich_df["review_status"].value_counts().to_dict()
        print(f"\n已保存: {self.rich_path}")
        print(f"已导出: {self.export_path} ({n_exported} 条确认标注)")
        if self.target_path:
            print(f"Target: {self.target_path}")
        print(f"状态统计: {stats}")
        if self.target_mode:
            has_action = self.rich_df["action_start_ms"].notna().sum()
            print(f"已设动作边界: {has_action}/{len(self.rich_df)}")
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
        elif key == "p":
            self.set_peak_midpoint()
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
        cue_label = row["gesture_label"]
        cue_id = int(row["cue_id"])
        status = row["review_status"]

        if self.target_mode:
            cue_start = int(row.get("cue_start_ms", 0))
            cue_end = int(row.get("cue_end_ms", 0))
            act_s = row.get("action_start_ms")
            act_e = row.get("action_end_ms")
            act_p = row.get("action_peak_ms")
            action_start = int(act_s) if pd.notna(act_s) else None
            action_end = int(act_e) if pd.notna(act_e) else None
            action_peak = int(act_p) if pd.notna(act_p) else None
        else:
            cue_start = int(row["start_timestamp_ms"])
            cue_end = int(row["end_timestamp_ms"])
            action_start = cue_start
            action_end = cue_end
            action_peak = None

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
        ax1.set_ylabel("加速度 (g)", fontproperties=CHINESE_FONT)
        ax1.legend(loc="upper right", fontsize=7, ncol=3)
        ax1.set_title("三轴加速度", fontsize=9, fontproperties=CHINESE_FONT)

        ax2.plot(t, imu_ctx["gx_dps"], color="#E74C3C", linewidth=0.8,
                 label="gx")
        ax2.plot(t, imu_ctx["gy_dps"], color="#3498DB", linewidth=0.8,
                 label="gy")
        ax2.plot(t, imu_ctx["gz_dps"], color="#2ECC71", linewidth=0.8,
                 label="gz")
        ax2.set_ylabel("角速度 (dps)", fontproperties=CHINESE_FONT)
        ax2.legend(loc="upper right", fontsize=7, ncol=3)
        ax2.set_title("三轴角速度", fontsize=9, fontproperties=CHINESE_FONT)

        ax3.plot(t, imu_ctx["accel_mag"], color="#1A1A1A", linewidth=0.8)
        ax3.axhline(1.0, color="#7F8C8D", linestyle="--", linewidth=0.5)
        ax3.set_ylabel("模长 (g)", fontproperties=CHINESE_FONT)
        ax3.set_title("加速度模长", fontsize=9, fontproperties=CHINESE_FONT)

        ax4.plot(t, imu_ctx["gyro_mag"], color="#1A1A1A", linewidth=0.8)
        ax4.set_ylabel("模长 (dps)", fontproperties=CHINESE_FONT)
        ax4.set_title("角速度模长", fontsize=9, fontproperties=CHINESE_FONT)
        ax4.set_xlabel("时间 (秒)", fontproperties=CHINESE_FONT)

        cue_start_s = cue_start / 1000.0
        cue_end_s = cue_end / 1000.0
        for ax in self.axes:
            ax.axvspan(cue_start_s, cue_end_s, alpha=0.15, color="#FFE66D",
                       zorder=0)
            ax.axvline(cue_start_s, color="#E67E22", linestyle="--",
                       linewidth=1, alpha=0.5)
            ax.axvline(cue_end_s, color="#E67E22", linestyle="--",
                       linewidth=1, alpha=0.5)
            if action_start is not None and action_end is not None:
                act_s_s = action_start / 1000.0
                act_e_s = action_end / 1000.0
                ax.axvspan(act_s_s, act_e_s, alpha=0.2, color="#2ECC71",
                           zorder=1)
                ax.axvline(act_s_s, color="#27AE60", linestyle="-",
                           linewidth=1.5, alpha=0.8)
                ax.axvline(act_e_s, color="#27AE60", linestyle="-",
                           linewidth=1.5, alpha=0.8)
            if action_peak is not None:
                ax.axvline(action_peak / 1000.0, color="#8E44AD",
                           linestyle=":", linewidth=1, alpha=0.7)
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

        if self.target_mode:
            act_str = f"动作={action_start}–{action_end} ms" if \
                action_start is not None else "动作=未设置"
            peak_str = f" 峰值={action_peak}" if action_peak is not None else ""
            status_text = (
                f"  [{self.current_idx + 1}/{len(self.rich_df)}]  "
                f"cue_id={cue_id}  "
                f"标签={cue_label}  "
                f"Cue={cue_start}–{cue_end}  "
                f"{act_str}{peak_str}  "
                f"状态={status}"
                f"{save_indicator}\n"
                f"  {pred_text}\n"
                f"  u/d/l/r=确认方向(需先设动作时间)  n=放弃  ?=未确认  "
                f"[/]=动作起±  ,/.=动作止±  p=设峰值  "
                f"Space=下一条  b=上一条  s=保存  q=退出"
            )
        else:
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
            fontproperties=CHINESE_FONT,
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
            fontproperties=CHINESE_FONT,
        )
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.redraw()
        print(f"绘图后端: {matplotlib.get_backend()}; 正在打开标注窗口...", flush=True)
        plt.show(block=True)


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 人工标注工具 (C7.4.6 target schema)"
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
    parser.add_argument("--target", action="store_true",
                        help="使用 target 格式 (action_start/end_ms)")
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
    target_path = out_dir / "annotations_target.csv" if args.target else None

    if args.rich and Path(args.rich).exists():
        rich_df = load_existing_rich(args.rich)
        print(f"加载已有标注: {args.rich} ({len(rich_df)} 条)")
        if args.target and not is_target_format(rich_df):
            rich_df = migrate_to_target(rich_df, cues)
            print(f"迁移到 target 格式 ({len(rich_df)} 条)")
    elif rich_path.exists():
        rich_df = load_existing_rich(str(rich_path))
        print(f"加载已有标注: {rich_path} ({len(rich_df)} 条)")
        if args.target and not is_target_format(rich_df):
            rich_df = migrate_to_target(rich_df, cues)
            print(f"迁移到 target 格式 ({len(rich_df)} 条)")
    elif args.target:
        rich_df = create_target_template(cues, recording_id, args.annotator)
        print(f"创建 target 格式模板: {len(rich_df)} 条 (动作时间未设置)")
    else:
        rich_df = create_template(cues, recording_id, args.annotator)
        print(f"创建新标注模板: {len(rich_df)} 条 (全部 unconfirmed)")

    session = AnnotationSession(
        imu, cues, segments, events, rich_df,
        recording_id, args.annotator,
        str(rich_path), str(export_path),
        str(target_path) if target_path else None,
    )
    session.run()


if __name__ == "__main__":
    main()
