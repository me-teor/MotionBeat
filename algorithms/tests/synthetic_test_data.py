"""合成测试数据生成器 (C7.4.5 任务 D)

所有数据明确标记为 synthetic，不伪装成真实 Ground Truth。
"""

import pandas as pd
from pathlib import Path


def make_synthetic_imu(
    n_samples: int = 1000,
    start_ms: int = 0,
    interval_ms: int = 10,
    device_id: int = 1,
) -> pd.DataFrame:
    rows = []
    for i in range(n_samples):
        t = start_ms + i * interval_ms
        rows.append({
            "device_id": device_id,
            "sequence": i + 1,
            "timestamp_ms": t,
            "ax_g": 0.01 * (i % 7),
            "ay_g": -0.01 * (i % 5),
            "az_g": 0.98 + 0.005 * (i % 3),
            "gx_dps": 0.1 * (i % 4),
            "gy_dps": -0.1 * (i % 6),
            "gz_dps": 0.05 * (i % 8),
        })
    return pd.DataFrame(rows)


def make_synthetic_annotations(
    n: int = 4,
    recording_id: str = "synthetic_test",
    directions: list[str] | None = None,
    start_ms: int = 100,
    interval_ms: int = 2000,
    duration_ms: int = 500,
    review_status: str = "confirmed",
    cue_id_start: int = 1,
) -> pd.DataFrame:
    if directions is None:
        directions = ["Up", "Down", "Left", "Right"]
    rows = []
    for i in range(n):
        d = directions[i % len(directions)]
        s = start_ms + i * interval_ms
        e = s + duration_ms
        rows.append({
            "annotation_id": i + 1,
            "recording_id": recording_id,
            "segment_id": 0,
            "cue_id": cue_id_start + i,
            "gesture_label": d,
            "start_timestamp_ms": s,
            "end_timestamp_ms": e,
            "annotator": "synthetic_test",
            "confidence": 1.0,
            "review_status": review_status,
            "notes": "synthetic test data, NOT real ground truth",
        })
    return pd.DataFrame(rows)


def make_synthetic_cues(
    annotations: pd.DataFrame,
    cue_labels: list[str] | None = None,
) -> pd.DataFrame:
    rows = []
    for idx, (_, ann) in enumerate(annotations.iterrows()):
        label = cue_labels[idx] if cue_labels and idx < len(cue_labels) else "UP"
        rows.append({
            "recording_id": ann["recording_id"],
            "cue_number": int(ann["cue_id"]),
            "cue_label": label,
            "start_timestamp_ms": int(ann["start_timestamp_ms"]),
            "end_timestamp_ms": int(ann["end_timestamp_ms"]),
            "sample_count": 50,
            "note": "synthetic CUE WINDOW, NOT real",
        })
    return pd.DataFrame(rows)


def make_target_format_annotations(
    n: int = 4,
    recording_id: str = "synthetic_target",
    directions: list[str] | None = None,
    action_start_ms: int = 100,
    interval_ms: int = 2000,
    action_duration_ms: int = 400,
    cue_duration_ms: int = 1512,
    review_status: str = "confirmed",
) -> pd.DataFrame:
    if directions is None:
        directions = ["Up", "Down", "Left", "Right"]
    rows = []
    for i in range(n):
        d = directions[i % len(directions)]
        cue_s = action_start_ms + i * interval_ms
        cue_e = cue_s + cue_duration_ms
        act_s = cue_s + 500
        act_e = act_s + action_duration_ms
        act_peak = act_s + action_duration_ms // 2
        rows.append({
            "annotation_id": i + 1,
            "recording_id": recording_id,
            "segment_id": 0,
            "cue_id": i + 1,
            "gesture_label": d,
            "action_start_ms": act_s,
            "action_end_ms": act_e,
            "action_peak_ms": act_peak,
            "cue_start_ms": cue_s,
            "cue_end_ms": cue_e,
            "annotator_id": "synthetic_test",
            "annotator_confidence": 1.0,
            "review_status": review_status,
            "reviewer_id": "",
            "notes": "synthetic target format, NOT real",
        })
    return pd.DataFrame(rows)


def write_test_data(
    dir_path: Path,
    imu: pd.DataFrame | None = None,
    annotations: pd.DataFrame | None = None,
    cues: pd.DataFrame | None = None,
) -> dict[str, str]:
    dir_path = Path(dir_path)
    dir_path.mkdir(parents=True, exist_ok=True)
    paths = {}
    if imu is not None:
        p = dir_path / "imu.csv"
        imu.to_csv(p, index=False)
        paths["imu"] = str(p)
    if annotations is not None:
        p = dir_path / "annotations_rich.csv"
        annotations.to_csv(p, index=False)
        paths["annotations"] = str(p)
    if cues is not None:
        p = dir_path / "cue_windows.csv"
        cues.to_csv(p, index=False)
        paths["cues"] = str(p)
    return paths
