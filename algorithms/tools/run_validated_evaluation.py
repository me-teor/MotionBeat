#!/usr/bin/env python3
"""Validate Ground Truth, export real actions, replay, and publish verified results.

All replay artifacts stay in a new staging directory until validation succeeds.
An existing nonempty output directory is preserved and must not be reused.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from annotation_contract import replay_annotations
from coordinate_config import load_coordinate_config
from dataset_manifest import Manifest, validate_manifests
from validate_ground_truth import (
    run_validation, write_json_report, write_markdown_report, sha256_file,
)


def find_replay_tool() -> str | None:
    candidates = [
        Path("algorithms/cpp/build/replay_tool.exe"),
        Path("algorithms/cpp/build/replay_tool"),
        Path("build/replay_tool.exe"),
        Path("build/replay_tool"),
    ]
    return next((str(p.resolve()) for p in candidates if p.is_file()), None)


def export_replay_annotations(rich_path: str, output_path: str) -> int:
    exported = replay_annotations(pd.read_csv(rich_path))
    exported.to_csv(output_path, index=False)
    return len(exported)


class ReplayValidationError(ValueError):
    """The process completed, but its input/provenance verification failed."""

    def __init__(self, message, returncode=0):
        super().__init__(message)
        self.returncode = returncode


def verify_replay_provenance(output_dir: str, expected_hashes: dict) -> dict:
    """Require raw-byte digests from the actual replay, never self-consistency alone."""
    path = Path(output_dir) / "provenance.json"
    try:
        replay = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"replay provenance missing or invalid: {path}: {exc}") from exc
    if not isinstance(replay, dict):
        raise ValueError("replay provenance must be a JSON object")
    for field, expected in expected_hashes.items():
        actual = replay.get(field)
        if (not isinstance(actual, str) or len(actual) != 64
                or any(c not in "0123456789abcdef" for c in actual)):
            raise ValueError(f"replay provenance missing/invalid SHA-256: {field}")
        if actual != expected:
            raise ValueError(f"replay SHA-256 mismatch: {field}; expected {expected}, got {actual}")
    return replay


def run_replay_tool(
    tool: str, imu: str, annotations: str, output_dir: str,
    data_source: str, tolerance: int,
    coordinate_config: str | None = None,
) -> subprocess.CompletedProcess:
    cmd = [tool, "--input", imu, "--annotations", annotations,
           "--output", output_dir, "--data-source", data_source,
           "--tolerance", str(tolerance)]
    if coordinate_config:
        cmd += ["--coordinate-config", coordinate_config]
    inputs = [("imu_sha256", imu), ("annotations_sha256", annotations)]
    if coordinate_config:
        inputs.append(("coordinate_config_sha256", coordinate_config))
    expected = {key: sha256_file(path) for key, path in inputs}
    print(f"运行 replay_tool: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    print(result.stderr)
    if result.returncode == 0:
        try:
            # C++ does not emit the annotation digest; Python still protects it
            # against changes while the child process is running.
            verify_replay_provenance(output_dir, {
                key: value for key, value in expected.items() if key != "annotations_sha256"
            })
            for key, path in inputs:
                if sha256_file(path) != expected[key]:
                    raise ValueError(f"input changed during replay: {path}")
        except (OSError, ValueError) as exc:
            raise ReplayValidationError(str(exc), result.returncode) from exc
    return result


def _optional_hash(path):
    if not path:
        return None
    try:
        return sha256_file(str(path)) if Path(path).is_file() else None
    except OSError:
        return None


def _absolute(path):
    return str(Path(path).resolve()) if path else None


def save_experiment_provenance(
    imu_path: str, ann_path: str, export_path: str | None,
    output_dir: str, tolerance: int, tool_path: str | None,
    validation_passed: bool | None, manifest_passed: bool | None,
    coordinate_config: str | None = None, *, outcome: dict | None = None,
    replay_dir: str | None = None,
):
    """Write truthful success/failure metadata, including absent files as null."""
    state = dict(outcome or {
        "status": "validated_only" if validation_passed else "failed",
        "evaluation_passed": None if validation_passed else False,
        "replay_executed": False, "replay_returncode": None,
        "hash_validation_passed": None,
    })
    try:
        git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
        git_sha = git.stdout.strip() if git.returncode == 0 else "unknown"
    except OSError:
        git_sha = "unknown"
    provenance = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_sha,
        "tool": "run_validated_evaluation.py",
        "inputs": {
            "imu_file": _absolute(imu_path), "imu_sha256": _optional_hash(imu_path),
            "annotations_file": _absolute(ann_path), "annotations_sha256": _optional_hash(ann_path),
            "exported_annotations": _absolute(export_path), "exported_sha256": _optional_hash(export_path),
        },
        "config": {
            "tolerance_ms": tolerance,
            "replay_tool": _absolute(tool_path), "replay_tool_sha256": _optional_hash(tool_path),
        },
        "validation_passed": validation_passed,
        "manifest_validation_passed": manifest_passed,
        **state,
    }
    if coordinate_config:
        provenance["config"].update({
            "coordinate_config_file": _absolute(coordinate_config),
            "coordinate_config_sha256": _optional_hash(coordinate_config),
        })
    if state["status"] == "succeeded":
        if not all(provenance["inputs"][key] for key in
                   ("imu_sha256", "annotations_sha256", "exported_sha256")):
            raise ValueError("required input file missing or unreadable during provenance save")
        if not provenance["config"]["replay_tool_sha256"]:
            raise ValueError("replay executable missing or unreadable during provenance save")
        expected = {"imu_sha256": provenance["inputs"]["imu_sha256"]}
        if coordinate_config:
            expected["coordinate_config_sha256"] = provenance["config"]["coordinate_config_sha256"]
        provenance["replay_provenance"] = verify_replay_provenance(replay_dir, expected)
        provenance["outputs"] = {
            Path(name).stem + "_sha256": sha256_file(str(Path(replay_dir) / name))
            for name in ("metrics.json", "events.csv", "segments.csv", "report.txt")
        }
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    temp_path = out / ".experiment_provenance.tmp"
    temp_path.write_text(json.dumps(provenance, indent=2, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(out / "experiment_provenance.json")
    return provenance


def _validate_manifest_inputs(directory, imu, annotations):
    root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"Manifest directory does not exist: {root}")
    manifests = []
    for path in sorted(root.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Manifest must be an object: {path}")
        if "schema_version" in data:
            manifests.append(Manifest.from_dict(data))
    if not manifests:
        raise ValueError(f"No Manifests found: {root}")
    errors = [f.message for f in validate_manifests(manifests) if f.severity == "ERROR"]
    for manifest in manifests:
        for path, digest in ((manifest.imu_file, manifest.imu_sha256),
                             (manifest.annotation_file, manifest.annotation_sha256)):
            if not path or not Path(path).is_file():
                errors.append(f"Manifest input file missing: {path}")
            elif sha256_file(path) != digest:
                errors.append(f"Manifest file SHA-256 mismatch: {path}")
    if not any(m.imu_sha256 == sha256_file(imu)
               and m.annotation_sha256 == sha256_file(annotations) for m in manifests):
        errors.append("No Manifest matches both evaluation input files")
    if errors:
        raise ValueError("; ".join(errors))


def _parser():
    parser = argparse.ArgumentParser(description="MotionBeat 校验后评估集成")
    parser.add_argument("--imu", required=True, help="IMU CSV")
    parser.add_argument("--annotations", required=True, help="current/target 人工标注 CSV")
    parser.add_argument("--cues", default=None, help="Cue 窗口 CSV")
    parser.add_argument("--config", default=None, help="CoordinateConfig JSON")
    parser.add_argument("--session-meta", default=None, help="录制会话元数据 JSON")
    parser.add_argument("--manifests-dir", default=None, help="Manifest 目录")
    parser.add_argument("--output", default="./validated_eval_output", help="新的或空的输出目录")
    parser.add_argument("--tolerance", type=int, default=500)
    parser.add_argument("--data-source", default="real_gestures")
    parser.add_argument("--split", default="exploratory", help="数据集划分标识")
    parser.add_argument("--tool", default=None, help="replay_tool 路径")
    parser.add_argument("--skip-replay", action="store_true", help="仅校验和导出，不评估")
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    out = Path(args.output).resolve()
    try:
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise ValueError(f"output directory is not empty; existing results preserved: {out}")
    except (OSError, ValueError) as exc:
        print(f"输出目录错误: {exc}", file=sys.stderr)
        return 1

    state = {
        "status": "failed", "evaluation_passed": False,
        "replay_executed": False, "replay_returncode": None,
        "hash_validation_passed": None, "failure_stage": "validation", "error": None,
    }
    validation_passed, manifest_passed = False, None
    tool, export_path, published = args.tool, None, None
    # This directory is newly created inside this invocation's empty output root.
    try:
        temp_context = tempfile.TemporaryDirectory(prefix=".evaluation-", dir=out)
    except OSError as exc:
        print(f"Cannot create evaluation staging directory: {exc}", file=sys.stderr)
        return 1
    with temp_context as temp:
        stage = Path(temp).resolve()
        if not stage.is_relative_to(out):
            raise ValueError("staging path escaped evaluation output")
        try:
            validation = run_validation(args.imu, args.annotations, args.cues,
                                        args.config, args.session_meta)
            validation.summary.setdefault("passed", validation.passed)
            val_dir = out / "validation"
            val_dir.mkdir()
            write_json_report(validation, str(val_dir / "validation_report.json"))
            write_markdown_report(validation, str(val_dir / "validation_report.md"))
            validation_passed = validation.passed
            if not validation_passed:
                raise ValueError("Ground Truth validation failed: " +
                                 "; ".join(f.message for f in validation.errors))
            if args.config:
                _, findings = load_coordinate_config(args.config)
                errors = [f.message for f in findings if f.severity == "ERROR"]
                if errors:
                    raise ValueError("CoordinateConfig validation failed: " + "; ".join(errors))
            if args.manifests_dir:
                state["failure_stage"] = "manifest"
                manifest_passed = False
                _validate_manifest_inputs(args.manifests_dir, args.imu, args.annotations)
                manifest_passed = True

            state["failure_stage"] = "export"
            export_path = out / "annotations_replay.csv"
            exported_count = export_replay_annotations(args.annotations, str(export_path))
            if exported_count == 0:
                raise ValueError("No reviewed annotations to evaluate")
            if args.skip_replay:
                state.update(status="validated_only", evaluation_passed=None,
                             failure_stage=None)
            else:
                state["failure_stage"] = "replay"
                tool = args.tool or find_replay_tool()
                if not tool:
                    raise ValueError("replay_tool not found")
                tool = str(Path(tool).resolve())
                if not Path(tool).is_file():
                    raise ValueError(f"replay executable does not exist: {tool}")
                result = run_replay_tool(tool, args.imu, str(export_path),
                                         str(stage / "replay_output"), args.data_source,
                                         args.tolerance, coordinate_config=args.config)
                state.update(replay_executed=True, replay_returncode=result.returncode)
                if result.returncode != 0:
                    raise ValueError(f"replay_tool failed (exit {result.returncode})")
                state["hash_validation_passed"] = True
                state["failure_stage"] = "outputs"
                replay = stage / "replay_output"
                for name in ("metrics.json", "events.csv", "segments.csv", "report.txt"):
                    if not (replay / name).is_file():
                        raise ValueError(f"Required replay output missing: {name}")
                metrics = json.loads((replay / "metrics.json").read_text(encoding="utf-8"))
                if not isinstance(metrics, dict):
                    raise ValueError("metrics.json must be an object")
                if type(metrics.get("total_annotations")) is not int or metrics["total_annotations"] != exported_count:
                    raise ValueError("metrics annotation count does not match the exported Ground Truth")
                published = out / "replay_output"
                replay.rename(published)
                state.update(status="succeeded", evaluation_passed=True, failure_stage=None)
        except Exception as exc:
            if isinstance(exc, ReplayValidationError):
                state.update(replay_executed=True, replay_returncode=exc.returncode,
                             hash_validation_passed=False, failure_stage="hash_validation")
            state.update(status="failed", evaluation_passed=False,
                         error=f"{type(exc).__name__}: {exc}")
            print(state["error"], file=sys.stderr)

        try:
            save_experiment_provenance(
                args.imu, args.annotations, str(export_path) if export_path else None,
                str(out), args.tolerance, tool,
                validation_passed=validation_passed, manifest_passed=manifest_passed,
                coordinate_config=args.config, outcome=state,
                replay_dir=str(published) if published else None,
            )
            if state["status"] == "succeeded":
                # Preserve the former success-side provenance location as well.
                (published / "experiment_provenance.json").write_bytes(
                    (out / "experiment_provenance.json").read_bytes())
        except Exception as exc:
            # Only this invocation's newly published results can be moved back.
            if published and published.exists():
                published.rename(stage / "unpublished_results")
            state.update(status="failed", evaluation_passed=False, failure_stage="provenance",
                         error=f"{type(exc).__name__}: {exc}")
            print(state["error"], file=sys.stderr)
            try:
                save_experiment_provenance(
                    args.imu, args.annotations, str(export_path) if export_path else None,
                    str(out), args.tolerance, tool,
                    validation_passed=validation_passed, manifest_passed=manifest_passed,
                    coordinate_config=args.config, outcome=state,
                )
            except OSError as write_error:
                print(f"Could not save failure provenance: {write_error}", file=sys.stderr)
    print(f"评估状态: {state['status']}; 溯源: {out / 'experiment_provenance.json'}")
    return 1 if state["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
