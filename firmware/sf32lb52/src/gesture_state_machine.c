#include "gesture_state_machine.h"
#include <string.h>

static uint32_t sm_elapsed_ms(uint32_t now, uint32_t prev)
{
    return now - prev;
}

static int sm_is_direction(int class_id)
{
    return class_id >= MB_GESTURE_SM_DIR_UP && class_id <= MB_GESTURE_SM_DIR_RIGHT;
}

static void sm_set_state(mb_gesture_sm_ctx_t *ctx, mb_gesture_sm_state_t s)
{
    if (ctx->state != s) {
        ctx->state = s;
        ctx->diag.state_transitions++;
    }
}

static void sm_clear_candidate(mb_gesture_sm_ctx_t *ctx)
{
    if (ctx->candidate_direction != MB_GESTURE_SM_DIR_NONE) {
        ctx->diag.cancelled_count++;
    }
    ctx->candidate_direction = MB_GESTURE_SM_DIR_NONE;
}

/* ---- 环形事件队列操作 ---- */

static int sm_queue_push(mb_gesture_sm_ctx_t *ctx, const mb_gesture_event_t *ev)
{
    if (ctx->event_count >= MB_GESTURE_SM_EVENT_QUEUE_SIZE) {
        ctx->diag.queue_overflows++;
        return 0;
    }
    uint8_t idx = (ctx->event_head + ctx->event_count) % MB_GESTURE_SM_EVENT_QUEUE_SIZE;
    ctx->event_queue[idx] = *ev;
    ctx->event_count++;
    return 1;
}

static int sm_queue_pop(mb_gesture_sm_ctx_t *ctx, mb_gesture_event_t *ev)
{
    if (ctx->event_count == 0) return 0;
    *ev = ctx->event_queue[ctx->event_head];
    ctx->event_head = (ctx->event_head + 1) % MB_GESTURE_SM_EVENT_QUEUE_SIZE;
    ctx->event_count--;
    return 1;
}

static void sm_queue_clear(mb_gesture_sm_ctx_t *ctx)
{
    ctx->event_head = 0;
    ctx->event_count = 0;
}

/* ---- 状态转换辅助 ---- */

static void sm_go_wait_neutral(mb_gesture_sm_ctx_t *ctx)
{
    sm_clear_candidate(ctx);
    ctx->latched_direction = MB_GESTURE_SM_DIR_NONE;
    ctx->have_none_start = 0;
    sm_queue_clear(ctx);
    sm_set_state(ctx, MB_GESTURE_SM_STATE_WAIT_NEUTRAL);
}

/* ---- 公开 API ---- */

void mb_gesture_sm_default_config(mb_gesture_sm_config_t *config)
{
    if (config == 0) return;
    config->arm_duration_ms    = 300u;
    config->confirm_duration_ms = 150u;
    config->release_duration_ms = 200u;
    config->cooldown_ms        = 300u;
}

void mb_gesture_sm_init(mb_gesture_sm_ctx_t *ctx,
                        const mb_gesture_sm_config_t *config)
{
    if (ctx == 0) return;
    memset(ctx, 0, sizeof(*ctx));
    if (config != 0) {
        ctx->config = *config;
    } else {
        mb_gesture_sm_default_config(&ctx->config);
    }
    if (ctx->config.arm_duration_ms == 0)
        ctx->config.arm_duration_ms = 300u;
    if (ctx->config.confirm_duration_ms == 0)
        ctx->config.confirm_duration_ms = 150u;
    if (ctx->config.release_duration_ms == 0)
        ctx->config.release_duration_ms = 200u;
    if (ctx->config.cooldown_ms == 0)
        ctx->config.cooldown_ms = 300u;
    ctx->candidate_direction = MB_GESTURE_SM_DIR_NONE;
    ctx->latched_direction = MB_GESTURE_SM_DIR_NONE;
    ctx->state = MB_GESTURE_SM_STATE_WAIT_NEUTRAL;
}

void mb_gesture_sm_update(mb_gesture_sm_ctx_t *ctx,
                          int class_id,
                          float confidence,
                          uint32_t infer_ts_ms,
                          int valid)
{
    if (ctx == 0) return;

    if (!valid) {
        ctx->diag.invalid_predictions++;
        sm_go_wait_neutral(ctx);
        return;
    }

    if (class_id < 0 || class_id > MB_GESTURE_SM_DIR_RIGHT) {
        ctx->diag.invalid_predictions++;
        sm_go_wait_neutral(ctx);
        return;
    }

    if (ctx->have_last_infer_ts) {
        if (infer_ts_ms == ctx->last_infer_ts_ms) {
            ctx->diag.time_anomalies++;
            return;
        }
        uint32_t gap = sm_elapsed_ms(infer_ts_ms, ctx->last_infer_ts_ms);
        if (gap > MB_GESTURE_SM_MAX_GAP_MS) {
            ctx->diag.time_anomalies++;
            sm_go_wait_neutral(ctx);
            ctx->last_infer_ts_ms = infer_ts_ms;
            ctx->have_last_infer_ts = 1;
            return;
        }
    }
    ctx->last_infer_ts_ms = infer_ts_ms;
    ctx->have_last_infer_ts = 1;

    switch (ctx->state) {
    case MB_GESTURE_SM_STATE_WAIT_NEUTRAL: {
        if (class_id == MB_GESTURE_SM_DIR_NONE) {
            if (!ctx->have_none_start) {
                ctx->none_start_ms = infer_ts_ms;
                ctx->have_none_start = 1;
            }
            uint32_t none_dur = sm_elapsed_ms(infer_ts_ms, ctx->none_start_ms);
            if (none_dur >= ctx->config.arm_duration_ms) {
                sm_set_state(ctx, MB_GESTURE_SM_STATE_ARMED);
            }
        } else {
            ctx->have_none_start = 0;
        }
        break;
    }

    case MB_GESTURE_SM_STATE_ARMED: {
        if (sm_is_direction(class_id)) {
            ctx->candidate_direction = class_id;
            ctx->candidate_start_ms = infer_ts_ms;
            ctx->diag.candidate_count++;
            sm_set_state(ctx, MB_GESTURE_SM_STATE_CANDIDATE);
        }
        break;
    }

    case MB_GESTURE_SM_STATE_CANDIDATE: {
        if (class_id == MB_GESTURE_SM_DIR_NONE) {
            sm_clear_candidate(ctx);
            sm_set_state(ctx, MB_GESTURE_SM_STATE_ARMED);
        } else if (class_id == ctx->candidate_direction) {
            uint32_t cand_dur = sm_elapsed_ms(infer_ts_ms, ctx->candidate_start_ms);
            if (cand_dur >= ctx->config.confirm_duration_ms) {
                ctx->latched_direction = ctx->candidate_direction;
                ctx->latched_event_ms = infer_ts_ms;

                mb_gesture_event_t ev;
                ev.direction = ctx->candidate_direction;
                ev.event_timestamp_ms = infer_ts_ms;
                ev.source_window_timestamp_ms = infer_ts_ms;
                ev.confidence = confidence;
                ctx->event_sequence++;
                ev.sequence = ctx->event_sequence;

                if (sm_queue_push(ctx, &ev)) {
                    ctx->diag.confirmed_count++;
                    if (ctx->candidate_direction >= 1 && ctx->candidate_direction <= 4)
                        ctx->diag.event_counts[ctx->candidate_direction - 1]++;
                }

                ctx->candidate_direction = MB_GESTURE_SM_DIR_NONE;
                ctx->have_none_start = 0;
                sm_set_state(ctx, MB_GESTURE_SM_STATE_LATCHED);
            }
        } else {
            ctx->candidate_direction = class_id;
            ctx->candidate_start_ms = infer_ts_ms;
            ctx->diag.candidate_count++;
        }
        break;
    }

    case MB_GESTURE_SM_STATE_LATCHED: {
        if (class_id == ctx->latched_direction) {
            ctx->diag.duplicate_blocks++;
            ctx->have_none_start = 0;
        } else if (class_id == MB_GESTURE_SM_DIR_NONE) {
            if (!ctx->have_none_start) {
                ctx->none_start_ms = infer_ts_ms;
                ctx->have_none_start = 1;
            }
            uint32_t none_dur = sm_elapsed_ms(infer_ts_ms, ctx->none_start_ms);
            uint32_t since_event = sm_elapsed_ms(infer_ts_ms, ctx->latched_event_ms);
            if (none_dur >= ctx->config.release_duration_ms) {
                if (since_event >= ctx->config.cooldown_ms) {
                    ctx->diag.release_count++;
                    ctx->latched_direction = MB_GESTURE_SM_DIR_NONE;
                    ctx->have_none_start = 0;
                    sm_set_state(ctx, MB_GESTURE_SM_STATE_ARMED);
                } else {
                    ctx->diag.cooldown_rejects++;
                }
            }
        } else {
            if (sm_is_direction(class_id)) {
                ctx->diag.blocked_directions++;
            }
            ctx->have_none_start = 0;
        }
        break;
    }
    }
}

int mb_gesture_sm_poll_event(mb_gesture_sm_ctx_t *ctx,
                             mb_gesture_event_t *event)
{
    if (ctx == 0 || event == 0) return 0;
    return sm_queue_pop(ctx, event);
}

int mb_gesture_sm_peek_event(const mb_gesture_sm_ctx_t *ctx,
                             mb_gesture_event_t *event)
{
    if (ctx == 0 || event == 0) return 0;
    if (ctx->event_count == 0) return 0;
    *event = ctx->event_queue[ctx->event_head];
    return 1;
}

int mb_gesture_sm_consume_event(mb_gesture_sm_ctx_t *ctx)
{
    if (ctx == 0) return 0;
    if (ctx->event_count == 0) return 0;
    ctx->event_head = (ctx->event_head + 1) % MB_GESTURE_SM_EVENT_QUEUE_SIZE;
    ctx->event_count--;
    return 1;
}

void mb_gesture_sm_reset(mb_gesture_sm_ctx_t *ctx)
{
    if (ctx == 0) return;
    mb_gesture_sm_config_t saved_config = ctx->config;
    mb_gesture_sm_diag_t saved_diag = ctx->diag;
    uint32_t saved_sequence = ctx->event_sequence;
    memset(ctx, 0, sizeof(*ctx));
    ctx->config = saved_config;
    ctx->diag = saved_diag;
    ctx->event_sequence = saved_sequence;
    ctx->candidate_direction = MB_GESTURE_SM_DIR_NONE;
    ctx->latched_direction = MB_GESTURE_SM_DIR_NONE;
    ctx->state = MB_GESTURE_SM_STATE_WAIT_NEUTRAL;
}

void mb_gesture_sm_reset_diag(mb_gesture_sm_ctx_t *ctx)
{
    if (ctx == 0) return;
    memset(&ctx->diag, 0, sizeof(ctx->diag));
}

mb_gesture_sm_state_t mb_gesture_sm_get_state(const mb_gesture_sm_ctx_t *ctx)
{
    if (ctx == 0) return MB_GESTURE_SM_STATE_WAIT_NEUTRAL;
    return ctx->state;
}

void mb_gesture_sm_get_diag(const mb_gesture_sm_ctx_t *ctx,
                            mb_gesture_sm_diag_t *diag)
{
    if (ctx == 0 || diag == 0) return;
    *diag = ctx->diag;
}

uint8_t mb_gesture_sm_get_queue_count(const mb_gesture_sm_ctx_t *ctx)
{
    if (ctx == 0) return 0;
    return ctx->event_count;
}
