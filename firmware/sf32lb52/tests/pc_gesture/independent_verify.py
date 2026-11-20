#!/usr/bin/env python3
"""Independent verification: Python reference vs ported C99 implementation."""
from __future__ import annotations
import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parents[3]
PORTED_SRC = _PROJECT_ROOT / "firmware" / "sf32lb52" / "src"

MODEL_ROOT = os.environ.get("MOTIONBEAT_MODEL_ROOT")
if MODEL_ROOT is None:
    print("ERROR: Environment variable MOTIONBEAT_MODEL_ROOT is not set.",
          file=sys.stderr)
    print("       Point it to the MotionBeat_Gesture4_Model_v1 package root.",
          file=sys.stderr)
    sys.exit(1)
MODEL_ROOT = Path(MODEL_ROOT)
if not MODEL_ROOT.is_dir():
    print(f"ERROR: MOTIONBEAT_MODEL_ROOT '{MODEL_ROOT}' does not exist.",
          file=sys.stderr)
    sys.exit(1)

TRAIN_SCRIPT = MODEL_ROOT / "train_gesture.py"
DATA_FILE = next((MODEL_ROOT / "data" / "raw").glob("*.log"))
MODEL_FILE = MODEL_ROOT / "model" / "gesture_rf.joblib"

spec = importlib.util.spec_from_file_location("train_gesture", TRAIN_SCRIPT)
tg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tg)

import joblib
model = joblib.load(MODEL_FILE)

df = tg.parse_log(DATA_FILE)
X, y, groups, metadata = tg.build_windows(df)

raw_windows = []
actions = df[df["label"].isin(["UP", "DOWN", "LEFT", "RIGHT"])]
for (label, cue), group in actions.groupby(["label", "cue"], sort=False):
    group = group.sort_values("sequence")
    raw_windows.append((label, group[["sequence", "timestamp_ms"] + tg.CHANNELS].to_numpy(float)))

static = df[df["phase"] == "static"].sort_values("line_no")
static = static.drop_duplicates(subset=["sequence"], keep="first")
for _, (start_ms, end_ms) in zip(["A", "B"], tg.STATIC_INTERVALS_MS):
    segment = static[static["timestamp_ms"].between(start_ms, end_ms)].sort_values("timestamp_ms")
    values = segment[["sequence", "timestamp_ms"] + tg.CHANNELS].to_numpy(float)
    for wi in range(len(values) // tg.WINDOW_SAMPLES):
        raw_windows.append(("NONE", values[wi * tg.WINDOW_SAMPLES:(wi + 1) * tg.WINDOW_SAMPLES]))

print(f"Total windows: {len(raw_windows)}")
print(f"Feature count: {tg.FEATURE_COUNT}")
print(f"Class names: {tg.CLASS_NAMES}")
print(f"Sample Hz: {tg.SAMPLE_HZ}")
print(f"Window samples: {tg.WINDOW_SAMPLES}")

class Sample(ctypes.Structure):
    _fields_ = [
        ("timestamp_ms", ctypes.c_uint32),
        ("ax_g", ctypes.c_float), ("ay_g", ctypes.c_float), ("az_g", ctypes.c_float),
        ("gx_dps", ctypes.c_float), ("gy_dps", ctypes.c_float), ("gz_dps", ctypes.c_float),
    ]

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    if os.name == "nt":
        lib_path = tmp / "port_test.dll"
        cmd = [
            "gcc", "-std=c99", "-O2", "-shared",
            str(PORTED_SRC / "gesture_model.c"),
            str(PORTED_SRC / "gesture_features.c"),
            "-I", str(PORTED_SRC), "-lm", "-o", str(lib_path),
        ]
    else:
        lib_path = tmp / "libport_test.so"
        cmd = [
            "gcc", "-std=c99", "-O2", "-fPIC", "-shared",
            str(PORTED_SRC / "gesture_model.c"),
            str(PORTED_SRC / "gesture_features.c"),
            "-I", str(PORTED_SRC), "-lm", "-o", str(lib_path),
        ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print("Compilation failed:", result.stderr)
        sys.exit(1)
    print(f"Compiled ported C code: {lib_path}")

    lib = ctypes.CDLL(str(lib_path))
    lib.mb_gesture_extract_features.argtypes = [
        ctypes.POINTER(Sample), ctypes.c_size_t, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float),
    ]
    lib.mb_gesture_extract_features.restype = ctypes.c_int
    lib.mb_gesture_predict.argtypes = [
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
    ]
    lib.mb_gesture_predict.restype = ctypes.c_int
    lib.mb_gesture_predict_proba.argtypes = [
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
    ]
    lib.mb_gesture_predict_proba.restype = ctypes.c_int

    max_feat_abs_err = 0.0
    max_feat_rel_err = 0.0
    max_prob_abs_err = 0.0
    pred_mismatches = 0
    mismatched_indices = []
    mismatched_features = []
    class_prob_diffs = {c: [] for c in range(tg.FEATURE_COUNT if hasattr(tg, 'FEATURE_COUNT') else 5)}

    per_class_prob_max_err = [0.0] * len(tg.CLASS_NAMES)

    for i, (label, rows) in enumerate(raw_windows):
        samples = (Sample * len(rows))()
        for j, row in enumerate(rows):
            values = np.asarray(row[2:8], dtype=np.float32)
            samples[j] = Sample(int(row[1]), *[float(v) for v in values])

        c_features = (ctypes.c_float * tg.FEATURE_COUNT)()
        rc = lib.mb_gesture_extract_features(
            samples, len(rows), ctypes.c_float(tg.SAMPLE_HZ), c_features
        )
        if rc != 0:
            print(f"  Window {i} ({label}): C extract_features returned {rc}")
            continue

        python_features = tg.window_features(rows)
        c_feat_arr = np.asarray(list(c_features), dtype=np.float32)

        feat_abs_err = np.abs(c_feat_arr - python_features)
        cur_max_abs = float(np.max(feat_abs_err))
        max_feat_abs_err = max(max_feat_abs_err, cur_max_abs)

        nonzero = np.abs(python_features) > 1e-10
        if np.any(nonzero):
            rel = feat_abs_err[nonzero] / np.abs(python_features[nonzero])
            max_feat_rel_err = max(max_feat_rel_err, float(np.max(rel)))

        if cur_max_abs > 1e-6:
            bad_idx = np.where(feat_abs_err > 1e-6)[0]
            mismatched_features.append((i, label, bad_idx.tolist()))

        c_probs = (ctypes.c_float * len(tg.CLASS_NAMES))()
        c_pred = lib.mb_gesture_predict(c_features, c_probs)
        python_pred = int(model.predict(python_features.reshape(1, -1))[0])

        if c_pred != python_pred:
            pred_mismatches += 1
            mismatched_indices.append((i, label, c_pred, python_pred))

        python_probs = model.predict_proba(python_features.reshape(1, -1))[0]
        c_prob_arr = np.asarray(list(c_probs), dtype=np.float32)
        prob_abs_err = np.abs(c_prob_arr - python_probs)
        max_prob_abs_err = max(max_prob_abs_err, float(np.max(prob_abs_err)))

        for c in range(len(tg.CLASS_NAMES)):
            per_class_prob_max_err[c] = max(per_class_prob_max_err[c], float(prob_abs_err[c]))

    print("\n=== Verification Results ===")
    print(f"Windows checked:              {len(raw_windows)}")
    print(f"Prediction mismatches:        {pred_mismatches}")
    print(f"Max feature abs error:        {max_feat_abs_err:.15e}")
    print(f"Max feature rel error:        {max_feat_rel_err:.15e}")
    print(f"Max probability abs error:    {max_prob_abs_err:.15e}")
    print(f"\nPer-class probability max abs error:")
    for c, name in enumerate(tg.CLASS_NAMES):
        print(f"  {name:6s} (class {c}): {per_class_prob_max_err[c]:.15e}")

    if mismatched_features:
        print(f"\nWindows with feature errors > 1e-6: {len(mismatched_features)}")
        for idx, label, bad in mismatched_features[:5]:
            print(f"  Window {idx} ({label}): feature indices {bad}")
    else:
        print(f"\nNo feature mismatches > 1e-6")

    if mismatched_indices:
        print(f"\nPrediction mismatches:")
        for idx, label, cp, pp in mismatched_indices:
            print(f"  Window {idx} ({label}): C={cp} Python={pp}")
    else:
        print(f"No prediction mismatches")

    result = {
        "windows_checked": len(raw_windows),
        "prediction_mismatches": pred_mismatches,
        "max_feature_abs_error": max_feat_abs_err,
        "max_feature_rel_error": max_feat_rel_err,
        "max_probability_abs_error": max_prob_abs_err,
        "per_class_prob_max_err": {tg.CLASS_NAMES[c]: per_class_prob_max_err[c] for c in range(len(tg.CLASS_NAMES))},
        "feature_mismatch_count": len(mismatched_features),
        "files_compared": {
            "ported_model_c": str(PORTED_SRC / "gesture_model.c"),
            "ported_features_c": str(PORTED_SRC / "gesture_features.c"),
            "python_reference": str(TRAIN_SCRIPT),
            "sklearn_model": str(MODEL_FILE),
        },
        "verdict": "PASS" if (pred_mismatches == 0 and max_feat_abs_err < 1e-6 and max_prob_abs_err < 1e-5) else "FAIL",
    }
    print(f"\nVerdict: {result['verdict']}")
    out_path = _SCRIPT_DIR / "independent_verification.json"
    out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Results saved to: {out_path}")

    if result["verdict"] != "PASS":
        sys.exit(1)
