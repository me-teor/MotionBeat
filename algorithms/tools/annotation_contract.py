"""Existing current/target annotation contracts, shared by validation and export.

This module is intentionally independent of the interactive annotation GUI.
File hashes are not part of this schema; action times are never filled from cues.
"""
import math
from numbers import Integral, Real

import pandas as pd

RICH_COLUMNS = [
    "annotation_id", "recording_id", "segment_id", "cue_id", "gesture_label",
    "start_timestamp_ms", "end_timestamp_ms", "annotator", "confidence",
    "review_status", "notes",
]
TARGET_COLUMNS = [
    "annotation_id", "recording_id", "segment_id", "cue_id", "gesture_label",
    "action_start_ms", "action_end_ms", "action_peak_ms", "cue_start_ms",
    "cue_end_ms", "annotator_id", "annotator_confidence", "review_status",
    "reviewer_id", "notes",
]
ACTION_COLUMNS = ["action_start_ms", "action_end_ms", "action_peak_ms"]
REPLAY_COLUMNS = ["recording_id", "gesture_label", "start_timestamp_ms", "end_timestamp_ms"]
REVIEWED = {"confirmed", "corrected"}
REVIEW_STATUSES = REVIEWED | {"rejected", "unconfirmed", "pending"}


def detect_annotation_format(df):
    # A damaged target must not fall back to legacy/Cue time columns.
    return "target" if set(TARGET_COLUMNS).difference(RICH_COLUMNS).intersection(df.columns) else "current"


def timestamp_ms(value):
    """Accept only finite, nonnegative integer milliseconds representable by uint64."""
    if isinstance(value, bool) or not isinstance(value, (Integral, Real)):
        raise ValueError("time must be an integer millisecond value")
    if not isinstance(value, Integral) and (not math.isfinite(value) or value != math.floor(value)):
        raise ValueError("time must be finite integer milliseconds")
    result = int(value)
    if not 0 <= result <= (1 << 64) - 1:
        raise ValueError("time is outside uint64 milliseconds")
    return result


def annotation_contract_errors(df):
    """Return structural/real-time errors; unreviewed drafts may keep empty times."""
    fmt = detect_annotation_format(df)
    required = TARGET_COLUMNS if fmt == "target" else RICH_COLUMNS
    missing = [c for c in required if c not in df.columns]
    if missing:
        return [("annotation_columns", f"{fmt} annotation missing columns: {missing}")]
    if df.empty:
        return [("annotation_columns", "annotation file is empty")]
    errors = []
    for idx, row in df.iterrows():
        prefix = f"annotation row {idx}: "
        status = row["review_status"]
        if status not in REVIEW_STATUSES:
            errors.append(("review_status", prefix + "invalid review_status"))
        rid = row["recording_id"]
        if not isinstance(rid, str) or not rid.strip() or any(c in rid for c in ',\r\n"'):
            errors.append(("annotation_identity", prefix + "recording_id is empty or not CSV-safe"))
        cols = ACTION_COLUMNS if fmt == "target" else REPLAY_COLUMNS[2:]
        values = []
        for col in cols:
            value = row[col]
            if pd.isna(value):
                if status in REVIEWED:
                    errors.append(("action_interval", prefix + f"{col} is required for {status}"))
                values.append(None)
                continue
            try:
                values.append(timestamp_ms(value))
            except (TypeError, ValueError, OverflowError) as exc:
                errors.append(("action_interval", prefix + f"{col}: {exc}"))
                values.append(None)
        start, end = values[:2]
        if start is not None and end is not None and start >= end:
            errors.append(("action_interval", prefix + "action start must precede end"))
        if fmt == "target" and all(v is not None for v in values):
            if not start <= values[2] <= end:
                errors.append(("action_interval", prefix + "action_peak_ms must lie within action bounds"))
            if (status in REVIEWED and pd.notna(row["cue_start_ms"])
                    and pd.notna(row["cue_end_ms"])
                    and start == row["cue_start_ms"] and end == row["cue_end_ms"]):
                errors.append(("cue_window_copy", prefix + "Cue bounds cannot substitute for real action bounds"))
    return errors


def replay_annotations(df):
    """Validate every reviewed row before selecting and exporting real action bounds."""
    errors = annotation_contract_errors(df)
    if errors:
        raise ValueError("; ".join(message for _, message in errors))
    reviewed = df[df["review_status"].isin(REVIEWED)].copy()
    if not reviewed["gesture_label"].isin(["Up", "Down", "Left", "Right"]).all():
        raise ValueError("C++ annotation export supports only reviewed Up/Down/Left/Right labels")
    fmt = detect_annotation_format(df)
    if fmt == "target":
        reviewed = reviewed.rename(columns={
            "action_start_ms": "_real_start_ms", "action_end_ms": "_real_end_ms",
        })
        out = reviewed[["recording_id", "gesture_label", "_real_start_ms", "_real_end_ms"]].copy()
        out.columns = REPLAY_COLUMNS
    else:
        out = reviewed[REPLAY_COLUMNS].copy()
    for col in REPLAY_COLUMNS[2:]:
        out[col] = out[col].map(timestamp_ms)
    return out
