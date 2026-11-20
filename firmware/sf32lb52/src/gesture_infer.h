#ifndef MB_GESTURE_INFER_H
#define MB_GESTURE_INFER_H

#include <stddef.h>
#include <stdint.h>
#include "gesture_features.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MB_GESTURE_WINDOW_SIZE       73
#define MB_GESTURE_DEFAULT_SAMPLE_HZ 47.61905f

typedef struct {
    int   class_id;
    float confidence;
    float probabilities[MB_GESTURE_CLASS_COUNT];
} mb_gesture_result_t;

typedef struct {
    mb_gesture_imu_sample_t window[MB_GESTURE_WINDOW_SIZE];
    uint8_t count;
    float   sample_hz;
} mb_gesture_infer_ctx_t;

int mb_gesture_infer_window(const mb_gesture_imu_sample_t *samples,
                            size_t sample_count,
                            float sample_hz,
                            mb_gesture_result_t *result);

void mb_gesture_infer_init(mb_gesture_infer_ctx_t *ctx, float sample_hz);

void mb_gesture_infer_push(mb_gesture_infer_ctx_t *ctx,
                           uint32_t timestamp_ms,
                           float ax_g, float ay_g, float az_g,
                           float gx_dps, float gy_dps, float gz_dps);

void mb_gesture_infer_push_raw(mb_gesture_infer_ctx_t *ctx,
                               uint32_t timestamp_ms,
                               int16_t ax_mg, int16_t ay_mg, int16_t az_mg,
                               int16_t gx_deci_dps, int16_t gy_deci_dps, int16_t gz_deci_dps);

int mb_gesture_infer_ready(const mb_gesture_infer_ctx_t *ctx);

int mb_gesture_infer_run(const mb_gesture_infer_ctx_t *ctx,
                         mb_gesture_result_t *result);

void mb_gesture_infer_reset(mb_gesture_infer_ctx_t *ctx);

uint8_t mb_gesture_infer_count(const mb_gesture_infer_ctx_t *ctx);

float mb_gesture_mg_to_g(int16_t mg);
float mb_gesture_deci_dps_to_dps(int16_t deci_dps);

#ifdef __cplusplus
}
#endif
#endif
