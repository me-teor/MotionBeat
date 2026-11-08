"""gyro_bias_estimator.py 的自动化测试 (C7.4.7-A2.1)

覆盖:
- 已知零偏合成数据恢复 (50Hz / 100Hz)
- 多静止片段合并
- 运动数据不误选为静止
- 时间戳重复/倒退/断层
- NaN / Inf 非法输入
- 无静止片段
- 零偏过大
- 片段间不一致
- 多设备混合 (P1-03: 提前拒绝，不估计零偏)
- 缺 device_id 列 (P1-03)
- 无效 device_id (P1-03)
- 原始数据未被修改
- 校准元数据可追溯
- A/B/C 消融可复现
- 补偿数学正确性
- SHA-256 记录 (P1-01: 文件/DataFrame 双哈希)
- 空输入
- 静止检测 F1 >= 0.95
- apply_compensation 状态校验 (P1-02: 拒绝非 success 状态)
- apply_compensation 设备一致性校验 (P1-02/P1-03)
- 合成数据不标记 real_hw
"""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from gyro_bias_estimator import (
    GyroBiasEstimator,
    BiasEstimationResult,
    BiasEstimationError,
    StationarySegment,
    PARAM_VERSION,
    _compute_sha256_from_dataframe,
)


def _make_stationary_df(
    n_samples: int = 100,
    interval_ms: int = 20,
    bias_dps: tuple[float, float, float] = (1.0, -3.1, -1.05),
    start_ms: int = 0,
    device_id: int = 1,
) -> pd.DataFrame:
    rows = []
    for i in range(n_samples):
        t = start_ms + i * interval_ms
        rows.append({
            "device_id": device_id,
            "sequence": i + 1,
            "timestamp_ms": t,
            "ax_g": 0.0,
            "ay_g": 0.0,
            "az_g": 1.0,
            "gx_dps": bias_dps[0],
            "gy_dps": bias_dps[1],
            "gz_dps": bias_dps[2],
        })
    return pd.DataFrame(rows)


def _make_motion_df(
    n_samples: int = 50,
    interval_ms: int = 20,
    start_ms: int = 0,
    device_id: int = 1,
) -> pd.DataFrame:
    rows = []
    for i in range(n_samples):
        t = start_ms + i * interval_ms
        rows.append({
            "device_id": device_id,
            "sequence": i + 1,
            "timestamp_ms": t,
            "ax_g": 2.0 * math.sin(2 * math.pi * i / 10),
            "ay_g": 2.0 * math.cos(2 * math.pi * i / 10),
            "az_g": 1.0,
            "gx_dps": 100.0 * math.sin(2 * math.pi * i / 10),
            "gy_dps": 100.0 * math.cos(2 * math.pi * i / 10),
            "gz_dps": 50.0,
        })
    return pd.DataFrame(rows)


def _make_ground_truth_data(
    interval_ms: int = 20,
    bias_dps: tuple[float, float, float] = (1.0, -3.1, -1.05),
) -> tuple[pd.DataFrame, list[bool]]:
    parts: list[dict] = []
    masks: list[bool] = []
    seq = 0
    t = 0

    segments = [
        ("stationary", 1200),
        ("motion", 600),
        ("stationary", 1000),
        ("motion", 600),
        ("stationary", 800),
    ]

    for seg_type, duration_ms in segments:
        n = duration_ms // interval_ms
        for i in range(n):
            if seg_type == "stationary":
                parts.append({
                    "device_id": 1, "sequence": seq + 1, "timestamp_ms": t,
                    "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                    "gx_dps": bias_dps[0], "gy_dps": bias_dps[1], "gz_dps": bias_dps[2],
                })
                masks.append(True)
            else:
                parts.append({
                    "device_id": 1, "sequence": seq + 1, "timestamp_ms": t,
                    "ax_g": 2.0 * math.sin(2 * math.pi * i / 10),
                    "ay_g": 2.0 * math.cos(2 * math.pi * i / 10),
                    "az_g": 1.0,
                    "gx_dps": 100.0 * math.sin(2 * math.pi * i / 10),
                    "gy_dps": 100.0 * math.cos(2 * math.pi * i / 10),
                    "gz_dps": 50.0,
                })
                masks.append(False)
            seq += 1
            t += interval_ms

    return pd.DataFrame(parts), masks


def _compute_f1(detected: list[bool], truth: list[bool]) -> float:
    tp = sum(d and g for d, g in zip(detected, truth))
    fp = sum(d and not g for d, g in zip(detected, truth))
    fn = sum(not d and g for d, g in zip(detected, truth))
    denom = 2 * tp + fp + fn
    if denom == 0:
        return 1.0
    return 2 * tp / denom


class GyroBiasEstimatorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_known_bias_50hz(self):
        bias = (1.0, -3.1, -1.05)
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=bias)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "success")
        for i in range(3):
            self.assertAlmostEqual(result.bias_dps[i], bias[i], places=6)
        bias_err = math.sqrt(sum((result.bias_dps[i] - bias[i]) ** 2 for i in range(3)))
        self.assertLess(bias_err, 0.5)

    def test_known_bias_100hz(self):
        bias = (0.5, 2.0, -0.8)
        df = _make_stationary_df(n_samples=200, interval_ms=10, bias_dps=bias)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "success")
        for i in range(3):
            self.assertAlmostEqual(result.bias_dps[i], bias[i], places=6)
        bias_err = math.sqrt(sum((result.bias_dps[i] - bias[i]) ** 2 for i in range(3)))
        self.assertLess(bias_err, 0.5)

    def test_multiple_stationary_segments(self):
        bias = (1.0, -3.1, -1.05)
        stat1 = _make_stationary_df(n_samples=60, interval_ms=20, bias_dps=bias)
        motion = _make_motion_df(n_samples=30, interval_ms=20, start_ms=1200)
        stat2 = _make_stationary_df(
            n_samples=50, interval_ms=20, bias_dps=bias, start_ms=1800
        )
        df = pd.concat([stat1, motion, stat2], ignore_index=True)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "success")
        self.assertGreaterEqual(result.stationary_segment_count, 2)
        for i in range(3):
            self.assertAlmostEqual(result.bias_dps[i], bias[i], places=4)

    def test_motion_not_detected_as_stationary(self):
        df = _make_motion_df(n_samples=200, interval_ms=20)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "no_stationary")
        self.assertEqual(result.stationary_segment_count, 0)

    def test_duplicate_timestamps(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50, "timestamp_ms"] = df.loc[49, "timestamp_ms"]
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertTrue(any("duplicate_timestamps" in a for a in result.anomaly_reasons))

    def test_regressive_timestamps(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50, "timestamp_ms"] = df.loc[49, "timestamp_ms"] - 100
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertTrue(any("regressive_timestamps" in a for a in result.anomaly_reasons))

    def test_time_gaps(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50:, "timestamp_ms"] = df.loc[50:, "timestamp_ms"] + 500
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertTrue(any("time_gaps" in a for a in result.anomaly_reasons))

    def test_nan_values(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[10, "gx_dps"] = float("nan")
        df.loc[20, "ay_g"] = float("nan")
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertTrue(any("invalid_samples" in a for a in result.anomaly_reasons))

    def test_inf_values(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[10, "gx_dps"] = float("inf")
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertTrue(any("invalid_samples" in a for a in result.anomaly_reasons))

    def test_no_stationary_segments(self):
        df = _make_motion_df(n_samples=300, interval_ms=20)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "no_stationary")
        self.assertEqual(result.stationary_segment_count, 0)
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))

    def test_excessive_bias(self):
        estimator = GyroBiasEstimator(
            gyro_norm_threshold_dps=100.0,
            max_bias_norm_dps=50.0,
        )
        bias = (60.0, 0.0, 0.0)
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=bias)
        result = estimator.estimate(df)
        self.assertEqual(result.status, "excessive_bias")

    def test_inconsistent_segments(self):
        bias1 = (1.0, 0.0, 0.0)
        bias2 = (8.0, 0.0, 0.0)
        stat1 = _make_stationary_df(n_samples=60, interval_ms=20, bias_dps=bias1)
        motion = _make_motion_df(n_samples=30, interval_ms=20, start_ms=1200)
        stat2 = _make_stationary_df(
            n_samples=60, interval_ms=20, bias_dps=bias2, start_ms=1800
        )
        df = pd.concat([stat1, motion, stat2], ignore_index=True)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "inconsistent_segments")
        self.assertEqual(result.stationary_segment_count, 2)

    def test_mixed_devices(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50:, "device_id"] = 2
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "mixed_devices")
        self.assertIsNone(result.device_id)
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))
        self.assertEqual(result.stationary_segment_count, 0)

    def test_original_data_not_modified(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, -3.1, -1.05))
        original = df.copy()
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        compensated = estimator.apply_compensation(df, result)
        pd.testing.assert_frame_equal(df, original)

    def test_metadata_traceable(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        d = result.to_dict()
        self.assertIn("status", d)
        self.assertIn("bias_dps", d)
        self.assertIn("std_dps", d)
        self.assertIn("stationary_segment_count", d)
        self.assertIn("valid_sample_count", d)
        self.assertIn("valid_stationary_duration_ms", d)
        self.assertIn("anomaly_reasons", d)
        self.assertIn("param_version", d)
        self.assertIn("device_id", d)
        self.assertIn("raw_file_sha256", d)
        self.assertIn("data_content_sha256", d)
        self.assertIn("digest_source", d)
        self.assertIn("segment_details", d)
        self.assertEqual(d["param_version"], PARAM_VERSION)
        self.assertGreater(len(d["data_content_sha256"]), 0)

    def test_ablation_a_b_c(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, -3.1, -1.05))
        estimator = GyroBiasEstimator()
        ablation = estimator.run_ablation(df)
        self.assertIn("A_no_compensation", ablation)
        self.assertIn("B_estimated_bias", ablation)
        self.assertIn("C_wrong_bias", ablation)
        self.assertIn("estimation", ablation)
        a = ablation["A_no_compensation"]
        b = ablation["B_estimated_bias"]
        c = ablation["C_wrong_bias"]
        self.assertEqual(a["compensation"].iloc[0], "none")
        self.assertEqual(b["compensation"].iloc[0], "estimated_bias")
        self.assertEqual(c["compensation"].iloc[0], "wrong_bias_plus_10")
        self.assertAlmostEqual(b["gx_dps"].iloc[0], 0.0, places=6)
        self.assertAlmostEqual(c["gx_dps"].iloc[0], -10.0, places=6)

    def test_compensation_correctness(self):
        bias = (1.0, -3.1, -1.05)
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=bias)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "success")
        compensated = estimator.apply_compensation(df, result)
        for i in range(len(compensated)):
            self.assertAlmostEqual(compensated["gx_dps"].iloc[i], 0.0, places=6)
            self.assertAlmostEqual(compensated["gy_dps"].iloc[i], 0.0, places=6)
            self.assertAlmostEqual(compensated["gz_dps"].iloc[i], 0.0, places=6)

    def test_sha256_recorded(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        expected_sha = _compute_sha256_from_dataframe(df)
        self.assertEqual(result.data_content_sha256, expected_sha)

    def test_empty_input(self):
        df = pd.DataFrame(columns=[
            "device_id", "sequence", "timestamp_ms",
            "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"
        ])
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "invalid_input")
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))

    def test_stationary_detection_f1(self):
        df, gt_mask = _make_ground_truth_data(interval_ms=20, bias_dps=(1.0, -3.1, -1.05))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        detected = [False] * len(df)
        for seg in result.segments:
            for i in range(seg.start_idx, seg.end_idx + 1):
                detected[i] = True
        f1 = _compute_f1(detected, gt_mask)
        self.assertGreaterEqual(f1, 0.95, f"F1={f1:.4f} < 0.95")

    def test_update_data_provenance(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        original_provenance = {"existing_key": "existing_value"}
        updated = estimator.update_data_provenance(original_provenance, result)
        self.assertIn("gyro_bias_calibration", updated)
        self.assertIn("existing_key", updated)
        self.assertEqual(updated["existing_key"], "existing_value")
        self.assertEqual(updated["gyro_bias_calibration"]["status"], "success")

    def test_cli_output_json(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        imu_path = self.tmp_path / "imu.csv"
        df.to_csv(imu_path, index=False)
        out_path = self.tmp_path / "result.json"
        estimator = GyroBiasEstimator()
        result = estimator.estimate(str(imu_path))
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)
        with open(out_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(loaded["status"], "success")
        self.assertEqual(loaded["bias_dps"], [1.0, 0.0, 0.0])


class Sha256DualHashTests(unittest.TestCase):
    """P1-01: SHA-256 文件/DataFrame 双哈希测试。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_sha256_file_input_records_file_hash(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        imu_path = self.tmp_path / "imu.csv"
        df.to_csv(imu_path, index=False)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(str(imu_path))
        self.assertGreater(len(result.raw_file_sha256), 0)
        self.assertEqual(result.digest_source, "file")
        self.assertGreater(len(result.data_content_sha256), 0)

    def test_sha256_dataframe_input_empty_file_hash(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.raw_file_sha256, "")
        self.assertEqual(result.digest_source, "dataframe")
        self.assertGreater(len(result.data_content_sha256), 0)

    def test_sha256_data_content_consistent_across_inputs(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        imu_path = self.tmp_path / "imu.csv"
        df.to_csv(imu_path, index=False)
        df_loaded = pd.read_csv(imu_path)
        estimator = GyroBiasEstimator()
        result_df = estimator.estimate(df_loaded)
        result_file = estimator.estimate(str(imu_path))
        self.assertEqual(result_df.data_content_sha256, result_file.data_content_sha256)

    def test_sha256_file_hash_changes_on_byte_modification(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        imu_path = self.tmp_path / "imu.csv"
        df.to_csv(imu_path, index=False)
        estimator = GyroBiasEstimator()
        result1 = estimator.estimate(str(imu_path))
        df2 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(2.0, 0.0, 0.0))
        imu_path2 = self.tmp_path / "imu2.csv"
        df2.to_csv(imu_path2, index=False)
        result2 = estimator.estimate(str(imu_path2))
        self.assertNotEqual(result1.raw_file_sha256, result2.raw_file_sha256)

    def test_sha256_data_content_stable_across_calls(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result1 = estimator.estimate(df)
        result2 = estimator.estimate(df)
        self.assertEqual(result1.data_content_sha256, result2.data_content_sha256)

    def test_sha256_data_content_changes_on_data_modification(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result1 = estimator.estimate(df)
        df_modified = df.copy()
        df_modified.loc[0, "gx_dps"] = 99.0
        result2 = estimator.estimate(df_modified)
        self.assertNotEqual(result1.data_content_sha256, result2.data_content_sha256)

    def test_sha256_metadata_roundtrip(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        d = result.to_dict()
        self.assertIn("raw_file_sha256", d)
        self.assertIn("data_content_sha256", d)
        self.assertIn("digest_source", d)
        self.assertEqual(d["raw_file_sha256"], result.raw_file_sha256)
        self.assertEqual(d["data_content_sha256"], result.data_content_sha256)
        self.assertEqual(d["digest_source"], result.digest_source)


class ApplyCompensationValidationTests(unittest.TestCase):
    """P1-02: apply_compensation 状态校验测试。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_apply_compensation_rejects_no_stationary(self):
        df = _make_motion_df(n_samples=300, interval_ms=20)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "no_stationary")
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, result)

    def test_apply_compensation_rejects_mixed_devices(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50:, "device_id"] = 2
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "mixed_devices")
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, result)

    def test_apply_compensation_rejects_insufficient_duration(self):
        estimator = GyroBiasEstimator(min_total_stationary_ms=10000)
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        result = estimator.estimate(df)
        self.assertEqual(result.status, "insufficient_duration")
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, result)

    def test_apply_compensation_rejects_excessive_bias(self):
        estimator = GyroBiasEstimator(
            gyro_norm_threshold_dps=100.0,
            max_bias_norm_dps=50.0,
        )
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(60.0, 0.0, 0.0))
        result = estimator.estimate(df)
        self.assertEqual(result.status, "excessive_bias")
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, result)

    def test_apply_compensation_rejects_inconsistent_segments(self):
        bias1 = (1.0, 0.0, 0.0)
        bias2 = (8.0, 0.0, 0.0)
        stat1 = _make_stationary_df(n_samples=60, interval_ms=20, bias_dps=bias1)
        motion = _make_motion_df(n_samples=30, interval_ms=20, start_ms=1200)
        stat2 = _make_stationary_df(
            n_samples=60, interval_ms=20, bias_dps=bias2, start_ms=1800
        )
        df = pd.concat([stat1, motion, stat2], ignore_index=True)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "inconsistent_segments")
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, result)

    def test_apply_compensation_rejects_non_finite_bias(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        synthetic_result = BiasEstimationResult(
            status="success",
            bias_dps=(float("nan"), 0.0, 0.0),
            std_dps=(0.0, 0.0, 0.0),
            stationary_segment_count=1,
            valid_sample_count=100,
            valid_stationary_duration_ms=2000,
            anomaly_reasons=[],
            param_version=PARAM_VERSION,
            segments=[],
            device_id=1,
            raw_file_sha256="",
            data_content_sha256="",
            digest_source="dataframe",
        )
        estimator = GyroBiasEstimator()
        with self.assertRaises(BiasEstimationError):
            estimator.apply_compensation(df, synthetic_result)

    def test_apply_compensation_rejects_device_mismatch(self):
        df1 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=1)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df1)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.device_id, 1)
        df2 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=2)
        with self.assertRaises(BiasEstimationError) as ctx:
            estimator.apply_compensation(df2, result)
        self.assertIn("设备 ID 不匹配", str(ctx.exception))


class MultiDeviceTests(unittest.TestCase):
    """P1-03: 多设备/缺设备/无效设备测试。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_single_device_normal(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=1)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.device_id, 1)

    def test_mixed_devices_no_bias_estimated(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df.loc[50:, "device_id"] = 2
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "mixed_devices")
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))
        self.assertEqual(result.stationary_segment_count, 0)
        self.assertIsNone(result.device_id)

    def test_two_devices_estimated_separately(self):
        bias1 = (1.0, 0.0, 0.0)
        bias2 = (5.0, -2.0, 3.0)
        df1 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=bias1, device_id=1)
        df2 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=bias2, device_id=2)
        estimator = GyroBiasEstimator()
        result1 = estimator.estimate(df1)
        result2 = estimator.estimate(df2)
        self.assertEqual(result1.status, "success")
        self.assertEqual(result2.status, "success")
        self.assertEqual(result1.device_id, 1)
        self.assertEqual(result2.device_id, 2)
        for i in range(3):
            self.assertAlmostEqual(result1.bias_dps[i], bias1[i], places=6)
            self.assertAlmostEqual(result2.bias_dps[i], bias2[i], places=6)

    def test_missing_device_id_column(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        df = df.drop(columns=["device_id"])
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "missing_device_id")
        self.assertIsNone(result.device_id)
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))

    def test_invalid_device_id(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=0)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "invalid_device_id")
        self.assertIsNone(result.device_id)
        self.assertEqual(result.bias_dps, (0.0, 0.0, 0.0))

    def test_invalid_device_id_negative(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=-1)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        self.assertEqual(result.status, "invalid_device_id")
        self.assertIsNone(result.device_id)

    def test_apply_compensation_rejects_multi_device_input(self):
        df1 = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0), device_id=1)
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df1)
        self.assertEqual(result.status, "success")
        mixed_df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        mixed_df.loc[50:, "device_id"] = 2
        with self.assertRaises(BiasEstimationError) as ctx:
            estimator.apply_compensation(mixed_df, result)
        self.assertIn("多个设备", str(ctx.exception))

    def test_synthetic_data_not_marked_real_hw(self):
        df = _make_stationary_df(n_samples=100, interval_ms=20, bias_dps=(1.0, 0.0, 0.0))
        estimator = GyroBiasEstimator()
        result = estimator.estimate(df)
        d = result.to_dict()
        self.assertNotIn("calibration_source", d)
        updated = estimator.update_data_provenance({}, result)
        self.assertNotIn("calibration_source", updated["gyro_bias_calibration"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
