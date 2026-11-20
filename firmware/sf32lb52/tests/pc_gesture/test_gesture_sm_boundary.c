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

static void feed_step(mb_gesture_sm_ctx_t *ctx, int cls, uint32_t ts0, int n, uint32_t step_ms)
{
    for (int i = 0; i < n; i++) {
        mb_gesture_sm_update(ctx, cls, cls ? 0.9f : 0.5f, ts0 + i * step_ms, 1);
    }
}

static uint32_t feed21(mb_gesture_sm_ctx_t *ctx, int cls, uint32_t ts, int n)
{
    feed_step(ctx, cls, ts, n, 21);
    return ts + n * 21;
}

static uint32_t arm_default(mb_gesture_sm_ctx_t *ctx)
{
    return feed21(ctx, 0, 0, 16);
}

/* ====================================================================== */
/* B1: 方向预测刚好达到确认时间                                            */
/* ====================================================================== */
static void b1_confirm_exact_boundary(void)
{
    test_info("B1. Confirm exact boundary (confirm=100ms, step=20ms)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {100, 100, 200, 300};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 6, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED, "ARMED");

    feed_step(&ctx, 1, 120, 5, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "CANDIDATE at 80ms < 100ms");

    mb_gesture_sm_update(&ctx, 1, 0.9f, 220, 1);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event at exactly 100ms");
    check(ev.direction == 1, "direction UP");
}

/* ====================================================================== */
/* B2: 方向预测差一个时间单位未达到确认时间                                */
/* ====================================================================== */
static void b2_confirm_one_short(void)
{
    test_info("B2. Confirm one unit short (confirm=100ms, step=20ms)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {100, 100, 200, 300};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 6, 20);
    feed_step(&ctx, 1, 120, 5, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "still CANDIDATE at 80ms (1 short of 100)");
    mb_gesture_event_t ev;
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no event");
}

/* ====================================================================== */
/* B3: NONE 刚好达到释放时间                                              */
/* ====================================================================== */
static void b3_release_exact_boundary(void)
{
    test_info("B3. Release exact boundary (release=100ms, cooldown=50ms)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 100, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event");
    uint32_t evt_ts = ev.event_timestamp_ms;

    feed_step(&ctx, 0, evt_ts + 20, 6, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED at exactly release=100ms and cooldown met");
}

/* ====================================================================== */
/* B4: NONE 未达到释放时间                                                */
/* ====================================================================== */
static void b4_release_one_short(void)
{
    test_info("B4. Release one unit short (release=100ms)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 100, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event");
    uint32_t evt_ts = ev.event_timestamp_ms;

    feed_step(&ctx, 0, evt_ts + 20, 4, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "still LATCHED at 80ms < 100ms release");
}

/* ====================================================================== */
/* B5: 冷却刚好结束                                                       */
/* ====================================================================== */
static void b5_cooldown_exact_boundary(void)
{
    test_info("B5. Cooldown exact boundary (release=50, cooldown=100)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 100};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event");
    uint32_t evt_ts = ev.event_timestamp_ms;

    feed_step(&ctx, 0, evt_ts + 20, 5, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED at exactly cooldown=100ms boundary");
}

/* ====================================================================== */
/* B6: 释放与冷却完成顺序交换（冷却先完成，释放后完成）                    */
/* ====================================================================== */
static void b6_cooldown_before_release(void)
{
    test_info("B6. Cooldown done before release (release=100, cooldown=50)");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 100, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event");
    uint32_t evt_ts = ev.event_timestamp_ms;

    feed_step(&ctx, 0, evt_ts + 20, 3, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED,
          "LATCHED at 60ms: cooldown(60>=50) done but release(60<100) not");

    feed_step(&ctx, 0, evt_ts + 80, 3, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED after release also done");
}

/* ====================================================================== */
/* B7: 多次重复消费事件                                                    */
/* ====================================================================== */
static void b7_poll_after_consume(void)
{
    test_info("B7. Poll after consume returns 0");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "first poll: event");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "second poll: no event");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "third poll: no event");
}

/* ====================================================================== */
/* B8: 未消费事件时产生新事件（队列保留）                                  */
/* ====================================================================== */
static void b8_unconsumed_overwrite(void)
{
    test_info("B8. Queue preserves both unconsumed events");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);

    feed_step(&ctx, 0, 160, 4, 20);
    feed_step(&ctx, 2, 240, 4, 20);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "first poll: UP event");
    check(ev.direction == 1, "first event is UP");
    check(ev.sequence == 1, "first sequence == 1");
    check(mb_gesture_sm_poll_event(&ctx, &ev), "second poll: DOWN event");
    check(ev.direction == 2, "second event is DOWN");
    check(ev.sequence == 2, "second sequence == 2");
}

/* ====================================================================== */
/* B9: 时间戳回绕                                                          */
/* ====================================================================== */
static void b9_wraparound(void)
{
    test_info("B9. Timestamp wraparound near uint32_t max");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t base = 0xFFFFFFF0u;
    feed_step(&ctx, 0, base, 4, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED across wraparound");

    feed_step(&ctx, 1, base + 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event across wraparound");
    check(ev.direction == 1, "UP across wraparound");

    feed_step(&ctx, 0, base + 160, 4, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "re-ARMED across wraparound");
}

/* ====================================================================== */
/* B10: 状态机 reset 后重新启动                                            */
/* ====================================================================== */
static void b10_reset_restart(void)
{
    test_info("B10. Reset then restart");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 4, 20);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event before reset");

    mb_gesture_sm_reset(&ctx);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after reset");

    feed_step(&ctx, 1, 1000, 4, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "direction in WAIT_NEUTRAL: no trigger without arm");

    feed_step(&ctx, 0, 2000, 4, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED after re-arm");

    feed_step(&ctx, 2, 2080, 4, 20);
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event after restart");
    check(ev.direction == 2, "DOWN after restart");
    check(ev.sequence == 2, "sequence continues after reset (preserved)");
}

/* ====================================================================== */
/* B11: 时间断层后旧候选失效                                                */
/* ====================================================================== */
static void b11_gap_invalidates_candidate(void)
{
    test_info("B11. Time gap invalidates candidate");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 100, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 1, 80, 3, 20);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "CANDIDATE");

    mb_gesture_sm_update(&ctx, 1, 0.9f, 20000, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after large gap");

    mb_gesture_event_t ev;
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no event: candidate invalidated");
}

static int count_events_helper(mb_gesture_sm_ctx_t *ctx)
{
    mb_gesture_event_t ev;
    int n = 0;
    while (mb_gesture_sm_poll_event(ctx, &ev)) n++;
    return n;
}

/* ====================================================================== */
/* B12: 长时间保持同一个方向（只触发一次）                                  */
/* ====================================================================== */
static void b12_long_direction_one_event(void)
{
    test_info("B12. Long direction hold: exactly one event");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    feed_step(&ctx, 0, 0, 4, 20);
    feed_step(&ctx, 3, 80, 500, 20);
    check(count_events_helper(&ctx) == 1, "exactly 1 event for 500 LEFT samples");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED, "LATCHED");
}

/* ====================================================================== */
/* B13: 四方向快速切换                                                      */
/* ====================================================================== */
static void b13_rapid_four_directions(void)
{
    test_info("B13. Rapid four direction switching");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = 0;
    int total = 0;
    for (int round = 0; round < 3; round++) {
        for (int d = 1; d <= 4; d++) {
            feed_step(&ctx, 0, ts, 4, 20); ts += 80;
            feed_step(&ctx, d, ts, 4, 20); ts += 80;
            mb_gesture_event_t ev;
            if (mb_gesture_sm_poll_event(&ctx, &ev)) {
                total++;
                check(ev.direction == d, "correct direction in rapid switch");
            }
            feed_step(&ctx, 0, ts, 4, 20); ts += 80;
        }
    }
    check(total == 12, "12 events for 3 rounds x 4 directions");
}

/* ====================================================================== */
/* B14: NONE 与方向频繁交替（无误触发）                                    */
/* ====================================================================== */
static void b14_none_direction_alternation(void)
{
    test_info("B14. NONE/direction alternation: no false trigger");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {300, 150, 200, 300};
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = arm_default(&ctx);
    for (int i = 0; i < 50; i++) {
        mb_gesture_sm_update(&ctx, 0, 0.5f, ts, 1); ts += 21;
        mb_gesture_sm_update(&ctx, 1, 0.9f, ts, 1); ts += 21;
    }
    mb_gesture_event_t ev;
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no false event from alternation");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_CANDIDATE,
          "CANDIDATE (last action was UP, none long enough to confirm)");
}

/* ====================================================================== */
/* B15: 连续两个不同方向事件，序号递增                                      */
/* ====================================================================== */
static void b15_sequence_monotonic(void)
{
    test_info("B15. Event sequence monotonically increasing");
    mb_gesture_sm_ctx_t ctx;
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(&ctx, &cfg);

    uint32_t ts = 0;
    uint32_t last_seq = 0;
    int ok = 1;
    for (int round = 0; round < 5; round++) {
        feed_step(&ctx, 0, ts, 4, 20); ts += 80;
        feed_step(&ctx, (round % 4) + 1, ts, 4, 20); ts += 80;
        mb_gesture_event_t ev;
        if (mb_gesture_sm_poll_event(&ctx, &ev)) {
            if (ev.sequence <= last_seq) ok = 0;
            last_seq = ev.sequence;
        }
        feed_step(&ctx, 0, ts, 4, 20); ts += 80;
    }
    check(ok, "sequence strictly increasing");
    check(last_seq == 5, "last sequence == 5");
}

int main(void)
{
    printf("=== Phase 4 Independent Boundary Tests ===\n");

    b1_confirm_exact_boundary();
    b2_confirm_one_short();
    b3_release_exact_boundary();
    b4_release_one_short();
    b5_cooldown_exact_boundary();
    b6_cooldown_before_release();
    b7_poll_after_consume();
    b8_unconsumed_overwrite();
    b9_wraparound();
    b10_reset_restart();
    b11_gap_invalidates_candidate();
    b12_long_direction_one_event();
    b13_rapid_four_directions();
    b14_none_direction_alternation();
    b15_sequence_monotonic();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail == 0 ? "ALL PASS" : "FAILURES");
    return g_fail == 0 ? 0 : 1;
}
