"""validate_ground_truth.py 的自动化测试 (C7.4.5 任务 D)

使用 unittest 标准库，不依赖 pytest。
覆盖:
- 有效标注
- 非法方向
- 重复 annotation_id
- 不唯一 cue_id 的安全关联
- Cue 时间冒充动作边界
- 时间戳倒退
- 非法动作区间
- 缺少同步元数据
- 未确认标注
- 标注来源不独立
"""

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).parent))
from validate_ground_truth import (
    run_validation, detect_annotation_format,
)
from synthetic_test_data import (
    make_synthetic_imu, make_synthetic_annotations, make_synthetic_cues,
    make_target_format_annotations, write_test_data,
)
from synthetic_test_data import (
    make_synthetic_imu, make_synthetic_annotations, make_synthetic_cues,
    make_target_format_annotations, write_test_data,
)


class ValidateGroundTruthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_valid_data(self):
        imu = make_synthetic_imu(n_samples=1000, start_ms=0, interval_ms=10)
        ann = make_synthetic_annotations(
            n=4, recording_id="synthetic_valid",
            directions=["Up", "Down", "Left", "Right"],
            start_ms=100, interval_ms=2000, duration_ms=500,
            review_status="confirmed",
        )
        return write_test_data(self.tmp_path, imu=imu, annotations=ann)

    def test_valid_annotations_pass(self):
        paths = self._make_valid_data()
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertTrue(report.passed, [f.message for f in report.errors])

    def test_info_findings_present(self):
        paths = self._make_valid_data()
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        info_count = sum(1 for f in report.findings if f.severity == "INFO")
        self.assertGreater(info_count, 0)

    def test_current_format_detected(self):
        paths = self._make_valid_data()
        df = pd.read_csv(paths["annotations"])
        self.assertEqual(detect_annotation_format(df), "current")

    def test_target_format_detected(self):
        ann = make_target_format_annotations(n=4)
        self.assertEqual(detect_annotation_format(ann), "target")

    def test_invalid_direction_label(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(directions=["Up", "Down", "Left", "Sideways"])
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "direction_labels" for f in report.errors))

    def test_unknown_label_allowed(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(directions=["Up", "Down", "Left", "Unknown"])
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        dir_errors = [f for f in report.errors if f.check == "direction_labels"]
        self.assertEqual(len(dir_errors), 0)

    def test_duplicate_annotation_id(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=4)
        ann.loc[1, "annotation_id"] = ann.loc[0, "annotation_id"]
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "annotation_id_unique" for f in report.errors))

    def test_non_unique_cue_id_warning(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=4, cue_id_start=1)
        ann.loc[1, "cue_id"] = 1
        ann.loc[3, "cue_id"] = 2
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        warnings = [f for f in report.warnings if f.check == "cue_id_uniqueness"]
        self.assertGreater(len(warnings), 0)

    def test_unique_cue_id_ok(self):
        paths = self._make_valid_data()
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        cue_warnings = [f for f in report.warnings if f.check == "cue_id_uniqueness"]
        self.assertEqual(len(cue_warnings), 0)

    def test_cue_window_copied_as_action(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=4, duration_ms=1512)
        cues = make_synthetic_cues(ann)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann, cues=cues)
        report = run_validation(paths["imu"], paths["annotations"], paths["cues"], None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "cue_window_copy" for f in report.errors))

    def test_real_action_boundaries_ok(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=4, duration_ms=400, start_ms=150)
        cues = make_synthetic_cues(ann)
        for i in range(len(cues)):
            cues.loc[i, "start_timestamp_ms"] = ann.loc[i, "start_timestamp_ms"] - 100
            cues.loc[i, "end_timestamp_ms"] = ann.loc[i, "end_timestamp_ms"] + 100
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann, cues=cues)
        report = run_validation(paths["imu"], paths["annotations"], paths["cues"], None, None)
        cue_errors = [f for f in report.errors if f.check == "cue_window_copy"]
        self.assertEqual(len(cue_errors), 0)

    def test_timestamp_non_monotonic(self):
        imu = make_synthetic_imu(n_samples=100)
        imu.loc[50, "timestamp_ms"] = imu.loc[49, "timestamp_ms"] - 5
        ann = make_synthetic_annotations(n=2, start_ms=200)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "timestamp_monotonicity" for f in report.errors))

    def test_duplicate_timestamp(self):
        imu = make_synthetic_imu(n_samples=100)
        imu.loc[50, "timestamp_ms"] = imu.loc[49, "timestamp_ms"]
        ann = make_synthetic_annotations(n=2, start_ms=200)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "timestamp_duplicates" for f in report.errors))

    def test_start_after_end(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=1, duration_ms=500)
        ann.loc[0, "start_timestamp_ms"] = 600
        ann.loc[0, "end_timestamp_ms"] = 100
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "action_interval" for f in report.errors))

    def test_action_outside_imu_range(self):
        imu = make_synthetic_imu(n_samples=100, start_ms=0, interval_ms=10)
        ann = make_synthetic_annotations(n=1, start_ms=5000, duration_ms=500)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "action_interval" for f in report.errors))

    def test_action_too_short(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=1, duration_ms=50)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        warnings = [f for f in report.warnings if f.check == "action_interval"]
        self.assertGreater(len(warnings), 0)

    def test_unconfirmed_blocks_evaluation(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=2, review_status="unconfirmed")
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "review_status" for f in report.errors))

    def test_pending_blocks_evaluation(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=2, review_status="pending")
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "review_status" for f in report.errors))

    def test_predicted_label_column_detected(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=2)
        ann["predicted_label"] = ["Up", "Down"]
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertTrue(any(f.check == "annotation_source" for f in report.errors))

    def test_auto_note_detected(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=2)
        ann.loc[0, "notes"] = "auto-generated from algorithm"
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertTrue(any(f.check == "annotation_source" for f in report.warnings))

    def test_imu_missing_column(self):
        imu = make_synthetic_imu()
        imu = imu.drop(columns=["az_g"])
        ann = make_synthetic_annotations(n=2)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)
        self.assertTrue(any(f.check == "imu_columns" for f in report.errors))

    def test_annotation_missing_column(self):
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=2)
        ann = ann.drop(columns=["review_status"])
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertFalse(report.passed)

    def test_no_session_meta_warning(self):
        paths = self._make_valid_data()
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        self.assertTrue(any(
            f.check == "time_sync" and f.severity == "WARNING"
            for f in report.warnings
        ))

    def test_target_format_no_cue_copy_warning(self):
        imu = make_synthetic_imu(n_samples=2000)
        ann = make_target_format_annotations(n=4)
        paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)
        report = run_validation(paths["imu"], paths["annotations"], None, None, None)
        fmt_warnings = [f for f in report.warnings if f.check == "annotation_format"]
        self.assertEqual(len(fmt_warnings), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
