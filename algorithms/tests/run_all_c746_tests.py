import unittest
import sys

modules = [
    'algorithms.tests.test_coordinate_config',
    'algorithms.tests.test_recording_session',
    'algorithms.tests.test_end_to_end',
    'algorithms.tests.test_validate_ground_truth',
    'algorithms.tests.test_dataset_manifest',
    'algorithms.tests.test_annotation_contract',
    'algorithms.tests.test_sha256_interop',
    'algorithms.tests.test_run_validated_evaluation',
    'algorithms.tests.test_gyro_bias',
    'algorithms.tests.test_startup_warmup_filter',
    'algorithms.tests.test_dc_offline_adapter',
    'algorithms.tests.test_dc_offline_adapter_r1',
    'algorithms.tests.test_dc_offline_adapter_r2',
    'algorithms.tests.test_dc_offline_adapter_r3_fixes',
    'algorithms.tests.test_dc_offline_adapter_r4_fixes',
]

loader = unittest.TestLoader()
suite = unittest.TestSuite()
total = 0
for m in modules:
    mod = __import__(m, fromlist=['*'])
    tests = loader.loadTestsFromModule(mod)
    count = tests.countTestCases()
    suite.addTests(tests)
    total += count
    print(f"  {m}: {count} tests")

print(f"\nTotal: {total} tests")
runner = unittest.TextTestRunner(verbosity=1)
result = runner.run(suite)
print(f"\nSuccess: {result.wasSuccessful()}")
print(f"Tests run: {result.testsRun}")
print(f"Failures: {len(result.failures)}")
print(f"Errors: {len(result.errors)}")
print(f"Skipped: {len(result.skipped)}")
sys.exit(0 if result.wasSuccessful() else 1)
