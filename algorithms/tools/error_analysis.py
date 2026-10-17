#!/usr/bin/env python3
"""MotionBeat 错误分析 (C7.4 任务 E)

对比人工标注与算法预测，分类错误原因并提出改进建议。

错误类别:
    - C3_missed:          C3 未检测到动作 (标注无匹配片段)
    - C3_over_segmented:  C3 将一个动作切成多个片段
    - C4_rejected_unknown: C4 将目标动作拒绝为 Unknown
    - C4_wrong_direction:  C4 方向识别错误
    - C4_false_accept:     C4 错误接受负样本
    - annotation_uncertain: 标注不确定

用法:
    python error_analysis.py --annotations <ann.csv> --events <events.csv> \
        --segments <segments.csv> [options]
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

ERROR_CATEGORIES = [
    "C3_missed",
    "C3_over_segmented",
    "C4_rejected_unknown",
    "C4_wrong_direction",
    "C4_false_accept",
    "annotation_uncertain",
]


def load_annotations(path):
    return pd.read_csv(path)


def load_events(path):
    return pd.read_csv(path)


def load_segments(path):
    return pd.read_csv(path)


def load_rich(path):
    if not path or not Path(path).exists():
        return None
    return pd.read_csv(path)


def analyze_errors(annotations, events, segments, rich_df, tolerance_ms=500):
    errors = []
    accepted_events = events[
        (events.get("classify_status", "") == "Accepted") &
        (events.get("label", "") != "Unknown")
    ].copy()
    rejected_events = events[
        events.get("classify_status", "") == "RejectedUnknown"
    ].copy()

    ann_matched = [False] * len(annotations)
    seg_matched = [False] * len(segments)

    for a_idx, (_, ann) in enumerate(annotations.iterrows()):
        ann_start = ann["start_timestamp_ms"]
        ann_end = ann["end_timestamp_ms"]
        ann_label = ann["gesture_label"]

        overlapping_segs = []
        for s_idx, (_, seg) in enumerate(segments.iterrows()):
            seg_start = seg["start_ms"]
            seg_end = seg["end_ms"]
            overlap = min(seg_end, ann_end + tolerance_ms) - \
                      max(seg_start, ann_start - tolerance_ms)
            if overlap > 0:
                overlapping_segs.append((s_idx, seg, overlap))

        if not overlapping_segs:
            errors.append({
                "category": "C3_missed",
                "annotation_index": a_idx,
                "annotation_label": ann_label,
                "annotation_start": int(ann_start),
                "annotation_end": int(ann_end),
                "detail": "C3 未检测到对应动作片段",
            })
            continue

        overlapping_segs.sort(key=lambda x: -x[2])
        if len(overlapping_segs) > 1:
            seg_times = [s["start_ms"] for _, s, _ in overlapping_segs]
            errors.append({
                "category": "C3_over_segmented",
                "annotation_index": a_idx,
                "annotation_label": ann_label,
                "annotation_start": int(ann_start),
                "annotation_end": int(ann_end),
                "detail": f"C3 产生 {len(overlapping_segs)} 个片段: "
                          f"starts={seg_times}",
            })

        best_s_idx, best_seg, _ = overlapping_segs[0]
        seg_matched[best_s_idx] = True
        ann_matched[a_idx] = True

        seg_id = best_s_idx + 1
        matching_events = events[events.get("segment_id", 0) == seg_id]

        if matching_events.empty:
            errors.append({
                "category": "C3_missed",
                "annotation_index": a_idx,
                "annotation_label": ann_label,
                "annotation_start": int(ann_start),
                "annotation_end": int(ann_end),
                "detail": f"片段 {seg_id} 无分类事件",
            })
            continue

        ev = matching_events.iloc[0]
        ev_status = ev.get("classify_status", "")
        ev_label = ev.get("label", "")

        if ev_status == "RejectedUnknown":
            errors.append({
                "category": "C4_rejected_unknown",
                "annotation_index": a_idx,
                "annotation_label": ann_label,
                "annotation_start": int(ann_start),
                "annotation_end": int(ann_end),
                "segment_id": int(seg_id),
                "predicted_label": ev_label,
                "confidence": float(ev.get("confidence", 0)),
                "detail": f"C4 将目标动作 {ann_label} 拒绝为 Unknown",
            })
        elif ev_status == "Accepted" and ev_label != ann_label:
            errors.append({
                "category": "C4_wrong_direction",
                "annotation_index": a_idx,
                "annotation_label": ann_label,
                "annotation_start": int(ann_start),
                "annotation_end": int(ann_end),
                "segment_id": int(seg_id),
                "predicted_label": ev_label,
                "confidence": float(ev.get("confidence", 0)),
                "detail": f"C4 方向错误: 真实={ann_label}, 预测={ev_label}",
            })

    for s_idx, (_, seg) in enumerate(segments.iterrows()):
        if seg_matched[s_idx]:
            continue
        seg_id = s_idx + 1
        matching_events = events[events.get("segment_id", 0) == seg_id]
        if matching_events.empty:
            continue
        ev = matching_events.iloc[0]
        if ev.get("classify_status", "") == "Accepted" and \
                ev.get("label", "") != "Unknown":
            errors.append({
                "category": "C4_false_accept",
                "segment_id": int(seg_id),
                "predicted_label": ev.get("label", ""),
                "confidence": float(ev.get("confidence", 0)),
                "segment_start": int(seg["start_ms"]),
                "segment_end": int(seg["end_ms"]),
                "detail": "C4 错误接受负样本为有效手势",
            })

    if rich_df is not None:
        for _, row in rich_df.iterrows():
            if row.get("review_status") == "unconfirmed":
                errors.append({
                    "category": "annotation_uncertain",
                    "annotation_id": int(row.get("annotation_id", 0)),
                    "cue_id": int(row.get("cue_id", 0)),
                    "detail": "标注未确认，无法判定正误",
                })

    return errors


def generate_suggestions(error_counts):
    suggestions = []

    n_missed = error_counts.get("C3_missed", 0)
    if n_missed > 0:
        suggestions.append(
            f"C3 漏检 {n_missed} 个动作。建议: 降低 C3 激活阈值 "
            f"或增加最大持续时间限制，减少漏检。"
        )

    n_over = error_counts.get("C3_over_segmented", 0)
    if n_over > 0:
        suggestions.append(
            f"C3 过分割 {n_over} 个动作。建议: 提高 C3 静息阈值 "
            f"或增加最小持续时间，合并相邻片段。"
        )

    n_rej = error_counts.get("C4_rejected_unknown", 0)
    if n_rej > 0:
        suggestions.append(
            f"C4 拒识 {n_rej} 个目标动作。建议: 降低 C4 置信度下限 "
            f"或调整方向判定阈值，减少误拒。"
        )

    n_wrong = error_counts.get("C4_wrong_direction", 0)
    if n_wrong > 0:
        suggestions.append(
            f"C4 方向错误 {n_wrong} 个。建议: 检查方向判定特征权重，"
            f"分析错误方向分布，校准方向阈值。"
        )

    n_false = error_counts.get("C4_false_accept", 0)
    if n_false > 0:
        suggestions.append(
            f"C4 误接受 {n_false} 个负样本。建议: 提高 C4 置信度下限 "
            f"或增加方向一致性约束，减少误接受。"
        )

    n_uncertain = error_counts.get("annotation_uncertain", 0)
    if n_uncertain > 0:
        suggestions.append(
            f"仍有 {n_uncertain} 条标注未确认。建议: 完成人工确认 "
            f"后再进行最终评估。"
        )

    if not suggestions:
        suggestions.append("未发现显著错误，算法表现良好。")

    return suggestions


def main():
    parser = argparse.ArgumentParser(
        description="MotionBeat 错误分析"
    )
    parser.add_argument("--annotations", required=True,
                        help="C++ 兼容标注 CSV")
    parser.add_argument("--events", required=True, help="events.csv")
    parser.add_argument("--segments", required=True, help="segments.csv")
    parser.add_argument("--rich", default=None,
                        help="Rich 标注 CSV (含状态信息)")
    parser.add_argument("--tolerance", type=int, default=500,
                        help="匹配时间容差 (ms)")
    parser.add_argument("--output", default=None,
                        help="输出 JSON 文件路径")
    args = parser.parse_args()

    annotations = load_annotations(args.annotations)
    events = load_events(args.events)
    segments = load_segments(args.segments)
    rich_df = load_rich(args.rich)

    errors = analyze_errors(
        annotations, events, segments, rich_df, args.tolerance
    )

    error_counts = defaultdict(int)
    for e in errors:
        error_counts[e["category"]] += 1

    suggestions = generate_suggestions(error_counts)

    result = {
        "total_errors": len(errors),
        "error_counts": dict(error_counts),
        "errors": errors,
        "suggestions": suggestions,
    }

    print("\n" + "=" * 60)
    print("错误分析结果")
    print("=" * 60)
    print(f"\n总错误数: {len(errors)}")
    print(f"\n错误类别分布:")
    for cat in ERROR_CATEGORIES:
        count = error_counts.get(cat, 0)
        print(f"  {cat:>25}: {count}")

    print(f"\n改进建议:")
    for i, s in enumerate(suggestions, 1):
        print(f"  {i}. {s}")
    print("=" * 60)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"\n错误分析已保存: {args.output}")


if __name__ == "__main__":
    main()
