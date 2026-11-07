"""BL06 digest gates and BL07 evaluation CLI lifecycle regressions."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_validated_evaluation as evaluation
from coordinate_config import sha256_file


class ReplayDigestGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.imu, self.ann, self.config = root / "imu.csv", root / "ann.csv", root / "config.json"
        self.out = root / "replay"
        self.out.mkdir()
        for path in (self.imu, self.ann, self.config):
            path.write_bytes(b"synthetic fixture\n")
        self.provenance = {
            "imu_sha256": sha256_file(str(self.imu)),
            "coordinate_config_sha256": sha256_file(str(self.config)),
        }

    def run_mock_replay(self):
        with patch.object(evaluation.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            return evaluation.run_replay_tool(
                "tool", str(self.imu), str(self.ann), str(self.out), "synthetic", 500,
                coordinate_config=str(self.config))

    def test_matching_digests_pass(self):
        (self.out / "provenance.json").write_text(json.dumps(self.provenance))
        self.assertEqual(self.run_mock_replay().returncode, 0)

    def test_missing_or_mismatched_digests_fail(self):
        for field in ("imu_sha256", "coordinate_config_sha256"):
            for value in (None, "", "0" * 64, "not-a-digest"):
                with self.subTest(field=field, value=value):
                    data = dict(self.provenance)
                    if value is None:
                        data.pop(field)
                    else:
                        data[field] = value
                    (self.out / "provenance.json").write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        self.run_mock_replay()

    def test_missing_provenance_fails(self):
        with self.assertRaises(ValueError):
            self.run_mock_replay()



CLI_SHIM = r"""
import hashlib,json,os,subprocess,sys
from pathlib import Path
sys.path.insert(0, 'algorithms/tools')
import run_validated_evaluation as app
original_run = subprocess.run
def fake_run(cmd, **kwargs):
    if Path(cmd[0]).name != 'a1-fake-replay':
        return original_run(cmd, **kwargs)
    mode = os.environ.get('A1_FAKE_REPLAY_MODE', 'success')
    def arg(name): return cmd[cmd.index(name)+1]
    out=Path(arg('--output')); out.mkdir(parents=True, exist_ok=True)
    prov={'imu_sha256':hashlib.sha256(Path(arg('--input')).read_bytes()).hexdigest()}
    if '--coordinate-config' in cmd:
        prov['coordinate_config_sha256']=hashlib.sha256(Path(arg('--coordinate-config')).read_bytes()).hexdigest()
    if mode == 'mismatch': prov['imu_sha256']='0'*64
    if mode == 'missing_hash': prov.pop('imu_sha256')
    if mode != 'missing_provenance':
        (out/'provenance.json').write_text(json.dumps(prov))
    if mode != 'missing_metrics':
        (out/'metrics.json').write_text('invalid JSON' if mode == 'bad_metrics' else ('{}' if mode == 'empty_metrics' else ('{"total_annotations":0}' if mode == 'wrong_count' else '{"total_annotations":1}')))
    if mode != 'missing_events': (out/'events.csv').write_text('synthetic,event\n')
    (out/'segments.csv').write_text('synthetic,segment\n')
    (out/'report.txt').write_text('synthetic test double, no hardware\n')
    return subprocess.CompletedProcess(cmd, 7 if mode == 'nonzero' else 0, '', 'synthetic replay')
app.subprocess.run=fake_run
sys.exit(app.main())
"""


class EvaluationCliTests(unittest.TestCase):
    def setUp(self):
        import os
        from algorithms.tests.synthetic_test_data import make_synthetic_imu, make_target_format_annotations
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.imu, self.ann = self.root / "imu.csv", self.root / "target.csv"
        self.config = self.root / "config.json"
        self.tool = self.root / "a1-fake-replay"
        self.tool.write_bytes(b"synthetic test double")
        self.out = self.root / "new" / "nested" / "evaluation"
        make_synthetic_imu(n_samples=200).to_csv(self.imu, index=False)
        make_target_format_annotations(n=1).to_csv(self.ann, index=False)
        self.config.write_text(json.dumps({
            "horizontal_axis": 0, "vertical_axis": 1,
            "horizontal_sign": 1, "vertical_sign": 1,
            "calibration_source": "unverified",
        }))
        self.env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")

    def cli(self, mode="success", extra=()):
        self.env["A1_FAKE_REPLAY_MODE"] = mode
        return subprocess.run([
            sys.executable, "-B", "-c", CLI_SHIM,
            "--imu", str(self.imu), "--annotations", str(self.ann),
            "--config", str(self.config), "--data-source", "synthetic",
            "--tool", str(self.tool), "--output", str(self.out), *extra,
        ], cwd=Path(__file__).resolve().parents[2], env=self.env,
           capture_output=True, text=True)

    def provenance(self):
        path = self.out / "experiment_provenance.json"
        self.assertTrue(path.is_file(), f"missing provenance: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_failed(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        p = self.provenance()
        self.assertEqual(p["status"], "failed")
        self.assertFalse(p["evaluation_passed"])
        self.assertTrue(p["error"])
        self.assertFalse((self.out / "replay_output" / "metrics.json").exists())
        self.assertFalse(p.get("outputs"))
        return p

    def test_success_publishes_verified_results_and_provenance(self):
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        p = self.provenance()
        self.assertEqual(p["status"], "succeeded")
        self.assertTrue(p["evaluation_passed"])
        self.assertTrue(p["validation_passed"])
        self.assertTrue(p["replay_executed"])
        self.assertEqual(p["replay_returncode"], 0)
        self.assertTrue(p["hash_validation_passed"])
        self.assertTrue((self.out / "replay_output" / "metrics.json").is_file())
        self.assertTrue((self.out / "replay_output" / "experiment_provenance.json").is_file())

    def test_skip_replay_is_validated_only_not_evaluated(self):
        r = self.cli(extra=["--skip-replay"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        p = self.provenance()
        self.assertEqual(p["status"], "validated_only")
        self.assertIsNone(p["evaluation_passed"])
        self.assertFalse(p["replay_executed"])
        self.assertIsNone(p["replay_returncode"])
        self.assertIsNone(p["hash_validation_passed"])
        self.assertFalse((self.out / "replay_output").exists())

    def test_ground_truth_failure_records_failure_without_export(self):
        import pandas as pd
        a = pd.read_csv(self.ann)
        a["action_peak_ms"] = float("nan")
        a.to_csv(self.ann, index=False)
        p = self.assert_failed(self.cli())
        self.assertFalse(p["validation_passed"])
        self.assertFalse(p["replay_executed"])
        self.assertFalse((self.out / "annotations_replay.csv").exists())

    def test_manifest_validation_failure_records_failure(self):
        md = self.root / "manifests"
        md.mkdir()
        (md / "invalid.json").write_text(json.dumps({
            "schema_version": "1.0.0", "recording_id": "synthetic_target",
            "split": "invalid",
        }))
        p = self.assert_failed(self.cli(extra=["--manifests-dir", str(md)]))
        self.assertFalse(p["manifest_validation_passed"])
        self.assertFalse(p["replay_executed"])

    def test_missing_or_empty_manifest_directory_is_not_success(self):
        md = self.root / "empty_manifests"
        md.mkdir()
        p = self.assert_failed(self.cli(extra=["--manifests-dir", str(md)]))
        self.assertFalse(p["manifest_validation_passed"])

    def test_replay_nonzero_quarantines_partial_results(self):
        p = self.assert_failed(self.cli(mode="nonzero"))
        self.assertTrue(p["replay_executed"])
        self.assertEqual(p["replay_returncode"], 7)

    def test_hash_mismatch_fails_without_publishing_metrics(self):
        p = self.assert_failed(self.cli(mode="mismatch"))
        self.assertTrue(p["replay_executed"])
        self.assertEqual(p["replay_returncode"], 0)
        self.assertFalse(p["hash_validation_passed"])

    def test_missing_digest_is_failure(self):
        self.assert_failed(self.cli(mode="missing_hash"))

    def test_missing_replay_provenance_is_failure(self):
        self.assert_failed(self.cli(mode="missing_provenance"))

    def test_missing_metrics_is_failure(self):
        self.assert_failed(self.cli(mode="missing_metrics"))

    def test_malformed_metrics_is_failure(self):
        self.assert_failed(self.cli(mode="bad_metrics"))

    def test_metrics_without_annotation_count_fail(self):
        self.assert_failed(self.cli(mode="empty_metrics"))

    def test_metrics_annotation_count_must_match_export(self):
        self.assert_failed(self.cli(mode="wrong_count"))

    def test_missing_events_is_failure(self):
        self.assert_failed(self.cli(mode="missing_events"))

    def test_missing_imu_has_failure_provenance_with_null_digest(self):
        self.imu.unlink()
        p = self.assert_failed(self.cli())
        self.assertIsNone(p["inputs"]["imu_sha256"])

    def test_missing_annotations_have_failure_provenance(self):
        self.ann.unlink()
        p = self.assert_failed(self.cli())
        self.assertIsNone(p["inputs"]["annotations_sha256"])

    def test_missing_config_has_failure_provenance(self):
        self.config.unlink()
        self.assert_failed(self.cli())

    def test_nonempty_output_is_preserved_and_rejected(self):
        self.out.mkdir(parents=True)
        old = self.out / "metrics.json"
        old.write_bytes(b"existing user result")
        r = self.cli()
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(old.read_bytes(), b"existing user result")
        self.assertFalse((self.out / "experiment_provenance.json").exists())

    def test_valid_manifest_allows_success(self):
        from dataset_manifest import create_manifest, save_manifest
        md = self.root / "valid_manifests"
        m = create_manifest(str(self.imu), str(self.ann), "synthetic_target",
                            "calibration", "synthetic_a1", recording_type="calibration")
        save_manifest(m, str(md / "recording.json"))
        r = self.cli(extra=["--manifests-dir", str(md)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.provenance()["manifest_validation_passed"])

    def test_missing_manifest_file_reference_fails(self):
        from dataset_manifest import create_manifest, save_manifest
        md = self.root / "missing_file_manifest"
        m = create_manifest(str(self.imu), str(self.ann), "synthetic_target",
                            "calibration", "synthetic_a1", recording_type="calibration")
        m.imu_file = str(self.root / "missing.csv")
        save_manifest(m, str(md / "recording.json"))
        p = self.assert_failed(self.cli(extra=["--manifests-dir", str(md)]))
        self.assertFalse(p["manifest_validation_passed"])

    def test_missing_executable_records_failure_without_claiming_execution(self):
        self.tool.unlink()
        p = self.assert_failed(self.cli())
        self.assertFalse(p["replay_executed"])
        self.assertIsNone(p["replay_returncode"])

    def test_output_path_that_is_a_file_fails_cleanly(self):
        self.out = self.root / "output_is_file"
        self.out.write_text("preserve")
        r = self.cli()
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.out.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
