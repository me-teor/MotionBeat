"""coordinate_config.py 的自动化测试 (C7.4.6 任务 D)

使用 unittest 标准库。
覆盖:
- 有效配置
- 轴索引非法
- 轴索引相同
- 符号非法
- 缺少 wearing_pose
- 缺少 calibration_session_id
- unverified 配置警告
- 文件加载与 SHA-256
- 文件不存在
- 创建配置
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from coordinate_config import (
    CoordinateConfig, validate_config, load_coordinate_config,
    create_config, sha256_file,
)


class CoordinateConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_config(self, **overrides):
        data = {
            "horizontal_axis": 0,
            "vertical_axis": 1,
            "horizontal_sign": 1.0,
            "vertical_sign": 1.0,
            "wearing_pose": "wrist_left",
            "calibration_session_id": "cal_001",
            "calibration_source": "real_hw",
        }
        data.update(overrides)
        p = self.tmp_path / "config.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return str(p)

    def test_valid_config(self):
        p = self._write_config()
        config, findings = load_coordinate_config(p)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 0)
        self.assertEqual(config.horizontal_axis, 0)
        self.assertEqual(config.vertical_axis, 1)

    def test_axis_out_of_range(self):
        p = self._write_config(horizontal_axis=5)
        config, findings = load_coordinate_config(p)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "horizontal_axis" for f in errors))

    def test_axis_conflict(self):
        p = self._write_config(horizontal_axis=1, vertical_axis=1)
        config, findings = load_coordinate_config(p)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "axis_conflict" for f in errors))

    def test_invalid_sign(self):
        p = self._write_config(horizontal_sign=0.5)
        config, findings = load_coordinate_config(p)
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "horizontal_sign" for f in errors))

    def test_missing_wearing_pose_warning(self):
        p = self._write_config(wearing_pose="")
        config, findings = load_coordinate_config(p)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "wearing_pose" for f in warnings))

    def test_missing_calibration_session_warning(self):
        p = self._write_config(calibration_session_id="")
        config, findings = load_coordinate_config(p)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "calibration_session_id" for f in warnings))

    def test_unverified_source_warning(self):
        p = self._write_config(calibration_source="unverified")
        config, findings = load_coordinate_config(p)
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "calibration_source" for f in warnings))

    def test_sha256_recorded(self):
        p = self._write_config()
        config, findings = load_coordinate_config(p)
        self.assertNotEqual(config.config_sha256, "")
        self.assertEqual(config.config_sha256, sha256_file(p))

    def test_file_not_found(self):
        config, findings = load_coordinate_config("nonexistent.json")
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "file_not_found" for f in errors))

    def test_create_config(self):
        p = self.tmp_path / "created.json"
        create_config(
            str(p),
            horizontal_axis=0,
            vertical_axis=1,
            horizontal_sign=-1.0,
            vertical_sign=-1.0,
            wearing_pose="wrist_left",
            calibration_session_id="cal_001",
            calibration_source="real_hw",
        )
        self.assertTrue(p.exists())
        config, findings = load_coordinate_config(str(p))
        self.assertEqual(config.horizontal_sign, -1.0)
        self.assertEqual(config.vertical_sign, -1.0)

    def test_default_signs_are_plus_one(self):
        config = CoordinateConfig()
        self.assertEqual(config.horizontal_sign, 1.0)
        self.assertEqual(config.vertical_sign, 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
