#!/usr/bin/env python3
"""陀螺仪静止零偏估计与补偿模块 (C7.4.7-A2.1)

在真实设备 IMU 数据进入 C 组算法前，检测静止片段并估计陀螺仪三轴零偏。
原始数据不被修改，校准结果写入 recording_session.json 的 data_provenance 字段。

用法:
    from gyro_bias_estimator import GyroBiasEstimator
    estimator = GyroBiasEstimator()
    result = estimator.estimate(imu_df)
    if result.status == "success":
        compensated = estimator.apply_compensation(imu_df, result)

CLI:
    python gyro_bias_estimator.py --imu <imu.csv> --output <result.json>
    python gyro_bias_estimator.py --imu <imu.csv> --compensated <out.csv>
    python gyro_bias_estimator.py --imu <imu.csv> --ablation-dir <dir>
"""

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


PARAM_VERSION = "A2.1-v1.1"

DEFAULT_ACCEL_NOMINAL_G = 1.0
DEFAULT_ACCEL_TOLERANCE_G = 0.15
DEFAULT_ACCEL_VARIANCE_THRESHOLD_G2 = 0.01
DEFAULT_GYRO_NORM_THRESHOLD_DPS = 10.0
DEFAULT_MIN_STATIONARY_DURATION_MS = 500
DEFAULT_WINDOW_DURATION_MS = 500
DEFAULT_MAX_BIAS_NORM_DPS = 50.0
DEFAULT_MIN_TOTAL_STATIONARY_MS = 1000
DEFAULT_TIME_GAP_FACTOR = 3.0
DEFAULT_SEGMENT_CONSISTENCY_DPS = 5.0

REQUIRED_COLUMNS = {"timestamp_ms", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"}


class BiasEstimationError(Exception):
    """零偏补偿拒绝异常 (P1-02)。"""
    pass


@dataclass
class StationarySegment:
    start_idx: int
    end_idx: int
    start_ms: int
    end_ms: int
    duration_ms: int
    sample_count: int
    mean_accel_norm_g: float
    accel_variance_g2: float
    mean_gyro_norm_dps: float


@dataclass
class BiasEstimationResult:
    status: str
    bias_dps: tuple[float, float, float]
    std_dps: tuple[float, float, float]
    stationary_segment_count: int
    valid_sample_count: int
    valid_stationary_duration_ms: int
    anomaly_reasons: list[str]
    param_version: str
    segments: list[StationarySegment]
    device_id: int | None
    raw_file_sha256: str
    data_content_sha256: str
    digest_source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "bias_dps": list(self.bias_dps),
            "std_dps": list(self.std_dps),
            "stationary_segment_count": self.stationary_segment_count,
            "valid_sample_count": self.valid_sample_count,
            "valid_stationary_duration_ms": self.valid_stationary_duration_ms,
            "anomaly_reasons": self.anomaly_reasons,
            "param_version": self.param_version,
            "device_id": self.device_id,
            "raw_file_sha256": self.raw_file_sha256,
            "data_content_sha256": self.data_content_sha256,
            "digest_source": self.digest_source,
            "segment_details": [
                {
                    "start_ms": s.start_ms,
                    "end_ms": s.end_ms,
                    "duration_ms": s.duration_ms,
                    "sample_count": s.sample_count,
                    "mean_accel_norm_g": s.mean_accel_norm_g,
                    "accel_variance_g2": s.accel_variance_g2,
                    "mean_gyro_norm_dps": s.mean_gyro_norm_dps,
                }
                for s in self.segments
            ],
        }


def _compute_sha256_from_dataframe(df: pd.DataFrame) -> str:
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    return hashlib.sha256(csv_bytes).hexdigest()


def _compute_sha256_from_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


class GyroBiasEstimator:
    def __init__(
        self,
        accel_nominal_g: float = DEFAULT_ACCEL_NOMINAL_G,
        accel_tolerance_g: float = DEFAULT_ACCEL_TOLERANCE_G,
        accel_variance_threshold_g2: float = DEFAULT_ACCEL_VARIANCE_THRESHOLD_G2,
        gyro_norm_threshold_dps: float = DEFAULT_GYRO_NORM_THRESHOLD_DPS,
        min_stationary_duration_ms: int = DEFAULT_MIN_STATIONARY_DURATION_MS,
        window_duration_ms: int = DEFAULT_WINDOW_DURATION_MS,
        max_bias_norm_dps: float = DEFAULT_MAX_BIAS_NORM_DPS,
        min_total_stationary_ms: int = DEFAULT_MIN_TOTAL_STATIONARY_MS,
        time_gap_factor: float = DEFAULT_TIME_GAP_FACTOR,
        segment_consistency_dps: float = DEFAULT_SEGMENT_CONSISTENCY_DPS,
    ):
        self.accel_nominal_g = accel_nominal_g
        self.accel_tolerance_g = accel_tolerance_g
        self.accel_variance_threshold_g2 = accel_variance_threshold_g2
        self.gyro_norm_threshold_dps = gyro_norm_threshold_dps
        self.min_stationary_duration_ms = min_stationary_duration_ms
        self.window_duration_ms = window_duration_ms
        self.max_bias_norm_dps = max_bias_norm_dps
        self.min_total_stationary_ms = min_total_stationary_ms
        self.time_gap_factor = time_gap_factor
        self.segment_consistency_dps = segment_consistency_dps

    def estimate(self, imu: pd.DataFrame | str) -> BiasEstimationResult:
        if isinstance(imu, str):
            df = pd.read_csv(imu)
            raw_file_sha256 = _compute_sha256_from_file(imu)
            data_content_sha256 = _compute_sha256_from_dataframe(df)
            digest_source = "file"
        else:
            df = imu
            raw_file_sha256 = ""
            data_content_sha256 = _compute_sha256_from_dataframe(df)
            digest_source = "dataframe"

        anomalies: list[str] = []

        if len(df) == 0:
            return BiasEstimationResult(
                status="invalid_input",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=["empty_dataframe"],
                param_version=PARAM_VERSION,
                segments=[],
                device_id=None,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        missing_cols = REQUIRED_COLUMNS - set(df.columns)
        if missing_cols:
            return BiasEstimationResult(
                status="invalid_input",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=[f"missing_columns: {sorted(missing_cols)}"],
                param_version=PARAM_VERSION,
                segments=[],
                device_id=None,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        if "device_id" not in df.columns:
            return BiasEstimationResult(
                status="missing_device_id",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=["device_id_column_missing"],
                param_version=PARAM_VERSION,
                segments=[],
                device_id=None,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        device_id_values = df["device_id"].unique().tolist()
        invalid_device_ids = [int(d) for d in device_id_values if int(d) <= 0]
        if invalid_device_ids:
            return BiasEstimationResult(
                status="invalid_device_id",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=[f"invalid_device_ids: {sorted(invalid_device_ids)}"],
                param_version=PARAM_VERSION,
                segments=[],
                device_id=None,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        if len(device_id_values) > 1:
            sorted_ids = sorted(int(d) for d in device_id_values)
            return BiasEstimationResult(
                status="mixed_devices",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=[f"mixed_devices: {sorted_ids}"],
                param_version=PARAM_VERSION,
                segments=[],
                device_id=None,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        device_id = int(device_id_values[0])

        timestamps = df["timestamp_ms"].to_numpy(dtype=float)
        ax = df["ax_g"].to_numpy(dtype=float)
        ay = df["ay_g"].to_numpy(dtype=float)
        az = df["az_g"].to_numpy(dtype=float)
        gx = df["gx_dps"].to_numpy(dtype=float)
        gy = df["gy_dps"].to_numpy(dtype=float)
        gz = df["gz_dps"].to_numpy(dtype=float)

        all_vals = np.concatenate([ax, ay, az, gx, gy, gz])
        n_invalid = int(np.sum(~np.isfinite(all_vals)))
        if n_invalid > 0:
            anomalies.append(f"invalid_samples: {n_invalid} samples with NaN or Inf")

        ts_diffs = np.diff(timestamps)
        n_duplicate = int(np.sum(ts_diffs == 0))
        n_regressive = int(np.sum(ts_diffs < 0))
        if n_duplicate > 0:
            anomalies.append(f"duplicate_timestamps: {n_duplicate}")
        if n_regressive > 0:
            anomalies.append(f"regressive_timestamps: {n_regressive}")

        valid_intervals = ts_diffs[ts_diffs > 0]
        if len(valid_intervals) > 0:
            median_interval = float(np.median(valid_intervals))
            gap_threshold = median_interval * self.time_gap_factor
            n_gaps = int(np.sum(ts_diffs > gap_threshold))
            if n_gaps > 0:
                anomalies.append(f"time_gaps: {n_gaps} gaps > {gap_threshold:.1f}ms")
        else:
            median_interval = 20.0

        segments = self._detect_stationary(
            timestamps, ax, ay, az, gx, gy, gz, median_interval
        )

        if len(segments) == 0:
            return BiasEstimationResult(
                status="no_stationary",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=0,
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=anomalies,
                param_version=PARAM_VERSION,
                segments=[],
                device_id=device_id,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        all_gx: list[float] = []
        all_gy: list[float] = []
        all_gz: list[float] = []
        total_duration = 0
        total_samples = 0
        for seg in segments:
            seg_gx = gx[seg.start_idx:seg.end_idx + 1]
            seg_gy = gy[seg.start_idx:seg.end_idx + 1]
            seg_gz = gz[seg.start_idx:seg.end_idx + 1]
            mask = np.isfinite(seg_gx) & np.isfinite(seg_gy) & np.isfinite(seg_gz)
            all_gx.extend(seg_gx[mask].tolist())
            all_gy.extend(seg_gy[mask].tolist())
            all_gz.extend(seg_gz[mask].tolist())
            total_duration += seg.duration_ms
            total_samples += int(np.sum(mask))

        if len(all_gx) == 0:
            return BiasEstimationResult(
                status="no_stationary",
                bias_dps=(0.0, 0.0, 0.0),
                std_dps=(0.0, 0.0, 0.0),
                stationary_segment_count=len(segments),
                valid_sample_count=0,
                valid_stationary_duration_ms=0,
                anomaly_reasons=anomalies + ["all_stationary_samples_invalid"],
                param_version=PARAM_VERSION,
                segments=segments,
                device_id=device_id,
                raw_file_sha256=raw_file_sha256,
                data_content_sha256=data_content_sha256,
                digest_source=digest_source,
            )

        bias_x = float(np.mean(all_gx))
        bias_y = float(np.mean(all_gy))
        bias_z = float(np.mean(all_gz))
        std_x = float(np.std(all_gx))
        std_y = float(np.std(all_gy))
        std_z = float(np.std(all_gz))

        status = "success"

        if total_duration < self.min_total_stationary_ms:
            status = "insufficient_duration"

        bias_norm = math.sqrt(bias_x ** 2 + bias_y ** 2 + bias_z ** 2)
        if bias_norm > self.max_bias_norm_dps:
            if status == "success":
                status = "excessive_bias"

        if len(segments) > 1:
            seg_biases: list[tuple[float, float, float]] = []
            for seg in segments:
                seg_gx = gx[seg.start_idx:seg.end_idx + 1]
                seg_gy = gy[seg.start_idx:seg.end_idx + 1]
                seg_gz = gz[seg.start_idx:seg.end_idx + 1]
                mask = np.isfinite(seg_gx) & np.isfinite(seg_gy) & np.isfinite(seg_gz)
                if int(np.sum(mask)) > 0:
                    seg_biases.append((
                        float(np.mean(seg_gx[mask])),
                        float(np.mean(seg_gy[mask])),
                        float(np.mean(seg_gz[mask])),
                    ))

            if len(seg_biases) > 1:
                max_diff = 0.0
                for i in range(len(seg_biases)):
                    for j in range(i + 1, len(seg_biases)):
                        diff = math.sqrt(
                            (seg_biases[i][0] - seg_biases[j][0]) ** 2 +
                            (seg_biases[i][1] - seg_biases[j][1]) ** 2 +
                            (seg_biases[i][2] - seg_biases[j][2]) ** 2
                        )
                        max_diff = max(max_diff, diff)
                if max_diff > self.segment_consistency_dps:
                    if status == "success":
                        status = "inconsistent_segments"
                    anomalies.append(f"segment_bias_max_diff: {max_diff:.2f} dps")

        return BiasEstimationResult(
            status=status,
            bias_dps=(bias_x, bias_y, bias_z),
            std_dps=(std_x, std_y, std_z),
            stationary_segment_count=len(segments),
            valid_sample_count=total_samples,
            valid_stationary_duration_ms=total_duration,
            anomaly_reasons=anomalies,
            param_version=PARAM_VERSION,
            segments=segments,
            device_id=device_id,
            raw_file_sha256=raw_file_sha256,
            data_content_sha256=data_content_sha256,
            digest_source=digest_source,
        )

    def _detect_stationary(
        self,
        timestamps: np.ndarray,
        ax: np.ndarray,
        ay: np.ndarray,
        az: np.ndarray,
        gx: np.ndarray,
        gy: np.ndarray,
        gz: np.ndarray,
        median_interval: float,
    ) -> list[StationarySegment]:
        n = len(timestamps)
        if n == 0:
            return []

        accel_norm = np.sqrt(ax ** 2 + ay ** 2 + az ** 2)
        gyro_norm = np.sqrt(gx ** 2 + gy ** 2 + gz ** 2)

        if median_interval <= 0:
            return []
        window_samples = max(int(math.ceil(self.window_duration_ms / median_interval)) + 1, 5)
        if n < window_samples:
            return []

        gap_threshold = median_interval * self.time_gap_factor
        candidates = np.zeros(n, dtype=bool)

        for i in range(n - window_samples + 1):
            j = i + window_samples
            wn_accel = accel_norm[i:j]
            wn_gyro = gyro_norm[i:j]
            wn_ts = timestamps[i:j]

            if not np.all(np.isfinite(wn_accel)) or not np.all(np.isfinite(wn_gyro)):
                continue

            wn_diffs = np.diff(wn_ts)
            if not np.all(wn_diffs > 0):
                continue
            if np.any(wn_diffs > gap_threshold):
                continue

            duration = wn_ts[-1] - wn_ts[0]
            if duration < self.min_stationary_duration_ms:
                continue

            mean_accel_norm = float(np.mean(wn_accel))
            if abs(mean_accel_norm - self.accel_nominal_g) > self.accel_tolerance_g:
                continue

            accel_var = float(np.var(wn_accel))
            if accel_var >= self.accel_variance_threshold_g2:
                continue

            mean_gyro_norm = float(np.mean(wn_gyro))
            if mean_gyro_norm >= self.gyro_norm_threshold_dps:
                continue

            candidates[i:j] = True

        segments: list[StationarySegment] = []
        i = 0
        while i < n:
            if candidates[i]:
                j = i
                while j < n and candidates[j]:
                    j += 1
                seg_ts = timestamps[i:j]
                seg_accel = accel_norm[i:j]
                seg_gyro = gyro_norm[i:j]
                duration = int(seg_ts[-1] - seg_ts[0])
                if duration >= self.min_stationary_duration_ms:
                    segments.append(StationarySegment(
                        start_idx=i,
                        end_idx=j - 1,
                        start_ms=int(seg_ts[0]),
                        end_ms=int(seg_ts[-1]),
                        duration_ms=duration,
                        sample_count=j - i,
                        mean_accel_norm_g=float(np.mean(seg_accel)),
                        accel_variance_g2=float(np.var(seg_accel)),
                        mean_gyro_norm_dps=float(np.mean(seg_gyro)),
                    ))
                i = j
            else:
                i += 1

        return segments

    def _apply_bias(
        self, imu: pd.DataFrame, bias_dps: tuple[float, float, float]
    ) -> pd.DataFrame:
        result = imu.copy()
        result["gx_dps"] = result["gx_dps"] - bias_dps[0]
        result["gy_dps"] = result["gy_dps"] - bias_dps[1]
        result["gz_dps"] = result["gz_dps"] - bias_dps[2]
        return result

    def apply_compensation(
        self, imu: pd.DataFrame, result: BiasEstimationResult
    ) -> pd.DataFrame:
        if result.status != "success":
            raise BiasEstimationError(
                f"拒绝补偿：估计状态为 '{result.status}'，仅 'success' 状态允许补偿"
            )
        if not all(math.isfinite(b) for b in result.bias_dps):
            raise BiasEstimationError(
                f"拒绝补偿：零偏包含非有限值 {result.bias_dps}"
            )
        if "device_id" in imu.columns and result.device_id is not None:
            imu_devices = set(int(d) for d in imu["device_id"].unique().tolist())
            if len(imu_devices) > 1:
                raise BiasEstimationError(
                    f"拒绝补偿：输入数据包含多个设备 ID {sorted(imu_devices)}"
                )
            if len(imu_devices) == 1:
                imu_device = imu_devices.pop()
                if imu_device != result.device_id:
                    raise BiasEstimationError(
                        f"拒绝补偿：设备 ID 不匹配（结果 device_id={result.device_id}，"
                        f"输入 device_id={imu_device}）"
                    )
        return self._apply_bias(imu, result.bias_dps)

    def run_ablation(self, imu: pd.DataFrame) -> dict[str, Any]:
        result = self.estimate(imu)
        a = imu.copy()
        a["compensation"] = "none"
        b = self._apply_bias(imu, result.bias_dps)
        b["compensation"] = "estimated_bias"
        wrong_bias = (
            result.bias_dps[0] + 10.0,
            result.bias_dps[1] + 10.0,
            result.bias_dps[2] + 10.0,
        )
        c = self._apply_bias(imu, wrong_bias)
        c["compensation"] = "wrong_bias_plus_10"
        return {
            "estimation": result,
            "A_no_compensation": a,
            "B_estimated_bias": b,
            "C_wrong_bias": c,
        }

    def update_data_provenance(
        self, data_provenance: dict[str, Any], result: BiasEstimationResult
    ) -> dict[str, Any]:
        updated = dict(data_provenance)
        updated["gyro_bias_calibration"] = result.to_dict()
        return updated


def main():
    parser = argparse.ArgumentParser(
        description="陀螺仪零偏估计与补偿 (C7.4.7-A2.1)"
    )
    parser.add_argument("--imu", required=True, help="输入 IMU CSV 文件路径")
    parser.add_argument("--output", help="输出 JSON 结果文件路径")
    parser.add_argument("--compensated", help="输出补偿后 IMU CSV 文件路径")
    parser.add_argument("--ablation-dir", help="输出消融实验目录路径")
    args = parser.parse_args()

    estimator = GyroBiasEstimator()
    result = estimator.estimate(args.imu)

    print(f"状态: {result.status}")
    print(f"零偏 (dps): [{result.bias_dps[0]:.4f}, {result.bias_dps[1]:.4f}, {result.bias_dps[2]:.4f}]")
    print(f"标准差 (dps): [{result.std_dps[0]:.4f}, {result.std_dps[1]:.4f}, {result.std_dps[2]:.4f}]")
    print(f"静止片段数: {result.stationary_segment_count}")
    print(f"有效样本数: {result.valid_sample_count}")
    print(f"有效静止时间: {result.valid_stationary_duration_ms} ms")
    if result.anomaly_reasons:
        print(f"异常: {result.anomaly_reasons}")

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)
        print(f"结果已保存: {args.output}")

    if args.compensated and result.status == "success":
        df = pd.read_csv(args.imu)
        compensated = estimator.apply_compensation(df, result)
        compensated.to_csv(args.compensated, index=False)
        print(f"补偿后数据已保存: {args.compensated}")

    if args.ablation_dir:
        ablation = estimator.run_ablation(pd.read_csv(args.imu))
        p = Path(args.ablation_dir)
        p.mkdir(parents=True, exist_ok=True)
        ablation["A_no_compensation"].to_csv(p / "A_no_compensation.csv", index=False)
        ablation["B_estimated_bias"].to_csv(p / "B_estimated_bias.csv", index=False)
        ablation["C_wrong_bias"].to_csv(p / "C_wrong_bias.csv", index=False)
        with open(p / "estimation_result.json", "w", encoding="utf-8") as f:
            json.dump(ablation["estimation"].to_dict(), f, indent=2, ensure_ascii=False)
        print(f"消融实验已保存: {args.ablation_dir}")


if __name__ == "__main__":
    main()
