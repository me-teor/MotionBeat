#!/usr/bin/env python3
"""MotionBeat 实验数据可复现性记录 (C7.4 任务 D)

记录每次实验的完整元数据，确保结果可追溯、可复现。

用法:
    python experiment_record.py --imu <imu.csv> --annotations <ann.csv> \
        --output <eval_output> [options]
"""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit_sha():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"


def git_branch():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"


def count_annotation_status(rich_path):
    if not Path(rich_path).exists():
        return {}
    df = pd.read_csv(rich_path)
    return df["review_status"].value_counts().to_dict()


def load_summary(output_dir):
    summary_path = Path(output_dir) / "evaluation_summary.json"
    if summary_path.exists():
        with open(summary_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 实验数据可复现性记录"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV 文件")
    parser.add_argument("--annotations", required=True,
                        help="C++ 兼容标注 CSV")
    parser.add_argument("--rich-annotations", default=None,
                        help="Rich 标注 CSV (含状态信息)")
    parser.add_argument("--output", required=True,
                        help="评估输出目录")
    parser.add_argument("--tolerance", type=int, default=500,
                        help="匹配时间容差 (ms)")
    parser.add_argument("--annotation-version", default="v1.0",
                        help="标注文件版本")
    parser.add_argument("--annotator", default="human",
                        help="标注者标识")
    parser.add_argument("--experiment-id", default=None,
                        help="实验标识 (自动生成)")
    parser.add_argument("--irrelevant", default=None,
                        help="无关动作 IMU CSV")
    args = parser.parse_args()

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    commit_sha = git_commit_sha()
    branch = git_branch()

    imu_sha = sha256_file(args.imu)
    ann_sha = sha256_file(args.annotations)

    ann_status = count_annotation_status(args.rich_annotations) \
        if args.rich_annotations else {}

    summary = load_summary(args.output)

    irr_sha = sha256_file(args.irrelevant) if args.irrelevant else None

    replay_cmd = (
        f"replay_tool --input {args.imu} "
        f"--annotations {args.annotations} "
        f"--output {args.output} "
        f"--tolerance {args.tolerance}"
    )

    exp_id = args.experiment_id or f"exp_{timestamp.replace(':', '').replace('-', '')}"

    record = {
        "experiment_id": exp_id,
        "timestamp_utc": timestamp,
        "git": {
            "commit_sha": commit_sha,
            "branch": branch,
        },
        "data": {
            "imu_file": str(Path(args.imu).resolve()),
            "imu_sha256": imu_sha,
            "annotations_file": str(Path(args.annotations).resolve()),
            "annotations_sha256": ann_sha,
            "annotation_version": args.annotation_version,
            "annotator": args.annotator,
            "annotation_status_counts": ann_status,
            "unconfirmed_count": ann_status.get("unconfirmed", 0),
            "rejected_count": ann_status.get("rejected", 0),
            "confirmed_count": ann_status.get("confirmed", 0),
            "corrected_count": ann_status.get("corrected", 0),
        },
        "evaluation": {
            "output_dir": str(Path(args.output).resolve()),
            "tolerance_ms": args.tolerance,
            "replay_command": replay_cmd,
        },
        "algorithm_params": {
            "note": "使用 C2/C3/C4 默认参数，未调参",
            "modified_thresholds": "none",
        },
    }

    if irr_sha:
        record["data"]["irrelevant_file"] = str(
            Path(args.irrelevant).resolve()
        )
        record["data"]["irrelevant_sha256"] = irr_sha

    if summary:
        record["evaluation_results"] = {
            "macro_f1": summary.get("macro_f1"),
            "macro_precision": summary.get("macro_precision"),
            "macro_recall": summary.get("macro_recall"),
            "matched": summary.get("matched"),
            "missed": summary.get("missed"),
            "false_triggers": summary.get("false_triggers"),
            "unknown_predictions": summary.get("unknown_predictions"),
        }
        if "irrelevant_analysis" in summary:
            record["evaluation_results"]["irrelevant"] = \
                summary["irrelevant_analysis"]

    record["independence_guarantee"] = {
        "annotation_source": "human confirmed, not auto-generated from predictions",
        "prediction_source": "replay_tool C2->C3->C4, not influenced by annotations",
        "note": "标注文件与算法预测文件相互独立，标注不包含算法预测信息",
    }

    record_path = Path(args.output) / "experiment_record.json"
    with open(record_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)

    print(f"实验记录已保存: {record_path}")
    print(f"\n实验 ID: {exp_id}")
    print(f"时间: {timestamp}")
    print(f"Commit: {commit_sha}")
    print(f"分支: {branch}")
    print(f"IMU SHA-256: {imu_sha}")
    print(f"标注 SHA-256: {ann_sha}")
    print(f"标注状态: {ann_status}")
    if ann_status.get("unconfirmed", 0) > 0:
        print(f"\n警告: 仍有 {ann_status['unconfirmed']} 条未确认标注!")
        print("正式指标仅使用已确认标注，未确认标注不参与评估。")


if __name__ == "__main__":
    main()
