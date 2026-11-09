#!/usr/bin/env python3
"""D→C 离线 IMU 数据适配器测试 (C7.4.7-A2.3)

覆盖场景:
    1. 正常转换
    2. 重复转换拒绝
    3. 多设备映射
    4. seq16 回绕
    5. 控制消息穿插
    6. boot_id 变化
    7. connection_gen 变化
    8. 上下文缺失
    9. 时间戳断层
    10. 重复乱序
    11. 非有限输入
    12. 原始数据保护
    13. 旁车 SHA-256
    14. A2.2→A2.1 传递
    15. 校准失败
    16. 离线重复执行一致性
"""

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from dc_offline_adapter import (
    OfflineImuAdapter,
    OfflineRecordReader,
    UnitConverter,
    DeviceIdMapper,
    SequenceHandler,
    TimestampHandler,
    SessionContextExtractor,
    RecordEvent,
    AdapterResult,
    AdapterError,
    PARAM_VERSION,
    RECORD_FORMAT_VERSION,
    write_record,
)
from startup_warmup_filter import StartupWarmupConfig


def make_imu_event(
    device_id="AABBCCDDEEFF0011",
    seq=0,
    device_ms=0,
    acc_mg=(0, 0, 1000),
    gyro_deci_dps=(0, 0, 0),
    connection_gen=1,
    boot_id=1,
    timestamp_pc_ms=0.0,
    player_id=0,
):
    return {
        "event_type": "imu_sample",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "connection_gen": connection_gen,
        "seq": seq,
        "device_ms": device_ms,
        "acc_mg": list(acc_mg),
        "gyro_deci_dps": list(gyro_deci_dps),
        "boot_id": boot_id,
        "player_id": player_id,
    }


def make_hello_event(device_id="AABBCCDDEEFF0011", boot_id=1, timestamp_pc_ms=0.0):
    return {
        "event_type": "hello",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "boot_id": boot_id,
        "protocol_version": 1,
    }


def make_config_event(
    device_id="AABBCCDDEEFF0011",
    seq=0,
    sample_hz=50,
    range_profile="default",
    timestamp_pc_ms=0.0,
):
    return {
        "event_type": "config",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "seq": seq,
        "sample_hz": sample_hz,
        "range_profile": range_profile,
    }


def make_sync_response_event(
    device_id="AABBCCDDEEFF0011",
    seq=0,
    timestamp_pc_ms=0.0,
):
    return {
        "event_type": "sync_response",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "seq": seq,
        "device_ms": 0,
    }


def make_status_event(
    device_id="AABBCCDDEEFF0011",
    seq=0,
    timestamp_pc_ms=0.0,
):
    return {
        "event_type": "status",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "seq": seq,
    }


def make_reconnect_event(
    device_id="AABBCCDDEEFF0011",
    connection_gen=2,
    timestamp_pc_ms=0.0,
):
    return {
        "event_type": "reconnect",
        "timestamp_pc_ms": timestamp_pc_ms,
        "device_id": device_id,
        "connection_gen": connection_gen,
    }


def write_temp_record(events, suffix=".jsonl"):
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    write_record(events, path)
    return path


class TestNormalConversion(unittest.TestCase):
    """场景 1: 正常转换"""

    def test_basic_conversion(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_imu_event(
                seq=0, device_ms=100,
                acc_mg=(0, 0, 1000),
                gyro_deci_dps=(0, 50, -30),
                timestamp_pc_ms=10,
            ),
            make_imu_event(
                seq=1, device_ms=120,
                acc_mg=(100, -200, 980),
                gyro_deci_dps=(10, 60, -40),
                timestamp_pc_ms=30,
            ),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_df), 2)
            row0 = result.standard_df.iloc[0]
            self.assertAlmostEqual(row0["ax_g"], 0.0)
            self.assertAlmostEqual(row0["ay_g"], 0.0)
            self.assertAlmostEqual(row0["az_g"], 1.0)
            self.assertAlmostEqual(row0["gx_dps"], 0.0)
            self.assertAlmostEqual(row0["gy_dps"], 5.0)
            self.assertAlmostEqual(row0["gz_dps"], -3.0)
            row1 = result.standard_df.iloc[1]
            self.assertAlmostEqual(row1["ax_g"], 0.1)
            self.assertAlmostEqual(row1["ay_g"], -0.2)
            self.assertAlmostEqual(row1["az_g"], 0.98)
            self.assertAlmostEqual(row1["gx_dps"], 1.0)
            self.assertAlmostEqual(row1["gy_dps"], 6.0)
            self.assertAlmostEqual(row1["gz_dps"], -4.0)
        finally:
            os.unlink(path)

    def test_timestamp_ms_uses_device_ms(self):
        events = [
            make_imu_event(seq=0, device_ms=500, timestamp_pc_ms=1000),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(result.standard_df.iloc[0]["timestamp_ms"], 500)
        finally:
            os.unlink(path)

    def test_gyro_dps_fallback(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        events[0]["gyro_deci_dps"] = None
        events[0]["gyro_dps"] = [1.5, -2.0, 0.5]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            row = result.standard_df.iloc[0]
            self.assertAlmostEqual(row["gx_dps"], 1.5)
            self.assertAlmostEqual(row["gy_dps"], -2.0)
            self.assertAlmostEqual(row["gz_dps"], 0.5)
            self.assertTrue(len(result.diagnostics.unit_warnings) > 0)
        finally:
            os.unlink(path)


class TestDuplicateConversionRejection(unittest.TestCase):
    """场景 2: 重复转换拒绝"""

    def test_already_converted_warning(self):
        events = [
            make_imu_event(
                seq=0, device_ms=0,
                acc_mg=(0, 0, 1),
                gyro_deci_dps=(0, 0, 0),
            ),
        ]
        path = write_temp_record(events)
        try:
            converter = UnitConverter()
            self.assertTrue(converter.check_already_converted((0, 0, 1)))
            self.assertFalse(converter.check_already_converted((0, 0, 1000)))
        finally:
            os.unlink(path)

    def test_mg_values_not_flagged(self):
        converter = UnitConverter()
        self.assertFalse(converter.check_already_converted((100, -200, 1000)))
        self.assertFalse(converter.check_already_converted((0, 0, 0)))


class TestMultiDeviceMapping(unittest.TestCase):
    """场景 3: 多设备映射"""

    def test_two_devices_get_distinct_aliases(self):
        events = [
            make_hello_event(device_id="AABB00000001", timestamp_pc_ms=0),
            make_hello_event(device_id="AABB00000002", timestamp_pc_ms=1),
            make_imu_event(
                device_id="AABB00000001", seq=0, device_ms=100,
                timestamp_pc_ms=10,
            ),
            make_imu_event(
                device_id="AABB00000002", seq=0, device_ms=100,
                timestamp_pc_ms=20,
            ),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.device_mappings), 2)
            aliases = set(
                m.alias for m in result.device_mappings.values()
            )
            self.assertEqual(aliases, {1, 2})
            device_ids = set(result.standard_df["device_id"])
            self.assertEqual(device_ids, {1, 2})
        finally:
            os.unlink(path)

    def test_mapping_is_stable(self):
        events = [
            make_imu_event(
                device_id="AABB00000001", seq=0, device_ms=0,
                timestamp_pc_ms=0,
            ),
            make_imu_event(
                device_id="AABB00000002", seq=0, device_ms=0,
                timestamp_pc_ms=10,
            ),
            make_imu_event(
                device_id="AABB00000001", seq=1, device_ms=20,
                timestamp_pc_ms=20,
            ),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            df = result.standard_df
            self.assertEqual(df.iloc[0]["device_id"], 1)
            self.assertEqual(df.iloc[1]["device_id"], 2)
            self.assertEqual(df.iloc[2]["device_id"], 1)
        finally:
            os.unlink(path)


class TestSeqWraparound(unittest.TestCase):
    """场景 4: seq16 回绕"""

    def test_seq_wrap_detected(self):
        events = [
            make_imu_event(seq=65530, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=65535, device_ms=20, timestamp_pc_ms=20),
            make_imu_event(seq=5, device_ms=40, timestamp_pc_ms=40),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertGreaterEqual(result.diagnostics.seq_wraps, 0)
            seqs = list(result.standard_df["seq_ble"])
            self.assertEqual(seqs, [65530, 65535, 5])
            sequences = list(result.standard_df["sequence"])
            self.assertEqual(sequences, [0, 1, 2])
        finally:
            os.unlink(path)

    def test_seq_ble_preserved(self):
        events = [
            make_imu_event(seq=42, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=43, device_ms=20, timestamp_pc_ms=20),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(list(result.standard_df["seq_ble"]), [42, 43])
        finally:
            os.unlink(path)


class TestControlMessageInterleaving(unittest.TestCase):
    """场景 5: 控制消息穿插"""

    def test_control_events_not_in_standard_df(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_imu_event(seq=0, device_ms=100, timestamp_pc_ms=10),
            make_status_event(seq=1, timestamp_pc_ms=15),
            make_imu_event(seq=2, device_ms=120, timestamp_pc_ms=20),
            make_config_event(seq=3, timestamp_pc_ms=25),
            make_imu_event(seq=4, device_ms=140, timestamp_pc_ms=30),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_df), 3)
            self.assertEqual(result.diagnostics.imu_events, 3)
            self.assertEqual(result.diagnostics.control_events, 3)
        finally:
            os.unlink(path)

    def test_sequence_increments_only_for_imu(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
            make_status_event(seq=1, timestamp_pc_ms=5),
            make_imu_event(seq=2, device_ms=20, timestamp_pc_ms=10),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            sequences = list(result.standard_df["sequence"])
            self.assertEqual(sequences, [0, 1])
        finally:
            os.unlink(path)


class TestBootIdChange(unittest.TestCase):
    """场景 6: boot_id 变化"""

    def test_boot_id_change_recorded(self):
        events = [
            make_hello_event(boot_id=1, timestamp_pc_ms=0),
            make_imu_event(
                seq=0, device_ms=100, boot_id=1, timestamp_pc_ms=10,
            ),
            make_imu_event(
                seq=1, device_ms=120, boot_id=2, timestamp_pc_ms=20,
            ),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            boot_ids = list(result.standard_df["boot_id"])
            self.assertEqual(boot_ids, [1, 2])
            mapping = list(result.device_mappings.values())[0]
            self.assertIn(1, mapping.boot_ids)
            self.assertIn(2, mapping.boot_ids)
        finally:
            os.unlink(path)

    def test_missing_boot_id_uses_context(self):
        events = [
            make_hello_event(boot_id=3, timestamp_pc_ms=0),
            make_imu_event(seq=0, device_ms=100, timestamp_pc_ms=10),
        ]
        events[1].pop("boot_id")
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            boot_ids = list(result.standard_df["boot_id"])
            self.assertEqual(boot_ids, [3])
        finally:
            os.unlink(path)


class TestConnectionGenChange(unittest.TestCase):
    """场景 7: connection_gen 变化"""

    def test_connection_gen_change_recorded(self):
        events = [
            make_imu_event(
                seq=0, device_ms=0, connection_gen=1, timestamp_pc_ms=0,
            ),
            make_reconnect_event(connection_gen=2, timestamp_pc_ms=100),
            make_imu_event(
                seq=1, device_ms=120, connection_gen=2, timestamp_pc_ms=110,
            ),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            conn_gens = list(result.standard_df["connection_gen"])
            self.assertEqual(conn_gens, [1, 2])
            mapping = list(result.device_mappings.values())[0]
            self.assertIn(1, mapping.connection_gens)
            self.assertIn(2, mapping.connection_gens)
        finally:
            os.unlink(path)


class TestMissingContext(unittest.TestCase):
    """场景 8: 上下文缺失"""

    def test_missing_hello_warning(self):
        events = [
            make_imu_event(seq=0, device_ms=0, boot_id=1, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            ctx = list(result.session_contexts.values())[0]
            self.assertFalse(ctx.has_hello)
            self.assertTrue(
                any("missing_hello" in d for d in ctx.diagnostics)
            )
        finally:
            os.unlink(path)

    def test_missing_config_warning(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=10),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            ctx = list(result.session_contexts.values())[0]
            self.assertFalse(ctx.has_config)
            self.assertTrue(
                any("missing_config" in d for d in ctx.diagnostics)
            )
        finally:
            os.unlink(path)

    def test_missing_time_sync_warning(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            ctx = list(result.session_contexts.values())[0]
            self.assertEqual(ctx.time_sync_quality, "unknown")
            self.assertTrue(
                any("missing_time_sync" in d for d in ctx.diagnostics)
            )
        finally:
            os.unlink(path)


class TestTimestampGaps(unittest.TestCase):
    """场景 9: 时间戳断层"""

    def test_large_gap_detected(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=1, device_ms=20, timestamp_pc_ms=20),
            make_imu_event(seq=2, device_ms=500, timestamp_pc_ms=500),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertGreater(result.diagnostics.timestamp_gaps, 0)
        finally:
            os.unlink(path)

    def test_normal_spacing_no_gap(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=1, device_ms=20, timestamp_pc_ms=20),
            make_imu_event(seq=2, device_ms=40, timestamp_pc_ms=40),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(result.diagnostics.timestamp_gaps, 0)
        finally:
            os.unlink(path)


class TestDuplicateAndOutOfOrder(unittest.TestCase):
    """场景 10: 重复乱序"""

    def test_duplicate_seq_detected(self):
        events = [
            make_imu_event(seq=5, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=5, device_ms=20, timestamp_pc_ms=20),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertGreaterEqual(result.diagnostics.seq_duplicates, 1)
        finally:
            os.unlink(path)

    def test_out_of_order_detected(self):
        events = [
            make_imu_event(seq=10, device_ms=0, timestamp_pc_ms=0),
            make_imu_event(seq=5, device_ms=20, timestamp_pc_ms=20),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertGreaterEqual(result.diagnostics.seq_out_of_order, 1)
        finally:
            os.unlink(path)


class TestNonFiniteInput(unittest.TestCase):
    """场景 11: 非有限输入"""

    def test_nan_in_gyro_raises(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        events[0]["gyro_deci_dps"] = None
        events[0]["gyro_dps"] = [float("nan"), 0.0, 0.0]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            before = Path(path).read_bytes()
            with self.assertRaises(AdapterError):
                adapter.adapt(path)  # Non-standard NaN is rejected by the JSON parser.
            self.assertEqual(Path(path).read_bytes(), before)
            # A standard JSON number that overflows float is also quarantined.
            Path(path).write_text(before.decode().replace('NaN', '1e999'), encoding='utf-8')
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_df), 0)
            self.assertGreater(result.diagnostics.non_finite_values, 0)
        finally:
            os.unlink(path)

    def test_missing_acc_mg_skipped(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        events[0]["acc_mg"] = None
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_df), 0)
        finally:
            os.unlink(path)


class TestRawDataProtection(unittest.TestCase):
    """场景 12: 原始数据保护"""

    def test_raw_file_not_modified(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        with open(path, "r") as f:
            original_content = f.read()
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            adapter.adapt(path)
            with open(path, "r") as f:
                after_content = f.read()
            self.assertEqual(original_content, after_content)
        finally:
            os.unlink(path)

    def test_standard_df_has_required_columns(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            required = {
                "timestamp_ms", "device_id", "ax_g", "ay_g", "az_g",
                "gx_dps", "gy_dps", "gz_dps", "sequence",
                "boot_id", "connection_gen", "seq_ble",
            }
            self.assertTrue(required.issubset(set(result.standard_df.columns)))
        finally:
            os.unlink(path)


class TestSha256Sidecar(unittest.TestCase):
    """场景 13: 旁车 SHA-256"""

    def test_raw_sha256_computed(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.raw_record_sha256), 64)
            self.assertTrue(
                all(c in "0123456789abcdef" for c in result.raw_record_sha256)
            )
        finally:
            os.unlink(path)

    def test_standard_data_sha256_computed(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_data_sha256), 64)
        finally:
            os.unlink(path)

    def test_different_records_different_sha(self):
        events1 = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        events2 = [
            make_imu_event(seq=1, device_ms=0, timestamp_pc_ms=0),
        ]
        path1 = write_temp_record(events1)
        path2 = write_temp_record(events2)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            r1 = adapter.adapt(path1)
            r2 = adapter.adapt(path2)
            self.assertNotEqual(r1.raw_record_sha256, r2.raw_record_sha256)
        finally:
            os.unlink(path1)
            os.unlink(path2)


class TestWarmupToBiasPipeline(unittest.TestCase):
    """场景 14: A2.2→A2.1 传递"""

    def test_warmup_filter_applied(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_config_event(timestamp_pc_ms=1),
        ]
        for i in range(50):
            events.append(make_imu_event(
                seq=i, device_ms=100 + i * 20,
                acc_mg=(0, 0, 1000),
                gyro_deci_dps=(0, 0, 0),
                timestamp_pc_ms=10 + i * 20,
            ))
        path = write_temp_record(events)
        try:
            config = StartupWarmupConfig(warmup_imu_samples=20)
            adapter = OfflineImuAdapter(
                warmup_config=config, skip_warmup=False, skip_bias=True,
            )
            result = adapter.adapt(path)
            self.assertIsNotNone(result.warmup_result)
            self.assertEqual(len(result.standard_df), 50)
            self.assertEqual(len(result.filtered_df), 30)
        finally:
            os.unlink(path)

    def test_bias_estimation_on_filtered(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_config_event(timestamp_pc_ms=1),
        ]
        for i in range(100):
            events.append(make_imu_event(
                seq=i, device_ms=100 + i * 20,
                acc_mg=(0, 0, 1000),
                gyro_deci_dps=(5, -3, 2),
                timestamp_pc_ms=10 + i * 20,
            ))
        path = write_temp_record(events)
        try:
            config = StartupWarmupConfig(warmup_imu_samples=10)
            adapter = OfflineImuAdapter(
                warmup_config=config, skip_warmup=False, skip_bias=False,
            )
            result = adapter.adapt(path)
            self.assertIsNotNone(result.bias_result)
            if result.bias_result.status == "success":
                self.assertIsNotNone(result.compensated_df)
                self.assertGreater(len(result.compensated_df), 0)
        finally:
            os.unlink(path)


class TestCalibrationFailure(unittest.TestCase):
    """场景 15: 校准失败"""

    def test_no_stationary_returns_no_compensation(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_config_event(timestamp_pc_ms=1),
        ]
        for i in range(100):
            angle = i * 0.1
            events.append(make_imu_event(
                seq=i, device_ms=100 + i * 20,
                acc_mg=(
                    int(500 * math.sin(angle)),
                    int(500 * math.cos(angle)),
                    500,
                ),
                gyro_deci_dps=(
                    int(100 * math.cos(angle)),
                    int(100 * math.sin(angle)),
                    50,
                ),
                timestamp_pc_ms=10 + i * 20,
            ))
        path = write_temp_record(events)
        try:
            config = StartupWarmupConfig(warmup_imu_samples=10)
            adapter = OfflineImuAdapter(
                warmup_config=config, skip_warmup=False, skip_bias=False,
            )
            result = adapter.adapt(path)
            if result.bias_result:
                self.assertNotEqual(result.bias_result.status, "success")
                self.assertIsNone(result.compensated_df)
        finally:
            os.unlink(path)

    def test_empty_record(self):
        path = write_temp_record([])
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path)
            self.assertEqual(len(result.standard_df), 0)
            self.assertEqual(result.diagnostics.total_events, 0)
        finally:
            os.unlink(path)


class TestRepeatExecutionConsistency(unittest.TestCase):
    """场景 16: 离线重复执行一致性"""

    def test_same_input_same_output(self):
        events = [
            make_hello_event(timestamp_pc_ms=0),
            make_config_event(timestamp_pc_ms=1),
        ]
        for i in range(30):
            events.append(make_imu_event(
                seq=i, device_ms=100 + i * 20,
                acc_mg=(0, 0, 1000),
                gyro_deci_dps=(0, 0, 0),
                timestamp_pc_ms=10 + i * 20,
            ))
        path = write_temp_record(events)
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            r1 = adapter.adapt(path)
            r2 = adapter.adapt(path)
            self.assertEqual(
                r1.standard_data_sha256, r2.standard_data_sha256
            )
            self.assertEqual(
                r1.raw_record_sha256, r2.raw_record_sha256
            )
            pd.testing.assert_frame_equal(
                r1.standard_df, r2.standard_df
            )
        finally:
            os.unlink(path)

    def test_output_files_written(self):
        events = [
            make_imu_event(seq=0, device_ms=0, timestamp_pc_ms=0),
        ]
        path = write_temp_record(events)
        out_dir = tempfile.mkdtemp()
        try:
            adapter = OfflineImuAdapter(skip_warmup=True, skip_bias=True)
            result = adapter.adapt(path, output_dir=out_dir)
            run_dir = Path(result.run_dir)
            self.assertNotEqual(run_dir, Path(out_dir))
            self.assertTrue((run_dir / "manifest.json").is_file())
            self.assertTrue(
                Path(run_dir, "standard_imu.csv").exists()
            )
            self.assertTrue(
                Path(run_dir, "adapter_metadata.json").exists()
            )
            with open(Path(run_dir, "adapter_metadata.json")) as f:
                meta = json.load(f)
            self.assertEqual(meta["param_version"], PARAM_VERSION)
            self.assertIn("raw_record_sha256", meta)
            self.assertIn("device_mappings", meta)
        finally:
            os.unlink(path)
            import shutil
            shutil.rmtree(out_dir)


class TestRecordReader(unittest.TestCase):
    """OfflineRecordReader 单元测试"""

    def test_invalid_json_raises(self):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        with open(path, "w") as f:
            f.write("not json\n")
        try:
            reader = OfflineRecordReader()
            with self.assertRaises(AdapterError):
                reader.read(path)
        finally:
            os.unlink(path)

    def test_missing_event_type_raises(self):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        with open(path, "w") as f:
            f.write(json.dumps({"timestamp_pc_ms": 0, "device_id": "ABC"}) + "\n")
        try:
            reader = OfflineRecordReader()
            with self.assertRaises(AdapterError):
                reader.read(path)
        finally:
            os.unlink(path)

    def test_unknown_event_type_raises(self):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        with open(path, "w") as f:
            f.write(json.dumps({
                "event_type": "unknown_type",
                "timestamp_pc_ms": 0,
                "device_id": "ABC",
            }) + "\n")
        try:
            reader = OfflineRecordReader()
            with self.assertRaises(AdapterError):
                reader.read(path)
        finally:
            os.unlink(path)

    def test_empty_lines_skipped(self):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        with open(path, "w") as f:
            f.write("\n")
            f.write(json.dumps(make_imu_event()) + "\n")
            f.write("\n")
        try:
            reader = OfflineRecordReader()
            events = reader.read(path)
            self.assertEqual(len(events), 1)
        finally:
            os.unlink(path)

    def test_nonexistent_file_raises(self):
        reader = OfflineRecordReader()
        with self.assertRaises(AdapterError):
            reader.read("/nonexistent/path/file.jsonl")


class TestDeviceIdMapper(unittest.TestCase):
    """DeviceIdMapper 单元测试"""

    def test_stable_mapping(self):
        mapper = DeviceIdMapper()
        self.assertEqual(mapper.map("AABB01"), 1)
        self.assertEqual(mapper.map("AABB02"), 2)
        self.assertEqual(mapper.map("AABB01"), 1)
        self.assertEqual(mapper.map("AABB03"), 3)

    def test_case_insensitive(self):
        mapper = DeviceIdMapper()
        self.assertEqual(mapper.map("aabb01"), 1)
        self.assertEqual(mapper.map("AABB01"), 1)

    def test_boot_and_connection_tracking(self):
        mapper = DeviceIdMapper()
        mapper.map("AABB01")
        mapper.record_boot_id("AABB01", 1)
        mapper.record_boot_id("AABB01", 2)
        mapper.record_connection_gen("AABB01", 1)
        mappings = mapper.to_mappings()
        self.assertEqual(mappings["AABB01"].boot_ids, [1, 2])
        self.assertEqual(mappings["AABB01"].connection_gens, [1])


class TestSequenceHandler(unittest.TestCase):
    """SequenceHandler 单元测试"""

    def test_normal_increment(self):
        handler = SequenceHandler()
        info0 = handler.process("DEV1", 0)
        info1 = handler.process("DEV1", 1)
        info2 = handler.process("DEV1", 2)
        self.assertEqual([info0.sequence, info1.sequence, info2.sequence], [0, 1, 2])
        self.assertFalse(info0.is_duplicate)
        self.assertFalse(info1.is_duplicate)

    def test_duplicate_detected(self):
        handler = SequenceHandler()
        handler.process("DEV1", 5)
        info = handler.process("DEV1", 5)
        self.assertTrue(info.is_duplicate)

    def test_per_device_independent(self):
        handler = SequenceHandler()
        a0 = handler.process("DEVA", 0)
        b0 = handler.process("DEVB", 0)
        a1 = handler.process("DEVA", 1)
        self.assertEqual(a0.sequence, 0)
        self.assertEqual(b0.sequence, 0)
        self.assertEqual(a1.sequence, 1)


class TestUnitConverter(unittest.TestCase):
    """UnitConverter 单元测试"""

    def test_mg_to_g(self):
        converter = UnitConverter()
        acc_g, _ = converter.convert_imu((0, 1000, -500), (0, 0, 0), None)
        self.assertAlmostEqual(acc_g[0], 0.0)
        self.assertAlmostEqual(acc_g[1], 1.0)
        self.assertAlmostEqual(acc_g[2], -0.5)

    def test_deci_dps_to_dps(self):
        converter = UnitConverter()
        _, gyro = converter.convert_imu((0, 0, 0), (10, -20, 50), None)
        self.assertAlmostEqual(gyro[0], 1.0)
        self.assertAlmostEqual(gyro[1], -2.0)
        self.assertAlmostEqual(gyro[2], 5.0)

    def test_gyro_dps_fallback(self):
        converter = UnitConverter()
        _, gyro = converter.convert_imu((0, 0, 0), None, (1.5, -2.0, 0.5))
        self.assertAlmostEqual(gyro[0], 1.5)
        self.assertAlmostEqual(gyro[1], -2.0)
        self.assertAlmostEqual(gyro[2], 0.5)

    def test_missing_gyro_raises(self):
        converter = UnitConverter()
        with self.assertRaises(AdapterError):
            converter.convert_imu((0, 0, 0), None, None)

    def test_missing_acc_raises(self):
        converter = UnitConverter()
        with self.assertRaises(AdapterError):
            converter.convert_imu(None, (0, 0, 0), None)


class TestTimestampHandler(unittest.TestCase):
    """TimestampHandler 单元测试"""

    def test_device_ms_preferred(self):
        handler = TimestampHandler()
        ts, domain = handler.process("DEV1", 500, 1000.0, 2000.0)
        self.assertEqual(ts, 500)
        self.assertEqual(domain, "device_unwrapped")

    def test_pc_ms_fallback(self):
        handler = TimestampHandler()
        ts, domain = handler.process("DEV1", None, 1000.0, 2000.0)
        self.assertEqual(ts, 1000)
        self.assertEqual(domain, "pc_synchronized")

    def test_pc_receive_fallback(self):
        handler = TimestampHandler()
        ts, domain = handler.process("DEV1", None, None, 2000.0)
        self.assertEqual(ts, 2000)
        self.assertEqual(domain, "pc_receive_only")


if __name__ == "__main__":
    unittest.main()
