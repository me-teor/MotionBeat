#!/usr/bin/env python3
"""Generate annotation template from cue windows (C7.4 Task B)

Creates a rich annotation file with all cue windows marked as 'unconfirmed'.
Does NOT auto-generate valid action labels - all entries require human confirmation.

Usage:
    python create_annotation_template.py --cues <cue_windows.csv> [options]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

RICH_COLUMNS = [
    "annotation_id",
    "recording_id",
    "segment_id",
    "cue_id",
    "gesture_label",
    "start_timestamp_ms",
    "end_timestamp_ms",
    "annotator",
    "confidence",
    "review_status",
    "notes",
]


def main():
    parser = argparse.ArgumentParser(
        description="Generate annotation template from cue windows"
    )
    parser.add_argument("--cues", required=True, help="Cue windows CSV")
    parser.add_argument("--output-dir", default=None,
                        help="Output directory")
    parser.add_argument("--annotator", default="pending",
                        help="Annotator identifier")
    args = parser.parse_args()

    cues = pd.read_csv(args.cues)
    recording_id = str(cues.iloc[0]["recording_id"])

    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        out_dir = Path("algorithms/data/annotations") / recording_id
    out_dir.mkdir(parents=True, exist_ok=True)

    rich_path = out_dir / "annotations_rich.csv"
    export_path = out_dir / "annotations.csv"

    rows = []
    for idx, (_, cue) in enumerate(cues.iterrows()):
        rows.append({
            "annotation_id": idx + 1,
            "recording_id": recording_id,
            "segment_id": 0,
            "cue_id": int(cue.get("cue_number", idx + 1)),
            "gesture_label": str(cue.get("cue_label", "Unknown")).capitalize(),
            "start_timestamp_ms": int(cue["start_timestamp_ms"]),
            "end_timestamp_ms": int(cue["end_timestamp_ms"]),
            "annotator": args.annotator,
            "confidence": 0.0,
            "review_status": "unconfirmed",
            "notes": "template from cue window, NOT auto-confirmed",
        })

    rich_df = pd.DataFrame(rows, columns=RICH_COLUMNS)
    rich_df.to_csv(rich_path, index=False)
    print(f"Rich annotation template: {rich_path} ({len(rich_df)} entries)")
    print(f"All entries marked as 'unconfirmed' - human review required")

    confirmed = rich_df[
        rich_df["review_status"].isin(["confirmed", "corrected"])
    ]
    export_cols = ["recording_id", "gesture_label",
                   "start_timestamp_ms", "end_timestamp_ms"]
    confirmed[export_cols].to_csv(export_path, index=False)
    print(f"C++ compatible export: {export_path} ({len(confirmed)} confirmed)")
    print(f"\nNOTE: 0 confirmed annotations. Run annotate.py to confirm entries.")

    status_counts = rich_df["review_status"].value_counts().to_dict()
    print(f"Status: {status_counts}")


if __name__ == "__main__":
    main()
