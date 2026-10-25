#!/usr/bin/env python3
"""MotionBeat 真实数据定量评估 (C7.4 任务 C)

使用人工确认的标注，通过现有 C++ replay_tool 计算分类指标。
不重新实现与现有 evaluator 不一致的指标。

用法:
    python run_evaluation.py --imu <imu.csv> --annotations <ann.csv> [options]

输出:
    - 调用 replay_tool 生成 metrics.json, report.txt
    - 补充计算 Macro-F1
    - 生成 evaluation_summary.json
"""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd


def find_replay_tool():
    candidates = [
        Path("algorithms/cpp/build/replay_tool.exe"),
        Path("algorithms/cpp/build/replay_tool"),
        Path("build/replay_tool.exe"),
        Path("build/replay_tool"),
    ]
    for c in candidates:
        if c.exists():
            return str(c.resolve())
    return None


def run_replay(tool_path, imu, annotations, output_dir, data_source,
               tolerance):
    cmd = [
        tool_path,
        "--input", imu,
        "--annotations", annotations,
        "--output", output_dir,
        "--data-source", data_source,
        "--tolerance", str(tolerance),
    ]
    print(f"运行: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"replay_tool 失败 (exit {result.returncode})")
        print(result.stderr)
        sys.exit(1)
    print(result.stderr)
    return result


def load_metrics(output_dir):
    metrics_path = Path(output_dir) / "metrics.json"
    if not metrics_path.exists():
        return None
    with open(metrics_path, "r", encoding="utf-8") as f:
        return json.load(f)


def compute_macro_f1(metrics):
    if metrics is None:
        return 0.0
    f1s = []
    for d in ["Up", "Down", "Left", "Right"]:
        if d in metrics.get("per_direction", {}):
            f1s.append(metrics["per_direction"][d]["f1"])
    return sum(f1s) / len(f1s) if f1s else 0.0


def compute_macro_precision(metrics):
    if metrics is None:
        return 0.0
    vals = []
    for d in ["Up", "Down", "Left", "Right"]:
        if d in metrics.get("per_direction", {}):
            vals.append(metrics["per_direction"][d]["precision"])
    return sum(vals) / len(vals) if vals else 0.0


def compute_macro_recall(metrics):
    if metrics is None:
        return 0.0
    vals = []
    for d in ["Up", "Down", "Left", "Right"]:
        if d in metrics.get("per_direction", {}):
            vals.append(metrics["per_direction"][d]["recall"])
    return sum(vals) / len(vals) if vals else 0.0


def count_duplicate_detections(events_path):
    if not Path(events_path).exists():
        return 0
    events = pd.read_csv(events_path)
    accepted = events[
        (events.get("classify_status", "") == "Accepted") &
        (events.get("label", "") != "Unknown")
    ]
    if accepted.empty:
        return 0
    time_bins = accepted["start_ms"] // 500
    return int(time_bins.duplicated().sum())


def evaluate_irrelevant(tool_path, imu, output_dir, tolerance):
    irr_output = str(Path(output_dir) / "irrelevant_analysis")
    cmd = [
        tool_path,
        "--input", imu,
        "--output", irr_output,
        "--data-source", "real_irrelevant",
        "--tolerance", str(tolerance),
    ]
    print(f"\n无关动作评估: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"replay_tool 失败: {result.stderr}")
        return None

    events_path = Path(irr_output) / "events.csv"
    if not events_path.exists():
        return None
    events = pd.read_csv(events_path)
    accepted = events[
        (events.get("classify_status", "") == "Accepted") &
        (events.get("label", "") != "Unknown")
    ]
    false_trigger_count = len(accepted)

    segments_path = Path(irr_output) / "segments.csv"
    duration_ms = 0
    if segments_path.exists():
        segs = pd.read_csv(segments_path)
        if not segs.empty:
            duration_ms = segs["end_ms"].max() - segs["start_ms"].min()

    imu_df = pd.read_csv(imu)
    if not imu_df.empty:
        rec_duration = imu_df["timestamp_ms"].max() - \
                       imu_df["timestamp_ms"].min()
    else:
        rec_duration = duration_ms

    rate_per_min = 0.0
    if rec_duration > 0:
        rate_per_min = false_trigger_count / (rec_duration / 60000.0)

    return {
        "false_trigger_count": int(false_trigger_count),
        "recording_duration_ms": int(rec_duration),
        "false_trigger_rate_per_min": round(rate_per_min, 4),
        "accepted_labels": accepted["label"].value_counts().to_dict()
            if not accepted.empty else {},
    }


def generate_summary(metrics, macro_p, macro_r, macro_f1, annotations_path,
                     events_path, output_dir, tolerance, irrelevant):
    summary = {
        "evaluation_type": "human_confirmed",
        "tolerance_ms": tolerance,
        "annotations_file": str(annotations_path),
    }

    if metrics:
        summary["total_annotations"] = metrics["total_annotations"]
        summary["total_predictions"] = metrics["total_predictions"]
        summary["unknown_predictions"] = metrics["unknown_predictions"]
        summary["matched"] = metrics["matched"]
        summary["missed"] = metrics["missed"]
        summary["false_triggers"] = metrics["false_triggers"]
        summary["false_trigger_rate_per_min"] = \
            metrics["false_trigger_rate_per_min"]
        summary["confusion_matrix"] = metrics["confusion_matrix"]
        summary["per_direction"] = metrics["per_direction"]
        summary["macro_precision"] = round(macro_p, 6)
        summary["macro_recall"] = round(macro_r, 6)
        summary["macro_f1"] = round(macro_f1, 6)
        summary["timing_errors"] = metrics["timing_errors"]
        summary["duplicate_detection_count"] = \
            count_duplicate_detections(events_path)

    if irrelevant:
        summary["irrelevant_analysis"] = irrelevant

    summary_path = Path(output_dir) / "evaluation_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\n评估摘要已保存: {summary_path}")
    return summary


def print_summary(summary):
    print("\n" + "=" * 60)
    print("定量评估结果 (仅使用人工确认标注)")
    print("=" * 60)

    if "total_annotations" in summary:
        print(f"\n总标注数:     {summary['total_annotations']}")
        print(f"总预测数:     {summary['total_predictions']}")
        print(f"Unknown 拒识: {summary['unknown_predictions']}")
        print(f"匹配数:       {summary['matched']}")
        print(f"漏检数:       {summary['missed']}")
        print(f"误触发数:     {summary['false_triggers']}")
        print(f"重复检测数:   {summary['duplicate_detection_count']}")

        cm = summary["confusion_matrix"]
        print(f"\n混淆矩阵 (行=真实, 列=预测):")
        print(f"          Up  Down Left Right")
        labels = ["Up  ", "Down", "Left", "Right"]
        for i, label in enumerate(labels):
            print(f"  {label}  {cm[i][0]:>3}  {cm[i][1]:>3}  "
                  f"{cm[i][2]:>3}  {cm[i][3]:>3}")

        print(f"\n各方向指标:")
        for d in ["Up", "Down", "Left", "Right"]:
            m = summary["per_direction"][d]
            print(f"  {d:>5}: P={m['precision']:.4f} "
                  f"R={m['recall']:.4f} F1={m['f1']:.4f} "
                  f"(TP={m['tp']} FP={m['fp']} FN={m['fn']})")

        print(f"\nMacro-P: {summary['macro_precision']:.4f}")
        print(f"Macro-R: {summary['macro_recall']:.4f}")
        print(f"Macro-F1: {summary['macro_f1']:.4f}")

        te = summary["timing_errors"]
        print(f"\n时间误差:")
        print(f"  平均起始误差: {te['mean_start_error_ms']:.1f} ms")
        print(f"  平均结束误差: {te['mean_end_error_ms']:.1f} ms")
        print(f"  平均延迟:     {te['mean_latency_ms']:.1f} ms")

    if "irrelevant_analysis" in summary and summary["irrelevant_analysis"]:
        irr = summary["irrelevant_analysis"]
        print(f"\n无关动作误触发:")
        print(f"  误触发数:     {irr['false_trigger_count']}")
        print(f"  录制时长:     {irr['recording_duration_ms']} ms")
        print(f"  每分钟误触发: {irr['false_trigger_rate_per_min']:.2f} /min")
        if irr["accepted_labels"]:
            print(f"  误接受方向:   {irr['accepted_labels']}")

    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 真实数据定量评估"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV 文件")
    parser.add_argument("--annotations", required=True,
                        help="人工确认标注 CSV (C++ 兼容格式)")
    parser.add_argument("--output", default="./eval_output",
                        help="评估输出目录")
    parser.add_argument("--tolerance", type=int, default=500,
                        help="匹配时间容差 (ms)")
    parser.add_argument("--data-source", default="real_gestures",
                        help="数据源标识")
    parser.add_argument("--irrelevant", default=None,
                        help="无关动作 IMU CSV (单独评估误触发)")
    parser.add_argument("--tool", default=None,
                        help="replay_tool 路径 (自动查找)")
    args = parser.parse_args()

    tool = args.tool or find_replay_tool()
    if not tool:
        print("错误: 找不到 replay_tool，请用 --tool 指定路径")
        sys.exit(1)
    print(f"replay_tool: {tool}")

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    run_replay(tool, args.imu, args.annotations, str(output_dir),
               args.data_source, args.tolerance)

    metrics = load_metrics(str(output_dir))
    macro_p = compute_macro_precision(metrics)
    macro_r = compute_macro_recall(metrics)
    macro_f1 = compute_macro_f1(metrics)

    events_path = str(output_dir / "events.csv")

    irrelevant = None
    if args.irrelevant:
        irrelevant = evaluate_irrelevant(
            tool, args.irrelevant, str(output_dir), args.tolerance
        )

    summary = generate_summary(
        metrics, macro_p, macro_r, macro_f1,
        args.annotations, events_path, str(output_dir),
        args.tolerance, irrelevant,
    )
    print_summary(summary)


if __name__ == "__main__":
    main()
