#!/usr/bin/env python3
"""MotionBeat 数据集 Manifest 管理 (C7.4.5 任务 B)

创建和校验数据集 Manifest，执行数据集划分检查。

用法:
    创建:  python dataset_manifest.py create --imu <imu.csv> --annotations <ann.csv> ...
    校验:  python dataset_manifest.py validate --manifests-dir <dir>
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

SCHEMA_VERSION = "1.0.0"
VALID_SPLITS = {"calibration", "validation", "test", "exploratory"}
VALID_RECORDING_TYPES = {"calibration", "test", "irrelevant", "static"}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit_sha() -> str:
    import subprocess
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


@dataclass
class Manifest:
    schema_version: str = SCHEMA_VERSION
    dataset_id: str = ""
    recording_id: str = ""
    device_id: int = 0
    session_id: str = ""
    participant_id: str = ""
    recording_type: str = ""
    split: str = ""
    imu_file: str = ""
    imu_sha256: str = ""
    annotation_file: str = ""
    annotation_sha256: str = ""
    timestamp_domain: str = "sensor_local"
    synchronization_method: str = "unknown"
    synchronization_error_ms: float | None = None
    wearing_pose: str = ""
    coordinate_config: dict[str, Any] = field(default_factory=dict)
    annotation_source: str = "human"
    review_status: str = ""
    collection_time: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)
    frozen: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Manifest":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known}
        return cls(**filtered)


def create_manifest(
    imu_path: str,
    annotations_path: str,
    recording_id: str,
    split: str,
    dataset_id: str,
    device_id: int = 1,
    session_id: str = "",
    participant_id: str = "",
    recording_type: str = "",
    wearing_pose: str = "",
    timestamp_domain: str = "sensor_local",
    synchronization_method: str = "unknown",
    synchronization_error_ms: float | None = None,
    coordinate_config: dict | None = None,
    annotation_source: str = "human",
    review_status: str = "",
    collection_time: str = "",
    frozen: bool = False,
) -> Manifest:
    return Manifest(
        dataset_id=dataset_id,
        recording_id=recording_id,
        device_id=device_id,
        session_id=session_id or recording_id,
        participant_id=participant_id,
        recording_type=recording_type or split,
        split=split,
        imu_file=str(Path(imu_path).resolve()),
        imu_sha256=sha256_file(imu_path),
        annotation_file=str(Path(annotations_path).resolve()),
        annotation_sha256=sha256_file(annotations_path),
        timestamp_domain=timestamp_domain,
        synchronization_method=synchronization_method,
        synchronization_error_ms=synchronization_error_ms,
        wearing_pose=wearing_pose,
        coordinate_config=coordinate_config or {},
        annotation_source=annotation_source,
        review_status=review_status,
        collection_time=collection_time,
        frozen=frozen,
        provenance={
            "git_commit": git_commit_sha(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "tool": "dataset_manifest.py",
        },
    )


@dataclass
class ManifestFinding:
    severity: str
    check: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


def validate_manifests(manifests: list[Manifest]) -> list[ManifestFinding]:
    findings: list[ManifestFinding] = []

    for m in manifests:
        if m.split not in VALID_SPLITS:
            findings.append(ManifestFinding(
                "ERROR", "split_value",
                f"Manifest {m.recording_id}: 非法 split 值 '{m.split}'",
                {"recording_id": m.recording_id, "split": m.split},
            ))
        if m.recording_type not in VALID_RECORDING_TYPES:
            findings.append(ManifestFinding(
                "ERROR", "recording_type",
                f"Manifest {m.recording_id}: 非法 recording_type '{m.recording_type}'",
                {"recording_id": m.recording_id, "recording_type": m.recording_type},
            ))
        if not m.imu_sha256:
            findings.append(ManifestFinding(
                "ERROR", "imu_hash",
                f"Manifest {m.recording_id}: 缺少 IMU SHA-256",
            ))
        if not m.annotation_sha256:
            findings.append(ManifestFinding(
                "ERROR", "annotation_hash",
                f"Manifest {m.recording_id}: 缺少标注 SHA-256",
            ))

    by_recording: dict[str, list[Manifest]] = {}
    for m in manifests:
        by_recording.setdefault(m.recording_id, []).append(m)
    for rid, group in by_recording.items():
        splits = {m.split for m in group}
        if len(splits) > 1:
            findings.append(ManifestFinding(
                "ERROR", "split_conflict",
                f"recording_id {rid} 同时属于多个 split: {splits}",
                {"recording_id": rid, "splits": list(splits)},
            ))

    by_session: dict[str, list[Manifest]] = {}
    for m in manifests:
        by_session.setdefault(m.session_id, []).append(m)
    for sid, group in by_session.items():
        splits = {m.split for m in group}
        if "calibration" in splits and "test" in splits:
            findings.append(ManifestFinding(
                "ERROR", "session_split_leak",
                f"session_id {sid} 同时包含 calibration 和 test 数据",
                {"session_id": sid, "splits": list(splits)},
            ))

    hash_to_manifests: dict[str, list[str]] = {}
    for m in manifests:
        hash_to_manifests.setdefault(m.imu_sha256, []).append(m.recording_id)
    for h, rids in hash_to_manifests.items():
        if len(rids) > 1:
            findings.append(ManifestFinding(
                "WARNING", "hash_duplicate",
                f"IMU 文件哈希重复，可能数据重叠: {rids}",
                {"sha256": h, "recording_ids": rids},
            ))

    ann_hash_to_manifests: dict[str, list[str]] = {}
    for m in manifests:
        if m.annotation_sha256:
            ann_hash_to_manifests.setdefault(
                m.annotation_sha256, []
            ).append(m.recording_id)
    for h, rids in ann_hash_to_manifests.items():
        if len(rids) > 1:
            findings.append(ManifestFinding(
                "WARNING", "annotation_hash_duplicate",
                f"标注文件哈希重复: {rids}",
                {"sha256": h, "recording_ids": rids},
            ))

    for m in manifests:
        if m.split == "exploratory":
            findings.append(ManifestFinding(
                "WARNING", "exploratory_in_dataset",
                f"recording_id {m.recording_id} 标记为 exploratory，不得自动进入正式测试集",
                {"recording_id": m.recording_id},
            ))

    test_manifests = [m for m in manifests if m.split == "test"]
    for m in test_manifests:
        if m.frozen:
            imu_path = Path(m.imu_file)
            if imu_path.exists():
                actual_hash = sha256_file(str(imu_path))
                if actual_hash != m.imu_sha256:
                    findings.append(ManifestFinding(
                        "ERROR", "frozen_test_modified",
                        f"已冻结测试集 {m.recording_id} 的 IMU 文件哈希不匹配",
                        {
                            "recording_id": m.recording_id,
                            "expected": m.imu_sha256,
                            "actual": actual_hash,
                        },
                    ))
                ann_path = Path(m.annotation_file)
                if ann_path.exists():
                    actual_ann_hash = sha256_file(str(ann_path))
                    if actual_ann_hash != m.annotation_sha256:
                        findings.append(ManifestFinding(
                            "ERROR", "frozen_test_modified",
                            f"已冻结测试集 {m.recording_id} 的标注文件哈希不匹配",
                            {
                                "recording_id": m.recording_id,
                                "expected": m.annotation_sha256,
                                "actual": actual_ann_hash,
                            },
                        ))

    if not findings:
        findings.append(ManifestFinding(
            "INFO", "manifest_validation",
            f"全部 {len(manifests)} 个 Manifest 校验通过",
        ))

    return findings


def load_manifests_from_dir(dir_path: str) -> list[Manifest]:
    manifests = []
    for p in sorted(Path(dir_path).glob("*.json")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "schema_version" in data:
                manifests.append(Manifest.from_dict(data))
        except Exception:
            continue
    return manifests


def save_manifest(manifest: Manifest, output_path: str):
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(manifest.to_dict(), f, indent=2, ensure_ascii=False)


def cmd_create(args):
    m = create_manifest(
        imu_path=args.imu,
        annotations_path=args.annotations,
        recording_id=args.recording_id,
        split=args.split,
        dataset_id=args.dataset_id,
        device_id=args.device_id,
        session_id=args.session_id,
        participant_id=args.participant_id,
        recording_type=args.recording_type,
        wearing_pose=args.wearing_pose,
        timestamp_domain=args.timestamp_domain,
        synchronization_method=args.sync_method,
        synchronization_error_ms=args.sync_error,
        coordinate_config=json.loads(args.config) if args.config else None,
        annotation_source=args.annotation_source,
        review_status=args.review_status,
        collection_time=args.collection_time,
        frozen=args.frozen,
    )
    save_manifest(m, args.output)
    print(f"Manifest 已保存: {args.output}")
    print(f"  recording_id: {m.recording_id}")
    print(f"  split: {m.split}")
    print(f"  imu_sha256: {m.imu_sha256}")
    print(f"  annotation_sha256: {m.annotation_sha256}")


def cmd_validate(args):
    manifests = load_manifests_from_dir(args.manifests_dir)
    if not manifests:
        print(f"未找到 Manifest 文件: {args.manifests_dir}")
        sys.exit(1)

    print(f"加载 {len(manifests)} 个 Manifest")
    findings = validate_manifests(manifests)

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARNING"]
    infos = [f for f in findings if f.severity == "INFO"]

    for f in findings:
        print(f"  [{f.severity}] {f.check}: {f.message}")

    print(f"\nERROR: {len(errors)}  WARNING: {len(warnings)}  INFO: {len(infos)}")

    output = {
        "manifest_count": len(manifests),
        "findings": [asdict(f) for f in findings],
        "summary": {
            "error_count": len(errors),
            "warning_count": len(warnings),
            "info_count": len(infos),
            "passed": len(errors) == 0,
        },
    }
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        print(f"校验报告: {args.output}")

    if errors:
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 数据集 Manifest 管理"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="创建 Manifest")
    p_create.add_argument("--imu", required=True)
    p_create.add_argument("--annotations", required=True)
    p_create.add_argument("--recording-id", required=True)
    p_create.add_argument("--split", required=True, choices=sorted(VALID_SPLITS))
    p_create.add_argument("--dataset-id", required=True)
    p_create.add_argument("--device-id", type=int, default=1)
    p_create.add_argument("--session-id", default="")
    p_create.add_argument("--participant-id", default="")
    p_create.add_argument("--recording-type", default="")
    p_create.add_argument("--wearing-pose", default="")
    p_create.add_argument("--timestamp-domain", default="sensor_local")
    p_create.add_argument("--sync-method", default="unknown")
    p_create.add_argument("--sync-error", type=float, default=None)
    p_create.add_argument("--config", default=None, help="CoordinateConfig JSON")
    p_create.add_argument("--annotation-source", default="human")
    p_create.add_argument("--review-status", default="")
    p_create.add_argument("--collection-time", default="")
    p_create.add_argument("--frozen", action="store_true")
    p_create.add_argument("--output", required=True)
    p_create.set_defaults(func=cmd_create)

    p_validate = sub.add_parser("validate", help="校验 Manifest")
    p_validate.add_argument("--manifests-dir", required=True)
    p_validate.add_argument("--output", default=None)
    p_validate.set_defaults(func=cmd_validate)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
