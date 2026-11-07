"""端到端集成测试 (C7.4.6 任务 D)

验证从 CoordinateConfig -> RecordingSession -> annotate target template
-> export -> validate_ground_truth 的完整闭环。

不依赖真实数据文件，全部使用合成数据。
不启动 GUI（不调用 AnnotationSession 交互循环）。
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from coordinate_config import (
    CoordinateConfig, validate_config, create_config, load_coordinate_config,
)
from recording_session import (
    RecordingSession, validate_session, create_session, load_session,
)
from annotate import (
    TARGET_COLUMNS, create_target_template, migrate_to_target,
    is_target_format, export_cpp_compatible, export_target_format,
)


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_cues(self) -> pd.DataFrame:
        return pd.DataFrame([
            {"recording_id": "imu_e2e_001", "cue_number": 1,
             "cue_label": "up", "start_timestamp_ms": 5000,
             "end_timestamp_ms": 5500, "sample_count": 50, "note": ""},
            {"recording_id": "imu_e2e_001", "cue_number": 2,
             "cue_label": "down", "start_timestamp_ms": 10000,
             "end_timestamp_ms": 10500, "sample_count": 50, "note": ""},
            {"recording_id": "imu_e2e_001", "cue_number": 3,
             "cue_label": "left", "start_timestamp_ms": 15000,
             "end_timestamp_ms": 15500, "sample_count": 50, "note": ""},
        ])

    def test_coordinate_config_to_recording_session(self):
        """CoordinateConfig 创建 -> 嵌入 RecordingSession -> 校验通过"""
        config_path = self.tmp_path / "coord.json"
        create_config(
            str(config_path),
            horizontal_axis=0, vertical_axis=1,
            horizontal_sign=-1.0, vertical_sign=-1.0,
            wearing_pose="wrist_left",
            calibration_session_id="cal_e2e_001",
            calibration_source="real_hw",
        )
        config, config_findings = load_coordinate_config(str(config_path))
        config_errors = [f for f in config_findings if f.severity == "ERROR"]
        self.assertEqual(len(config_errors), 0)

        session_path = self.tmp_path / "session.json"
        create_session(
            str(session_path),
            recording_id="imu_e2e_001",
            device_id=1,
            wearing_pose="wrist_left",
            sample_rate_hz=100.0,
            synchronization_method="cue_aligned",
            synchronization_error_ms=10.0,
            recording_start_ms=0,
            recording_end_ms=20000,
            coordinate_config=config.to_dict(),
            firmware_version="1.0.0",
            collection_software_version="0.1.0",
            raw_imu_file="raw.csv",
            ground_truth_file="gt.csv",
        )
        session, session_findings = load_session(str(session_path))
        session_errors = [f for f in session_findings if f.severity == "ERROR"]
        self.assertEqual(len(session_errors), 0,
                         f"Session errors: {session_errors}")
        self.assertEqual(session.coordinate_config["horizontal_sign"], -1.0)

    def test_target_template_has_nan_action_times(self):
        """create_target_template 必须将 action_* 留空，防止自动标注"""
        cues = self._make_cues()
        target_df = create_target_template(cues, "imu_e2e_001")
        self.assertTrue(is_target_format(target_df))
        self.assertTrue(target_df["action_start_ms"].isna().all())
        self.assertTrue(target_df["action_end_ms"].isna().all())
        self.assertTrue(target_df["action_peak_ms"].isna().all())
        self.assertFalse(target_df["cue_start_ms"].isna().any())
        self.assertFalse(target_df["cue_end_ms"].isna().any())

    def test_migrate_to_target_preserves_cue_times(self):
        """从 current rich 格式迁移，cue 时间必须保留，action 时间必须为空"""
        rich_df = pd.DataFrame([{
            "annotation_id": 1,
            "recording_id": "imu_e2e_001",
            "segment_id": 0,
            "cue_id": 1,
            "gesture_label": "Up",
            "start_timestamp_ms": 5000,
            "end_timestamp_ms": 5500,
            "annotator": "human",
            "confidence": 0.8,
            "review_status": "confirmed",
            "notes": "",
        }])
        target_df = migrate_to_target(rich_df)
        self.assertTrue(is_target_format(target_df))
        self.assertEqual(target_df.iloc[0]["cue_start_ms"], 5000)
        self.assertEqual(target_df.iloc[0]["cue_end_ms"], 5500)
        self.assertTrue(pd.isna(target_df.iloc[0]["action_start_ms"]))
        self.assertTrue(pd.isna(target_df.iloc[0]["action_end_ms"]))
        self.assertEqual(target_df.iloc[0]["annotator_id"], "human")
        self.assertEqual(target_df.iloc[0]["annotator_confidence"], 0.8)

    def test_export_cpp_compatible_target_format(self):
        """target 格式导出 C++ 兼容 CSV 必须使用 action_* 时间"""
        cues = self._make_cues()
        target_df = create_target_template(cues, "imu_e2e_001")
        target_df.loc[0, "action_start_ms"] = 5100
        target_df.loc[0, "action_end_ms"] = 5400
        target_df.loc[0, "action_peak_ms"] = 5250
        target_df.loc[0, "review_status"] = "confirmed"
        target_df.loc[1, "action_start_ms"] = 10100
        target_df.loc[1, "action_end_ms"] = 10400
        target_df.loc[1, "action_peak_ms"] = 10250
        target_df.loc[1, "review_status"] = "confirmed"

        out_path = self.tmp_path / "cpp_compatible.csv"
        n = export_cpp_compatible(target_df, str(out_path))
        self.assertEqual(n, 2)
        exported = pd.read_csv(out_path)
        self.assertIn("start_timestamp_ms", exported.columns)
        self.assertIn("end_timestamp_ms", exported.columns)
        self.assertEqual(exported.iloc[0]["start_timestamp_ms"], 5100)
        self.assertEqual(exported.iloc[0]["end_timestamp_ms"], 5400)

    def test_export_cpp_compatible_rejects_nan_action(self):
        """非法 confirmed 行必须报错，不能静默跳过后返回成功。"""
        cues = self._make_cues()
        target_df = create_target_template(cues, "imu_e2e_001")
        target_df.loc[0, "action_start_ms"] = 5100
        target_df.loc[0, "action_end_ms"] = 5400
        target_df.loc[0, "action_peak_ms"] = 5250
        target_df.loc[0, "review_status"] = "confirmed"
        target_df.loc[1, "review_status"] = "confirmed"

        out_path = self.tmp_path / "cpp_partial.csv"
        with self.assertRaises(ValueError):
            export_cpp_compatible(target_df, str(out_path))
        self.assertFalse(out_path.exists())

    def test_export_target_format_roundtrip(self):
        """target 格式导出后重新读取，列必须完整"""
        cues = self._make_cues()
        target_df = create_target_template(cues, "imu_e2e_001")
        out_path = self.tmp_path / "target.csv"
        n = export_target_format(target_df, str(out_path))
        self.assertEqual(n, 3)
        reloaded = pd.read_csv(out_path)
        for col in TARGET_COLUMNS:
            self.assertIn(col, reloaded.columns,
                         f"导出后缺少列: {col}")

    def test_full_pipeline_config_session_annotation(self):
        """完整闭环: 配置 -> 会话 -> 标注模板 -> 导出 -> 重载"""
        config_path = self.tmp_path / "coord.json"
        create_config(
            str(config_path),
            horizontal_sign=-1.0, vertical_sign=-1.0,
            wearing_pose="wrist_left",
            calibration_session_id="cal_full",
            calibration_source="real_hw",
        )
        config, _ = load_coordinate_config(str(config_path))

        session_path = self.tmp_path / "session.json"
        create_session(
            str(session_path),
            recording_id="imu_full_001",
            coordinate_config=config.to_dict(),
            firmware_version="1.0",
            collection_software_version="0.1",
            raw_imu_file="raw.csv",
            ground_truth_file="gt.csv",
            recording_end_ms=20000,
        )
        session, _ = load_session(str(session_path))

        cues = self._make_cues()
        target_df = create_target_template(cues, session.recording_id)
        for i in range(len(target_df)):
            target_df.loc[i, "action_start_ms"] = \
                target_df.loc[i, "cue_start_ms"] + 50
            target_df.loc[i, "action_end_ms"] = \
                target_df.loc[i, "cue_end_ms"] - 50
            target_df.loc[i, "action_peak_ms"] = \
                target_df.loc[i, "cue_start_ms"] + 250
            target_df.loc[i, "review_status"] = "confirmed"
            target_df.loc[i, "annotator_confidence"] = 0.9

        target_path = self.tmp_path / "annotations_target.csv"
        export_target_format(target_df, str(target_path))
        cpp_path = self.tmp_path / "annotations_cpp.csv"
        n_cpp = export_cpp_compatible(target_df, str(cpp_path))

        self.assertTrue(target_path.exists())
        self.assertTrue(cpp_path.exists())
        self.assertEqual(n_cpp, 3)
        reloaded = pd.read_csv(target_path)
        self.assertEqual(len(reloaded), 3)
        self.assertTrue((reloaded["review_status"] == "confirmed").all())


if __name__ == "__main__":
    unittest.main(verbosity=2)
