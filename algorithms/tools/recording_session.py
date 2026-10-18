#!/usr/bin/env python3
"""MotionBeat 录制会话元数据 Schema (C7.4.6 任务 C)

定义 recording_session.json 的字段规范，校验合法性。
明确区分已实现字段和需要 B/D 组提供的字段。

用法:
    from recording_session import load_session, validate_session
    session, findings = load_session("recording_session.json")

CLI:
    python recording_session.py --session <session.json>
    python recording_session.py --create --output <path> [options]
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "1.0.0"

IMPLEMENTED_FIELDS = {
    "schema_version", "recording_id", "session_id", "device_id",
    "participant_id", "wearing_pose", "sample_rate_hz",
    "accel_unit", "gyro_unit", "timestamp_domain",
    "synchronization_method", "synchronization_error_ms",
    "coordinate_config", "recording_start_ms", "recording_end_ms",
    "data_provenance",
}

BD_GROUP_REQUIRED_FIELDS = {
    "firmware_version": "B 组: 设备固件版本",
    "collection_software_version": "D 组: 采集软件版本",
    "raw_imu_file": "D 组: 原始 IMU 文件路径",
    "ground_truth_file": "D 组: Ground Truth 文件路径",
}

VALID_TIMESTAMP_DOMAINS = {
    "sensor_local", "sensor_utc", "host_local", "host_utc", "ntp_synced",
}

VALID_SYNC_METHODS = {
    "unknown", "none", "ntp", "ptp", "hardware_trigger",
    "software_marker", "cue_aligned",
}

VALID_WEARING_POSES = {
    "wrist_left", "wrist_right", "waist", "chest", "head", "custom", "",
}


@dataclass
class SessionFinding:
    severity: str
    check: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class RecordingSession:
    schema_version: str = SCHEMA_VERSION
    recording_id: str = ""
    session_id: str = ""
    device_id: int = 0
    participant_id: str = ""
    wearing_pose: str = ""
    sample_rate_hz: float = 0.0
    accel_unit: str = "g"
    gyro_unit: str = "dps"
    timestamp_domain: str = "sensor_local"
    synchronization_method: str = "unknown"
    synchronization_error_ms: float = 0.0
    coordinate_config: dict[str, Any] = field(default_factory=dict)
    firmware_version: str = ""
    collection_software_version: str = ""
    raw_imu_file: str = ""
    ground_truth_file: str = ""
    recording_start_ms: int = 0
    recording_end_ms: int = 0
    data_provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "RecordingSession":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known}
        return cls(**filtered)


def validate_session(session: RecordingSession) -> list[SessionFinding]:
    findings: list[SessionFinding] = []

    if not session.recording_id:
        findings.append(SessionFinding(
            "ERROR", "recording_id", "缺少 recording_id",
        ))

    if not session.session_id:
        findings.append(SessionFinding(
            "WARNING", "session_id", "缺少 session_id",
        ))

    if session.device_id <= 0:
        findings.append(SessionFinding(
            "ERROR", "device_id",
            f"device_id={session.device_id} 不合法",
        ))

    if session.sample_rate_hz <= 0:
        findings.append(SessionFinding(
            "ERROR", "sample_rate_hz",
            f"sample_rate_hz={session.sample_rate_hz} 不合法",
        ))

    if session.accel_unit != "g":
        findings.append(SessionFinding(
            "WARNING", "accel_unit",
            f"accel_unit='{session.accel_unit}'，期望 'g'",
        ))

    if session.gyro_unit != "dps":
        findings.append(SessionFinding(
            "WARNING", "gyro_unit",
            f"gyro_unit='{session.gyro_unit}'，期望 'dps'",
        ))

    if session.timestamp_domain not in VALID_TIMESTAMP_DOMAINS:
        findings.append(SessionFinding(
            "ERROR", "timestamp_domain",
            f"timestamp_domain='{session.timestamp_domain}' 不合法",
            detail={"valid_values": sorted(VALID_TIMESTAMP_DOMAINS)},
        ))

    if session.synchronization_method not in VALID_SYNC_METHODS:
        findings.append(SessionFinding(
            "ERROR", "synchronization_method",
            f"synchronization_method='{session.synchronization_method}' 不合法",
            detail={"valid_values": sorted(VALID_SYNC_METHODS)},
        ))

    if session.synchronization_method == "unknown":
        findings.append(SessionFinding(
            "WARNING", "synchronization_method",
            "时间同步方式未知，时间精度不可信",
        ))

    if session.synchronization_error_ms > 50:
        findings.append(SessionFinding(
            "WARNING", "synchronization_error_ms",
            f"同步误差 {session.synchronization_error_ms}ms > 50ms",
        ))

    if session.wearing_pose not in VALID_WEARING_POSES:
        findings.append(SessionFinding(
            "WARNING", "wearing_pose",
            f"wearing_pose='{session.wearing_pose}' 非标准值",
        ))

    if not session.wearing_pose:
        findings.append(SessionFinding(
            "WARNING", "wearing_pose",
            "未指定 wearing_pose",
        ))

    cc = session.coordinate_config
    if cc:
        h_sign = cc.get("horizontal_sign")
        v_sign = cc.get("vertical_sign")
        h_axis = cc.get("horizontal_axis")
        v_axis = cc.get("vertical_axis")
        if h_axis is not None and v_axis is not None and h_axis == v_axis:
            findings.append(SessionFinding(
                "ERROR", "coordinate_config",
                f"horizontal_axis ({h_axis}) == vertical_axis ({v_axis})",
            ))
        for name, val in [("horizontal_sign", h_sign), ("vertical_sign", v_sign)]:
            if val is not None and val not in (1.0, -1.0, 1, -1):
                findings.append(SessionFinding(
                    "ERROR", "coordinate_config",
                    f"{name}={val}，必须为 +1 或 -1",
                ))

    for field_name, description in BD_GROUP_REQUIRED_FIELDS.items():
        val = getattr(session, field_name, "")
        if not val:
            findings.append(SessionFinding(
                "WARNING", field_name,
                f"缺少 {field_name}（{description}）",
            ))

    if session.recording_end_ms > 0 and \
            session.recording_start_ms >= session.recording_end_ms:
        findings.append(SessionFinding(
            "ERROR", "recording_range",
            f"recording_start_ms ({session.recording_start_ms}) >= "
            f"recording_end_ms ({session.recording_end_ms})",
        ))

    if not findings or all(f.severity == "WARNING" for f in findings):
        findings.append(SessionFinding(
            "INFO", "session_valid",
            f"会话元数据校验完成: recording_id={session.recording_id}",
        ))

    return findings


def load_session(path: str) -> tuple[RecordingSession, list[SessionFinding]]:
    p = Path(path)
    if not p.exists():
        empty = RecordingSession()
        return empty, [SessionFinding(
            "ERROR", "file_not_found",
            f"会话元数据文件不存在: {path}",
        )]

    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        empty = RecordingSession()
        return empty, [SessionFinding(
            "ERROR", "parse_error",
            f"会话元数据解析失败: {e}",
        )]

    session = RecordingSession.from_dict(data)
    findings = validate_session(session)
    return session, findings


def create_session(
    output_path: str,
    recording_id: str,
    device_id: int = 1,
    session_id: str = "",
    participant_id: str = "",
    wearing_pose: str = "wrist_left",
    sample_rate_hz: float = 100.0,
    timestamp_domain: str = "sensor_local",
    synchronization_method: str = "unknown",
    synchronization_error_ms: float = 0.0,
    coordinate_config: dict | None = None,
    recording_start_ms: int = 0,
    recording_end_ms: int = 0,
    firmware_version: str = "",
    collection_software_version: str = "",
    raw_imu_file: str = "",
    ground_truth_file: str = "",
):
    session = RecordingSession(
        recording_id=recording_id,
        session_id=session_id or recording_id,
        device_id=device_id,
        participant_id=participant_id,
        wearing_pose=wearing_pose,
        sample_rate_hz=sample_rate_hz,
        timestamp_domain=timestamp_domain,
        synchronization_method=synchronization_method,
        synchronization_error_ms=synchronization_error_ms,
        coordinate_config=coordinate_config or {},
        recording_start_ms=recording_start_ms,
        recording_end_ms=recording_end_ms,
        firmware_version=firmware_version,
        collection_software_version=collection_software_version,
        raw_imu_file=raw_imu_file,
        ground_truth_file=ground_truth_file,
    )

    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(session.to_dict(), f, indent=2, ensure_ascii=False)

    print(f"会话元数据已保存: {p}")
    return str(p)


def main():
    parser = argparse.ArgumentParser(
        description="录制会话元数据 Schema 管理"
    )
    sub = parser.add_subparsers(dest="command")

    p_load = sub.add_parser("load", help="加载并校验会话元数据")
    p_load.add_argument("--session", required=True)

    p_create = sub.add_parser("create", help="创建会话元数据")
    p_create.add_argument("--output", required=True)
    p_create.add_argument("--recording-id", required=True)
    p_create.add_argument("--device-id", type=int, default=1)
    p_create.add_argument("--session-id", default="")
    p_create.add_argument("--participant-id", default="")
    p_create.add_argument("--wearing-pose", default="wrist_left")
    p_create.add_argument("--sample-rate", type=float, default=100.0)
    p_create.add_argument("--timestamp-domain", default="sensor_local")
    p_create.add_argument("--sync-method", default="unknown")
    p_create.add_argument("--sync-error", type=float, default=0.0)
    p_create.add_argument("--recording-start", type=int, default=0)
    p_create.add_argument("--recording-end", type=int, default=0)
    p_create.add_argument("--firmware-version", default="")
    p_create.add_argument("--collection-software-version", default="")
    p_create.add_argument("--raw-imu-file", default="")
    p_create.add_argument("--ground-truth-file", default="")

    args = parser.parse_args()

    if args.command == "load":
        session, findings = load_session(args.session)
        print(f"会话元数据: {args.session}")
        for f in findings:
            print(f"  [{f.severity}] {f.check}: {f.message}")
        errors = [f for f in findings if f.severity == "ERROR"]
        if errors:
            sys.exit(1)

    elif args.command == "create":
        create_session(
            args.output,
            recording_id=args.recording_id,
            device_id=args.device_id,
            session_id=args.session_id,
            participant_id=args.participant_id,
            wearing_pose=args.wearing_pose,
            sample_rate_hz=args.sample_rate,
            timestamp_domain=args.timestamp_domain,
            synchronization_method=args.sync_method,
            synchronization_error_ms=args.sync_error,
            recording_start_ms=args.recording_start,
            recording_end_ms=args.recording_end,
            firmware_version=args.firmware_version,
            collection_software_version=args.collection_software_version,
            raw_imu_file=args.raw_imu_file,
            ground_truth_file=args.ground_truth_file,
        )

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
