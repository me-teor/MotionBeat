#!/usr/bin/env python3
"""MotionBeat 校验后评估集成 (C7.4.5 任务 C)

按顺序执行:
1. Ground Truth 校验
2. Manifest 校验 (如提供)
3. 导出回放兼容标注
4. 执行 replay_tool
5. 保存实验输入/配置/输出哈希

不修改 C2/C3/C4 核心算法或分类阈值。

用法:
    python run_validated_evaluation.py --imu <imu.csv> --annotations <ann_rich.csv> [options]
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from validate_ground_truth import (
    run_validation, write_json_report, write_markdown_report,
    sha256_file, detect_annotation_format,
)
from dataset_manifest import (
    create_manifest, save_manifest, validate_manifests, Manifest,
)


def find_replay_tool() -> str | None:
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


def export_replay_annotations(rich_path: str, output_path: str) -> int:
    df = pd.read_csv(rich_path)
    confirmed = df[df["review_status"].isin(["confirmed", "corrected"])].copy()
    export_cols = ["recording_id", "gesture_label",
                   "start_timestamp_ms", "end_timestamp_ms"]
    missing = [c for c in export_cols if c not in confirmed.columns]
    if missing:
        print(f"错误: 标注缺少导出所需列: {missing}")
        return 0
    confirmed[export_cols].to_csv(output_path, index=False)
    return len(confirmed)


def run_replay_tool(
    tool: str, imu: str, annotations: str, output_dir: str,
    data_source: str, tolerance: int,
    coordinate_config: str | None = None,
) -> subprocess.CompletedProcess:
    cmd = [
        tool, "--input", imu, "--annotations", annotations,
        "--output", output_dir, "--data-source", data_source,
        "--tolerance", str(tolerance),
    ]
    if coordinate_config:
        cmd += ["--coordinate-config", coordinate_config]
    print(f"运行 replay_tool: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"replay_tool 失败 (exit {result.returncode})")
        print(result.stderr)
    else:
        print(result.stderr)
    return result


def save_experiment_provenance(
    imu_path: str, ann_path: str, export_path: str,
    output_dir: str, tolerance: int, tool_path: str,
    validation_passed: bool, manifest_passed: bool | None,
    coordinate_config: str | None = None,
):
    import subprocess
    from datetime import datetime, timezone

    try:
        git_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True
        ).stdout.strip()
    except Exception:
        git_sha = "unknown"

    provenance = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_sha,
        "tool": "run_validated_evaluation.py",
        "inputs": {
            "imu_file": str(Path(imu_path).resolve()),
            "imu_sha256": sha256_file(imu_path),
            "annotations_file": str(Path(ann_path).resolve()),
            "annotations_sha256": sha256_file(ann_path),
            "exported_annotations": str(Path(export_path).resolve()),
            "exported_sha256": sha256_file(export_path),
        },
        "config": {
            "tolerance_ms": tolerance,
            "replay_tool": str(Path(tool_path).resolve()),
            "replay_tool_sha256": sha256_file(tool_path) if tool_path and Path(tool_path).exists() else "",
        },
        "validation_passed": validation_passed,
        "manifest_validation_passed": manifest_passed,
    }

    if coordinate_config:
        provenance["config"]["coordinate_config_file"] = str(
            Path(coordinate_config).resolve())
        provenance["config"]["coordinate_config_sha256"] = sha256_file(
            coordinate_config)

    replay_prov_path = Path(output_dir) / "provenance.json"
    if replay_prov_path.exists():
        with open(replay_prov_path, "r", encoding="utf-8") as f:
            replay_prov = json.load(f)
        provenance["replay_provenance"] = replay_prov
        if coordinate_config and "coordinate_config_sha256" in provenance["config"]:
            replay_sha = replay_prov.get("coordinate_config_sha256", "")
            if replay_sha and replay_sha != provenance["config"]["coordinate_config_sha256"]:
                print(f"警告: replay_tool 配置 SHA-256 与请求不一致!")
                print(f"  请求: {provenance['config']['coordinate_config_sha256']}")
                print(f"  实际: {replay_sha}")

    metrics_path = Path(output_dir) / "metrics.json"
    if metrics_path.exists():
        provenance["outputs"] = {
            "metrics_sha256": sha256_file(str(metrics_path)),
        }
        events_path = Path(output_dir) / "events.csv"
        if events_path.exists():
            provenance["outputs"]["events_sha256"] = sha256_file(str(events_path))

    prov_path = Path(output_dir) / "experiment_provenance.json"
    with open(prov_path, "w", encoding="utf-8") as f:
        json.dump(provenance, f, indent=2, ensure_ascii=False)
    print(f"实验溯源记录: {prov_path}")
    return provenance


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 校验后评估集成"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV")
    parser.add_argument("--annotations", required=True,
                        help="Rich 标注 CSV")
    parser.add_argument("--cues", default=None, help="Cue 窗口 CSV")
    parser.add_argument("--config", default=None,
                        help="CoordinateConfig JSON")
    parser.add_argument("--session-meta", default=None,
                        help="录制会话元数据 JSON")
    parser.add_argument("--manifests-dir", default=None,
                        help="Manifest 目录 (校验数据集划分)")
    parser.add_argument("--output", default="./validated_eval_output",
                        help="输出目录")
    parser.add_argument("--tolerance", type=int, default=500)
    parser.add_argument("--data-source", default="real_gestures")
    parser.add_argument("--split", default="exploratory",
                        help="数据集划分标识")
    parser.add_argument("--tool", default=None, help="replay_tool 路径")
    parser.add_argument("--skip-replay", action="store_true",
                        help="跳过 replay_tool (仅校验)")
    args = parser.parse_args()

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    val_dir = out_dir / "validation"
    val_dir.mkdir(exist_ok=True)

    print("=" * 60)
    print("步骤 1: Ground Truth 校验")
    print("=" * 60)
    report = run_validation(
        args.imu, args.annotations, args.cues,
        args.config, args.session_meta,
    )
    write_json_report(report, str(val_dir / "validation_report.json"))
    write_markdown_report(report, str(val_dir / "validation_report.md"))
    print(f"ERROR: {len(report.errors)}  WARNING: {len(report.warnings)}")
    print(f"校验: {'通过' if report.passed else '不通过'}")

    if not report.passed:
        print("\n校验未通过，停止评估。")
        print("如需强制运行，请修复 ERROR 后重试。")
        save_experiment_provenance(
            args.imu, args.annotations, str(val_dir / "skip"),
            str(out_dir), args.tolerance, args.tool or "",
            validation_passed=False, manifest_validation_passed=None,
        )
        sys.exit(1)

    manifest_passed = None
    if args.manifests_dir:
        print("\n" + "=" * 60)
        print("步骤 2: Manifest 校验")
        print("=" * 60)
        from dataset_manifest import load_manifests_from_dir
        manifests = load_manifests_from_dir(args.manifests_dir)
        if manifests:
            findings = validate_manifests(manifests)
            errors = [f for f in findings if f.severity == "ERROR"]
            manifest_passed = len(errors) == 0
            print(f"Manifest: {len(manifests)} 个, ERROR: {len(errors)}")
            for f in findings:
                print(f"  [{f.severity}] {f.check}: {f.message}")
            if not manifest_passed:
                print("\nManifest 校验未通过，停止评估。")
                sys.exit(1)
        else:
            print(f"未找到 Manifest: {args.manifests_dir}")

    print("\n" + "=" * 60)
    print("步骤 3: 导出回放兼容标注")
    print("=" * 60)
    export_path = out_dir / "annotations_replay.csv"
    n_exported = export_replay_annotations(
        args.annotations, str(export_path)
    )
    print(f"导出 {n_exported} 条确认标注: {export_path}")
    if n_exported == 0:
        print("无确认标注，停止评估。")
        sys.exit(1)

    if args.skip_replay:
        print("\n--skip-replay: 跳过 replay_tool")
        save_experiment_provenance(
            args.imu, args.annotations, str(export_path),
            str(out_dir), args.tolerance, args.tool or "",
            validation_passed=True, manifest_validation_passed=manifest_passed,
            coordinate_config=args.config,
        )
        return

    print("\n" + "=" * 60)
    print("步骤 4: 执行 replay_tool")
    print("=" * 60)
    tool = args.tool or find_replay_tool()
    if not tool:
        print("错误: 找不到 replay_tool")
        sys.exit(1)
    print(f"replay_tool: {tool}")

    if args.config:
        print(f"CoordinateConfig: {args.config}")
        try:
            sys.path.insert(0, str(Path(__file__).parent))
            from coordinate_config import load_coordinate_config
            cc, cc_findings = load_coordinate_config(args.config)
            cc_errors = [f for f in cc_findings if f.severity == "ERROR"]
            if cc_errors:
                print("错误: CoordinateConfig 校验失败:")
                for f in cc_findings:
                    print(f"  [{f.severity}] {f.check}: {f.message}")
                sys.exit(1)
            print(f"  h_sign={cc.horizontal_sign} v_sign={cc.vertical_sign}")
        except ImportError:
            print("警告: coordinate_config.py 不可用，跳过 Python 侧校验")

    replay_dir = out_dir / "replay_output"
    result = run_replay_tool(
        tool, args.imu, str(export_path), str(replay_dir),
        args.data_source, args.tolerance,
        coordinate_config=args.config,
    )
    if result.returncode != 0:
        sys.exit(1)

    print("\n" + "=" * 60)
    print("步骤 5: 保存实验溯源")
    print("=" * 60)
    save_experiment_provenance(
        args.imu, args.annotations, str(export_path),
        str(replay_dir), args.tolerance, tool,
        validation_passed=True, manifest_validation_passed=manifest_passed,
        coordinate_config=args.config,
    )

    print("\n" + "=" * 60)
    print("完成")
    print("=" * 60)


if __name__ == "__main__":
    main()
