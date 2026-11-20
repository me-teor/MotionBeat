#include "gesture_features.h"

#include <math.h>

static double mb_get_axis(const mb_gesture_imu_sample_t *s, int axis)
{
    switch (axis) {
        case 0: return s->ax_g;
        case 1: return s->ay_g;
        case 2: return s->az_g;
        case 3: return s->gx_dps;
        case 4: return s->gy_dps;
        default: return s->gz_dps;
    }
}

int mb_gesture_extract_features(
    const mb_gesture_imu_sample_t *samples,
    size_t sample_count,
    float sample_hz,
    float out_features[MB_GESTURE_FEATURE_COUNT])
{
    size_t n, bin, axis, i;
    size_t feature_index = 0;
    double baseline[6];
    double sum_sq[6] = {0, 0, 0, 0, 0, 0};
    double min_delta[6];
    double max_delta[6];
    double acc_mag_sum = 0.0, acc_mag_max = 0.0;
    double gyro_mag_sum = 0.0, gyro_mag_max = 0.0;

    if (samples == 0 || out_features == 0) return -1;
    if (sample_count < 17 || sample_count > MB_GESTURE_MAX_WINDOW_SAMPLES) return -2;
    if (!(sample_hz > 0.0f) || !isfinite(sample_hz)) return -3;

    for (i = 0; i < sample_count; ++i) {
        if (!isfinite(samples[i].ax_g) || !isfinite(samples[i].ay_g) ||
            !isfinite(samples[i].az_g) || !isfinite(samples[i].gx_dps) ||
            !isfinite(samples[i].gy_dps) || !isfinite(samples[i].gz_dps))
            return -5;
    }

    /* Match Python: discard samples[0], then center on samples[1]. */
    n = sample_count - 1;
    for (axis = 0; axis < 6; ++axis) {
        baseline[axis] = mb_get_axis(&samples[1], (int)axis);
        min_delta[axis] = 0.0;
        max_delta[axis] = 0.0;
    }

    /* Four temporal bins: means first, then standard deviations. */
    for (bin = 0; bin < 4; ++bin) {
        size_t base = n / 4;
        size_t rem = n % 4;
        size_t start = bin * base + (bin < rem ? bin : rem);
        size_t count = base + (bin < rem ? 1 : 0);

        for (axis = 0; axis < 6; ++axis) {
            double sum = 0.0;
            for (i = start; i < start + count; ++i) {
                double d = mb_get_axis(&samples[i + 1], (int)axis) - baseline[axis];
                sum += d;
                if (d < min_delta[axis]) min_delta[axis] = d;
                if (d > max_delta[axis]) max_delta[axis] = d;
                sum_sq[axis] += d * d;
            }
            out_features[feature_index++] = (float)(sum / (double)count);
        }
    }

    for (bin = 0; bin < 4; ++bin) {
        size_t base = n / 4;
        size_t rem = n % 4;
        size_t start = bin * base + (bin < rem ? bin : rem);
        size_t count = base + (bin < rem ? 1 : 0);

        for (axis = 0; axis < 6; ++axis) {
            double mean = 0.0, variance = 0.0;
            for (i = start; i < start + count; ++i) {
                mean += mb_get_axis(&samples[i + 1], (int)axis) - baseline[axis];
            }
            mean /= (double)count;
            for (i = start; i < start + count; ++i) {
                double d = mb_get_axis(&samples[i + 1], (int)axis) - baseline[axis];
                double e = d - mean;
                variance += e * e;
            }
            out_features[feature_index++] = (float)sqrt(variance / (double)count);
        }
    }

    /* Global RMS and peak-to-peak for the six baseline-corrected channels. */
    for (axis = 0; axis < 6; ++axis) {
        out_features[feature_index++] = (float)sqrt(sum_sq[axis] / (double)n);
    }
    for (axis = 0; axis < 6; ++axis) {
        out_features[feature_index++] = (float)(max_delta[axis] - min_delta[axis]);
    }

    /* Raw acceleration and gyro magnitudes over the complete window. */
    for (i = 0; i < sample_count; ++i) {
        double ax = samples[i].ax_g, ay = samples[i].ay_g, az = samples[i].az_g;
        double gx = samples[i].gx_dps, gy = samples[i].gy_dps, gz = samples[i].gz_dps;
        double am = sqrt(ax * ax + ay * ay + az * az);
        double gm = sqrt(gx * gx + gy * gy + gz * gz);
        acc_mag_sum += am;
        gyro_mag_sum += gm;
        if (am > acc_mag_max) acc_mag_max = am;
        if (gm > gyro_mag_max) gyro_mag_max = gm;
    }
    out_features[feature_index++] = (float)(acc_mag_sum / (double)sample_count);
    out_features[feature_index++] = (float)acc_mag_max;
    out_features[feature_index++] = (float)(gyro_mag_sum / (double)sample_count);
    out_features[feature_index++] = (float)gyro_mag_max;

    out_features[feature_index++] = (float)((double)sample_count / (double)sample_hz);

    return (feature_index == MB_GESTURE_FEATURE_COUNT) ? 0 : -4;
}
