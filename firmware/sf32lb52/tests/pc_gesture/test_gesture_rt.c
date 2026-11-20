#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "gesture_model.h"
#include "gesture_features.h"
#include "gesture_infer.h"
#include "gesture_rt.h"
#include "test_gesture_data.h"

static int g_pass = 0;
static int g_fail = 0;

static void check(int condition, const char *name, const char *detail)
{
    if (condition) {
        g_pass++;
        printf("  [PASS] %s\n", name);
    } else {
        g_fail++;
        printf("  [FAIL] %s%s%s\n", name,
               detail ? " -- " : "", detail ? detail : "");
    }
}

static void test_info(const char *name)
{
    printf("\n--- %s ---\n", name);
}

static void test_rt_basic_streaming(void)
{
    test_info("RT basic streaming (5 classes)");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        mb_gesture_rt_ctx_t ctx;
        mb_gesture_rt_config_t cfg;
        mb_gesture_rt_default_config(&cfg);
        mb_gesture_rt_init(&ctx, &cfg);

        mb_gesture_result_t result;
        int got_result = 0;
        for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
            const mb_gesture_imu_sample_t *s = &tc->window[j];
            int16_t ax_mg  = (int16_t)(s->ax_g * 1000.0f);
            int16_t ay_mg  = (int16_t)(s->ay_g * 1000.0f);
            int16_t az_mg  = (int16_t)(s->az_g * 1000.0f);
            int16_t gx_dd  = (int16_t)(s->gx_dps * 10.0f);
            int16_t gy_dd  = (int16_t)(s->gy_dps * 10.0f);
            int16_t gz_dd  = (int16_t)(s->gz_dps * 10.0f);
            mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                                   ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
            if (mb_gesture_rt_poll(&ctx, &result))
                got_result = 1;
        }
        char detail[128];
        if (!got_result) {
            check(0, tc->name, "no result");
            continue;
        }
        snprintf(detail, sizeof(detail), "expected=%d got=%d conf=%.3f",
                 tc->expected_class_id, result.class_id, result.confidence);
        check(result.class_id == tc->expected_class_id, tc->name, detail);
    }
}

static void test_rt_window_fill_progress(void)
{
    test_info("RT window fill progress");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE - 1; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        char name[64];
        snprintf(name, sizeof(name), "fill=%d after push %d", j + 1, j);
        check(ctx.diag.window_fill == (uint8_t)(j + 1), name, 0);
    }
    check(ctx.diag.total_samples == TEST_WINDOW_SIZE - 1,
          "total_samples == 72", 0);

    mb_gesture_result_t result;
    int got = mb_gesture_rt_poll(&ctx, &result);
    check(!got, "no inference before window full", 0);

    const mb_gesture_imu_sample_t *s = &test_window_none[TEST_WINDOW_SIZE - 1];
    int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
    int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
    int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
    int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
    int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
    int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
    mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                           ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
    check(ctx.diag.window_fill == TEST_WINDOW_SIZE,
          "fill == 73 after final push", 0);
    got = mb_gesture_rt_poll(&ctx, &result);
    check(got, "inference after window full", 0);
    check(result.class_id == 0, "classified NONE", 0);
}

static void test_rt_sample_gap_detection(void)
{
    test_info("RT sample gap detection");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.sample_timeout_ms = 1000;
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 21, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0, "no gap for 21ms interval", 0);

    mb_gesture_rt_push_raw(&ctx, 42, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0, "no gap for 21ms interval (2)", 0);

    mb_gesture_rt_push_raw(&ctx, 200, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 1, "gap detected for 158ms jump", 0);
    check(ctx.diag.window_resets == 1, "reset on >50ms gap (max_gap)", 0);
    check(ctx.diag.discontinuities == 1, "discontinuity counted", 0);
    check(ctx.diag.estimated_lost_samples > 0, "lost samples estimated", 0);

    mb_gesture_rt_push_raw(&ctx, 221, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 1, "no new gap for 21ms", 0);

    mb_gesture_rt_push_raw(&ctx, 1500, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 2, "gap detected for 1279ms jump", 0);
    check(ctx.diag.window_resets == 2, "second reset on >50ms gap", 0);
    check(ctx.diag.discontinuities == 2, "second discontinuity", 0);
    check(ctx.diag.window_fill == 1, "window_fill == 1 after reset+push", 0);
}

static void test_rt_infer_period(void)
{
    test_info("RT configurable inference period");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.infer_period_ms = 100;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_result_t result;
    int inference_count = 0;
    for (int j = 0; j < TEST_WINDOW_SIZE + 20; j++) {
        uint32_t ts = (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
        if (mb_gesture_rt_poll(&ctx, &result))
            inference_count++;
    }
    check(inference_count >= 1, "at least 1 inference", 0);
    check(ctx.diag.total_inferences == (uint32_t)inference_count,
          "diag count matches", 0);

    mb_gesture_rt_ctx_t ctx2;
    mb_gesture_rt_config_t cfg2;
    mb_gesture_rt_default_config(&cfg2);
    cfg2.infer_period_ms = 0;
    mb_gesture_rt_init(&ctx2, &cfg2);
    int inference_count2 = 0;
    for (int j = 0; j < TEST_WINDOW_SIZE + 20; j++) {
        uint32_t ts = (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx2, ts, 0, 0, -1000, 0, 0, 0);
        if (mb_gesture_rt_poll(&ctx2, &result))
            inference_count2++;
    }
    check(inference_count2 > inference_count,
          "period=0 infers more often than period=100", 0);
}

static void test_rt_diagnostics(void)
{
    test_info("RT diagnostics tracking");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_result_t result;
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        mb_gesture_rt_poll(&ctx, &result);
    }

    mb_gesture_rt_diag_t diag;
    mb_gesture_rt_get_diag(&ctx, &diag);

    check(diag.total_samples == TEST_WINDOW_SIZE,
          "total_samples == 73", 0);
    check(diag.total_inferences == 1, "total_inferences == 1", 0);
    check(diag.pred_counts[0] == 1, "pred_counts[NONE] == 1", 0);
    check(diag.last_class_id == 0, "last_class_id == NONE", 0);
    check(diag.last_confidence > 0.0f, "last_confidence > 0", 0);
    check(diag.window_fill == TEST_WINDOW_SIZE, "window_fill == 73", 0);
    check(diag.sample_gaps == 0, "no sample gaps", 0);
    check(diag.window_resets == 0, "no resets", 0);
    check(diag.invalid_inputs == 0, "no invalid inputs", 0);
    check(diag.infer_max_us >= diag.infer_min_us,
          "max >= min inference time", 0);
    check(diag.infer_total_us >= diag.infer_min_us,
          "avg >= min inference time", 0);

    printf("  inference time: min=%u max=%u avg=%llu us\n",
           diag.infer_min_us, diag.infer_max_us,
           (unsigned long long)diag.infer_total_us);
}

static void test_rt_reset(void)
{
    test_info("RT reset clears state");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
    }
    check(ctx.diag.window_fill == TEST_WINDOW_SIZE, "filled before reset", 0);

    mb_gesture_rt_reset(&ctx);
    check(ctx.diag.window_fill == 0, "window_fill == 0 after reset", 0);
    check(ctx.have_last_sample == 0, "have_last_sample cleared", 0);
    check(ctx.diag.window_resets == 1, "window_resets == 1", 0);

    mb_gesture_result_t result;
    int got = mb_gesture_rt_poll(&ctx, &result);
    check(!got, "no inference after reset", 0);

    mb_gesture_rt_push_raw(&ctx, 500, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0,
          "no gap after reset (last_sample cleared)", 0);
    check(ctx.diag.window_fill == 1, "fresh push after reset", 0);
}

static void test_rt_continuous_stream(void)
{
    test_info("RT continuous stream (overflow + re-infer)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_result_t result;
    int inference_count = 0;
    int last_class = -1;
    for (int j = 0; j < TEST_WINDOW_SIZE + 50; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j % TEST_WINDOW_SIZE];
        uint32_t ts = (uint32_t)j * 21;
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, ts,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        if (mb_gesture_rt_poll(&ctx, &result)) {
            inference_count++;
            last_class = result.class_id;
        }
    }
    check(inference_count == 51, "51 inferences (73..122)", 0);
    check(last_class == 0, "last classification == NONE", 0);
    check(ctx.diag.total_samples == TEST_WINDOW_SIZE + 50,
          "total_samples == 123", 0);
}

static void test_rt_null_safety(void)
{
    test_info("RT null safety");
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);

    mb_gesture_rt_init(0, &cfg);
    g_pass++;
    printf("  [PASS] init(NULL) safe\n");

    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_init(&ctx, 0);
    check(ctx.config.sample_hz > 0.0f, "init with NULL config uses default", 0);

    mb_gesture_rt_push_raw(0, 0, 0, 0, 0, 0, 0, 0);
    g_pass++;
    printf("  [PASS] push_raw(NULL) safe\n");

    mb_gesture_result_t result;
    check(mb_gesture_rt_poll(0, &result) == 0, "poll(NULL) returns 0", 0);
    check(mb_gesture_rt_poll(&ctx, 0) == 0, "poll(NULL result) returns 0", 0);

    mb_gesture_rt_reset(0);
    g_pass++;
    printf("  [PASS] reset(NULL) safe\n");

    mb_gesture_rt_diag_t diag;
    mb_gesture_rt_get_diag(0, &diag);
    g_pass++;
    printf("  [PASS] get_diag(NULL) safe\n");
    mb_gesture_rt_get_diag(&ctx, 0);
    g_pass++;
    printf("  [PASS] get_diag(NULL out) safe\n");
}

static void test_rt_all_classes(void)
{
    test_info("RT all 5 classes via streaming");
    int seen[5] = {0, 0, 0, 0, 0};
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        mb_gesture_rt_ctx_t ctx;
        mb_gesture_rt_config_t cfg;
        mb_gesture_rt_default_config(&cfg);
        mb_gesture_rt_init(&ctx, &cfg);
        mb_gesture_result_t result;
        for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
            const mb_gesture_imu_sample_t *s = &tc->window[j];
            int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
            int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
            int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
            int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
            int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
            int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
            mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                                   ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
            if (mb_gesture_rt_poll(&ctx, &result)) {
                if (result.class_id >= 0 && result.class_id < 5)
                    seen[result.class_id] = 1;
            }
        }
    }
    for (int c = 0; c < 5; c++) {
        char name[32];
        snprintf(name, sizeof(name), "class %d seen", c);
        check(seen[c], name, 0);
    }
}

/* ================================================================== */
/* R3-F1: 采样时间连续性 —— 间隔边界精确测试                          */
/* ================================================================== */

static void test_rt_gap_threshold_boundary(void)
{
    test_info("R3-F1 gap threshold boundary (max_gap=50)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 49, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 0, "49ms gap: no discontinuity", 0);
    check(ctx.diag.window_valid == 0, "49ms gap: window not yet full", 0);

    mb_gesture_rt_init(&ctx, &cfg);
    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 50, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 0, "50ms gap: no discontinuity (== not >)", 0);

    mb_gesture_rt_init(&ctx, &cfg);
    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 51, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 1, "51ms gap: discontinuity triggered", 0);
    check(ctx.diag.window_resets == 1, "51ms gap: window reset", 0);
    check(ctx.diag.estimated_lost_samples > 0, "51ms gap: lost samples estimated", 0);
}

/* ================================================================== */
/* R3-F1: 31ms / 32ms 间隔 —— 采样异常但不构成断层                    */
/* ================================================================== */

static void test_rt_31ms_32ms_interval(void)
{
    test_info("R3-F1 31ms/32ms interval (no discontinuity)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 31, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0, "31ms: no sample_gap (threshold=31, not >)", 0);
    check(ctx.diag.discontinuities == 0, "31ms: no discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 63, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 1, "32ms gap: sample_gap counted (32 > 31)", 0);
    check(ctx.diag.discontinuities == 0, "32ms: no discontinuity (< 50)", 0);
    check(ctx.diag.window_resets == 0, "32ms: no window reset", 0);
}

/* ================================================================== */
/* R3-F1: 100ms / 500ms 大间隔 —— 构成断层                            */
/* ================================================================== */

static void test_rt_100ms_500ms_gap(void)
{
    test_info("R3-F1 100ms/500ms gap (discontinuity)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 100, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 1, "100ms: discontinuity", 0);
    check(ctx.diag.window_resets == 1, "100ms: window reset", 0);
    check(ctx.diag.window_valid == 0, "100ms: window_valid=0", 0);

    mb_gesture_rt_push_raw(&ctx, 600, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 2, "500ms: second discontinuity", 0);
    check(ctx.diag.window_resets == 2, "500ms: second reset", 0);
    check(ctx.diag.estimated_lost_samples > 0, "500ms: lost samples accumulated", 0);
}

/* ================================================================== */
/* R3-F1: 断层后不足 73 个样本 —— 不推理                               */
/* ================================================================== */

static void test_rt_discontinuity_insufficient_samples(void)
{
    test_info("R3-F1 discontinuity then <73 samples: no inference");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        uint32_t ts = (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
    }
    check(ctx.diag.window_valid == 1, "73 continuous: window_valid=1", 0);

    mb_gesture_result_t result;
    int got = mb_gesture_rt_poll(&ctx, &result);
    check(got, "inference before discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 5000, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 1, "discontinuity at 5000ms", 0);
    check(ctx.diag.window_valid == 0, "window_valid=0 after discontinuity", 0);

    for (int j = 0; j < 71; j++) {
        uint32_t ts = 5021 + (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
    }
    check(ctx.diag.window_fill == 72, "fill=72 after discontinuity+72 pushes", 0);
    check(ctx.diag.window_valid == 0, "window_valid=0 with 72 samples", 0);

    got = mb_gesture_rt_poll(&ctx, &result);
    check(!got, "no inference with 72 samples after discontinuity", 0);
}

/* ================================================================== */
/* R3-F1: 断层后重新填满 73 个样本 —— 恢复推理                         */
/* ================================================================== */

static void test_rt_discontinuity_refill_73(void)
{
    test_info("R3-F1 discontinuity then refill 73: inference resumes");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        uint32_t ts = (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
    }
    mb_gesture_result_t result;
    mb_gesture_rt_poll(&ctx, &result);
    uint32_t inferences_before = ctx.diag.total_inferences;
    check(inferences_before == 1, "1 inference before discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 5000, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.window_valid == 0, "window_valid=0 after discontinuity", 0);

    for (int j = 0; j < TEST_WINDOW_SIZE - 1; j++) {
        uint32_t ts = 5021 + (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
    }
    check(ctx.diag.window_fill == TEST_WINDOW_SIZE, "fill=73 after refill", 0);
    check(ctx.diag.window_valid == 1, "window_valid=1 after refill 73", 0);

    int got = mb_gesture_rt_poll(&ctx, &result);
    check(got, "inference resumes after refill 73", 0);
    check(ctx.diag.total_inferences == 2, "2nd inference after refill", 0);
}

/* ================================================================== */
/* R3-F1: 连续多次断层                                                 */
/* ================================================================== */

static void test_rt_multiple_consecutive_discontinuities(void)
{
    test_info("R3-F1 multiple consecutive discontinuities");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
    for (int i = 1; i <= 5; i++) {
        uint32_t ts = (uint32_t)i * 100;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
        char name[64];
        snprintf(name, sizeof(name), "disc=%d after %d*100ms", i, i);
        check(ctx.diag.discontinuities == (uint32_t)i, name, 0);
    }
    check(ctx.diag.window_resets == 5, "5 window resets", 0);
    check(ctx.diag.window_valid == 0, "window_valid=0 after 5 discontinuities", 0);
    check(ctx.diag.window_fill == 1, "window_fill=1 (last push only)", 0);
}

/* ================================================================== */
/* R3-F1: 时间戳回绕 (uint32_t 溢出)                                   */
/* ================================================================== */

static void test_rt_timestamp_wraparound(void)
{
    test_info("R3-F1 timestamp wraparound (uint32_t overflow)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_rt_push_raw(&ctx, 0xFFFFFFFEu, 0, 0, -1000, 0, 0, 0);
    mb_gesture_rt_push_raw(&ctx, 0xFFFFFFFFu, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0, "1ms gap near overflow: no sample_gap", 0);
    check(ctx.diag.discontinuities == 0, "1ms gap near overflow: no discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 0x00000000u, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.sample_gaps == 0, "1ms gap across wraparound: no sample_gap", 0);
    check(ctx.diag.discontinuities == 0, "1ms gap across wraparound: no discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 0x00000032u, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 0, "50ms gap after wraparound: no discontinuity", 0);

    mb_gesture_rt_push_raw(&ctx, 0x00000096u, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.discontinuities == 1, "100ms gap after wraparound: discontinuity", 0);
}

/* ================================================================== */
/* R3-F2: 注入时钟 —— 验证 tick_us_fn 注入工作                        */
/* ================================================================== */

static uint32_t g_injected_tick_counter = 0;
static uint32_t test_injected_tick_us(void)
{
    g_injected_tick_counter += 100;
    return g_injected_tick_counter;
}

static void test_rt_injected_tick_us(void)
{
    test_info("R3-F2 injected tick_us_fn");
    g_injected_tick_counter = 0;

    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.tick_us_fn = test_injected_tick_us;
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
    }

    mb_gesture_result_t result;
    int got = mb_gesture_rt_poll(&ctx, &result);
    check(got, "inference with injected tick", 0);
    check(ctx.diag.infer_min_us == 100, "infer_min_us == 100 (injected)", 0);
    check(ctx.diag.infer_max_us == 100, "infer_max_us == 100 (injected)", 0);
    check(ctx.diag.infer_total_us > 0, "infer_total_us > 0 (injected)", 0);

    mb_gesture_rt_diag_t diag;
    mb_gesture_rt_get_diag(&ctx, &diag);
    check(diag.infer_min_us == 100, "diag.infer_min_us == 100", 0);
}

/* ================================================================== */
/* R3-F2: NULL 时钟 —— 不测量推理耗时                                  */
/* ================================================================== */

static void test_rt_null_tick_us(void)
{
    test_info("R3-F2 NULL tick_us_fn (no timing)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.tick_us_fn = 0;
    mb_gesture_rt_init(&ctx, &cfg);

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, s->timestamp_ms,
                               ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
    }

    mb_gesture_result_t result;
    int got = mb_gesture_rt_poll(&ctx, &result);
    check(got, "inference with NULL tick works", 0);
    check(ctx.diag.infer_min_us == 0, "infer_min_us == 0 (NULL tick)", 0);
    check(ctx.diag.infer_max_us == 0, "infer_max_us == 0 (NULL tick)", 0);
    check(ctx.diag.infer_total_us == 0, "infer_total_us == 0 (NULL tick)", 0);
}

/* ================================================================== */
/* R3-F1: window_valid 状态转换                                        */
/* ================================================================== */

static void test_rt_window_valid_transitions(void)
{
    test_info("R3-F1 window_valid state transitions");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    check(ctx.diag.window_valid == 0, "initial: window_valid=0", 0);
    check(ctx.window_valid == 0, "initial: ctx.window_valid=0", 0);

    for (int j = 0; j < TEST_WINDOW_SIZE - 1; j++) {
        uint32_t ts = (uint32_t)j * 21;
        mb_gesture_rt_push_raw(&ctx, ts, 0, 0, -1000, 0, 0, 0);
    }
    check(ctx.diag.window_valid == 0, "72 samples: window_valid=0", 0);

    mb_gesture_rt_push_raw(&ctx, (TEST_WINDOW_SIZE - 1) * 21, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.window_valid == 1, "73 samples: window_valid=1", 0);

    mb_gesture_rt_push_raw(&ctx, 5000, 0, 0, -1000, 0, 0, 0);
    check(ctx.diag.window_valid == 0, "after discontinuity: window_valid=0", 0);

    mb_gesture_rt_reset(&ctx);
    check(ctx.diag.window_valid == 0, "after reset: window_valid=0", 0);
    check(ctx.window_valid == 0, "after reset: ctx.window_valid=0", 0);
}

/* ================================================================== */
/* R3-F3: 实时调用链模拟 —— 模拟 main.c 主循环行为                     */
/* ================================================================== */

static void test_rt_call_chain_simulation(void)
{
    test_info("R3-F3 call chain simulation (main.c pattern)");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    cfg.tick_us_fn = 0;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_result_t result;
    int have_result = 0;
    int inference_count = 0;
    uint32_t frame_count = 0;

    for (int j = 0; j < TEST_WINDOW_SIZE + 30; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j % TEST_WINDOW_SIZE];
        uint32_t t_ms = (uint32_t)j * 21;
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);

        mb_gesture_rt_push_raw(&ctx, t_ms, ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        if (mb_gesture_rt_poll(&ctx, &result)) {
            have_result = 1;
            inference_count++;
        }
        frame_count++;
    }

    check(have_result, "got at least 1 result", 0);
    check(inference_count == 31, "31 inferences (73..102)", 0);
    check(frame_count == TEST_WINDOW_SIZE + 30, "103 frames processed", 0);
    check(ctx.diag.total_samples == frame_count, "total_samples == frame_count", 0);
    check(ctx.diag.discontinuities == 0, "no discontinuities in continuous stream", 0);
    check(ctx.diag.window_valid == 1, "window_valid=1 at end", 0);

    mb_gesture_rt_diag_t diag;
    mb_gesture_rt_get_diag(&ctx, &diag);
    check(diag.total_inferences == (uint32_t)inference_count,
          "diag.total_inferences matches", 0);
}

/* ================================================================== */
/* R3-F3: 调用链模拟带断层 —— 模拟传感器瞬时故障后恢复                 */
/* ================================================================== */

static void test_rt_call_chain_with_discontinuity(void)
{
    test_info("R3-F3 call chain with discontinuity + recovery");
    mb_gesture_rt_ctx_t ctx;
    mb_gesture_rt_config_t cfg;
    mb_gesture_rt_default_config(&cfg);
    cfg.max_gap_ms = 50;
    mb_gesture_rt_init(&ctx, &cfg);

    mb_gesture_result_t result;
    int inference_count = 0;
    uint32_t t_ms = 0;

    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, t_ms, ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        if (mb_gesture_rt_poll(&ctx, &result))
            inference_count++;
        t_ms += 21;
    }
    check(inference_count == 1, "1 inference before discontinuity", 0);

    t_ms += 200;
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_rt_push_raw(&ctx, t_ms, ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
        if (mb_gesture_rt_poll(&ctx, &result))
            inference_count++;
        t_ms += 21;
    }
    check(ctx.diag.discontinuities == 1, "1 discontinuity during recovery", 0);
    check(inference_count == 2, "2nd inference after recovery", 0);
    check(ctx.diag.window_valid == 1, "window_valid=1 after recovery", 0);
}

/* ================================================================== */
/* R3-F1: 可配置 max_gap_ms —— 不同门限值                              */
/* ================================================================== */

static void test_rt_configurable_max_gap(void)
{
    test_info("R3-F1 configurable max_gap_ms");
    {
        mb_gesture_rt_ctx_t ctx;
        mb_gesture_rt_config_t cfg;
        mb_gesture_rt_default_config(&cfg);
        cfg.max_gap_ms = 30;
        mb_gesture_rt_init(&ctx, &cfg);

        mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
        mb_gesture_rt_push_raw(&ctx, 31, 0, 0, -1000, 0, 0, 0);
        check(ctx.diag.discontinuities == 1, "max_gap=30: 31ms triggers discontinuity", 0);
    }
    {
        mb_gesture_rt_ctx_t ctx;
        mb_gesture_rt_config_t cfg;
        mb_gesture_rt_default_config(&cfg);
        cfg.max_gap_ms = 200;
        mb_gesture_rt_init(&ctx, &cfg);

        mb_gesture_rt_push_raw(&ctx, 0, 0, 0, -1000, 0, 0, 0);
        mb_gesture_rt_push_raw(&ctx, 150, 0, 0, -1000, 0, 0, 0);
        check(ctx.diag.discontinuities == 0, "max_gap=200: 150ms no discontinuity", 0);

        mb_gesture_rt_push_raw(&ctx, 400, 0, 0, -1000, 0, 0, 0);
        check(ctx.diag.discontinuities == 1, "max_gap=200: 250ms triggers discontinuity", 0);
    }
}

int main(int argc, char *argv[])
{
    printf("=== MotionBeat Gesture4 Real-Time Pipeline Test ===\n");
    printf("Model: RF %d trees, %d nodes, %d features, %d classes\n",
           MB_GESTURE_TREE_COUNT, MB_GESTURE_NODE_COUNT,
           MB_GESTURE_FEATURE_COUNT, MB_GESTURE_CLASS_COUNT);
    printf("Window: %d samples @ %.5f Hz\n", TEST_WINDOW_SIZE, TEST_SAMPLE_HZ);

    test_rt_basic_streaming();
    test_rt_window_fill_progress();
    test_rt_sample_gap_detection();
    test_rt_infer_period();
    test_rt_diagnostics();
    test_rt_reset();
    test_rt_continuous_stream();
    test_rt_null_safety();
    test_rt_all_classes();

    printf("\n--- R3-F1/F2/F3 Phase 3.1 Tests ---\n");
    test_rt_gap_threshold_boundary();
    test_rt_31ms_32ms_interval();
    test_rt_100ms_500ms_gap();
    test_rt_discontinuity_insufficient_samples();
    test_rt_discontinuity_refill_73();
    test_rt_multiple_consecutive_discontinuities();
    test_rt_timestamp_wraparound();
    test_rt_window_valid_transitions();
    test_rt_configurable_max_gap();
    test_rt_injected_tick_us();
    test_rt_null_tick_us();
    test_rt_call_chain_simulation();
    test_rt_call_chain_with_discontinuity();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail == 0 ? "ALL PASS" : "FAILURES");

    return g_fail == 0 ? 0 : 1;
}
