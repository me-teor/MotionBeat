"""dataset_manifest.py 的自动化测试 (C7.4.5 任务 D)

使用 unittest 标准库，不依赖 pytest。
覆盖:
- 有效 Manifest
- 同一录制属于多个 split
- 同一会话跨 calibration 和 test
- 文件哈希重复
- exploratory 数据进入测试集
- 已冻结测试集被修改
- Manifest 哈希不一致
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).parent))
from dataset_manifest import (
    create_manifest, validate_manifests, save_manifest,
    load_manifests_from_dir,
)
from synthetic_test_data import (
    make_synthetic_imu, make_synthetic_annotations, write_test_data,
)


class DatasetManifestTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        imu = make_synthetic_imu()
        ann = make_synthetic_annotations(n=4)
        self.paths = write_test_data(self.tmp_path, imu=imu, annotations=ann)

    def tearDown(self):
        self._tmp.cleanup()

    def test_single_valid_manifest(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
        )
        findings = validate_manifests([m])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 0)

    def test_multiple_valid_manifests(self):
        m1 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
            session_id="session_001",
        )
        m2 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_002",
            split="test",
            dataset_id="ds_001",
            session_id="session_002",
        )
        findings = validate_manifests([m1, m2])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertEqual(len(errors), 0)

    def test_same_recording_multiple_splits(self):
        m1 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
        )
        m2 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="test",
            dataset_id="ds_001",
        )
        findings = validate_manifests([m1, m2])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "split_conflict" for f in errors))

    def test_session_cross_calib_and_test(self):
        m1 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
            session_id="shared_session",
        )
        m2 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_002",
            split="test",
            dataset_id="ds_001",
            session_id="shared_session",
        )
        findings = validate_manifests([m1, m2])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "session_split_leak" for f in errors))

    def test_imu_hash_duplicate(self):
        m1 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
            session_id="s1",
        )
        m2 = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_002",
            split="test",
            dataset_id="ds_001",
            session_id="s2",
        )
        findings = validate_manifests([m1, m2])
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "hash_duplicate" for f in warnings))

    def test_exploratory_warning(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="exploratory",
            dataset_id="ds_001",
        )
        findings = validate_manifests([m])
        warnings = [f for f in findings if f.severity == "WARNING"]
        self.assertTrue(any(f.check == "exploratory_in_dataset" for f in warnings))

    def test_frozen_test_hash_mismatch(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="test",
            dataset_id="ds_001",
            frozen=True,
        )
        m.imu_sha256 = "0" * 64
        findings = validate_manifests([m])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "frozen_test_modified" for f in errors))

    def test_frozen_test_hash_match(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="test",
            dataset_id="ds_001",
            frozen=True,
        )
        findings = validate_manifests([m])
        errors = [f for f in findings if f.severity == "ERROR"]
        frozen_errors = [f for f in errors if f.check == "frozen_test_modified"]
        self.assertEqual(len(frozen_errors), 0)

    def test_invalid_split_value(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
        )
        m.split = "invalid_split"
        findings = validate_manifests([m])
        errors = [f for f in findings if f.severity == "ERROR"]
        self.assertTrue(any(f.check == "split_value" for f in errors))

    def test_save_and_load(self):
        m = create_manifest(
            imu_path=self.paths["imu"],
            annotations_path=self.paths["annotations"],
            recording_id="synthetic_001",
            split="calibration",
            dataset_id="ds_001",
        )
        out_dir = self.tmp_path / "manifests"
        save_manifest(m, str(out_dir / "m1.json"))
        loaded = load_manifests_from_dir(str(out_dir))
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].recording_id, "synthetic_001")
        self.assertEqual(loaded[0].split, "calibration")


if __name__ == "__main__":
    unittest.main(verbosity=2)
