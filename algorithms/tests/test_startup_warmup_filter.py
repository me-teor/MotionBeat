"""startup_warmup_filter.py 的自动化测试 (C7.4.7-A2.2)

覆盖:
- 单设备正常预热
- N=0 / N=20 / N 大于样本数
- STATUS/ACK 穿插不推进计数
- seq 不连续 / seq16 回绕 / 重复 IMU
- 旧 connection_gen 迟到事件
- 新 boot_id / 相同 boot_id 重连 / 缺失 boot_id
- Stream 重启但 boot_id 不变
- 两设备独立预热
- 时间戳重复/倒退
- 非法设备 ID
- 原始输入未被修改
- 过滤统计及旁车记录一致
- A2.1 不接收被过滤样本
- 合成启动事件与真实设备事件严格区分
- 50Hz / 100Hz 不同采样率
- 空输入 / 缺列
- update_data_provenance
"""

import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from startup_warmup_filter import (
    StartupWarmupFilter,
    StartupWarmupConfig,
    ImuSample,
    NonImuMessage,
    WarmupDecision,
    WarmupState,
    MessageType,
    FilterReason,
    FilterResult,
    WarmupStatistics,
    DeviceWarmupStats,
    PARAM_VERSION,
    BLE_SEQ_MODULO,
)
from gyro_bias_estimator import GyroBiasEstimator


def _make_imu_df(
    n_samples: int = 30,
    interval_ms: int = 20,
    device_id: int = 1,
    start_seq: int = 0,
    start_ms: int = 0,
    bias_dps: tuple[float, float, float] = (1.0, 0.0, 0.0),
) -> pd.DataFrame:
    rows = []
    for i in range(n_samples):
        rows.append({
            "device_id": device_id,
            "sequence": start_seq + i,
            "timestamp_ms": start_ms + i * interval_ms,
            "ax_g": 0.0,
            "ay_g": 0.0,
            "az_g": 1.0,
            "gx_dps": bias_dps[0],
            "gy_dps": bias_dps[1],
            "gz_dps": bias_dps[2],
        })
    return pd.DataFrame(rows)


def _make_sample(
    device_id: int = 1,
    seq: int = 0,
    timestamp_ms: int = 0,
    boot_id: int | None = 1,
    connection_gen: int = 0,
) -> ImuSample:
    return ImuSample(
        device_id=device_id,
        seq=seq,
        timestamp_ms=timestamp_ms,
        ax_g=0.0, ay_g=0.0, az_g=1.0,
        gx_dps=1.0, gy_dps=0.0, gz_dps=0.0,
        boot_id=boot_id,
        connection_gen=connection_gen,
    )


class StartupWarmupBasicTests(unittest.TestCase):
    """基础预热场景测试。"""

    def test_single_device_normal_warmup(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=25, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 5)
        self.assertEqual(result.statistics.warmup_filtered_count, 20)
        self.assertEqual(result.statistics.passed_count, 5)
        self.assertEqual(result.statistics.rejected_count, 0)

    def test_n_zero_all_pass(self):
        config = StartupWarmupConfig(warmup_imu_samples=0)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 30)
        self.assertEqual(result.statistics.warmup_filtered_count, 0)
        self.assertEqual(result.statistics.passed_count, 30)

    def test_n_20_exact(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=20, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertEqual(result.statistics.warmup_filtered_count, 20)

    def test_n_greater_than_samples(self):
        config = StartupWarmupConfig(warmup_imu_samples=100)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertEqual(result.statistics.warmup_filtered_count, 30)

    def test_50hz_warmup(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=50, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 30)
        self.assertEqual(result.statistics.warmup_filtered_count, 20)

    def test_100hz_warmup(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=50, interval_ms=10)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 30)
        self.assertEqual(result.statistics.warmup_filtered_count, 20)

    def test_empty_input(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = pd.DataFrame(columns=[
            "device_id", "sequence", "timestamp_ms",
            "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"
        ])
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertEqual(result.original_count, 0)

    def test_missing_columns(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = pd.DataFrame({"device_id": [1], "timestamp_ms": [0]})
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertEqual(result.statistics.rejected_count, 1)


class MessageCountingTests(unittest.TestCase):
    """IMU_SAMPLE 计数逻辑测试。"""

    def test_status_ack_interleaved(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        for i in range(3):
            decision = filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20))
            self.assertFalse(decision.allow)
            self.assertEqual(decision.reason, FilterReason.WARMUP_FILTERED)
        status_msg = NonImuMessage(device_id=1, message_type=MessageType.STATUS, seq=100, boot_id=1)
        status_decision = filt.process_non_imu_message(status_msg)
        self.assertFalse(status_decision.allow)
        self.assertEqual(status_decision.reason, FilterReason.NON_IMU_MESSAGE)
        self.assertEqual(status_decision.valid_imu_count, 3)
        ack_msg = NonImuMessage(device_id=1, message_type=MessageType.ACK, seq=101, boot_id=1)
        ack_decision = filt.process_non_imu_message(ack_msg)
        self.assertEqual(ack_decision.valid_imu_count, 3)
        for i in range(3, 5):
            decision = filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20))
            self.assertFalse(decision.allow)
        decision = filt.process_imu_sample(_make_sample(seq=5, timestamp_ms=5 * 20))
        self.assertTrue(decision.allow)
        self.assertEqual(decision.state, WarmupState.READY)

    def test_seq_discontinuity(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0))
        self.assertEqual(decision.valid_imu_count, 1)
        decision = filt.process_imu_sample(_make_sample(seq=50, timestamp_ms=20))
        self.assertEqual(decision.valid_imu_count, 2)
        decision = filt.process_imu_sample(_make_sample(seq=200, timestamp_ms=40))
        self.assertEqual(decision.valid_imu_count, 3)
        decision = filt.process_imu_sample(_make_sample(seq=300, timestamp_ms=60))
        self.assertTrue(decision.allow)
        self.assertEqual(decision.valid_imu_count, 4)

    def test_seq16_wraparound(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=BLE_SEQ_MODULO - 2, timestamp_ms=0))
        self.assertEqual(decision.valid_imu_count, 1)
        decision = filt.process_imu_sample(_make_sample(seq=BLE_SEQ_MODULO - 1, timestamp_ms=20))
        self.assertEqual(decision.valid_imu_count, 2)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=40))
        self.assertEqual(decision.valid_imu_count, 3)
        decision = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=60))
        self.assertTrue(decision.allow)
        self.assertEqual(decision.valid_imu_count, 4)

    def test_duplicate_imu_sample(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0))
        filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=20))
        decision = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=40))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.DUPLICATE_SEQ)
        self.assertEqual(decision.valid_imu_count, 2)
        decision = filt.process_imu_sample(_make_sample(seq=2, timestamp_ms=40))
        self.assertEqual(decision.valid_imu_count, 3)
        decision = filt.process_imu_sample(_make_sample(seq=3, timestamp_ms=60))
        self.assertTrue(decision.allow)


class DeviceIdentityTests(unittest.TestCase):
    """设备身份与启动周期测试。"""

    def test_stale_connection_gen(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=2))
        decision = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=20, connection_gen=1))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.STALE_CONNECTION)

    def test_new_boot_id_new_warmup(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        for i in range(5):
            filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20, boot_id=1))
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=100, boot_id=2))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.WARMUP_FILTERED)
        self.assertEqual(decision.valid_imu_count, 1)

    def test_same_boot_id_reconnect_no_redrop(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        for i in range(3):
            filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20, boot_id=1, connection_gen=0))
        decision = filt.process_imu_sample(_make_sample(seq=3, timestamp_ms=60, boot_id=1, connection_gen=0))
        self.assertTrue(decision.allow)
        decision = filt.process_imu_sample(_make_sample(seq=4, timestamp_ms=80, boot_id=1, connection_gen=1))
        self.assertTrue(decision.allow)
        self.assertEqual(decision.reason, FilterReason.PASSED)

    def test_stream_restart_same_boot_id(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        for i in range(5):
            filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20, boot_id=1, connection_gen=0))
        decision = filt.process_imu_sample(_make_sample(seq=5, timestamp_ms=100, boot_id=1, connection_gen=1))
        self.assertTrue(decision.allow)
        self.assertEqual(decision.reason, FilterReason.PASSED)

    def test_missing_boot_id(self):
        config = StartupWarmupConfig(warmup_imu_samples=3, require_boot_id=True)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, boot_id=None))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.MISSING_BOOT_ID)

    def test_missing_boot_id_fallback(self):
        config = StartupWarmupConfig(warmup_imu_samples=3, require_boot_id=False, fallback_mode=True)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, boot_id=None))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.WARMUP_FILTERED)

    def test_two_devices_independent(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        for i in range(3):
            d1 = filt.process_imu_sample(_make_sample(device_id=1, seq=i, timestamp_ms=i * 20, boot_id=1))
            d2 = filt.process_imu_sample(_make_sample(device_id=2, seq=i, timestamp_ms=i * 20, boot_id=1))
            self.assertFalse(d1.allow)
            self.assertFalse(d2.allow)
        d1 = filt.process_imu_sample(_make_sample(device_id=1, seq=3, timestamp_ms=60, boot_id=1))
        d2 = filt.process_imu_sample(_make_sample(device_id=2, seq=3, timestamp_ms=60, boot_id=1))
        self.assertTrue(d1.allow)
        self.assertTrue(d2.allow)

    def test_invalid_device_id(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(device_id=0, seq=0, timestamp_ms=0))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.INVALID_DEVICE_ID)
        decision = filt.process_imu_sample(_make_sample(device_id=-1, seq=0, timestamp_ms=0))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.INVALID_DEVICE_ID)


class TimestampAnomalyTests(unittest.TestCase):
    """时间戳异常测试。"""

    def test_timestamp_duplicate(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=100))
        decision = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=100))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.TIMESTAMP_DUPLICATE)

    def test_timestamp_regressive(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=200))
        decision = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=100))
        self.assertFalse(decision.allow)
        self.assertEqual(decision.reason, FilterReason.TIMESTAMP_REGRESSIVE)


class DataProtectionTests(unittest.TestCase):
    """原始数据保护测试。"""

    def test_original_input_not_modified(self):
        config = StartupWarmupConfig(warmup_imu_samples=10)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        original = df.copy()
        result = filt.filter_dataframe(df, boot_id=1)
        pd.testing.assert_frame_equal(df, original)

    def test_passed_df_is_copy(self):
        config = StartupWarmupConfig(warmup_imu_samples=10)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        if len(result.passed_df) > 0:
            result.passed_df.iloc[0, result.passed_df.columns.get_loc("gx_dps")] = 999.0
            self.assertNotEqual(df.iloc[20, df.columns.get_loc("gx_dps")], 999.0)


class StatisticsTests(unittest.TestCase):
    """过滤统计及旁车记录测试。"""

    def test_filter_statistics_consistent(self):
        config = StartupWarmupConfig(warmup_imu_samples=10)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        s = result.statistics
        self.assertEqual(s.total_samples, 30)
        self.assertEqual(s.passed_count, 20)
        self.assertEqual(s.warmup_filtered_count, 10)
        self.assertEqual(s.rejected_count, 0)
        self.assertEqual(s.passed_count + s.warmup_filtered_count + s.rejected_count, s.total_samples)
        self.assertIn(1, s.per_device)
        dev_stats = s.per_device[1]
        self.assertEqual(dev_stats.valid_imu_count, 30)
        self.assertEqual(dev_stats.filtered_count, 10)
        self.assertEqual(dev_stats.passed_count, 20)

    def test_filter_reasons_recorded(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        rows = []
        for i in range(5):
            rows.append({
                "device_id": 1, "sequence": i, "timestamp_ms": i * 20,
                "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                "gx_dps": 1.0, "gy_dps": 0.0, "gz_dps": 0.0,
            })
        rows.append({
            "device_id": 1, "sequence": 2, "timestamp_ms": 100,
            "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
            "gx_dps": 1.0, "gy_dps": 0.0, "gz_dps": 0.0,
        })
        df = pd.DataFrame(rows)
        result = filt.filter_dataframe(df, boot_id=1)
        s = result.statistics
        self.assertIn("warmup_filtered", s.filter_reasons)
        self.assertIn("duplicate_seq", s.filter_reasons)

    def test_param_version_recorded(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=10, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(result.param_version, PARAM_VERSION)
        self.assertEqual(result.statistics.param_version, PARAM_VERSION)

    def test_update_data_provenance(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=10, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        original_provenance = {"existing_key": "value"}
        updated = filt.update_data_provenance(original_provenance, result.statistics)
        self.assertIn("startup_warmup_filter", updated)
        self.assertIn("existing_key", updated)
        self.assertEqual(updated["existing_key"], "value")


class A21IntegrationTests(unittest.TestCase):
    """A2.1 集成测试。"""

    def test_a21_does_not_receive_filtered_samples(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        bias = (5.0, -3.0, 2.0)
        rows = []
        for i in range(30):
            rows.append({
                "device_id": 1, "sequence": i, "timestamp_ms": i * 20,
                "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                "gx_dps": 100.0, "gy_dps": 100.0, "gz_dps": 100.0,
            })
        for i in range(30, 100):
            rows.append({
                "device_id": 1, "sequence": i, "timestamp_ms": i * 20,
                "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                "gx_dps": bias[0], "gy_dps": bias[1], "gz_dps": bias[2],
            })
        df = pd.DataFrame(rows)
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 80)
        estimator = GyroBiasEstimator()
        cal_result = estimator.estimate(result.passed_df)
        self.assertEqual(cal_result.status, "success")
        for i in range(3):
            self.assertAlmostEqual(cal_result.bias_dps[i], bias[i], places=6)

    def test_a21_device_id_preserved(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=20, interval_ms=20, device_id=3)
        result = filt.filter_dataframe(df, boot_id=1)
        estimator = GyroBiasEstimator()
        cal_result = estimator.estimate(result.passed_df)
        self.assertEqual(cal_result.device_id, 3)


class SyntheticDataTests(unittest.TestCase):
    """合成数据与真实硬件区分测试。"""

    def test_synthetic_not_marked_real_hw(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=10, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        d = result.to_dict()
        self.assertNotIn("calibration_source", d)
        updated = filt.update_data_provenance({}, result.statistics)
        self.assertNotIn("calibration_source", updated["startup_warmup_filter"])

    def test_synthetic_boot_id_flagged(self):
        config = StartupWarmupConfig(warmup_imu_samples=5, fallback_mode=False)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=10, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=None)
        self.assertEqual(len(result.passed_df), 5)
        for dev_stats in result.statistics.per_device.values():
            self.assertTrue(dev_stats.synthetic_boot_id)

    def test_real_boot_id_not_flagged(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=10, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=42)
        for dev_stats in result.statistics.per_device.values():
            self.assertFalse(dev_stats.synthetic_boot_id)


class DecisionFieldsTests(unittest.TestCase):
    """WarmupDecision 字段完整性测试。"""

    def test_decision_contains_all_fields(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, boot_id=1, connection_gen=0))
        self.assertIsInstance(decision, WarmupDecision)
        self.assertFalse(decision.allow)
        self.assertEqual(decision.state, WarmupState.WARMING_UP)
        self.assertEqual(decision.reason, FilterReason.WARMUP_FILTERED)
        self.assertEqual(decision.device_id, 1)
        self.assertEqual(decision.boot_id, 1)
        self.assertEqual(decision.connection_gen, 0)
        self.assertEqual(decision.valid_imu_count, 1)
        self.assertEqual(decision.filtered_count, 1)
        self.assertEqual(decision.rejected_count, 0)
        self.assertEqual(decision.config.warmup_imu_samples, 3)

    def test_decision_to_dict(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        decision = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0))
        d = decision.to_dict()
        self.assertIn("allow", d)
        self.assertIn("state", d)
        self.assertIn("reason", d)
        self.assertIn("device_id", d)
        self.assertIn("boot_id", d)
        self.assertIn("connection_gen", d)
        self.assertIn("valid_imu_count", d)
        self.assertIn("filtered_count", d)
        self.assertIn("rejected_count", d)


class CliTests(unittest.TestCase):
    """CLI 接口测试。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_filter_output(self):
        df = _make_imu_df(n_samples=30, interval_ms=20)
        imu_path = self.tmp_path / "imu.csv"
        df.to_csv(imu_path, index=False)
        out_path = self.tmp_path / "filtered.csv"
        report_path = self.tmp_path / "report.json"
        import subprocess
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "tools" / "startup_warmup_filter.py"),
             "--imu", str(imu_path), "--output", str(out_path),
             "--report", str(report_path), "--warmup-samples", "10", "--boot-id", "1"],
            capture_output=True, text=True, cwd=str(Path(__file__).parent.parent.parent)
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        filtered_df = pd.read_csv(out_path)
        self.assertEqual(len(filtered_df), 20)
        import json
        with open(report_path, "r", encoding="utf-8") as f:
            report = json.load(f)
        self.assertEqual(report["passed_count"], 20)
        self.assertEqual(report["original_count"], 30)


class StaleNonImuCountingTests(unittest.TestCase):
    """P1-01: 旧连接非 IMU 事件统计一致性测试。"""

    def test_stale_status_not_counted_as_non_imu(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=2))
        stale_msg = NonImuMessage(
            device_id=1, message_type=MessageType.STATUS, seq=100, boot_id=1, connection_gen=1,
        )
        decision = filt.process_non_imu_message(stale_msg)
        self.assertEqual(decision.reason, FilterReason.STALE_CONNECTION)
        state = filt._device_states[(1, 1)]
        self.assertEqual(state.non_imu_count, 0)
        self.assertEqual(state.rejected_count, 1)

    def test_stale_ack_not_counted_as_non_imu(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=2))
        stale_msg = NonImuMessage(
            device_id=1, message_type=MessageType.ACK, seq=100, boot_id=1, connection_gen=1,
        )
        decision = filt.process_non_imu_message(stale_msg)
        self.assertEqual(decision.reason, FilterReason.STALE_CONNECTION)
        state = filt._device_states[(1, 1)]
        self.assertEqual(state.non_imu_count, 0)
        self.assertEqual(state.rejected_count, 1)

    def test_current_status_counted_as_non_imu(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=0))
        msg = NonImuMessage(
            device_id=1, message_type=MessageType.STATUS, seq=100, boot_id=1, connection_gen=0,
        )
        decision = filt.process_non_imu_message(msg)
        self.assertEqual(decision.reason, FilterReason.NON_IMU_MESSAGE)
        state = filt._device_states[(1, 1)]
        self.assertEqual(state.non_imu_count, 1)
        self.assertEqual(state.rejected_count, 0)

    def test_stale_non_imu_does_not_advance_warmup(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=1))
        stale_msg = NonImuMessage(
            device_id=1, message_type=MessageType.STATUS, seq=100, boot_id=1, connection_gen=0,
        )
        filt.process_non_imu_message(stale_msg)
        state = filt._device_states[(1, 1)]
        self.assertEqual(state.valid_imu_count, 1)

    def test_stale_non_imu_does_not_change_state(self):
        config = StartupWarmupConfig(warmup_imu_samples=2)
        filt = StartupWarmupFilter(config)
        for i in range(3):
            filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20, connection_gen=1))
        state_before = filt._device_states[(1, 1)].state
        stale_msg = NonImuMessage(
            device_id=1, message_type=MessageType.STATUS, seq=100, boot_id=1, connection_gen=0,
        )
        filt.process_non_imu_message(stale_msg)
        state_after = filt._device_states[(1, 1)].state
        self.assertEqual(state_before, state_after)

    def test_stale_imu_and_non_imu_both_rejected(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0, connection_gen=2))
        d1 = filt.process_imu_sample(_make_sample(seq=1, timestamp_ms=20, connection_gen=1))
        self.assertEqual(d1.reason, FilterReason.STALE_CONNECTION)
        msg = NonImuMessage(
            device_id=1, message_type=MessageType.ACK, seq=100, boot_id=1, connection_gen=1,
        )
        d2 = filt.process_non_imu_message(msg)
        self.assertEqual(d2.reason, FilterReason.STALE_CONNECTION)
        state = filt._device_states[(1, 1)]
        self.assertEqual(state.rejected_count, 2)
        self.assertEqual(state.non_imu_count, 0)


class PerDeviceStatisticsScopeTests(unittest.TestCase):
    """P1-02: per_device 统计范围一致性测试。"""

    def test_per_device_matches_top_level_single_call(self):
        config = StartupWarmupConfig(warmup_imu_samples=10)
        filt = StartupWarmupFilter(config)
        df = _make_imu_df(n_samples=30, interval_ms=20)
        result = filt.filter_dataframe(df, boot_id=1)
        s = result.statistics
        dev = s.per_device[1]
        self.assertEqual(dev.valid_imu_count, s.total_samples)
        self.assertEqual(dev.passed_count, s.passed_count)
        self.assertEqual(dev.filtered_count, s.warmup_filtered_count)

    def test_per_device_matches_top_level_second_call(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        df1 = _make_imu_df(n_samples=10, interval_ms=20)
        filt.filter_dataframe(df1, boot_id=1)
        df2 = _make_imu_df(n_samples=10, interval_ms=20, start_seq=10, start_ms=200)
        result2 = filt.filter_dataframe(df2, boot_id=1)
        s = result2.statistics
        dev = s.per_device[1]
        self.assertEqual(dev.valid_imu_count, s.total_samples)
        self.assertEqual(dev.passed_count, s.passed_count)

    def test_per_device_second_call_empty(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        df1 = _make_imu_df(n_samples=10, interval_ms=20)
        filt.filter_dataframe(df1, boot_id=1)
        empty_df = pd.DataFrame(columns=[
            "device_id", "sequence", "timestamp_ms",
            "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps",
        ])
        result2 = filt.filter_dataframe(empty_df, boot_id=1)
        self.assertEqual(len(result2.statistics.per_device), 0)

    def test_per_device_cross_batch_warmup_preserved(self):
        config = StartupWarmupConfig(warmup_imu_samples=5)
        filt = StartupWarmupFilter(config)
        df1 = _make_imu_df(n_samples=3, interval_ms=20)
        result1 = filt.filter_dataframe(df1, boot_id=1)
        self.assertEqual(result1.statistics.per_device[1].filtered_count, 3)
        df2 = _make_imu_df(n_samples=5, interval_ms=20, start_seq=3, start_ms=60)
        result2 = filt.filter_dataframe(df2, boot_id=1)
        dev2 = result2.statistics.per_device[1]
        self.assertEqual(dev2.filtered_count, 2)
        self.assertEqual(dev2.passed_count, 3)

    def test_two_devices_interleaved_batches(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        df1 = _make_imu_df(n_samples=5, interval_ms=20, device_id=1)
        filt.filter_dataframe(df1, boot_id=1)
        df2 = _make_imu_df(n_samples=5, interval_ms=20, device_id=2)
        result2 = filt.filter_dataframe(df2, boot_id=1)
        self.assertIn(2, result2.statistics.per_device)
        dev2 = result2.statistics.per_device[2]
        self.assertEqual(dev2.valid_imu_count, 5)
        self.assertEqual(dev2.passed_count, 2)
        self.assertEqual(dev2.filtered_count, 3)
        self.assertNotIn(1, result2.statistics.per_device)

    def test_per_device_stats_sum_to_top_level(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        rows = []
        for i in range(5):
            rows.append({
                "device_id": 1, "sequence": i, "timestamp_ms": i * 20,
                "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                "gx_dps": 1.0, "gy_dps": 0.0, "gz_dps": 0.0,
            })
        for i in range(5):
            rows.append({
                "device_id": 2, "sequence": i, "timestamp_ms": i * 20,
                "ax_g": 0.0, "ay_g": 0.0, "az_g": 1.0,
                "gx_dps": 1.0, "gy_dps": 0.0, "gz_dps": 0.0,
            })
        df = pd.DataFrame(rows)
        result = filt.filter_dataframe(df, boot_id=1)
        s = result.statistics
        total_valid = sum(d.valid_imu_count for d in s.per_device.values())
        total_passed = sum(d.passed_count for d in s.per_device.values())
        total_filtered = sum(d.filtered_count for d in s.per_device.values())
        self.assertEqual(total_valid, s.total_samples)
        self.assertEqual(total_passed, s.passed_count)
        self.assertEqual(total_filtered, s.warmup_filtered_count)


class FilterReasonEnumTests(unittest.TestCase):
    """P1-03: FilterReason 枚举一致性测试。"""

    def test_new_boot_cycle_not_in_filter_reason(self):
        self.assertFalse(hasattr(FilterReason, "NEW_BOOT_CYCLE"))

    def test_invalid_input_used_for_missing_columns(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = pd.DataFrame({"device_id": [1], "timestamp_ms": [0]})
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertIn(FilterReason.INVALID_INPUT.value, result.statistics.filter_reasons)

    def test_invalid_input_used_for_missing_device_id(self):
        config = StartupWarmupConfig(warmup_imu_samples=20)
        filt = StartupWarmupFilter(config)
        df = pd.DataFrame({
            "timestamp_ms": [0], "ax_g": [0], "ay_g": [0], "az_g": [1],
            "gx_dps": [0], "gy_dps": [0], "gz_dps": [0],
        })
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertIn(FilterReason.INVALID_INPUT.value, result.statistics.filter_reasons)


class SeenSeqsBoundedTests(unittest.TestCase):
    """P2-01: seen_seqs 有界去重测试。"""

    def test_max_seen_seqs_config(self):
        config = StartupWarmupConfig(warmup_imu_samples=3, max_seen_seqs=100)
        self.assertEqual(config.max_seen_seqs, 100)

    def test_default_max_seen_seqs(self):
        config = StartupWarmupConfig()
        self.assertEqual(config.max_seen_seqs, 65536)

    def test_seen_seqs_cleared_when_full(self):
        config = StartupWarmupConfig(warmup_imu_samples=0, max_seen_seqs=5)
        filt = StartupWarmupFilter(config)
        for i in range(5):
            d = filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20))
            self.assertTrue(d.allow)
        d = filt.process_imu_sample(_make_sample(seq=5, timestamp_ms=100))
        self.assertTrue(d.allow)
        self.assertEqual(d.reason, FilterReason.PASSED)

    def test_no_duplicate_after_clear(self):
        config = StartupWarmupConfig(warmup_imu_samples=0, max_seen_seqs=5)
        filt = StartupWarmupFilter(config)
        for i in range(5):
            filt.process_imu_sample(_make_sample(seq=i, timestamp_ms=i * 20))
        d = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=100))
        self.assertNotEqual(d.reason, FilterReason.DUPLICATE_SEQ)
        self.assertTrue(d.allow)

    def test_duplicate_within_window_still_detected(self):
        config = StartupWarmupConfig(warmup_imu_samples=0, max_seen_seqs=100)
        filt = StartupWarmupFilter(config)
        filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=0))
        d = filt.process_imu_sample(_make_sample(seq=0, timestamp_ms=20))
        self.assertEqual(d.reason, FilterReason.DUPLICATE_SEQ)


class MissingDeviceIdTests(unittest.TestCase):
    """P2-05: device_id 缺列可观测拒绝测试。"""

    def test_missing_device_id_observable_rejection(self):
        config = StartupWarmupConfig(warmup_imu_samples=3)
        filt = StartupWarmupFilter(config)
        df = pd.DataFrame({
            "sequence": [0, 1, 2],
            "timestamp_ms": [0, 20, 40],
            "ax_g": [0.0, 0.0, 0.0],
            "ay_g": [0.0, 0.0, 0.0],
            "az_g": [1.0, 1.0, 1.0],
            "gx_dps": [1.0, 1.0, 1.0],
            "gy_dps": [0.0, 0.0, 0.0],
            "gz_dps": [0.0, 0.0, 0.0],
        })
        result = filt.filter_dataframe(df, boot_id=1)
        self.assertEqual(len(result.passed_df), 0)
        self.assertGreater(result.statistics.rejected_count, 0)
        self.assertIn(FilterReason.INVALID_INPUT.value, result.statistics.filter_reasons)


if __name__ == "__main__":
    unittest.main(verbosity=2)
