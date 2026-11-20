#include "gesture_rt.h"
#include <string.h>

static uint32_t mb_rt_elapsed_ms(uint32_t now, uint32_t prev)
{
    return now - prev;
}

void mb_gesture_rt_default_config(mb_gesture_rt_config_t *config)
{
    if (config == 0) return;
    config->sample_hz         = MB_GESTURE_DEFAULT_SAMPLE_HZ;
    config->infer_period_ms   = 0;
    config->sample_timeout_ms = MB_GESTURE_RT_DEFAULT_TIMEOUT_MS;
    config->max_gap_ms        = MB_GESTURE_RT_DEFAULT_MAX_GAP_MS;
    config->tick_us_fn        = 0;
}

void mb_gesture_rt_init(mb_gesture_rt_ctx_t *ctx,
                        const mb_gesture_rt_config_t *config)
{
    if (ctx == 0) return;
    memset(ctx, 0, sizeof(*ctx));
    if (config != 0) {
        ctx->config = *config;
    } else {
        mb_gesture_rt_default_config(&ctx->config);
    }
    if (!(ctx->config.sample_hz > 0.0f))
        ctx->config.sample_hz = MB_GESTURE_DEFAULT_SAMPLE_HZ;
    if (ctx->config.max_gap_ms == 0)
        ctx->config.max_gap_ms = MB_GESTURE_RT_DEFAULT_MAX_GAP_MS;
    mb_gesture_infer_init(&ctx->infer, ctx->config.sample_hz);
    ctx->window_valid = 0;
}

void mb_gesture_rt_push_raw(mb_gesture_rt_ctx_t *ctx,
                            uint32_t timestamp_ms,
                            int16_t ax_mg, int16_t ay_mg, int16_t az_mg,
                            int16_t gx_deci_dps, int16_t gy_deci_dps, int16_t gz_deci_dps)
{
    if (ctx == 0) return;

    if (ctx->have_last_sample) {
        uint32_t gap = mb_rt_elapsed_ms(timestamp_ms, ctx->last_sample_ms);
        uint32_t expected = (uint32_t)(1000.0f / ctx->config.sample_hz);
        uint32_t threshold = (expected * MB_GESTURE_RT_GAP_FACTOR_Q8) >> 8;

        if (gap > threshold) {
            ctx->diag.sample_gaps++;
        }

        if (ctx->config.max_gap_ms > 0 && gap > ctx->config.max_gap_ms) {
            mb_gesture_infer_reset(&ctx->infer);
            ctx->diag.window_resets++;
            ctx->diag.discontinuities++;
            if (expected > 0) {
                ctx->diag.estimated_lost_samples += gap / expected;
            }
            ctx->window_valid = 0;
        }

        if (ctx->config.sample_timeout_ms > 0 && gap > ctx->config.sample_timeout_ms) {
            if (gap <= ctx->config.max_gap_ms) {
                mb_gesture_infer_reset(&ctx->infer);
                ctx->diag.window_resets++;
                ctx->window_valid = 0;
            }
        }
    }

    mb_gesture_infer_push_raw(&ctx->infer, timestamp_ms,
                              ax_mg, ay_mg, az_mg,
                              gx_deci_dps, gy_deci_dps, gz_deci_dps);

    ctx->last_sample_ms = timestamp_ms;
    ctx->have_last_sample = 1;
    ctx->diag.total_samples++;
    ctx->diag.last_sample_ms = timestamp_ms;
    ctx->diag.window_fill = mb_gesture_infer_count(&ctx->infer);

    if (ctx->diag.window_fill >= MB_GESTURE_WINDOW_SIZE && !ctx->window_valid) {
        ctx->window_valid = 1;
    }
    ctx->diag.window_valid = ctx->window_valid;
}

int mb_gesture_rt_poll(mb_gesture_rt_ctx_t *ctx,
                       mb_gesture_result_t *result)
{
    uint32_t t0, t1, dur;
    int rc;

    if (ctx == 0 || result == 0) return 0;
    if (!mb_gesture_infer_ready(&ctx->infer)) return 0;
    if (!ctx->window_valid) return 0;

    if (ctx->config.infer_period_ms > 0 && ctx->diag.total_inferences > 0) {
        uint32_t since_last = mb_rt_elapsed_ms(ctx->last_sample_ms,
                                               ctx->last_infer_ms);
        if (since_last < ctx->config.infer_period_ms)
            return 0;
    }

    t0 = 0;
    if (ctx->config.tick_us_fn)
        t0 = ctx->config.tick_us_fn();
    rc = mb_gesture_infer_run(&ctx->infer, result);
    t1 = 0;
    if (ctx->config.tick_us_fn)
        t1 = ctx->config.tick_us_fn();

    if (rc != 0) {
        ctx->diag.invalid_inputs++;
        return 0;
    }

    dur = t1 - t0;
    ctx->diag.total_inferences++;
    ctx->diag.last_infer_ms = ctx->last_sample_ms;
    ctx->last_infer_ms = ctx->last_sample_ms;
    ctx->diag.last_class_id = result->class_id;
    ctx->diag.last_confidence = result->confidence;

    if (result->class_id >= 0 && result->class_id < MB_GESTURE_CLASS_COUNT)
        ctx->diag.pred_counts[result->class_id]++;

    if (ctx->diag.total_inferences == 1) {
        ctx->diag.infer_min_us = dur;
        ctx->diag.infer_max_us = dur;
    } else {
        if (dur < ctx->diag.infer_min_us) ctx->diag.infer_min_us = dur;
        if (dur > ctx->diag.infer_max_us) ctx->diag.infer_max_us = dur;
    }
    ctx->diag.infer_total_us += dur;

    return 1;
}

void mb_gesture_rt_reset(mb_gesture_rt_ctx_t *ctx)
{
    if (ctx == 0) return;
    mb_gesture_infer_reset(&ctx->infer);
    ctx->have_last_sample = 0;
    ctx->window_valid = 0;
    ctx->diag.window_resets++;
    ctx->diag.window_fill = 0;
    ctx->diag.window_valid = 0;
}

void mb_gesture_rt_get_diag(const mb_gesture_rt_ctx_t *ctx,
                            mb_gesture_rt_diag_t *diag)
{
    if (ctx == 0 || diag == 0) return;
    *diag = ctx->diag;
    if (ctx->diag.total_inferences > 0) {
        diag->infer_total_us = ctx->diag.infer_total_us /
                               ctx->diag.total_inferences;
    }
}

uint32_t mb_gesture_rt_get_last_infer_ms(const mb_gesture_rt_ctx_t *ctx)
{
    if (ctx == 0) return 0;
    return ctx->last_infer_ms;
}
