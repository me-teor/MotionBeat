"""BL05 regressions: real action times, schema selection and C++ export."""
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from annotate import TARGET_COLUMNS, create_target_template, export_cpp_compatible
from run_validated_evaluation import export_replay_annotations
from validate_ground_truth import run_validation, detect_annotation_format
from algorithms.tests.synthetic_test_data import make_synthetic_imu, make_synthetic_annotations


class AnnotationContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.imu = self.root / "imu.csv"
        make_synthetic_imu(n_samples=200).to_csv(self.imu, index=False)
        self.cues = pd.DataFrame([{
            "recording_id": "synthetic_a1", "cue_number": 1, "cue_label": "UP",
            "start_timestamp_ms": 100, "end_timestamp_ms": 700,
        }])

    def target(self):
        ann = create_target_template(self.cues, "synthetic_a1")
        ann.loc[0, ["action_start_ms", "action_end_ms", "action_peak_ms",
                    "review_status"]] = [200, 600, 350, "confirmed"]
        return ann

    def validate(self, ann, cues=None):
        path = self.root / "annotations.csv"
        ann.to_csv(path, index=False)
        cp = self.root / "cues.csv"
        if cues is not None:
            cues.to_csv(cp, index=False)
        return run_validation(str(self.imu), str(path),
                              str(cp) if cues is not None else None, None, None)

    def test_template_is_exactly_fifteen_columns_and_has_no_action_times(self):
        ann = create_target_template(self.cues, "synthetic_a1")
        self.assertEqual(list(ann), TARGET_COLUMNS)
        self.assertEqual(len(ann.columns), 15)
        self.assertTrue(ann[["action_start_ms", "action_end_ms",
                             "action_peak_ms"]].isna().all().all())
        self.assertEqual(ann.loc[0, "review_status"], "unconfirmed")
        self.assertFalse(self.validate(ann).passed)

    def test_pure_target_passes_without_legacy_columns(self):
        ann = self.target()
        self.assertNotIn("start_timestamp_ms", ann)
        report = self.validate(ann)
        self.assertTrue(report.passed, report.errors)

    def test_confirmed_and_corrected_require_all_three_action_times(self):
        for status in ("confirmed", "corrected"):
            for col in ("action_start_ms", "action_end_ms", "action_peak_ms"):
                with self.subTest(status=status, column=col):
                    ann = self.target()
                    ann.loc[0, "review_status"] = status
                    ann.loc[0, col] = pd.NA
                    # Legacy times must never rescue missing real action times.
                    ann["start_timestamp_ms"], ann["end_timestamp_ms"] = 200, 600
                    self.assertFalse(self.validate(ann).passed)

    def test_partial_target_cannot_fall_back_to_legacy_schema(self):
        for col in TARGET_COLUMNS:
            with self.subTest(missing=col):
                ann = self.target().drop(columns=[col])
                ann["start_timestamp_ms"], ann["end_timestamp_ms"] = 200, 600
                self.assertEqual(detect_annotation_format(ann), "target")
                self.assertFalse(self.validate(ann).passed)

    def test_peak_must_be_inside_real_action_interval(self):
        for peak in (199, 601):
            with self.subTest(peak=peak):
                ann = self.target()
                ann.loc[0, "action_peak_ms"] = peak
                self.assertFalse(self.validate(ann).passed)

    def test_peak_endpoints_are_inclusive(self):
        for peak in (200, 600):
            with self.subTest(peak=peak):
                ann = self.target()
                ann.loc[0, "action_peak_ms"] = peak
                self.assertTrue(self.validate(ann).passed)

    def test_invalid_action_numeric_values_fail_without_truncation(self):
        for val in (-1, 200.5, float("inf"), "not-a-time"):
            with self.subTest(value=val):
                ann = self.target()
                ann.loc[0, "action_start_ms"] = val
                self.assertFalse(self.validate(ann).passed)

    def test_legacy_schema_still_validates_and_exports(self):
        ann = make_synthetic_annotations(n=1, start_ms=200, duration_ms=400)
        self.assertTrue(self.validate(ann).passed)
        path = self.root / "legacy.csv"
        ann.to_csv(path, index=False)
        self.assertEqual(export_replay_annotations(str(path), str(self.root / "out.csv")), 1)

    def test_target_export_uses_action_times_even_with_conflicting_legacy_columns(self):
        ann = self.target()
        ann["start_timestamp_ms"], ann["end_timestamp_ms"] = 100, 700
        path, out = self.root / "target.csv", self.root / "out.csv"
        ann.to_csv(path, index=False)
        self.assertEqual(export_replay_annotations(str(path), str(out)), 1)
        exported = pd.read_csv(out)
        self.assertEqual(list(exported), ["recording_id", "gesture_label",
                                         "start_timestamp_ms", "end_timestamp_ms"])
        self.assertEqual(exported.loc[0, "start_timestamp_ms"], 200)
        self.assertEqual(exported.loc[0, "end_timestamp_ms"], 600)
        self.assertNotIn(".0", out.read_text())

    def test_pure_target_export_works(self):
        path, out = self.root / "target.csv", self.root / "out.csv"
        self.target().to_csv(path, index=False)
        self.assertEqual(export_replay_annotations(str(path), str(out)), 1)

    def test_both_exporters_reject_invalid_confirmed_row_instead_of_skipping(self):
        for col in ("action_start_ms", "action_end_ms", "action_peak_ms"):
            ann = pd.concat([self.target(), self.target()], ignore_index=True)
            ann.loc[1, "annotation_id"] = 2
            ann.loc[1, col] = pd.NA
            path = self.root / "invalid.csv"
            ann.to_csv(path, index=False)
            for name in ("gui", "evaluation"):
                with self.subTest(column=col, exporter=name):
                    out = self.root / (col + name + ".csv")
                    with self.assertRaises(ValueError):
                        if name == "gui":
                            export_cpp_compatible(ann, str(out))
                        else:
                            export_replay_annotations(str(path), str(out))
                    self.assertFalse(out.exists())

    def test_cue_bounds_cannot_become_action_bounds_without_external_cue_file(self):
        ann = self.target()
        ann.loc[0, ["action_start_ms", "action_end_ms"]] = [100, 700]
        self.assertFalse(self.validate(ann).passed)

    def test_one_cue_copy_among_valid_rows_is_an_error(self):
        ann = pd.concat([self.target(), self.target()], ignore_index=True)
        ann.loc[1, ["annotation_id", "cue_id"]] = [2, 2]
        ann.loc[1, ["action_start_ms", "action_end_ms"]] = [100, 700]
        self.assertFalse(self.validate(ann, self.cues).passed)

    def test_gui_confirmation_requires_a_real_peak(self):
        from annotate import AnnotationSession
        session = object.__new__(AnnotationSession)
        session.rich_df = self.target()
        session.current_idx = 0
        session.target_mode = True
        session.rich_df.loc[0, "action_peak_ms"] = pd.NA
        self.assertFalse(session._has_action_time())

    def test_no_confirmed_rows_cannot_pass_formal_evaluation(self):
        ann = self.target()
        ann.loc[0, "review_status"] = "rejected"
        self.assertFalse(self.validate(ann).passed)


if __name__ == "__main__":
    unittest.main()
