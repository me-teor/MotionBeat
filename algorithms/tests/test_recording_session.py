"""recording_session.py 的自动化测试 (C7.4.6 任务 D)

使用 unittest 标准库。
覆盖:
- 有效会话
- 缺少 recording_id (ERROR)
- device_id 非法 (ERROR)
- sample_rate_hz 非法 (ERROR)
- timestamp_domain 非法 (ERROR)
- synchronization_method 非法 (ERROR)
- 同步方式 unknown 警告
- 同步误差过大警告
- 缺少 wearing_pose 警告
- coordinate_config 轴冲突
- coordinate_config 符号非法
- B/D 组字段缺失警告
- recording_start >= recording_end (ERROR)
- 文件不存在
- 创建会话
- from_dict 忽略未知字段
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from recording_session import (
    RecordingSession, validate_session, load_session, create_session,
    SCHEMA_VERSION, IMPLEMENTED_FIELDS, BD_GROUP_REQUIRED_FIELDS,
)


class RecordingSessionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_valid_session(self, **overrides) -> RecordingSession:
        kwargs = dict(
            recording_id="imu_20261018_100000",
            session_id="sess_001",
            device_id=1,
            participant_id="p01",
            wearing_pose="wrist_left",
            sample_rate_hz=100.0,
            timestamp_domain="sensor_local",
            synchronization_method="cue_aligned",
            synchronization_error_ms=10.0,
            coordinate_config={
                "horizontal_axis": 0,
                "vertical_axis": 1,
                "horizontal_sign": 1.0,
                "vertical_sign": 1.0,
            },
            recording_start_ms=1000,
            recording_end_ms=60000,
            firmware_version="1.2.3",
            collection_software_version="0.1.0",
            raw_imu_file="data/raw/imu.csv",
            ground_truth_file="data/gt/annotations.csv",
        )
        kwargs.update(overrides)
        return RecordingSession(**kwargs)

    def _write_session(self, session: RecordingSession) -> str:
        p = self.tmp_path / "session.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(session.to_dict(), f, indent=2, ensure_ascii=False)
        return str(p)

    def test_valid_session(self):
        session = self._make_valid_session()
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 0, f"Unexpected errors: {errors}")

    def test_missing_recording_id(self):
        session = self._make_valid_session(recording_id="")
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "recording_id" for f in errors))

    def test_invalid_device_id(self):
        session = self._make_valid_session(device_id=0)
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "device_id" for f in errors))

    def test_invalid_sample_rate(self):
        session = self._make_valid_session(sample_rate_hz=0.0)
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "sample_rate_hz" for f in errors))

    def test_invalid_timestamp_domain(self):
        session = self._make_valid_session(timestamp_domain="bogus")
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "timestamp_domain" for f in errors))

    def test_invalid_sync_method(self):
        session = self._make_valid_session(synchronization_method="bogus")
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "synchronization_method" for f in errors))

    def test_unknown_sync_warning(self):
        session = self._make_valid_session(synchronization_method="unknown")
        findings = validate_session(session)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "synchronization_method" for f in warnings))

    def test_large_sync_error_warning(self):
        session = self._make_valid_session(synchronization_error_ms=100.0)
        findings = validate_session(session)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "synchronization_error_ms" for f in warnings))

    def test_missing_wearing_pose_warning(self):
        session = self._make_valid_session(wearing_pose="")
        findings = validate_session(session)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "wearing_pose" for f in warnings))

    def test_coordinate_config_axis_conflict(self):
        session = self._make_valid_session(coordinate_config={
            "horizontal_axis": 1,
            "vertical_axis": 1,
            "horizontal_sign": 1.0,
            "vertical_sign": 1.0,
        })
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "coordinate_config" for f in errors))

    def test_coordinate_config_invalid_sign(self):
        session = self._make_valid_session(coordinate_config={
            "horizontal_axis": 0,
            "vertical_axis": 1,
            "horizontal_sign": 0.5,
            "vertical_sign": 1.0,
        })
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "coordinate_config" for f in errors))

    def test_bd_group_fields_missing_warning(self):
        session = self._make_valid_session(
            firmware_version="",
            collection_software_version="",
            raw_imu_file="",
            ground_truth_file="",
        )
        findings = validate_session(session)
        warnings = [f for f in findings if f.severity == "WARNING"]
        for field_name in BD_GROUP_REQUIRED_FIELDS:
            self.assertTrue(
                any(f.check == field_name for f in warnings),
                f"缺少 {field_name} 警告未产生",
            )

    def test_recording_range_error(self):
        session = self._make_valid_session(
            recording_start_ms=60000,
            recording_end_ms=1000,
        )
        findings = validate_session(session)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "recording_range" for f in errors))

    def test_file_not_found(self):
        session, findings = load_session("nonexistent_session.json")
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "file_not_found" for f in errors))

    def test_create_session(self):
        p = self.tmp_path / "created_session.json"
        create_session(
            str(p),
            recording_id="imu_test_001",
            device_id=2,
            wearing_pose="wrist_right",
            sample_rate_hz=200.0,
            timestamp_domain="sensor_utc",
            synchronization_method="ntp",
            synchronization_error_ms=5.0,
            recording_start_ms=0,
            recording_end_ms=30000,
            firmware_version="2.0.0",
            collection_software_version="1.0.0",
            raw_imu_file="raw.csv",
            ground_truth_file="gt.csv",
        )
        self.assertTrue(p.exists())
        session, findings = load_session(str(p))
        self.assertEqual(session.recording_id, "imu_test_001")
        self.assertEqual(session.device_id, 2)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 0, f"Unexpected errors: {errors}")

    def test_from_dict_ignores_unknown_fields(self):
        data = self._make_valid_session().to_dict()
        data["unknown_future_field"] = "should_be_ignored"
        session = RecordingSession.from_dict(data)
        self.assertFalse(hasattr(session, "unknown_future_field"))

    def test_schema_version(self):
        session = self._make_valid_session()
        self.assertEqual(session.schema_version, SCHEMA_VERSION)

    def test_implemented_vs_bd_group_disjoint(self):
        overlap = IMPLEMENTED_FIELDS & set(BD_GROUP_REQUIRED_FIELDS)
        self.assertEqual(len(overlap), 0,
                         f"IMPLEMENTED 与 BD_GROUP 字段重叠: {overlap}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
