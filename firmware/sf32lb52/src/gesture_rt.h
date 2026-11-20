#ifndef MB_GESTURE_RT_H
#define MB_GESTURE_RT_H

#include <stdint.h>
#include "gesture_infer.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MB_GESTURE_RT_DEFAULT_TIMEOUT_MS 500u
#define MB_GESTURE_RT_DEFAULT_MAX_GAP_MS 50u
#define MB_GESTURE_RT_GAP_FACTOR_Q8     384u  /* 1.5 * 256 */

typedef uint32_t (*mb_gesture_tick_us_fn)(void);

typedef struct {
    float    sample_hz;
    uint32_t infer_period_ms;
    uint32_t sample_timeout_ms;
    uint32_t max_gap_ms;
    mb_gesture_tick_us_fn tick_us_fn;
} mb_gesture_rt_config_t;

typedef struct {
    uint32_t total_samples;
    uint32_t total_inferences;
    uint32_t pred_counts[MB_GESTURE_CLASS_COUNT];
    uint32_t invalid_inputs;
    uint32_t sample_gaps;
    uint32_t window_resets;
    uint32_t discontinuities;
    uint32_t estimated_lost_samples;
    uint32_t infer_min_us;
    uint32_t infer_max_us;
    uint64_t infer_total_us;
    int      last_class_id;
    float    last_confidence;
    uint32_t last_sample_ms;
    uint32_t last_infer_ms;
    uint8_t  window_fill;
    uint8_t  window_valid;
} mb_gesture_rt_diag_t;

typedef struct {
    mb_gesture_infer_ctx_t  infer;
    mb_gesture_rt_config_t  config;
    mb_gesture_rt_diag_t    diag;
    uint32_t last_sample_ms;
    uint32_t last_infer_ms;
    uint8_t  have_last_sample;
    uint8_t  window_valid;
} mb_gesture_rt_ctx_t;

void mb_gesture_rt_default_config(mb_gesture_rt_config_t *config);

void mb_gesture_rt_init(mb_gesture_rt_ctx_t *ctx,
                        const mb_gesture_rt_config_t *config);

void mb_gesture_rt_push_raw(mb_gesture_rt_ctx_t *ctx,
                            uint32_t timestamp_ms,
                            int16_t ax_mg, int16_t ay_mg, int16_t az_mg,
                            int16_t gx_deci_dps, int16_t gy_deci_dps, int16_t gz_deci_dps);

int mb_gesture_rt_poll(mb_gesture_rt_ctx_t *ctx,
                       mb_gesture_result_t *result);

void mb_gesture_rt_reset(mb_gesture_rt_ctx_t *ctx);

void mb_gesture_rt_get_diag(const mb_gesture_rt_ctx_t *ctx,
                            mb_gesture_rt_diag_t *diag);

/*
 * 返回最近一次推理对应的设备采样时间戳（窗口末尾样本时间戳）。
 * 未执行过推理时返回 0。
 */
uint32_t mb_gesture_rt_get_last_infer_ms(const mb_gesture_rt_ctx_t *ctx);

#ifdef __cplusplus
}
#endif
#endif
