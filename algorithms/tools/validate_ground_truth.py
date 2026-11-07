#!/usr/bin/env python3
"""MotionBeat Ground Truth 数据校验工具 (C7.4.5 任务 A)

校验 IMU 数据和人工标注的完整性、一致性和可信度。
不修改原始文件。

用法:
    python validate_ground_truth.py --imu <imu.csv> --annotations <ann_rich.csv> [options]

输出:
    validation_report.json  — 机器可读报告
    validation_report.md    — 人类可读报告

严重级别:
    ERROR   — 数据不可用于正式评估
    WARNING — 存在风险，需人工确认
    INFO    — 信息性提示
"""

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import pandas as pd

from annotation_contract import (
    RICH_COLUMNS, detect_annotation_format, annotation_contract_errors, timestamp_ms,
)

IMU_REQUIRED_COLUMNS = [
    "device_id", "sequence", "timestamp_ms",
    "ax_g", "ay_g", "az_g",
    "gx_dps", "gy_dps", "gz_dps",
]

ANNOTATION_REQUIRED_COLUMNS = RICH_COLUMNS

ANNOTATION_TARGET_COLUMNS = [
    "action_start_ms", "action_end_ms", "action_peak_ms",
]

CUE_REQUIRED_COLUMNS = [
    "recording_id", "cue_number", "cue_label",
    "start_timestamp_ms", "end_timestamp_ms",
]

VALID_DIRECTIONS = {"Up", "Down", "Left", "Right"}
VALID_REVIEW_STATUS = {"confirmed", "corrected", "rejected", "unconfirmed", "pending"}
VALID_LABELS_WITH_UNKNOWN = VALID_DIRECTIONS | {"Unknown"}

ACTION_MIN_DURATION_MS = 100
ACTION_MAX_DURATION_MS = 2000
EXPECTED_SAMPLE_RATE_HZ = 100
EXPECTED_SAMPLE_INTERVAL_MS = 10
SAMPLE_INTERVAL_TOLERANCE_MS = 5


@dataclass
class Finding:
    severity: str
    check: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationReport:
    imu_path: str
    annotations_path: str
    cues_path: str | None
    findings: list[Finding] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def add(self, severity: str, check: str, message: str, **detail):
        self.findings.append(Finding(severity, check, message, detail))

    def error(self, check: str, message: str, **detail):
        self.add("ERROR", check, message, **detail)

    def warning(self, check: str, message: str, **detail):
        self.add("WARNING", check, message, **detail)

    def info(self, check: str, message: str, **detail):
        self.add("INFO", check, message, **detail)

    @property
    def errors(self):
        return [f for f in self.findings if f.severity == "ERROR"]

    @property
    def warnings(self):
        return [f for f in self.findings if f.severity == "WARNING"]

    @property
    def passed(self):
        return len(self.errors) == 0


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def check_imu_columns(imu: pd.DataFrame, report: ValidationReport):
    missing = [c for c in IMU_REQUIRED_COLUMNS if c not in imu.columns]
    if missing:
        report.error(
            "imu_columns",
            f"IMU 数据缺少必需列: {missing}",
            missing_columns=missing,
        )
        return

    report.info("imu_columns", "IMU 数据包含全部必需列")


def check_imu_types(imu: pd.DataFrame, report: ValidationReport):
    numeric_cols = ["timestamp_ms", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"]
    int_cols = ["device_id", "sequence"]

    for col in int_cols:
        if col in imu.columns:
            if not pd.api.types.is_integer_dtype(imu[col]):
                non_int = imu[col].dropna()
                if not non_int.apply(lambda x: float(x).is_integer()).all():
                    report.error(
                        "imu_types",
                        f"列 {col} 包含非整数值",
                    )

    for col in numeric_cols:
        if col in imu.columns:
            if imu[col].isna().any():
                report.error(
                    "imu_types",
                    f"列 {col} 包含 NaN/空值",
                    nan_count=int(imu[col].isna().sum()),
                )
            if not pd.api.types.is_numeric_dtype(imu[col]):
                report.error(
                    "imu_types",
                    f"列 {col} 不是数值类型",
                )


def check_imu_units(imu: pd.DataFrame, report: ValidationReport):
    if "az_g" in imu.columns:
        az_rest = imu["az_g"].iloc[:100] if len(imu) > 100 else imu["az_g"]
        az_mean = az_rest.abs().mean()
        if az_mean > 5.0:
            report.warning(
                "imu_units",
                f"az_g 静止均值绝对值 {az_mean:.2f} 远大于 1.0g，可能单位不是 g",
                az_abs_mean=float(az_mean),
            )
        elif 0.5 < az_mean < 1.5:
            report.info("imu_units", "az_g 静止均值接近 1.0g，单位确认为 g")

    if "gx_dps" in imu.columns:
        gx_max = imu["gx_dps"].abs().max()
        if gx_max > 2000:
            report.warning(
                "imu_units",
                f"gx_dps 最大值 {gx_max:.1f} 超出常见范围，可能单位不是 dps",
                gx_max=float(gx_max),
            )


def check_recording_identity(imu: pd.DataFrame, report: ValidationReport):
    if "device_id" not in imu.columns:
        return
    device_ids = imu["device_id"].unique()
    if len(device_ids) > 1:
        report.warning(
            "recording_identity",
            f"IMU 数据包含 {len(device_ids)} 个 device_id: {list(device_ids)}",
            device_ids=[int(x) for x in device_ids],
        )
    else:
        report.info(
            "recording_identity",
            f"单一 device_id: {int(device_ids[0])}",
        )


def check_timestamp_monotonicity(imu: pd.DataFrame, report: ValidationReport):
    if "timestamp_ms" not in imu.columns:
        return
    ts = imu["timestamp_ms"].values
    n = len(ts)
    if n < 2:
        report.warning("timestamp_monotonicity", "IMU 数据不足 2 行")
        return

    diffs = ts[1:] - ts[:-1]
    negative = (diffs < 0).sum()
    zero = (diffs == 0).sum()

    if negative > 0:
        bad_indices = [int(i) for i in range(len(diffs)) if diffs[i] < 0]
        report.error(
            "timestamp_monotonicity",
            f"时间戳非单调递增: {int(negative)} 处倒退",
            negative_count=int(negative),
            first_bad_indices=bad_indices[:5],
        )

    if zero > 0:
        report.error(
            "timestamp_duplicates",
            f"重复时间戳: {int(zero)} 处",
            duplicate_count=int(zero),
        )
    else:
        report.info("timestamp_monotonicity", "时间戳严格单调递增")

    positive_diffs = diffs[diffs > 0]
    if len(positive_diffs) == 0:
        return
    median_interval = float(positive_diffs.mean())
    expected = EXPECTED_SAMPLE_INTERVAL_MS
    tol = SAMPLE_INTERVAL_TOLERANCE_MS

    abnormal = ((positive_diffs > expected + tol) | (positive_diffs < expected - tol)).sum()
    if abnormal > 0:
        pct = abnormal / len(positive_diffs) * 100
        if pct > 10:
            report.warning(
                "sampling_interval",
                f"采样间隔异常: {int(abnormal)} 处 ({pct:.1f}%)，期望 ~{expected}ms",
                abnormal_count=int(abnormal),
                percentage=round(pct, 2),
                median_interval=round(median_interval, 2),
            )
        else:
            report.info(
                "sampling_interval",
                f"采样间隔异常: {int(abnormal)} 处 ({pct:.1f}%)",
                abnormal_count=int(abnormal),
            )
    else:
        report.info(
            "sampling_interval",
            f"采样间隔正常，中位数 {median_interval:.1f}ms",
        )


def check_annotation_columns(ann: pd.DataFrame, report: ValidationReport):
    contract_errors = annotation_contract_errors(ann)
    for check, message in contract_errors:
        report.error(check, message)
    if any(check == "annotation_columns" for check, _ in contract_errors):
        return

    fmt = detect_annotation_format(ann)
    report.info(
        "annotation_format",
        f"检测到标注格式: {fmt}",
        format=fmt,
    )
    if fmt == "target":
        report.info(
            "annotation_format",
            "按 target Schema 检查 action_start_ms/action_end_ms/action_peak_ms",
        )
    else:
        report.warning(
            "annotation_format",
            "标注缺少 action_start_ms/action_end_ms，使用 start_timestamp_ms/end_timestamp_ms",
        )


def check_annotation_id_unique(ann: pd.DataFrame, report: ValidationReport):
    if "annotation_id" not in ann.columns:
        return
    ids = ann["annotation_id"]
    duplicates = ids[ids.duplicated()]
    if len(duplicates) > 0:
        report.error(
            "annotation_id_unique",
            f"annotation_id 重复: {len(duplicates)} 个",
            duplicate_ids=[int(x) for x in duplicates.unique()[:10]],
        )
    else:
        report.info(
            "annotation_id_unique",
            f"annotation_id 全局唯一 ({len(ids)} 条)",
        )


def check_direction_labels(ann: pd.DataFrame, report: ValidationReport):
    if "gesture_label" not in ann.columns:
        return
    labels = ann["gesture_label"].unique()
    invalid = [str(l) for l in labels if l not in VALID_LABELS_WITH_UNKNOWN]
    if invalid:
        report.error(
            "direction_labels",
            f"非法方向标签: {invalid}",
            invalid_labels=invalid,
        )
    else:
        dir_counts = ann["gesture_label"].value_counts().to_dict()
        report.info(
            "direction_labels",
            f"方向标签合法，分布: {dir_counts}",
            distribution={str(k): int(v) for k, v in dir_counts.items()},
        )


def check_review_status(ann: pd.DataFrame, report: ValidationReport):
    if "review_status" not in ann.columns:
        return
    statuses = ann["review_status"].unique()
    invalid = [str(s) for s in statuses if s not in VALID_REVIEW_STATUS]
    if invalid:
        report.error(
            "review_status",
            f"非法 review_status: {invalid}",
            invalid_statuses=invalid,
        )

    status_counts = ann["review_status"].value_counts().to_dict()
    unconfirmed = int(status_counts.get("unconfirmed", 0))
    pending = int(status_counts.get("pending", 0))

    if unconfirmed > 0 or pending > 0:
        report.error(
            "review_status",
            f"存在未确认标注: unconfirmed={unconfirmed}, pending={pending}，不可用于正式评估",
            status_counts={str(k): int(v) for k, v in status_counts.items()},
        )
    else:
        confirmed = int(status_counts.get("confirmed", 0))
        corrected = int(status_counts.get("corrected", 0))
        rejected = int(status_counts.get("rejected", 0))
        report.info(
            "review_status",
            f"全部标注已确认: confirmed={confirmed}, corrected={corrected}, rejected={rejected}",
        )


def get_action_bounds(row: pd.Series, fmt: str) -> tuple[int, int] | None:
    if fmt == "target":
        s = row.get("action_start_ms")
        e = row.get("action_end_ms")
    else:
        s = row.get("start_timestamp_ms")
        e = row.get("end_timestamp_ms")
    try:
        return timestamp_ms(s), timestamp_ms(e)
    except (TypeError, ValueError, OverflowError):
        return None


def check_action_intervals(
    ann: pd.DataFrame, imu: pd.DataFrame, report: ValidationReport, fmt: str
):
    if "timestamp_ms" not in imu.columns or len(imu) == 0:
        return
    imu_min = int(imu["timestamp_ms"].min())
    imu_max = int(imu["timestamp_ms"].max())

    bad_count = 0
    for idx, row in ann.iterrows():
        bounds = get_action_bounds(row, fmt)
        if bounds is None:
            continue
        start, end = bounds
        duration = end - start
        if duration <= 0:
            report.error(
                "action_interval",
                f"标注 {int(row.get('annotation_id', idx))}: 起止时间倒置 (start={start}, end={end})",
                annotation_id=int(row.get("annotation_id", idx)),
            )
            bad_count += 1
        elif duration < ACTION_MIN_DURATION_MS:
            report.warning(
                "action_interval",
                f"标注 {int(row.get('annotation_id', idx))}: 动作时长 {duration}ms < {ACTION_MIN_DURATION_MS}ms",
                annotation_id=int(row.get("annotation_id", idx)),
                duration_ms=duration,
            )
            bad_count += 1
        elif duration > ACTION_MAX_DURATION_MS:
            report.warning(
                "action_interval",
                f"标注 {int(row.get('annotation_id', idx))}: 动作时长 {duration}ms > {ACTION_MAX_DURATION_MS}ms",
                annotation_id=int(row.get("annotation_id", idx)),
                duration_ms=duration,
            )
            bad_count += 1

        if start < imu_min or end > imu_max:
            report.error(
                "action_interval",
                f"标注 {int(row.get('annotation_id', idx))}: 时间超出 IMU 数据范围 [{imu_min}, {imu_max}]",
                annotation_id=int(row.get("annotation_id", idx)),
                action_range=[start, end],
                imu_range=[imu_min, imu_max],
            )
            bad_count += 1

    if bad_count == 0:
        report.info("action_interval", "全部标注区间合法")


def check_cue_id_uniqueness(ann: pd.DataFrame, report: ValidationReport):
    if "cue_id" not in ann.columns:
        return
    cue_ids = ann["cue_id"]
    unique_cues = cue_ids.nunique()
    total = len(cue_ids)
    if unique_cues < total:
        ratio = total / unique_cues if unique_cues > 0 else float("inf")
        report.warning(
            "cue_id_uniqueness",
            f"cue_id 不唯一: {unique_cues} 个唯一值对应 {total} 条标注 (扩张比 {ratio:.1f}x)",
            unique_cue_count=int(unique_cues),
            total_annotations=int(total),
        )
        if "cue_window_id" not in ann.columns:
            report.warning(
                "cue_id_uniqueness",
                "缺少 cue_window_id 列，按 cue_id 合并将产生多对多错误",
            )
    else:
        report.info("cue_id_uniqueness", "cue_id 唯一")


def check_cue_window_copy(
    ann: pd.DataFrame, cues: pd.DataFrame | None, report: ValidationReport, fmt: str
):
    if cues is None or len(ann) == 0:
        return

    if fmt == "target":
        s_col, e_col = "action_start_ms", "action_end_ms"
        cue_s_col, cue_e_col = "cue_start_ms", "cue_end_ms"
    else:
        s_col, e_col = "start_timestamp_ms", "end_timestamp_ms"
        cue_s_col, cue_e_col = "start_timestamp_ms", "end_timestamp_ms"

    if s_col not in ann.columns or e_col not in ann.columns:
        return

    exact_match = 0
    for idx, row in ann.iterrows():
        ann_s = row.get(s_col)
        ann_e = row.get(e_col)
        if pd.isna(ann_s) or pd.isna(ann_e):
            continue
        for _, cue in cues.iterrows():
            cue_s = cue.get("start_timestamp_ms")
            cue_e = cue.get("end_timestamp_ms")
            if ann_s == cue_s and ann_e == cue_e:
                exact_match += 1
                break

    if exact_match == len(ann) and len(ann) > 0:
        report.error(
            "cue_window_copy",
            f"全部 {exact_match}/{len(ann)} 条标注的时间与 Cue 窗口精确匹配，"
            "标注时间 = Cue 窗口时间，非真实动作边界",
            exact_match_count=int(exact_match),
            total=int(len(ann)),
        )
    elif exact_match > 0:
        report.error(
            "cue_window_copy",
            f"{exact_match}/{len(ann)} 条标注的时间与 Cue 窗口精确匹配",
            exact_match_count=int(exact_match),
            total=int(len(ann)),
        )
    else:
        report.info("cue_window_copy", "标注时间与 Cue 窗口无精确匹配，有真实动作边界")


def check_annotation_source_independence(ann: pd.DataFrame, report: ValidationReport):
    suspicious_cols = ["predicted_label", "algorithm_label", "auto_label", "c4_label"]
    found = [c for c in suspicious_cols if c in ann.columns]
    if found:
        report.error(
            "annotation_source",
            f"标注数据包含算法预测列: {found}，标注来源可能不独立",
            suspicious_columns=found,
        )
    else:
        report.info("annotation_source", "标注数据不包含算法预测列，来源独立")

    if "notes" in ann.columns:
        auto_notes = ann["notes"].astype(str).str.contains(
            "auto|algorithm|prediction", case=False, na=False
        )
        if auto_notes.any():
            report.warning(
                "annotation_source",
                f"{int(auto_notes.sum())} 条标注的 notes 包含 'auto/algorithm/prediction' 关键词",
                suspicious_count=int(auto_notes.sum()),
            )


def check_coordinate_config(
    config_path: str | None, report: ValidationReport, ann: pd.DataFrame
):
    if config_path is None:
        report.warning(
            "coordinate_config",
            "未提供 CoordinateConfig 文件，无法校验方向映射配置",
        )
        return

    config_file = Path(config_path)
    if not config_file.exists():
        report.error(
            "coordinate_config",
            f"CoordinateConfig 文件不存在: {config_path}",
        )
        return

    try:
        with open(config_file, "r", encoding="utf-8") as f:
            config = json.load(f)
    except Exception as e:
        report.error("coordinate_config", f"CoordinateConfig 文件解析失败: {e}")
        return

    cc = config.get("coordinate_config", config)
    h_sign = cc.get("horizontal_sign")
    v_sign = cc.get("vertical_sign")
    h_axis = cc.get("horizontal_axis")
    v_axis = cc.get("vertical_axis")

    if h_axis is not None and v_axis is not None and h_axis == v_axis:
        report.error(
            "coordinate_config",
            f"horizontal_axis ({h_axis}) == vertical_axis ({v_axis})",
        )

    for name, val in [("horizontal_sign", h_sign), ("vertical_sign", v_sign)]:
        if val is not None and val not in (1.0, -1.0, 1, -1):
            report.error(
                "coordinate_config",
                f"{name} = {val}，必须为 +1 或 -1",
            )

    if h_sign is not None and v_sign is not None:
        report.info(
            "coordinate_config",
            f"CoordinateConfig: h_sign={h_sign}, v_sign={v_sign}, h_axis={h_axis}, v_axis={v_axis}",
        )


def check_time_sync(
    session_meta_path: str | None, report: ValidationReport
):
    if session_meta_path is None:
        report.warning(
            "time_sync",
            "未提供录制会话元数据，无法校验时间同步方式",
        )
        return

    meta_file = Path(session_meta_path)
    if not meta_file.exists():
        report.warning("time_sync", f"会话元数据文件不存在: {session_meta_path}")
        return

    try:
        with open(meta_file, "r", encoding="utf-8") as f:
            meta = json.load(f)
    except Exception as e:
        report.warning("time_sync", f"会话元数据解析失败: {e}")
        return

    sync_method = meta.get("synchronization_method")
    if sync_method is None:
        report.warning("time_sync", "会话元数据缺少 synchronization_method")
    else:
        report.info("time_sync", f"时间同步方式: {sync_method}")

    sync_error = meta.get("synchronization_error_ms")
    if sync_error is not None and sync_error > 50:
        report.warning(
            "time_sync",
            f"时间同步误差 {sync_error}ms > 50ms",
            synchronization_error_ms=sync_error,
        )

    ts_domain = meta.get("timestamp_domain")
    if ts_domain is None:
        report.warning("time_sync", "会话元数据缺少 timestamp_domain")
    else:
        report.info("time_sync", f"时间戳域: {ts_domain}")


def check_recording_id_consistency(
    imu: pd.DataFrame, ann: pd.DataFrame, report: ValidationReport
):
    if "recording_id" not in ann.columns:
        return
    ann_recording_ids = ann["recording_id"].unique()
    if len(ann_recording_ids) == 0:
        report.error("recording_id_consistency", "标注为空")
        return
    if len(ann_recording_ids) > 1:
        report.error(
            "recording_id_consistency",
            f"标注数据包含 {len(ann_recording_ids)} 个 recording_id: {list(ann_recording_ids)}",
        )
    report.info(
        "recording_id_consistency",
        f"标注 recording_id: {ann_recording_ids[0]}",
    )


def run_validation(
    imu_path: str,
    annotations_path: str,
    cues_path: str | None,
    config_path: str | None,
    session_meta_path: str | None,
) -> ValidationReport:
    report = ValidationReport(
        imu_path=str(Path(imu_path).resolve()),
        annotations_path=str(Path(annotations_path).resolve()),
        cues_path=str(Path(cues_path).resolve()) if cues_path else None,
    )

    try:
        imu = pd.read_csv(imu_path)
    except Exception as e:
        report.error("imu_load", f"IMU 数据加载失败: {e}")
        return report

    try:
        ann = pd.read_csv(annotations_path)
    except Exception as e:
        report.error("annotation_load", f"标注数据加载失败: {e}")
        return report

    cues = None
    if cues_path:
        try:
            cues = pd.read_csv(cues_path)
        except Exception as e:
            report.warning("cue_load", f"Cue 窗口数据加载失败: {e}")

    report.info("data_loaded", f"IMU: {len(imu)} 行, 标注: {len(ann)} 行")

    check_imu_columns(imu, report)
    check_imu_types(imu, report)
    check_imu_units(imu, report)
    check_recording_identity(imu, report)
    check_timestamp_monotonicity(imu, report)

    check_annotation_columns(ann, report)
    if "review_status" in ann and not ann["review_status"].isin(["confirmed", "corrected"]).any():
        report.error("review_status", "没有可用于正式评估的 confirmed/corrected 标注")
    fmt = detect_annotation_format(ann)
    check_annotation_id_unique(ann, report)
    check_direction_labels(ann, report)
    check_review_status(ann, report)
    check_action_intervals(ann, imu, report, fmt)
    check_cue_id_uniqueness(ann, report)
    check_cue_window_copy(ann, cues, report, fmt)
    check_annotation_source_independence(ann, report)
    check_recording_id_consistency(imu, ann, report)

    check_coordinate_config(config_path, report, ann)
    check_time_sync(session_meta_path, report)

    error_count = len(report.errors)
    warning_count = len(report.warnings)
    info_count = len(report.info.__self__) if False else sum(
        1 for f in report.findings if f.severity == "INFO"
    )

    report.summary = {
        "total_findings": len(report.findings),
        "error_count": error_count,
        "warning_count": warning_count,
        "info_count": info_count,
        "passed": error_count == 0,
        "annotation_format": fmt,
        "imu_sha256": sha256_file(imu_path),
        "annotations_sha256": sha256_file(annotations_path),
        "imu_rows": len(imu),
        "annotation_rows": len(ann),
    }

    return report


def write_json_report(report: ValidationReport, path: str):
    data = {
        "imu_path": report.imu_path,
        "annotations_path": report.annotations_path,
        "cues_path": report.cues_path,
        "summary": report.summary,
        "findings": [asdict(f) for f in report.findings],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def write_markdown_report(report: ValidationReport, path: str):
    lines = []
    lines.append("# Ground Truth 校验报告\n")
    lines.append(f"- IMU: `{report.imu_path}`")
    lines.append(f"- 标注: `{report.annotations_path}`")
    if report.cues_path:
        lines.append(f"- Cue: `{report.cues_path}`")
    lines.append("")

    s = report.summary
    lines.append("## 摘要\n")
    lines.append(f"- 总检查项: {s.get('total_findings', 0)}")
    lines.append(f"- ERROR: {s.get('error_count', 0)}")
    lines.append(f"- WARNING: {s.get('warning_count', 0)}")
    lines.append(f"- INFO: {s.get('info_count', 0)}")
    lines.append(f"- 标注格式: {s.get('annotation_format', 'unknown')}")
    lines.append(f"- 校验结果: {'通过' if s.get('passed') else '不通过'}")
    lines.append("")

    if report.errors:
        lines.append("## ERROR\n")
        for f in report.errors:
            lines.append(f"### {f.check}")
            lines.append(f"**{f.message}**")
            if f.detail:
                lines.append("")
                for k, v in f.detail.items():
                    lines.append(f"- {k}: {v}")
            lines.append("")

    if report.warnings:
        lines.append("## WARNING\n")
        for f in report.warnings:
            lines.append(f"### {f.check}")
            lines.append(f"{f.message}")
            if f.detail:
                lines.append("")
                for k, v in f.detail.items():
                    lines.append(f"- {k}: {v}")
            lines.append("")

    lines.append("## INFO\n")
    for f in report.findings:
        if f.severity == "INFO":
            lines.append(f"- **{f.check}**: {f.message}")
    lines.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat Ground Truth 数据校验工具"
    )
    parser.add_argument("--imu", required=True, help="IMU CSV 文件")
    parser.add_argument("--annotations", required=True,
                        help="标注 CSV 文件 (rich 格式)")
    parser.add_argument("--cues", default=None, help="Cue 窗口 CSV (可选)")
    parser.add_argument("--config", default=None,
                        help="CoordinateConfig JSON (可选)")
    parser.add_argument("--session-meta", default=None,
                        help="录制会话元数据 JSON (可选)")
    parser.add_argument("--output-dir", default="./validation_output",
                        help="输出目录")
    args = parser.parse_args()

    report = run_validation(
        args.imu, args.annotations, args.cues,
        args.config, args.session_meta,
    )

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / "validation_report.json"
    md_path = out_dir / "validation_report.md"

    write_json_report(report, str(json_path))
    write_markdown_report(report, str(md_path))

    print(f"校验报告已保存: {json_path}")
    print(f"校验报告已保存: {md_path}")
    print(f"\nERROR: {len(report.errors)}  WARNING: {len(report.warnings)}  "
          f"INFO: {sum(1 for f in report.findings if f.severity == 'INFO')}")
    print(f"校验结果: {'通过' if report.passed else '不通过'}")

    if not report.passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
