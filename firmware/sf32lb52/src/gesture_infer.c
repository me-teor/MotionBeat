#include "gesture_infer.h"
#include <string.h>

float mb_gesture_mg_to_g(int16_t mg)
{
    return (float)mg / 1000.0f;
}

float mb_gesture_deci_dps_to_dps(int16_t deci_dps)
{
    return (float)deci_dps / 10.0f;
}

int mb_gesture_infer_window(const mb_gesture_imu_sample_t *samples,
                            size_t sample_count,
                            float sample_hz,
                            mb_gesture_result_t *result)
{
    float features[MB_GESTURE_FEATURE_COUNT];
    int pred;

    if (samples == 0 || result == 0) return -1;

    if (mb_gesture_extract_features(samples, sample_count, sample_hz, features) != 0)
        return -2;

    pred = mb_gesture_predict(features, result->probabilities);
    if (pred < 0) return -3;

    result->class_id = pred;
    result->confidence = result->probabilities[pred];
    return 0;
}

void mb_gesture_infer_init(mb_gesture_infer_ctx_t *ctx, float sample_hz)
{
    if (ctx == 0) return;
    memset(ctx, 0, sizeof(*ctx));
    ctx->sample_hz = (sample_hz > 0.0f) ? sample_hz : MB_GESTURE_DEFAULT_SAMPLE_HZ;
}

void mb_gesture_infer_push(mb_gesture_infer_ctx_t *ctx,
                           uint32_t timestamp_ms,
                           float ax_g, float ay_g, float az_g,
                           float gx_dps, float gy_dps, float gz_dps)
{
    mb_gesture_imu_sample_t *slot;

    if (ctx == 0) return;

    if (ctx->count >= MB_GESTURE_WINDOW_SIZE) {
        memmove(&ctx->window[0], &ctx->window[1],
                (MB_GESTURE_WINDOW_SIZE - 1) * sizeof(ctx->window[0]));
        slot = &ctx->window[MB_GESTURE_WINDOW_SIZE - 1];
    } else {
        slot = &ctx->window[ctx->count];
        ctx->count++;
    }

    slot->timestamp_ms = timestamp_ms;
    slot->ax_g  = ax_g;
    slot->ay_g  = ay_g;
    slot->az_g  = az_g;
    slot->gx_dps = gx_dps;
    slot->gy_dps = gy_dps;
    slot->gz_dps = gz_dps;
}

void mb_gesture_infer_push_raw(mb_gesture_infer_ctx_t *ctx,
                               uint32_t timestamp_ms,
                               int16_t ax_mg, int16_t ay_mg, int16_t az_mg,
                               int16_t gx_deci_dps, int16_t gy_deci_dps, int16_t gz_deci_dps)
{
    mb_gesture_infer_push(ctx, timestamp_ms,
                          mb_gesture_mg_to_g(ax_mg),
                          mb_gesture_mg_to_g(ay_mg),
                          mb_gesture_mg_to_g(az_mg),
                          mb_gesture_deci_dps_to_dps(gx_deci_dps),
                          mb_gesture_deci_dps_to_dps(gy_deci_dps),
                          mb_gesture_deci_dps_to_dps(gz_deci_dps));
}

int mb_gesture_infer_ready(const mb_gesture_infer_ctx_t *ctx)
{
    if (ctx == 0) return 0;
    return (ctx->count >= MB_GESTURE_WINDOW_SIZE) ? 1 : 0;
}

int mb_gesture_infer_run(const mb_gesture_infer_ctx_t *ctx,
                         mb_gesture_result_t *result)
{
    if (ctx == 0 || result == 0) return -1;
    if (ctx->count < MB_GESTURE_WINDOW_SIZE) return -2;
    return mb_gesture_infer_window(ctx->window, MB_GESTURE_WINDOW_SIZE,
                                   ctx->sample_hz, result);
}

void mb_gesture_infer_reset(mb_gesture_infer_ctx_t *ctx)
{
    if (ctx == 0) return;
    memset(ctx->window, 0, sizeof(ctx->window));
    ctx->count = 0;
}

uint8_t mb_gesture_infer_count(const mb_gesture_infer_ctx_t *ctx)
{
    if (ctx == 0) return 0;
    return ctx->count;
}
