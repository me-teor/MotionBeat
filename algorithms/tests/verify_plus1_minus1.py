"""C7.4.6-S 任务 E: 真实 IMU +1/-1 对照验证"""
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

os.chdir(r"D:\VC\MotionBeat")

TOOL = r"algorithms\cpp\build_c746s\Debug\replay_tool.exe"
IMU = r"algorithms\data\processed\real_20261017\numeric_id_test\imu_20261017_201243.csv"
CONFIG_PLUS1 = r"algorithms\data\config\coord_plus1_reference.json"
CONFIG_MINUS1 = r"algorithms\data\config\coord_minus1_unverified_example.json"
OUT_PLUS1 = r"algorithms\data\results\c746s_plus1"
OUT_MINUS1 = r"algorithms\data\results\c746s_minus1"

def run_replay(config_path, output_dir, data_source):
    cmd = [TOOL, "--input", IMU, "--output", output_dir,
           "--data-source", data_source, "--coordinate-config", config_path]
    print(f"运行: {data_source}")
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stderr)
    return r

def load_events(path):
    events = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            events.append(row)
    return events

def load_provenance(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

print("=" * 60)
print("任务 E: 真实 IMU +1/-1 对照验证")
print("=" * 60)

r1 = run_replay(CONFIG_PLUS1, OUT_PLUS1, "real_plus1")
r2 = run_replay(CONFIG_MINUS1, OUT_MINUS1, "real_minus1")

if r1.returncode != 0 or r2.returncode != 0:
    print(f"错误: replay_tool 失败 (plus1={r1.returncode}, minus1={r2.returncode})")
    sys.exit(1)

prov1 = load_provenance(os.path.join(OUT_PLUS1, "provenance.json"))
prov2 = load_provenance(os.path.join(OUT_MINUS1, "provenance.json"))

events1 = load_events(os.path.join(OUT_PLUS1, "events.csv"))
events2 = load_events(os.path.join(OUT_MINUS1, "events.csv"))

segments1 = load_events(os.path.join(OUT_PLUS1, "segments.csv"))
segments2 = load_events(os.path.join(OUT_MINUS1, "segments.csv"))

print("\n=== 基本统计 ===")
print(f"plus1:  samples={prov1['total_samples']}, segments={prov1['total_segments']}, events={len(events1)}")
print(f"minus1: samples={prov2['total_samples']}, segments={prov2['total_segments']}, events={len(events2)}")

checks = []
fails = []

def check(name, actual, expected):
    ok = actual == expected
    checks.append(ok)
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] {name}: {actual} == {expected}")
    if not ok:
        fails.append(name)

print("\n=== 样本数和片段数 ===")
check("plus1 samples", prov1["total_samples"], 7270)
check("minus1 samples", prov2["total_samples"], 7270)
check("plus1 segments", prov1["total_segments"], 81)
check("minus1 segments", prov2["total_segments"], 81)

acc1 = [e for e in events1 if e["classify_status"] == "Accepted"]
acc2 = [e for e in events2 if e["classify_status"] == "Accepted"]

print("\n=== Accepted 数量 ===")
check("plus1 Accepted", len(acc1), 46)
check("minus1 Accepted", len(acc2), 46)

print("\n=== 生效配置 ===")
print(f"plus1:  h_sign={prov1['effective_horizontal_sign']}, v_sign={prov1['effective_vertical_sign']}")
print(f"minus1: h_sign={prov2['effective_horizontal_sign']}, v_sign={prov2['effective_vertical_sign']}")
check("plus1 h_sign", prov1["effective_horizontal_sign"], 1.0)
check("plus1 v_sign", prov1["effective_vertical_sign"], 1.0)
check("minus1 h_sign", prov2["effective_horizontal_sign"], -1.0)
check("minus1 v_sign", prov2["effective_vertical_sign"], -1.0)

print("\n=== 峰值时间一致性 ===")
peak_times1 = [e["peak_ms"] for e in acc1]
peak_times2 = [e["peak_ms"] for e in acc2]
check("peak times identical", peak_times1, peak_times2)

print("\n=== 置信度一致性 ===")
conf1 = [float(e["confidence"]) for e in acc1]
conf2 = [float(e["confidence"]) for e in acc2]
check("confidence identical", conf1, conf2)

print("\n=== 方向反转验证 (Up<->Down, Left<->Right) ===")
labels1 = [e["label"] for e in acc1]
labels2 = [e["label"] for e in acc2]
print(f"plus1  labels: {labels1}")
print(f"minus1 labels: {labels2}")

swap = {"Up": "Down", "Down": "Up", "Left": "Right", "Right": "Left"}
swapped_labels2 = [swap.get(l, l) for l in labels2]
check("direction swapped", swapped_labels2, labels1)

print("\n=== 片段时间一致性 ===")
seg_starts1 = [s["start_ms"] for s in segments1]
seg_starts2 = [s["start_ms"] for s in segments2]
check("segment starts identical", seg_starts1, seg_starts2)

print(f"\n{'=' * 60}")
print(f"总计: {len(checks)} 项检查, {len(fails)} 项失败")
print(f"{'=' * 60}")
if fails:
    print(f"失败项: {fails}")
    sys.exit(1)
else:
    print("全部通过!")
