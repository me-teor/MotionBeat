"""BL06 raw-byte and Python/C++ interoperability regressions."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from coordinate_config import sha256_file, sha256_dict


class FileDigestTests(unittest.TestCase):
    def test_file_bytes_are_distinct_from_normalized_json(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a.json", Path(td) / "b.json"
            a.write_bytes(b'{"a":1,"b":2}\n')
            b.write_bytes(b'{ "b": 2, "a": 1 }\r\n')
            self.assertEqual(json.loads(a.read_bytes()), json.loads(b.read_bytes()))
            self.assertEqual(sha256_dict(json.loads(a.read_bytes())),
                             sha256_dict(json.loads(b.read_bytes())))
            self.assertNotEqual(sha256_file(str(a)), sha256_file(str(b)))
            self.assertEqual(sha256_file(str(a)), hashlib.sha256(a.read_bytes()).hexdigest())


class CppDigestInteropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        value = os.environ.get("MOTIONBEAT_REPLAY_TOOL")
        if not value:
            raise unittest.SkipTest("Set MOTIONBEAT_REPLAY_TOOL to a freshly built replay_tool")
        cls.tool = Path(value).resolve()
        if not cls.tool.is_file():
            raise RuntimeError(f"replay_tool does not exist: {cls.tool}")

    def test_same_config_and_imu_file_hashes_match_hashlib_for_each_byte_variant(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = {
                "horizontal_axis": 0, "vertical_axis": 1,
                "horizontal_sign": 1, "vertical_sign": 1,
                "wearing_pose": "wrist_left", "calibration_source": "unverified",
            }
            config_digests, imu_digests = [], []
            for index, newline in enumerate(("\n", "\r\n")):
                with self.subTest(newline=repr(newline)):
                    cp, ip, out = root / f"config{index}.json", root / f"imu{index}.csv", root / str(index)
                    cp.write_bytes((json.dumps(cfg, indent=index * 2 or None) + newline).encode())
                    header = "device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps"
                    ip.write_bytes((header + newline + newline.join(
                        f"1,{i},{i*10},0,0,1,0,0,0" for i in range(200)) + newline).encode())
                    result = subprocess.run([
                        str(self.tool), "--input", str(ip), "--coordinate-config", str(cp),
                        "--output", str(out), "--data-source", "synthetic",
                    ], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    p = json.loads((out / "provenance.json").read_text())
                    self.assertEqual(p["coordinate_config_sha256"], hashlib.sha256(cp.read_bytes()).hexdigest())
                    self.assertEqual(p["imu_sha256"], hashlib.sha256(ip.read_bytes()).hexdigest())
                    config_digests.append(p["coordinate_config_sha256"])
                    imu_digests.append(p["imu_sha256"])
            self.assertEqual(len(set(config_digests)), 2)
            self.assertEqual(len(set(imu_digests)), 2)

    def test_real_cli_target_pipeline_publishes_only_verified_results(self):
        from algorithms.tests.synthetic_test_data import make_synthetic_imu, make_target_format_annotations
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            imu, ann = root / "imu.csv", root / "target.csv"
            make_synthetic_imu(n_samples=200).to_csv(imu, index=False)
            make_target_format_annotations(n=1).to_csv(ann, index=False)
            out = root / "evaluation"
            r = subprocess.run([
                sys.executable, "-B", "algorithms/tools/run_validated_evaluation.py",
                "--imu", str(imu), "--annotations", str(ann), "--tool", str(self.tool),
                "--data-source", "synthetic", "--output", str(out),
            ], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            p = json.loads((out / "experiment_provenance.json").read_text(encoding="utf-8"))
            self.assertEqual(p["status"], "succeeded")
            self.assertTrue(p["evaluation_passed"])
            self.assertTrue(p["hash_validation_passed"])
            self.assertEqual(p["inputs"]["imu_sha256"], hashlib.sha256(imu.read_bytes()).hexdigest())
            self.assertTrue((out / "replay_output" / "metrics.json").is_file())

    def test_real_replay_cannot_succeed_with_a_partial_invalid_annotation_file(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            imu, ann = root / "imu.csv", root / "annotations.csv"
            imu.write_text("device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps\n"
                           "1,1,0,0,0,1,0,0,0\n")
            ann.write_text("recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms\n"
                           "synthetic,Up,100,600\nsynthetic,Down,100x,600\n")
            out = root / "replay"
            r = subprocess.run([str(self.tool), "--input", str(imu), "--annotations", str(ann),
                                "--output", str(out), "--data-source", "synthetic"],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("invalid annotation", r.stderr.lower())
            self.assertFalse((out / "metrics.json").exists())


if __name__ == "__main__":
    unittest.main()
