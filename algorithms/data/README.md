# MotionBeat Data Directory

## Structure

```
data/
  raw/           # Raw IMU recordings from real devices (empty - no real data yet)
  processed/     # Processed/filtered recordings (empty)
  synthetic/     # Synthetic test fixtures with known ground truth
```

## IMU CSV Format

```
device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
```

- `device_id`: uint32, device identifier
- `sequence`: uint32, sample sequence number (monotonic)
- `timestamp_ms`: uint64, milliseconds, device monotonic clock
- `ax_g, ay_g, az_g`: float, acceleration in g (including gravity)
- `gx_dps, gy_dps, gz_dps`: float, angular velocity in degrees per second

## Annotation Format

```
recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms
```

- `recording_id`: string, recording session identifier
- `gesture_label`: one of Up, Down, Left, Right
- `start_timestamp_ms`: uint64, action start in device clock
- `end_timestamp_ms`: uint64, action end in device clock

## Status

**No real device data has been recorded yet.** The `raw/` and `processed/`
directories are empty. All current testing uses synthetic data generated
in-test or from the `synthetic/` fixtures.

Real Huangshanpai IMU recordings must be placed in `raw/` with corresponding
annotation files. The `replay_tool` can then be used to evaluate algorithm
performance against ground truth.
