#!/usr/bin/env python3
"""MotionBeat CoordinateConfig 运行时配置 (C7.4.6 任务 B)

从 JSON 文件加载方向映射配置，校验合法性，记录 SHA-256。
不修改 C++ 头文件默认值。不将 -1 固化为所有设备默认值。

用法:
    from coordinate_config import load_coordinate_config, validate_config
    config = load_coordinate_config("config/real_hw.json")
    findings = validate_config(config)

CLI:
    python coordinate_config.py --config <config.json>
    python coordinate_config.py --create --output <path> [options]
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


@dataclass
class ConfigFinding:
    severity: str
    check: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class CoordinateConfig:
    horizontal_axis: int = 0
    vertical_axis: int = 1
    horizontal_sign: float = 1.0
    vertical_sign: float = 1.0
    wearing_pose: str = ""
    calibration_session_id: str = ""
    calibration_source: str = ""
    config_sha256: str = ""
    config_path: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CoordinateConfig":
        return cls(
            horizontal_axis=int(d.get("horizontal_axis", 0)),
            vertical_axis=int(d.get("vertical_axis", 1)),
            horizontal_sign=float(d.get("horizontal_sign", 1.0)),
            vertical_sign=float(d.get("vertical_sign", 1.0)),
            wearing_pose=str(d.get("wearing_pose", "")),
            calibration_session_id=str(d.get("calibration_session_id", "")),
            calibration_source=str(d.get("calibration_source", "")),
        )


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_dict(d: dict) -> str:
    return hashlib.sha256(
        json.dumps(d, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def validate_config(config: CoordinateConfig) -> list[ConfigFinding]:
    findings: list[ConfigFinding] = []

    if config.horizontal_axis not in (0, 1, 2):
        findings.append(ConfigFinding(
            "ERROR", "horizontal_axis",
            f"horizontal_axis={config.horizontal_axis} 不在 {{0,1,2}}",
        ))
    if config.vertical_axis not in (0, 1, 2):
        findings.append(ConfigFinding(
            "ERROR", "vertical_axis",
            f"vertical_axis={config.vertical_axis} 不在 {{0,1,2}}",
        ))
    if config.horizontal_axis == config.vertical_axis:
        findings.append(ConfigFinding(
            "ERROR", "axis_conflict",
            f"horizontal_axis ({config.horizontal_axis}) == "
            f"vertical_axis ({config.vertical_axis})",
        ))

    for name, val in [("horizontal_sign", config.horizontal_sign),
                       ("vertical_sign", config.vertical_sign)]:
        if val not in (1.0, -1.0, 1, -1):
            findings.append(ConfigFinding(
                "ERROR", name,
                f"{name}={val}，必须为 +1.0 或 -1.0",
            ))

    if not config.wearing_pose:
        findings.append(ConfigFinding(
            "WARNING", "wearing_pose",
            "未指定 wearing_pose，无法追溯佩戴方向",
        ))

    if not config.calibration_session_id:
        findings.append(ConfigFinding(
            "WARNING", "calibration_session_id",
            "未指定 calibration_session_id，配置来源不可追溯",
        ))

    if not config.calibration_source:
        findings.append(ConfigFinding(
            "WARNING", "calibration_source",
            "未指定 calibration_source",
        ))
    elif config.calibration_source == "unverified":
        findings.append(ConfigFinding(
            "WARNING", "calibration_source",
            "calibration_source='unverified'，配置未经真实设备校准",
        ))

    if not findings or all(f.severity == "WARNING" for f in findings):
        findings.append(ConfigFinding(
            "INFO", "config_valid",
            f"配置: h_axis={config.horizontal_axis}, "
            f"v_axis={config.vertical_axis}, "
            f"h_sign={config.horizontal_sign}, "
            f"v_sign={config.vertical_sign}",
        ))

    return findings


def load_coordinate_config(path: str) -> tuple[CoordinateConfig, list[ConfigFinding]]:
    p = Path(path)
    if not p.exists():
        empty = CoordinateConfig()
        return empty, [ConfigFinding(
            "ERROR", "file_not_found",
            f"配置文件不存在: {path}",
        )]

    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        empty = CoordinateConfig()
        return empty, [ConfigFinding(
            "ERROR", "parse_error",
            f"配置文件解析失败: {e}",
        )]

    config = CoordinateConfig.from_dict(data)
    config.config_sha256 = sha256_file(path)
    config.config_path = str(p.resolve())

    findings = validate_config(config)
    return config, findings


def create_config(
    output_path: str,
    horizontal_axis: int = 0,
    vertical_axis: int = 1,
    horizontal_sign: float = 1.0,
    vertical_sign: float = 1.0,
    wearing_pose: str = "",
    calibration_session_id: str = "",
    calibration_source: str = "unverified",
):
    config = CoordinateConfig(
        horizontal_axis=horizontal_axis,
        vertical_axis=vertical_axis,
        horizontal_sign=horizontal_sign,
        vertical_sign=vertical_sign,
        wearing_pose=wearing_pose,
        calibration_session_id=calibration_session_id,
        calibration_source=calibration_source,
    )
    data = config.to_dict()
    data.pop("config_sha256", None)
    data.pop("config_path", None)

    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(f"配置已保存: {p}")
    print(f"  horizontal_axis={horizontal_axis}, vertical_axis={vertical_axis}")
    print(f"  horizontal_sign={horizontal_sign}, vertical_sign={vertical_sign}")
    print(f"  wearing_pose={wearing_pose}")
    print(f"  calibration_source={calibration_source}")
    return str(p)


def main():
    parser = argparse.ArgumentParser(
        description="CoordinateConfig 运行时配置管理"
    )
    sub = parser.add_subparsers(dest="command")

    p_load = sub.add_parser("load", help="加载并校验配置")
    p_load.add_argument("--config", required=True)

    p_create = sub.add_parser("create", help="创建配置文件")
    p_create.add_argument("--output", required=True)
    p_create.add_argument("--horizontal-axis", type=int, default=0)
    p_create.add_argument("--vertical-axis", type=int, default=1)
    p_create.add_argument("--horizontal-sign", type=float, default=1.0)
    p_create.add_argument("--vertical-sign", type=float, default=1.0)
    p_create.add_argument("--wearing-pose", default="")
    p_create.add_argument("--calibration-session-id", default="")
    p_create.add_argument("--calibration-source", default="unverified")

    args = parser.parse_args()

    if args.command == "load":
        config, findings = load_coordinate_config(args.config)
        print(f"配置文件: {args.config}")
        print(f"SHA-256: {config.config_sha256}")
        for f in findings:
            print(f"  [{f.severity}] {f.check}: {f.message}")
        errors = [f for f in findings if f.severity == "ERROR"]
        if errors:
            sys.exit(1)

    elif args.command == "create":
        create_config(
            args.output,
            horizontal_axis=args.horizontal_axis,
            vertical_axis=args.vertical_axis,
            horizontal_sign=args.horizontal_sign,
            vertical_sign=args.vertical_sign,
            wearing_pose=args.wearing_pose,
            calibration_session_id=args.calibration_session_id,
            calibration_source=args.calibration_source,
        )

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
