#include <stdio.h>
#include <string.h>
#include "gesture_state_machine.h"

static int g_pass = 0;
static int g_fail = 0;

static void check(int cond, const char *name)
{
    if (cond) { g_pass++; printf("  [PASS] %s\n", name); }
    else      { g_fail++; printf("  [FAIL] %s\n", name); }
}

static void test_info(const char *name)
{
    printf("\n--- %s ---\n", name);
}

static uint32_t feed(mb_gesture_sm_ctx_t *ctx, int cls, uint32_t ts, int n)
{
    for (int i = 0; i < n; i++) {
        mb_gesture_sm_update(ctx, cls, cls ? 0.9f : 0.5f, ts, 1);
        ts += 21;
    }
    return ts;
}

static uint32_t arm_ctx(mb_gesture_sm_ctx_t *ctx)
{
    return feed(ctx, 0, 0, 16);
}

static int has_event(mb_gesture_sm_ctx_t *ctx, mb_gesture_event_t *ev)
{
    return mb_gesture_sm_poll_event(ctx, ev);
}

static int count_events(mb_gesture_sm_ctx_t *ctx)
{
    mb_gesture_event_t ev;
    int n = 0;
    while (has_event(ctx, &ev)) n++;
    return n;
}

/* ====================================================================== */
/* 基础分类 1-5                                                            */
/* ====================================================================== */

static void test_none_no_event(void)
{
    test_info("1. NONE does not produce event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    feed(&ctx, 0, 0, 100);
    check(count_events(&ctx) == 0, "no event for pure NONE");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "state is ARMED after sustained NONE");
}

static void test_direction_trigger(int dir, const char *name)
{
    test_info(name);
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, dir, ts, 9);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "event produced");
    check(ev.direction == dir, "correct direction");
    check(ev.sequence == 1, "sequence == 1");
    check(ev.confidence > 0.0f, "confidence > 0");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "state is LATCHED");
}

static void test_up_trigger(void)    { test_direction_trigger(1, "2. UP triggers correctly"); }
static void test_down_trigger(void)  { test_direction_trigger(2, "3. DOWN triggers correctly"); }
static void test_left_trigger(void)  { test_direction_trigger(3, "4. LEFT triggers correctly"); }
static void test_right_trigger(void) { test_direction_trigger(4, "5. RIGHT triggers correctly"); }

/* ====================================================================== */
/* 去抖 6-10                                                               */
/* ====================================================================== */

static void test_single_prediction_no_trigger(void)
{
    test_info("6. Single direction prediction does not trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1);
    check(count_events(&ctx) == 0, "no event from single prediction");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "state is CANDIDATE");
}

static void test_insufficient_duration_no_trigger(void)
{
    test_info("7. Insufficient duration does not trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 8);
    check(count_events(&ctx) == 0, "no event with 8 samples (147ms < 150ms)");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "still CANDIDATE");
}

static void test_confirm_boundary_trigger(void)
{
    test_info("8. Confirm duration boundary triggers");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    check(count_events(&ctx) == 1, "event at 9 samples (168ms >= 150ms)");
}

static void test_candidate_direction_change(void)
{
    test_info("9. Candidate direction change resets timer");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 5);
    check(count_events(&ctx) == 0, "no event yet for UP");
    feed(&ctx, 2, ts + 5 * 21, 5);
    check(count_events(&ctx) == 0, "no event after switch to DOWN (short)");
    feed(&ctx, 2, ts + 10 * 21, 5);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "event after extended DOWN");
    check(ev.direction == 2, "direction is DOWN");
}

static void test_none_cancels_candidate(void)
{
    test_info("10. NONE cancels candidate");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 5);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "in CANDIDATE");
    mb_gesture_sm_update(&ctx, 0, 0.5f, ts + 5 * 21, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "back to ARMED after NONE");
    check(count_events(&ctx) == 0, "no event produced");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.cancelled_count >= 1, "candidate cancelled");
}

/* ====================================================================== */
/* 重复触发 11-14                                                          */
/* ====================================================================== */

static void test_continuous_one_trigger(int dir, const char *name)
{
    test_info(name);
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, dir, ts, 50);
    check(count_events(&ctx) == 1, "only 1 event for continuous direction");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "state is LATCHED");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.duplicate_blocks > 0, "duplicate blocks counted");
}

static void test_continuous_up(void)    { test_continuous_one_trigger(1, "11. Continuous UP: one trigger"); }
static void test_continuous_down(void)  { test_continuous_one_trigger(2, "12. Continuous DOWN: one trigger"); }
static void test_continuous_left(void)  { test_continuous_one_trigger(3, "13. Continuous LEFT: one trigger"); }
static void test_continuous_right(void) { test_continuous_one_trigger(4, "14. Continuous RIGHT: one trigger"); }

/* ====================================================================== */
/* 释放 15-17                                                              */
/* ====================================================================== */

static void test_release_not_reached(void)
{
    test_info("15. NONE below release duration: no re-trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    count_events(&ctx);
    uint32_t ts2 = ts + 9 * 21;
    feed(&ctx, 0, ts2, 9);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "still LATCHED (189ms < 200ms release)");
    feed(&ctx, 1, ts2 + 9 * 21, 9);
    check(count_events(&ctx) == 0, "no new event (still LATCHED)");
}

static void test_release_reached(void)
{
    test_info("16. NONE reaches release duration: re-arm");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    count_events(&ctx);
    uint32_t ts2 = ts + 9 * 21;
    feed(&ctx, 0, ts2, 15);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "back to ARMED after release + cooldown");
}

static void test_none_direction_no_false_trigger(void)
{
    test_info("17. NONE/direction oscillation: no false trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    count_events(&ctx);
    uint32_t ts2 = ts + 9 * 21;

    for (int cycle = 0; cycle < 10; cycle++) {
        mb_gesture_sm_update(&ctx, 0, 0.5f, ts2, 1); ts2 += 21;
        mb_gesture_sm_update(&ctx, 1, 0.9f, ts2, 1); ts2 += 21;
    }
    check(count_events(&ctx) == 0, "no false events during oscillation");
}

/* ====================================================================== */
/* 冷却 18-21                                                              */
/* ====================================================================== */

static void test_cooldown_no_event(void)
{
    test_info("18. Cooldown period: no new event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    count_events(&ctx);
    uint32_t ts2 = ts + 9 * 21;
    feed(&ctx, 0, ts2, 14);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "still LATCHED (release ok but cooldown not met)");
    feed(&ctx, 2, ts2 + 14 * 21, 9);
    check(count_events(&ctx) == 0, "no event during cooldown");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.cooldown_rejects > 0, "cooldown rejects counted");
}

static void test_cooldown_boundary(void)
{
    test_info("19. Cooldown boundary correct");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 100;
    cfg.confirm_duration_ms = 100;
    cfg.release_duration_ms = 100;
    cfg.cooldown_ms = 200;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = feed(&ctx, 0, 0, 6);
    feed(&ctx, 1, ts, 6);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "event produced");
    uint32_t event_ts = ev.source_window_timestamp_ms;

    uint32_t none_ts = event_ts + 21;
    feed(&ctx, 0, none_ts, 7);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "LATCHED: release ok but cooldown not met");

    feed(&ctx, 0, none_ts + 7 * 21, 3);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED at cooldown boundary");
}

static void test_release_done_cooldown_not_done(void)
{
    test_info("20. Release done but cooldown not done: no trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 50;
    cfg.confirm_duration_ms = 50;
    cfg.release_duration_ms = 50;
    cfg.cooldown_ms = 300;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = feed(&ctx, 0, 0, 4);
    feed(&ctx, 1, ts, 4);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "event produced");
    uint32_t event_ts = ev.source_window_timestamp_ms;

    mb_gesture_sm_update(&ctx, 0, 0.5f, event_ts + 60, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "LATCHED: release(60>=50) ok but cooldown(60<300) not met");
    feed(&ctx, 2, event_ts + 80, 5);
    check(count_events(&ctx) == 0, "no new event");
}

static void test_release_and_cooldown_done(void)
{
    test_info("21. Release and cooldown both done: next action allowed");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 50;
    cfg.confirm_duration_ms = 50;
    cfg.release_duration_ms = 50;
    cfg.cooldown_ms = 100;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = feed(&ctx, 0, 0, 4);
    feed(&ctx, 1, ts, 4);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "first event (UP)");
    uint32_t event_ts = ev.source_window_timestamp_ms;

    feed(&ctx, 0, event_ts + 21, 6);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED after release+cooldown");

    feed(&ctx, 2, event_ts + 21 + 6 * 21, 4);
    check(has_event(&ctx, &ev), "second event (DOWN)");
    check(ev.direction == 2, "second event is DOWN");
    check(ev.sequence == 2, "sequence == 2");
}

/* ====================================================================== */
/* 异常 22-27                                                              */
/* ====================================================================== */

static void test_invalid_class_no_event(void)
{
    test_info("22. Invalid class: no event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 7, 0.9f, ts, 1);
    check(count_events(&ctx) == 0, "no event for class 7");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "reset to WAIT_NEUTRAL");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.invalid_predictions > 0, "invalid prediction counted");
}

static void test_duplicate_timestamp_no_event(void)
{
    test_info("23. Duplicate timestamp: no event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1);
    check(count_events(&ctx) == 0, "no event from duplicate ts");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.time_anomalies > 0, "time anomaly counted");
}

static void test_time_backwards_no_event(void)
{
    test_info("24. Time backwards: no event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts - 100, 1);
    check(count_events(&ctx) == 0, "no event from backwards ts");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.time_anomalies > 0, "time anomaly counted");
}

static void test_time_gap_requires_rearm(void)
{
    test_info("25. Time gap: must re-confirm NONE");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts + 20000, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after large gap");
    check(count_events(&ctx) == 0, "no event");
}

static void test_reset_clears_candidate(void)
{
    test_info("26. Reset clears old candidate");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 5);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "in CANDIDATE");
    mb_gesture_sm_reset(&ctx);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after reset");
    feed(&ctx, 1, 1000, 9);
    check(count_events(&ctx) == 0, "no event: needs re-arm first");
}

static void test_timestamp_wraparound(void)
{
    test_info("27. Timestamp wraparound handled");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 50;
    cfg.confirm_duration_ms = 50;
    cfg.release_duration_ms = 50;
    cfg.cooldown_ms = 50;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t base = 0xFFFFFFF0u;
    feed(&ctx, 0, base, 4);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED across wraparound");

    feed(&ctx, 1, base + 4 * 21, 4);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "event across wraparound");
    check(ev.direction == 1, "UP across wraparound");
}

/* ====================================================================== */
/* 稳定性 28-32                                                            */
/* ====================================================================== */

static void test_multiple_actions(void)
{
    test_info("28. Multiple consecutive actions");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 50;
    cfg.confirm_duration_ms = 50;
    cfg.release_duration_ms = 50;
    cfg.cooldown_ms = 50;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = 0;
    int total_events = 0;
    for (int round = 0; round < 4; round++) {
        ts = feed(&ctx, 0, ts, 4);
        ts = feed(&ctx, 1, ts, 4);
        total_events += count_events(&ctx);
        ts = feed(&ctx, 0, ts, 6);
    }
    check(total_events == 4, "4 events for 4 rounds");
}

static void test_alternating_directions(void)
{
    test_info("29. Four directions alternating");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 50;
    cfg.confirm_duration_ms = 50;
    cfg.release_duration_ms = 50;
    cfg.cooldown_ms = 50;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = 0;
    int dirs[4] = {1, 2, 3, 4};
    for (int i = 0; i < 4; i++) {
        ts = feed(&ctx, 0, ts, 4);
        ts = feed(&ctx, dirs[i], ts, 4);
        mb_gesture_event_t ev;
        check(has_event(&ctx, &ev), "event produced");
        check(ev.direction == dirs[i], "correct direction");
        ts = feed(&ctx, 0, ts, 6);
    }
}

static void test_long_none(void)
{
    test_info("30. Long NONE: no events");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    feed(&ctx, 0, 0, 1000);
    check(count_events(&ctx) == 0, "no events for 1000 NONE");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED");
}

static void test_long_direction(void)
{
    test_info("31. Long single direction: one event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 3, ts, 200);
    check(count_events(&ctx) == 1, "only 1 event for 200 LEFT");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "LATCHED");
}

static void test_continuous_invalid(void)
{
    test_info("32. Continuous invalid inputs");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    for (int i = 0; i < 20; i++) {
        mb_gesture_sm_update(&ctx, -1, 0.0f, ts + (uint32_t)i * 21, 1);
    }
    check(count_events(&ctx) == 0, "no events from invalid inputs");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after invalids");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.invalid_predictions >= 20, "all invalids counted");
}

/* ====================================================================== */
/* 额外: 无效推理/NULL 安全/配置                          */
/* ====================================================================== */

static void test_invalid_inference_no_event(void)
{
    test_info("33. Invalid inference (valid=0): no event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 0);
    check(count_events(&ctx) == 0, "no event for invalid inference");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after invalid");
}

static void test_null_safety(void)
{
    test_info("34. NULL safety");
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);

    mb_gesture_sm_init(0, &cfg);
    g_pass++; printf("  [PASS] init(NULL) safe\n");

    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_init(&ctx, 0);
    check(ctx.config.arm_duration_ms > 0, "default config applied");

    mb_gesture_sm_update(0, 0, 0.0f, 0, 1);
    g_pass++; printf("  [PASS] update(NULL) safe\n");

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(0, &ev) == 0, "poll(NULL) returns 0");
    check(mb_gesture_sm_poll_event(&ctx, 0) == 0, "poll(NULL event) returns 0");

    mb_gesture_sm_reset(0);
    g_pass++; printf("  [PASS] reset(NULL) safe\n");

    check(mb_gesture_sm_get_state(0) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "get_state(NULL) returns WAIT_NEUTRAL");

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(0, &diag);
    g_pass++; printf("  [PASS] get_diag(NULL) safe\n");
    mb_gesture_sm_get_diag(&ctx, 0);
    g_pass++; printf("  [PASS] get_diag(NULL out) safe\n");
}

static void test_reset_preserves_config_and_diag(void)
{
    test_info("35. Reset preserves config and diag");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    cfg.arm_duration_ms = 123;
    cfg.confirm_duration_ms = 456;
    cfg.release_duration_ms = 789;
    cfg.cooldown_ms = 321;
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 23);
    count_events(&ctx);

    mb_gesture_sm_reset(&ctx);
    check(ctx.config.arm_duration_ms == 123, "config preserved: arm");
    check(ctx.config.confirm_duration_ms == 456, "config preserved: confirm");
    check(ctx.config.cooldown_ms == 321, "config preserved: cooldown");
    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.confirmed_count == 1, "diag preserved: confirmed_count");
}

static void test_event_consume_clears_ready(void)
{
    test_info("36. Event consumed clears ready");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg;
    mb_gesture_sm_default_config(&cfg);
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_ctx(&ctx);
    feed(&ctx, 1, ts, 9);
    mb_gesture_event_t ev;
    check(has_event(&ctx, &ev), "first poll gets event");
    check(!has_event(&ctx, &ev), "second poll: no event");
}

int main(void)
{
    printf("=== MotionBeat Gesture4 State Machine Test ===\n");

    test_none_no_event();
    test_up_trigger();
    test_down_trigger();
    test_left_trigger();
    test_right_trigger();
    test_single_prediction_no_trigger();
    test_insufficient_duration_no_trigger();
    test_confirm_boundary_trigger();
    test_candidate_direction_change();
    test_none_cancels_candidate();
    test_continuous_up();
    test_continuous_down();
    test_continuous_left();
    test_continuous_right();
    test_release_not_reached();
    test_release_reached();
    test_none_direction_no_false_trigger();
    test_cooldown_no_event();
    test_cooldown_boundary();
    test_release_done_cooldown_not_done();
    test_release_and_cooldown_done();
    test_invalid_class_no_event();
    test_duplicate_timestamp_no_event();
    test_time_backwards_no_event();
    test_time_gap_requires_rearm();
    test_reset_clears_candidate();
    test_timestamp_wraparound();
    test_multiple_actions();
    test_alternating_directions();
    test_long_none();
    test_long_direction();
    test_continuous_invalid();
    test_invalid_inference_no_event();
    test_null_safety();
    test_reset_preserves_config_and_diag();
    test_event_consume_clears_ready();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail == 0 ? "ALL PASS" : "FAILURES");
    return g_fail == 0 ? 0 : 1;
}
