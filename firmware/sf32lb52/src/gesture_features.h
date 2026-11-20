#ifndef MB_GESTURE_FEATURES_H
#define MB_GESTURE_FEATURES_H

#include <stddef.h>
#include <stdint.h>

#include "gesture_model.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MB_GESTURE_MAX_WINDOW_SAMPLES 128

typedef struct {
    uint32_t timestamp_ms;
    float ax_g;
    float ay_g;
    float az_g;
    float gx_dps;
    float gy_dps;
    float gz_dps;
} mb_gesture_imu_sample_t;

/*
 * Extract the same 65 features used by the Python training pipeline.
 * The first sample is treated as the boundary/overlap sample and excluded
 * from centered time-series statistics. Magnitudes use the full raw window.
 * sample_hz should be the measured sensor rate (47.619 Hz for this dataset).
 * Returns 0 on success, negative on invalid input.
 */
int mb_gesture_extract_features(
    const mb_gesture_imu_sample_t *samples,
    size_t sample_count,
    float sample_hz,
    float out_features[MB_GESTURE_FEATURE_COUNT]);

#ifdef __cplusplus
}
#endif
#endif
