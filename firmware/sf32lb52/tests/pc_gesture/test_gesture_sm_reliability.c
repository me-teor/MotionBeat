/*
 * Phase 4.1 Event Reliability Tests
 *
 * Tests the ring buffer event queue, exception event clearing,
 * event_sequence reset semantics, reset_diag API, blocked_directions
 * counter, queue overflow handling, and ring buffer wraparound.
 *
 * Fast config: arm=50 confirm=50 release=50 cooldown=50, step=20ms
 *   Arm:     4 NONE  (t=0,20,40,60) -> ARMED at t=60
 *   Confirm: 4 dir   (cand_dur=60>=50) -> LATCHED, event produced
 *   Release: 4 NONE  (none_dur=60>=50, since_event=80>=50) -> ARMED
 */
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

static uint32_t feed20(mb_gesture_sm_ctx_t *ctx, int cls, uint32_t ts, int n)
{
    feed_step(ctx, cls, ts, n, 20);
    return ts + n * 20;
}

static void init_fast(mb_gesture_sm_ctx_t *ctx)
{
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(ctx, &cfg);
}

static uint32_t arm_fast(mb_gesture_sm_ctx_t *ctx)
{
    return feed20(ctx, 0, 0, 4);
}

static uint32_t produce_event(mb_gesture_sm_ctx_t *ctx, int dir, uint32_t ts)
{
    ts = feed20(ctx, dir, ts, 4);
    ts = feed20(ctx, 0, ts, 4);
    return ts;
}

static int count_events(mb_gesture_sm_ctx_t *ctx)
{
    mb_gesture_event_t ev;
    int n = 0;
    while (mb_gesture_sm_poll_event(ctx, &ev)) n++;
    return n;
}

/* ====================================================================== */
/* R1: Single event enqueue and dequeue                                    */
/* ====================================================================== */
static void r1_single_event_enqueue_dequeue(void)
{
    test_info("R1. Single event enqueue and dequeue");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event exists");
    check(ev.direction == 1, "direction UP");
    check(ev.sequence == 1, "sequence == 1");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no more events");
}

/* ====================================================================== */
/* R2: Multiple events FIFO order (3 events)                               */
/* ====================================================================== */
static void r2_multiple_events_fifo(void)
{
    test_info("R2. Multiple events FIFO order");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);
    ts = produce_event(&ctx, 3, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "first event");
    check(ev.direction == 1, "first is UP");
    check(ev.sequence == 1, "first seq == 1");
    check(mb_gesture_sm_poll_event(&ctx, &ev), "second event");
    check(ev.direction == 2, "second is DOWN");
    check(ev.sequence == 2, "second seq == 2");
    check(mb_gesture_sm_poll_event(&ctx, &ev), "third event");
    check(ev.direction == 3, "third is LEFT");
    check(ev.sequence == 3, "third seq == 3");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no more events");
}

/* ====================================================================== */
/* R3: Queue full - all 8 events preserved                                 */
/* ====================================================================== */
static void r3_queue_full_preserved(void)
{
    test_info("R3. Queue full: all 8 events preserved");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    int dirs[] = {1, 2, 3, 4, 1, 2, 3, 4};
    for (int i = 0; i < 8; i++)
        ts = produce_event(&ctx, dirs[i], ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 8, "queue_count == 8");

    mb_gesture_event_t ev;
    int ok = 1;
    for (int i = 0; i < 8; i++) {
        if (!mb_gesture_sm_poll_event(&ctx, &ev)) { ok = 0; break; }
        if (ev.direction != dirs[i]) ok = 0;
        if (ev.sequence != (uint32_t)(i + 1)) ok = 0;
    }
    check(ok, "all 8 events correct direction and sequence");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "queue empty after 8 polls");
}

/* ====================================================================== */
/* R4: Queue empty - poll returns 0                                        */
/* ====================================================================== */
static void r4_queue_empty(void)
{
    test_info("R4. Queue empty: poll returns 0");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    mb_gesture_event_t ev;
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no event on fresh ctx");
    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "queue_count == 0");
}

/* ====================================================================== */
/* R5: Unconsumed events preserved when new events produced                */
/* ====================================================================== */
static void r5_unconsumed_preserved(void)
{
    test_info("R5. Unconsumed events preserved");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);
    ts = produce_event(&ctx, 3, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "first: UP");
    check(ev.direction == 1, "is UP");
    check(mb_gesture_sm_poll_event(&ctx, &ev), "second: DOWN");
    check(ev.direction == 2, "is DOWN");
    check(mb_gesture_sm_poll_event(&ctx, &ev), "third: LEFT");
    check(ev.direction == 3, "is LEFT");
}

/* ====================================================================== */
/* R6: Event consumed then new event enqueued                              */
/* ====================================================================== */
static void r6_consume_then_produce(void)
{
    test_info("R6. Consume then produce");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "first event");
    check(ev.direction == 1 && ev.sequence == 1, "UP seq=1");

    ts = produce_event(&ctx, 2, ts);
    check(mb_gesture_sm_poll_event(&ctx, &ev), "second event");
    check(ev.direction == 2 && ev.sequence == 2, "DOWN seq=2");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "no more events");
}

/* ====================================================================== */
/* R7: reset clears queue but preserves event_sequence                     */
/* ====================================================================== */
static void r7_reset_clears_queue_preserves_sequence(void)
{
    test_info("R7. Reset clears queue, preserves sequence");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "2 events before reset");

    mb_gesture_sm_reset(&ctx);
    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "queue cleared by reset");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after reset");

    ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 3, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event after reset");
    check(ev.sequence == 3, "sequence == 3 (preserved across reset)");
}

/* ====================================================================== */
/* R8: Exception (invalid class) clears pending events                     */
/* ====================================================================== */
static void r8_exception_invalid_class_clears_queue(void)
{
    test_info("R8. Exception (invalid class) clears queue");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "2 events before exception");

    mb_gesture_sm_update(&ctx, 7, 0.9f, ts, 1);

    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "queue cleared by invalid class");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after invalid class");

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.invalid_predictions == 1, "invalid_predictions == 1");
}

/* ====================================================================== */
/* R9: Exception (time gap) clears pending events                          */
/* ====================================================================== */
static void r9_exception_time_gap_clears_queue(void)
{
    test_info("R9. Exception (time gap) clears queue");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "2 events before gap");

    mb_gesture_sm_update(&ctx, 0, 0.5f, ts + 10001u, 1);

    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "queue cleared by time gap");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after time gap");

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.time_anomalies == 1, "time_anomalies == 1");
}

/* ====================================================================== */
/* R10: After exception, re-arm required                                   */
/* ====================================================================== */
static void r10_after_exception_re_arm_required(void)
{
    test_info("R10. After exception, re-arm required");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);

    mb_gesture_sm_update(&ctx, 7, 0.9f, ts, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "WAIT_NEUTRAL after invalid");

    feed20(&ctx, 1, ts + 20, 1);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_WAIT_NEUTRAL,
          "direction without arm: still WAIT_NEUTRAL");

    ts = feed20(&ctx, 0, ts + 100, 4);
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "ARMED after re-arm");

    ts = produce_event(&ctx, 2, ts);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event after re-arm");
    check(ev.direction == 2, "DOWN after re-arm");
}

/* ====================================================================== */
/* R11: event_sequence continuous increment                                 */
/* ====================================================================== */
static void r11_sequence_continuous_increment(void)
{
    test_info("R11. Sequence continuous increment");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    int ok = 1;
    for (int i = 0; i < 5; i++) {
        ts = produce_event(&ctx, (i % 4) + 1, ts);
        mb_gesture_event_t ev;
        if (!mb_gesture_sm_poll_event(&ctx, &ev)) { ok = 0; break; }
        if (ev.sequence != (uint32_t)(i + 1)) ok = 0;
    }
    check(ok, "sequences 1..5 in order");
}

/* ====================================================================== */
/* R12: event_sequence preserved across reset                               */
/* ====================================================================== */
static void r12_sequence_preserved_across_reset(void)
{
    test_info("R12. Sequence preserved across reset");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    for (int i = 0; i < 3; i++) {
        ts = produce_event(&ctx, (i % 4) + 1, ts);
        mb_gesture_event_t ev;
        mb_gesture_sm_poll_event(&ctx, &ev);
    }

    mb_gesture_sm_reset(&ctx);

    ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 4, ts);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event after reset");
    check(ev.sequence == 4, "sequence == 4 (preserved across reset)");
}

/* ====================================================================== */
/* R13: reset_diag only clears diag, not queue or state                    */
/* ====================================================================== */
static void r13_reset_diag_only_clears_diag(void)
{
    test_info("R13. reset_diag only clears diag");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    ts = produce_event(&ctx, 2, ts);

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.confirmed_count == 2, "confirmed_count == 2 before reset_diag");

    mb_gesture_sm_reset_diag(&ctx);
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.confirmed_count == 0, "confirmed_count == 0 after reset_diag");
    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "queue preserved");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_ARMED,
          "state preserved (ARMED)");

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event still accessible");
    check(ev.direction == 1, "first event UP");
}

/* ====================================================================== */
/* R14: Queue overflow counter (9th event dropped)                         */
/* ====================================================================== */
static void r14_queue_overflow_counter(void)
{
    test_info("R14. Queue overflow counter");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    int dirs[] = {1, 2, 3, 4, 1, 2, 3, 4};
    for (int i = 0; i < 8; i++)
        ts = produce_event(&ctx, dirs[i], ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 8, "queue full (8)");

    ts = produce_event(&ctx, 1, ts);

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.queue_overflows == 1, "queue_overflows == 1");
    check(diag.confirmed_count == 8, "confirmed_count == 8 (9th not counted)");
    check(mb_gesture_sm_get_queue_count(&ctx) == 8, "queue still 8 (9th dropped)");

    mb_gesture_event_t ev;
    int ok = 1;
    for (int i = 0; i < 8; i++) {
        if (!mb_gesture_sm_poll_event(&ctx, &ev)) { ok = 0; break; }
        if (ev.direction != dirs[i]) ok = 0;
    }
    check(ok, "original 8 events intact");
}

/* ====================================================================== */
/* R15: blocked_directions counter (LATCHED, different direction)          */
/* ====================================================================== */
static void r15_blocked_directions_counter(void)
{
    test_info("R15. blocked_directions counter");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    ts = feed20(&ctx, 1, ts, 4);

    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "UP event");
    check(mb_gesture_sm_get_state(&ctx) == MB_GESTURE_SM_STATE_LATCHED, "LATCHED");

    feed20(&ctx, 2, ts, 1);
    feed20(&ctx, 3, ts + 20, 1);

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.blocked_directions == 2, "blocked_directions == 2");
    check(diag.duplicate_blocks == 0, "duplicate_blocks == 0 (different dirs)");
}

/* ====================================================================== */
/* R16: get_queue_count API correctness                                    */
/* ====================================================================== */
static void r16_get_queue_count_api(void)
{
    test_info("R16. get_queue_count API");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "initial count 0");

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 1, ts);
    check(mb_gesture_sm_get_queue_count(&ctx) == 1, "count 1 after produce");

    mb_gesture_event_t ev;
    mb_gesture_sm_poll_event(&ctx, &ev);
    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "count 0 after poll");

    ts = produce_event(&ctx, 2, ts);
    ts = produce_event(&ctx, 3, ts);
    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "count 2 after 2 produces");

    mb_gesture_sm_poll_event(&ctx, &ev);
    check(mb_gesture_sm_get_queue_count(&ctx) == 1, "count 1 after 1 poll");
    mb_gesture_sm_poll_event(&ctx, &ev);
    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "count 0 after 2 polls");
}

/* ====================================================================== */
/* R17: Continuous four-direction stress (20 events)                       */
/* ====================================================================== */
static void r17_continuous_four_direction_stress(void)
{
    test_info("R17. Continuous four-direction stress (20 events)");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    int ok = 1;
    for (int i = 0; i < 20; i++) {
        int expected_dir = (i % 4) + 1;
        ts = produce_event(&ctx, expected_dir, ts);
        mb_gesture_event_t ev;
        if (!mb_gesture_sm_poll_event(&ctx, &ev)) { ok = 0; break; }
        if (ev.direction != expected_dir) ok = 0;
        if (ev.sequence != (uint32_t)(i + 1)) ok = 0;
    }
    check(ok, "20 events correct direction and sequence");

    mb_gesture_sm_diag_t diag;
    mb_gesture_sm_get_diag(&ctx, &diag);
    check(diag.confirmed_count == 20, "confirmed_count == 20");
    check(diag.queue_overflows == 0, "no queue overflows");
}

/* ====================================================================== */
/* R18: Multiple resets with event production between                       */
/* ====================================================================== */
static void r18_multiple_resets_with_events(void)
{
    test_info("R18. Multiple resets with events");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    for (int cycle = 0; cycle < 3; cycle++) {
        uint32_t ts = arm_fast(&ctx);
        ts = produce_event(&ctx, (cycle % 4) + 1, ts);
        mb_gesture_event_t ev;
        mb_gesture_sm_poll_event(&ctx, &ev);
        mb_gesture_sm_reset(&ctx);
    }

    uint32_t ts = arm_fast(&ctx);
    ts = produce_event(&ctx, 4, ts);
    mb_gesture_event_t ev;
    check(mb_gesture_sm_poll_event(&ctx, &ev), "event after 3 resets");
    check(ev.sequence == 4, "sequence == 4 (preserved across 3 resets)");
}

/* ====================================================================== */
/* R19: NULL safety for new APIs                                           */
/* ====================================================================== */
static void r19_null_safety_new_apis(void)
{
    test_info("R19. NULL safety for new APIs");
    mb_gesture_sm_reset_diag(0);
    check(1, "reset_diag(NULL) safe");

    check(mb_gesture_sm_get_queue_count(0) == 0, "get_queue_count(NULL) == 0");

    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);
    check(mb_gesture_sm_get_queue_count(&ctx) == 0, "count 0 after init");
}

/* ====================================================================== */
/* R20: Ring buffer wraparound (head advances past capacity)               */
/* ====================================================================== */
static void r20_ring_buffer_wraparound(void)
{
    test_info("R20. Ring buffer wraparound");
    mb_gesture_sm_ctx_t ctx;
    init_fast(&ctx);

    uint32_t ts = arm_fast(&ctx);
    int dirs6[] = {1, 2, 3, 4, 1, 2};
    for (int i = 0; i < 6; i++)
        ts = produce_event(&ctx, dirs6[i], ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 6, "6 events queued");

    mb_gesture_event_t ev;
    for (int i = 0; i < 4; i++)
        mb_gesture_sm_poll_event(&ctx, &ev);

    check(mb_gesture_sm_get_queue_count(&ctx) == 2, "2 remaining after 4 polls");

    int dirs4[] = {3, 4, 1, 2};
    for (int i = 0; i < 4; i++)
        ts = produce_event(&ctx, dirs4[i], ts);

    check(mb_gesture_sm_get_queue_count(&ctx) == 6, "6 after 4 more produces");

    int expected[] = {1, 2, 3, 4, 1, 2};
    int ok = 1;
    for (int i = 0; i < 6; i++) {
        if (!mb_gesture_sm_poll_event(&ctx, &ev)) { ok = 0; break; }
        if (ev.direction != expected[i]) ok = 0;
    }
    check(ok, "6 events correct after wraparound");
    check(!mb_gesture_sm_poll_event(&ctx, &ev), "empty after wraparound test");
}

int main(void)
{
    printf("=== Phase 4.1 Event Reliability Tests ===\n");

    r1_single_event_enqueue_dequeue();
    r2_multiple_events_fifo();
    r3_queue_full_preserved();
    r4_queue_empty();
    r5_unconsumed_preserved();
    r6_consume_then_produce();
    r7_reset_clears_queue_preserves_sequence();
    r8_exception_invalid_class_clears_queue();
    r9_exception_time_gap_clears_queue();
    r10_after_exception_re_arm_required();
    r11_sequence_continuous_increment();
    r12_sequence_preserved_across_reset();
    r13_reset_diag_only_clears_diag();
    r14_queue_overflow_counter();
    r15_blocked_directions_counter();
    r16_get_queue_count_api();
    r17_continuous_four_direction_stress();
    r18_multiple_resets_with_events();
    r19_null_safety_new_apis();
    r20_ring_buffer_wraparound();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail == 0 ? "ALL PASS" : "FAILURES");
    return g_fail == 0 ? 0 : 1;
}
