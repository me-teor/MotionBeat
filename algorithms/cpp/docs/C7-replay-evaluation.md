# C7: Real IMU Data Replay and Algorithm Evaluation

## Purpose

A command-line tool and supporting library that reads real Huangshanpai IMU
CSV recordings, replays them through the existing C1-C6 algorithm pipeline
(C2 -> C3 -> C4 only, without C5 rhythm scoring), and evaluates gesture
recognition quality against human annotations.

This module does **not** add new gesture classification logic. It only
wraps existing C2/C3/C4 components for offline replay and computes metrics.

## Architecture

```
CSV File ──> csv_loader ──> GestureReplaySession ──> ReplayEvent[]
                                  │
                                  ├── IMUStreamProcessor (C2)
                                  ├── MotionSegmenter (C3)
                                  ├── MotionFeatureExtractor (C4 features)
                                  └── GestureClassifier (C4 classify)

Annotation File ──> annotation loader ──> Annotation[]

ReplayEvent[] + Annotation[] ──> evaluator ──> EvaluationReport
```

### Why not MotionPipeline?

`MotionPipeline` (C6) requires a `BeatMap` and a `TimeMap` to start, because
it includes C5 rhythm scoring. C7 evaluates gesture recognition in isolation
without song time synchronization. `GestureReplaySession` composes C2/C3/C4
directly, avoiding the need to fabricate a beat map or fake BLE time sync.

## Components

### csv_loader (`csv_loader.hpp/cpp`)

Parses IMU CSV files with strict validation:

```
device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
```

- Rejects NaN, infinity, and empty fields per-line.
- Reports duplicate sequence numbers and timestamp regressions as warnings.
- Continues parsing after per-line errors to collect all issues.
- Never silently interpolates or rewrites timestamps.

### annotation (`annotation.hpp/cpp`)

Parses ground-truth annotation files:

```
recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms
```

- `gesture_label` must be one of: Up, Down, Left, Right.
- `start_timestamp_ms` must be strictly less than `end_timestamp_ms`.

### replay_session (`replay_session.hpp/cpp`)

`GestureReplaySession` wraps C2/C3/C4 with the same state-transition logic
as `MotionPipeline::process_sample` but without C5:

1. Feed sample through `IMUStreamProcessor` (C2 filter/validate).
2. Feed filtered sample through `MotionSegmenter` (C3).
3. Drive `MotionFeatureExtractor` from segmenter state transitions.
4. On segment emission: extract features, classify gesture (C4).
5. `finish()` drains in-flight segments by feeding synthetic quiet samples.

### evaluator (`evaluator.hpp/cpp`)

Computes metrics by one-to-one matching:

**Matching rule**: A prediction matches an annotation if the prediction's
peak timestamp falls within
`[annotation.start - tolerance, annotation.end + tolerance]`.
Matching is by **time only** (not label), so wrong-direction predictions
appear as off-diagonal entries in the confusion matrix.

**Greedy closest-first**: All candidate pairs are sorted by temporal distance
and matched greedily, ensuring each annotation and prediction is matched at
most once. This prevents a single real action from being counted as correct
by multiple predictions.

**Per-direction metrics** (Up/Down/Left/Right):
- TP = confusion[d][d]
- FP = sum(confusion[other][d]) + false triggers with label d
- FN = sum(confusion[d][other]) + missed annotations with label d
- Precision = TP / (TP + FP)
- Recall = TP / (TP + FN)
- F1 = 2 * P * R / (P + R)

**Unknown predictions** are counted separately and excluded from the
confusion matrix and per-direction P/R/F1.

**Timing errors** (over matched pairs):
- Start error = predicted.start - annotation.start
- End error = predicted.end - annotation.end
- Latency = predicted.peak - annotation.end

**False trigger rate** = false_triggers / (recording_duration_ms / 60000)

### replay_tool (`replay_tool.cpp`)

CLI tool:

```
replay_tool --input <imu.csv> [--annotations <ann.csv>] \
            [--output <dir>] [--tolerance <ms>]
```

Output files:
- `segments.csv` - all detected segments
- `events.csv` - all classification events with status and rejection reason
- `metrics.json` - evaluation metrics (if annotations provided)
- `report.txt` - human-readable summary

## Time Domains

Three distinct time axes exist in the system:

1. **Device monotonic clock** - `IMUSample.timestamp_ms`, from the IMU sensor.
   Used by C2/C3/C4. This is the axis in the CSV files.
2. **PC monotonic clock** - not used in C7 (no BLE sync).
3. **Song playback time** - not used in C7 (no beat map).

C7 operates entirely in the device clock domain. BLE time synchronization and
song time mapping are deferred to cross-team integration.

## Data Format

### IMU CSV

```
device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
1,1,1000,0.01,0.02,0.98,0.5,1.2,-0.3
```

Units:
- `ax_g, ay_g, az_g`: acceleration in g (including gravity)
- `gx_dps, gy_dps, gz_dps`: angular velocity in degrees per second
- `timestamp_ms`: milliseconds, monotonic non-decreasing

### Annotation CSV

```
recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms
rec001,Up,1000,1200
rec001,Down,2000,2200
```

### Manifest (optional, not parsed by the tool)

A separate JSON manifest can record experiment metadata:
- `user_id`: participant identifier
- `wearing_method`: wrist/chest/waist
- `device_config`: sensor settings
- `experiment_batch`: recording session identifier

## Known Limitations

1. **No real device evaluation**: All testing uses synthetic data. Real
   Huangshanpai IMU recordings have not been processed. Reports must state
   this explicitly.
2. **Thresholds uncalibrated**: All segmentation/classification thresholds
   are initial guesses, not tuned against real hardware captures.
3. **Fixed wearing pose**: `GravityModel` assumes a fixed sensor orientation.
4. **Single device per session**: `GestureReplaySession` handles one device.
   Multi-device recordings require multiple sessions.
5. **No BLE time sync**: C7 operates in device clock domain only.
6. **finish() uses synthetic quiet samples**: Draining in-flight segments
   feeds gyro=0/accel=gravity samples. If the real recording ends mid-motion,
   the segment may be finalized differently than with real trailing data.
   Events produced by `finish()` are flagged with `flushed=true` in
   `ReplayEvent` and `events.csv`. Timing errors for flushed events may be
   unreliable because `end_timestamp_ms` is based on synthetic samples.

## C7.1 Reliability Audit

### Audit Findings

| # | Check | Result | Fix |
|---|-------|--------|-----|
| 1 | UNKNOWN/missed in Recall | Correct | None needed |
| 2 | False positive counting | Correct | None needed |
| 3 | Greedy matching cardinality | **BUG** | Replaced with Kuhn's algorithm |
| 4 | finish() marks incomplete as Normal | **BUG** | Added `flushed` flag to ReplayEvent |
| 5 | Duplicate/interrupt/abnormal end | Partial | Fixed via Issue 4 |
| 6 | P/R/F1/confusion matrix consistency | Correct | None needed |
| 7 | Distinguish real vs synthetic | **Missing** | Added `--data-source` CLI flag |

### Issue 3: Greedy Matching Suboptimal Cardinality

**Counter-example**: Two annotations (Up at t=1000, Down at t=1002) and two
predictions (Up at t=1003, Down at t=1005) with tolerance=4. Greedy matches
the closest pair (A2-P1, distance=1) first, blocking A1 entirely → 1 match.
Optimal: A1-P1 + A2-P2 → 2 matches.

**Fix**: Replaced greedy closest-first with Kuhn's augmenting path algorithm
for maximum bipartite matching. Edges sorted by distance ensure closer
predictions are preferred when multiple maximum matchings exist.

### Issue 4: finish() Masks Incomplete Actions

**Problem**: `finish()` feeds synthetic quiet samples (gyro=0, accel=gravity)
to flush in-flight segments. The segmenter emits these with `Normal`
termination, making incomplete actions appear as valid gestures.

**Fix**: `ReplayEvent` now has a `bool flushed` field. Events produced by
`finish()` set `flushed=true`. The `events.csv` output includes a `flushed`
column. The report shows the count of flushed events. Consumers can
optionally exclude flushed events from timing error statistics or flag them
as lower confidence.

### Issue 7: Data Source Identification

**Problem**: Reports did not distinguish synthetic vs real device data.

**Fix**: Added `--data-source <name>` CLI flag (default: `synthetic`). The
value appears in `report.txt` and stderr output. When `data-source=synthetic`,
the report explicitly notes "Synthetic data; real device evaluation not
performed."

## Test Coverage

- `test_csv_loader.cpp`: 10 tests (valid parse, missing columns, NaN, inf,
  empty field, duplicate sequence, time regression, file not found, partial
  valid, no header)
- `test_evaluator.cpp`: 12 tests (perfect match, no predictions, no
  annotations, wrong direction, multi-direction, one-to-one, timing errors,
  false trigger rate, unknown predictions, out-of-tolerance, **maximum
  cardinality matching**, **three-way matching**)
- `test_replay_session.cpp`: 9 tests (Up gesture, quiet, deterministic,
  reset, ambiguous, finish drains, multi-instance, **finish sets flushed**,
  **normal events not flushed**)
