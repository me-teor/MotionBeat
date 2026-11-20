#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "gesture_model.h"
#include "gesture_features.h"
#include "gesture_infer.h"
#include "test_gesture_data.h"

static int g_pass = 0;
static int g_fail = 0;
static int g_skip = 0;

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

static float absf(float v) { return v < 0.0f ? -v : v; }

static void test_model_constants(void)
{
    test_info("Model constants");
    check(MB_GESTURE_FEATURE_COUNT == 65, "feature count == 65", 0);
    check(MB_GESTURE_CLASS_COUNT == 5, "class count == 5", 0);
    check(MB_GESTURE_TREE_COUNT == 20, "tree count == 20", 0);
    check(MB_GESTURE_NODE_COUNT == 264, "node count == 264", 0);
}

static void test_label_lookup(void)
{
    test_info("Label lookup");
    check(strcmp(mb_gesture_label(0), "NONE") == 0, "label(0)==NONE", 0);
    check(strcmp(mb_gesture_label(1), "UP") == 0, "label(1)==UP", 0);
    check(strcmp(mb_gesture_label(2), "DOWN") == 0, "label(2)==DOWN", 0);
    check(strcmp(mb_gesture_label(3), "LEFT") == 0, "label(3)==LEFT", 0);
    check(strcmp(mb_gesture_label(4), "RIGHT") == 0, "label(4)==RIGHT", 0);
    check(strcmp(mb_gesture_label(-1), "UNKNOWN") == 0, "label(-1)==UNKNOWN", 0);
    check(strcmp(mb_gesture_label(99), "UNKNOWN") == 0, "label(99)==UNKNOWN", 0);
}

static void test_feature_extraction(void)
{
    test_info("Feature extraction (5 classes)");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        float features[MB_GESTURE_FEATURE_COUNT];
        int rc = mb_gesture_extract_features(tc->window, TEST_WINDOW_SIZE,
                                              TEST_SAMPLE_HZ, features);
        char detail[128];
        if (rc != 0) {
            snprintf(detail, sizeof(detail), "rc=%d", rc);
            check(0, tc->name, detail);
            continue;
        }
        int has_nan = 0;
        for (int j = 0; j < MB_GESTURE_FEATURE_COUNT; j++) {
            if (features[j] != features[j]) { has_nan = 1; break; }
        }
        snprintf(detail, sizeof(detail), "has_nan=%d", has_nan);
        check(!has_nan, tc->name, detail);
    }
}

static void test_classification(void)
{
    test_info("Classification (5 classes)");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        float features[MB_GESTURE_FEATURE_COUNT];
        float probs[MB_GESTURE_CLASS_COUNT];
        int rc = mb_gesture_extract_features(tc->window, TEST_WINDOW_SIZE,
                                              TEST_SAMPLE_HZ, features);
        if (rc != 0) { check(0, tc->name, "extract failed"); continue; }
        int pred = mb_gesture_predict(features, probs);
        char detail[128];
        snprintf(detail, sizeof(detail), "expected=%d got=%d", tc->expected_class_id, pred);
        check(pred == tc->expected_class_id, tc->name, detail);
    }
}

static void test_probability_sum(void)
{
    test_info("Probability sum ~ 1.0");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        float features[MB_GESTURE_FEATURE_COUNT];
        float probs[MB_GESTURE_CLASS_COUNT];
        int rc = mb_gesture_extract_features(tc->window, TEST_WINDOW_SIZE,
                                              TEST_SAMPLE_HZ, features);
        if (rc != 0) { check(0, tc->name, "extract failed"); continue; }
        mb_gesture_predict(features, probs);
        float sum = 0.0f;
        for (int j = 0; j < MB_GESTURE_CLASS_COUNT; j++) sum += probs[j];
        char detail[128];
        snprintf(detail, sizeof(detail), "sum=%.6f", sum);
        check(absf(sum - 1.0f) < 1e-5f, tc->name, detail);
    }
}

static void test_infer_window(void)
{
    test_info("gesture_infer_window (one-shot)");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        mb_gesture_result_t result;
        int rc = mb_gesture_infer_window(tc->window, TEST_WINDOW_SIZE,
                                         TEST_SAMPLE_HZ, &result);
        char detail[128];
        if (rc != 0) {
            snprintf(detail, sizeof(detail), "rc=%d", rc);
            check(0, tc->name, detail);
            continue;
        }
        snprintf(detail, sizeof(detail), "expected=%d got=%d conf=%.3f",
                 tc->expected_class_id, result.class_id, result.confidence);
        check(result.class_id == tc->expected_class_id, tc->name, detail);
    }
}

static void test_infer_streaming(void)
{
    test_info("gesture_infer streaming (push + run)");
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        const test_case_t *tc = &test_cases[i];
        mb_gesture_infer_ctx_t ctx;
        mb_gesture_infer_init(&ctx, TEST_SAMPLE_HZ);
        for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
            const mb_gesture_imu_sample_t *s = &tc->window[j];
            mb_gesture_infer_push(&ctx, s->timestamp_ms,
                                  s->ax_g, s->ay_g, s->az_g,
                                  s->gx_dps, s->gy_dps, s->gz_dps);
        }
        char detail[128];
        if (!mb_gesture_infer_ready(&ctx)) {
            check(0, tc->name, "not ready");
            continue;
        }
        mb_gesture_result_t result;
        int rc = mb_gesture_infer_run(&ctx, &result);
        if (rc != 0) {
            snprintf(detail, sizeof(detail), "rc=%d", rc);
            check(0, tc->name, detail);
            continue;
        }
        snprintf(detail, sizeof(detail), "expected=%d got=%d", tc->expected_class_id, result.class_id);
        check(result.class_id == tc->expected_class_id, tc->name, detail);
    }
}

static void test_infer_streaming_overflow(void)
{
    test_info("gesture_infer streaming overflow (push > window size)");
    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, TEST_SAMPLE_HZ);
    for (int j = 0; j < TEST_WINDOW_SIZE + 10; j++) {
        mb_gesture_infer_push(&ctx, j * 21, 0.0f, 0.0f, -1.0f, 0.0f, 0.0f, 0.0f);
    }
    check(mb_gesture_infer_ready(&ctx), "ready after overflow", 0);
    check(mb_gesture_infer_count(&ctx) == TEST_WINDOW_SIZE, "count clamped", 0);
    mb_gesture_infer_reset(&ctx);
    check(mb_gesture_infer_count(&ctx) == 0, "count==0 after reset", 0);
    check(!mb_gesture_infer_ready(&ctx), "not ready after reset", 0);
}

static void test_unit_conversion(void)
{
    test_info("Unit conversion");
    float g = mb_gesture_mg_to_g(1000);
    check(absf(g - 1.0f) < 1e-6f, "1000mg -> 1.0g", 0);
    g = mb_gesture_mg_to_g(-2000);
    check(absf(g - (-2.0f)) < 1e-6f, "-2000mg -> -2.0g", 0);
    g = mb_gesture_mg_to_g(0);
    check(g == 0.0f, "0mg -> 0.0g", 0);

    float dps = mb_gesture_deci_dps_to_dps(100);
    check(absf(dps - 10.0f) < 1e-6f, "100 deci-dps -> 10.0 dps", 0);
    dps = mb_gesture_deci_dps_to_dps(-50);
    check(absf(dps - (-5.0f)) < 1e-6f, "-50 deci-dps -> -5.0 dps", 0);
}

static void test_infer_push_raw(void)
{
    test_info("gesture_infer_push_raw (firmware native units)");
    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, TEST_SAMPLE_HZ);
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        int16_t ax_mg = (int16_t)(s->ax_g * 1000.0f);
        int16_t ay_mg = (int16_t)(s->ay_g * 1000.0f);
        int16_t az_mg = (int16_t)(s->az_g * 1000.0f);
        int16_t gx_dd = (int16_t)(s->gx_dps * 10.0f);
        int16_t gy_dd = (int16_t)(s->gy_dps * 10.0f);
        int16_t gz_dd = (int16_t)(s->gz_dps * 10.0f);
        mb_gesture_infer_push_raw(&ctx, s->timestamp_ms,
                                  ax_mg, ay_mg, az_mg, gx_dd, gy_dd, gz_dd);
    }
    check(mb_gesture_infer_ready(&ctx), "ready after raw push", 0);
    mb_gesture_result_t result;
    int rc = mb_gesture_infer_run(&ctx, &result);
    char detail[128];
    snprintf(detail, sizeof(detail), "rc=%d class=%d", rc, result.class_id);
    check(rc == 0 && result.class_id == 0, "NONE classified via raw push", detail);
}

static void test_abnormal_null_features(void)
{
    test_info("Abnormal: NULL to extract_features");
    float out[MB_GESTURE_FEATURE_COUNT];
    int rc = mb_gesture_extract_features(0, 73, 47.6f, out);
    check(rc < 0, "NULL samples -> error", 0);
    rc = mb_gesture_extract_features(test_window_none, 73, 47.6f, 0);
    check(rc < 0, "NULL out_features -> error", 0);
}

static void test_abnormal_null_predict(void)
{
    test_info("Abnormal: NULL to predict");
    float features[MB_GESTURE_FEATURE_COUNT] = {0};
    float probs[MB_GESTURE_CLASS_COUNT];
    int rc = mb_gesture_predict_proba(0, probs);
    check(rc < 0, "NULL features -> error", 0);
    rc = mb_gesture_predict_proba(features, 0);
    check(rc < 0, "NULL probs -> error", 0);
}

static void test_abnormal_too_few_samples(void)
{
    test_info("Abnormal: too few samples");
    float out[MB_GESTURE_FEATURE_COUNT];
    int rc = mb_gesture_extract_features(test_window_none, 16, 47.6f, out);
    check(rc < 0, "16 samples -> error", 0);
    rc = mb_gesture_extract_features(test_window_none, 17, 47.6f, out);
    check(rc == 0, "17 samples -> ok (minimum)", 0);
}

static void test_abnormal_too_many_samples(void)
{
    test_info("Abnormal: too many samples");
    mb_gesture_imu_sample_t big[129];
    memset(big, 0, sizeof(big));
    for (int i = 0; i < 129; i++) {
        big[i].timestamp_ms = i * 21;
        big[i].az_g = -1.0f;
    }
    float out[MB_GESTURE_FEATURE_COUNT];
    int rc = mb_gesture_extract_features(big, 129, 47.6f, out);
    check(rc < 0, "129 samples -> error", 0);
    rc = mb_gesture_extract_features(big, 128, 47.6f, out);
    check(rc == 0, "128 samples -> ok (maximum)", 0);
}

static void test_abnormal_zero_hz(void)
{
    test_info("Abnormal: zero/negative sample_hz");
    float out[MB_GESTURE_FEATURE_COUNT];
    int rc = mb_gesture_extract_features(test_window_none, 73, 0.0f, out);
    check(rc < 0, "0.0 Hz -> error", 0);
    rc = mb_gesture_extract_features(test_window_none, 73, -1.0f, out);
    check(rc < 0, "-1.0 Hz -> error", 0);
}

static void test_abnormal_infer_null(void)
{
    test_info("Abnormal: NULL to infer functions");
    mb_gesture_result_t result;
    int rc = mb_gesture_infer_window(0, 73, 47.6f, &result);
    check(rc < 0, "NULL samples -> error", 0);
    rc = mb_gesture_infer_window(test_window_none, 73, 47.6f, 0);
    check(rc < 0, "NULL result -> error", 0);

    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, 47.6f);
    rc = mb_gesture_infer_run(0, &result);
    check(rc < 0, "NULL ctx -> error", 0);
    rc = mb_gesture_infer_run(&ctx, 0);
    check(rc < 0, "NULL result -> error", 0);
}

static void test_abnormal_infer_not_ready(void)
{
    test_info("Abnormal: infer_run when not ready");
    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, 47.6f);
    mb_gesture_result_t result;
    int rc = mb_gesture_infer_run(&ctx, &result);
    check(rc < 0, "empty ctx -> error", 0);
    mb_gesture_infer_push(&ctx, 0, 0, 0, -1, 0, 0, 0);
    rc = mb_gesture_infer_run(&ctx, &result);
    check(rc < 0, "1 sample -> error", 0);
}

static void test_all_classes_represented(void)
{
    test_info("All 5 classes represented in test data");
    int seen[5] = {0, 0, 0, 0, 0};
    for (int i = 0; i < TEST_CASE_COUNT; i++) {
        float features[MB_GESTURE_FEATURE_COUNT];
        float probs[MB_GESTURE_CLASS_COUNT];
        int rc = mb_gesture_extract_features(test_cases[i].window,
                                              TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, features);
        if (rc != 0) continue;
        int pred = mb_gesture_predict(features, probs);
        if (pred >= 0 && pred < 5) seen[pred] = 1;
    }
    for (int c = 0; c < 5; c++) {
        char name[32];
        snprintf(name, sizeof(name), "class %d predicted", c);
        check(seen[c], name, 0);
    }
}

static void test_abnormal_nan_inf_input(void)
{
    test_info("Abnormal: NaN/Infinity input rejected by extract_features");
    mb_gesture_imu_sample_t win[TEST_WINDOW_SIZE];
    float out[MB_GESTURE_FEATURE_COUNT];

    memcpy(win, test_window_none, sizeof(win));
    int rc = mb_gesture_extract_features(win, TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, out);
    check(rc == 0, "baseline valid window -> ok", 0);

    memcpy(win, test_window_none, sizeof(win));
    win[10].ax_g = NAN;
    rc = mb_gesture_extract_features(win, TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, out);
    check(rc == -5, "NaN in ax_g -> -5", 0);

    memcpy(win, test_window_none, sizeof(win));
    win[20].gy_dps = INFINITY;
    rc = mb_gesture_extract_features(win, TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, out);
    check(rc == -5, "+Infinity in gy_dps -> -5", 0);

    memcpy(win, test_window_none, sizeof(win));
    win[30].az_g = -INFINITY;
    rc = mb_gesture_extract_features(win, TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, out);
    check(rc == -5, "-Infinity in az_g -> -5", 0);

    memcpy(win, test_window_none, sizeof(win));
    win[0].gx_dps = NAN;
    rc = mb_gesture_extract_features(win, TEST_WINDOW_SIZE, TEST_SAMPLE_HZ, out);
    check(rc == -5, "NaN in first sample -> -5", 0);

    rc = mb_gesture_extract_features(test_window_none, TEST_WINDOW_SIZE,
                                     INFINITY, out);
    check(rc == -3, "+Infinity sample_hz -> -3", 0);

    rc = mb_gesture_extract_features(test_window_none, TEST_WINDOW_SIZE,
                                     NAN, out);
    check(rc == -3, "NaN sample_hz -> -3", 0);
}

static void test_abnormal_nan_streaming(void)
{
    test_info("Abnormal: NaN in streaming push rejected at inference");
    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, TEST_SAMPLE_HZ);
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        float ax = s->ax_g;
        if (j == 10) ax = NAN;
        mb_gesture_infer_push(&ctx, s->timestamp_ms,
                              ax, s->ay_g, s->az_g,
                              s->gx_dps, s->gy_dps, s->gz_dps);
    }
    mb_gesture_result_t result;
    int rc = mb_gesture_infer_run(&ctx, &result);
    check(rc < 0, "NaN in window -> infer_run error", 0);
}

static void test_reset_clears_window(void)
{
    test_info("reset() clears window history completely");
    mb_gesture_infer_ctx_t ctx;
    mb_gesture_infer_init(&ctx, TEST_SAMPLE_HZ);
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        const mb_gesture_imu_sample_t *s = &test_window_none[j];
        mb_gesture_infer_push(&ctx, s->timestamp_ms,
                              s->ax_g, s->ay_g, s->az_g,
                              s->gx_dps, s->gy_dps, s->gz_dps);
    }
    check(mb_gesture_infer_ready(&ctx), "ready before reset", 0);

    int has_nonzero_before = 0;
    for (int j = 0; j < TEST_WINDOW_SIZE; j++) {
        if (ctx.window[j].ax_g != 0.0f || ctx.window[j].ay_g != 0.0f ||
            ctx.window[j].az_g != 0.0f || ctx.window[j].gx_dps != 0.0f ||
            ctx.window[j].gy_dps != 0.0f || ctx.window[j].gz_dps != 0.0f) {
            has_nonzero_before = 1;
            break;
        }
    }
    check(has_nonzero_before, "window has data before reset", 0);

    mb_gesture_infer_reset(&ctx);
    check(ctx.count == 0, "count == 0 after reset", 0);
    check(!mb_gesture_infer_ready(&ctx), "not ready after reset", 0);

    int all_zero = 1;
    for (int j = 0; j < MB_GESTURE_WINDOW_SIZE; j++) {
        if (ctx.window[j].ax_g != 0.0f || ctx.window[j].ay_g != 0.0f ||
            ctx.window[j].az_g != 0.0f || ctx.window[j].gx_dps != 0.0f ||
            ctx.window[j].gy_dps != 0.0f || ctx.window[j].gz_dps != 0.0f ||
            ctx.window[j].timestamp_ms != 0) {
            all_zero = 0;
            break;
        }
    }
    check(all_zero, "window array all zero after reset", 0);

    check(ctx.sample_hz == TEST_SAMPLE_HZ, "sample_hz preserved after reset", 0);

    mb_gesture_infer_push(&ctx, 100, 0.0f, 0.0f, -1.0f, 0.0f, 0.0f, 0.0f);
    check(ctx.count == 1, "push starts fresh at index 0", 0);
    check(ctx.window[0].timestamp_ms == 100, "new sample at window[0]", 0);
    int slot1_zero = (ctx.window[1].ax_g == 0.0f && ctx.window[1].timestamp_ms == 0);
    check(slot1_zero, "window[1] still zero (no stale data)", 0);
}

static void test_resource_stats(void)
{
    test_info("Resource statistics");
    size_t node_bytes = sizeof(mb_gesture_node_t) * MB_GESTURE_NODE_COUNT;
    size_t root_bytes = sizeof(uint16_t) * MB_GESTURE_TREE_COUNT;
    size_t ctx_bytes = sizeof(mb_gesture_infer_ctx_t);
    size_t sample_bytes = sizeof(mb_gesture_imu_sample_t);
    printf("  mb_gesture_node_t size:    %zu bytes\n", sizeof(mb_gesture_node_t));
    printf("  model nodes total:         %zu bytes (%d nodes)\n",
           node_bytes, MB_GESTURE_NODE_COUNT);
    printf("  tree roots total:          %zu bytes\n", root_bytes);
    printf("  model const memory total:  %zu bytes (%.1f KB)\n",
           node_bytes + root_bytes,
           (node_bytes + root_bytes) / 1024.0);
    printf("  imu_sample_t size:         %zu bytes\n", sample_bytes);
    printf("  infer_ctx_t size:          %zu bytes (%.1f KB)\n",
           ctx_bytes, ctx_bytes / 1024.0);
    printf("  window buffer:             %zu bytes (%.1f KB)\n",
           sample_bytes * MB_GESTURE_WINDOW_SIZE,
           sample_bytes * MB_GESTURE_WINDOW_SIZE / 1024.0);
    printf("  feature vector:            %zu bytes\n",
           sizeof(float) * MB_GESTURE_FEATURE_COUNT);
    printf("  probability vector:        %zu bytes\n",
           sizeof(float) * MB_GESTURE_CLASS_COUNT);
    g_pass++;
    printf("  [PASS] resource stats printed\n");
}

int main(int argc, char *argv[])
{
    printf("=== MotionBeat Gesture4 PC Test Suite ===\n");
    printf("Model: RF %d trees, %d nodes, %d features, %d classes\n",
           MB_GESTURE_TREE_COUNT, MB_GESTURE_NODE_COUNT,
           MB_GESTURE_FEATURE_COUNT, MB_GESTURE_CLASS_COUNT);
    printf("Window: %d samples @ %.5f Hz\n", TEST_WINDOW_SIZE, TEST_SAMPLE_HZ);
    printf("Test cases: %d\n", TEST_CASE_COUNT);

    test_model_constants();
    test_label_lookup();
    test_feature_extraction();
    test_classification();
    test_probability_sum();
    test_all_classes_represented();
    test_infer_window();
    test_infer_streaming();
    test_infer_streaming_overflow();
    test_infer_push_raw();
    test_unit_conversion();
    test_abnormal_null_features();
    test_abnormal_null_predict();
    test_abnormal_too_few_samples();
    test_abnormal_too_many_samples();
    test_abnormal_zero_hz();
    test_abnormal_infer_null();
    test_abnormal_infer_not_ready();
    test_abnormal_nan_inf_input();
    test_abnormal_nan_streaming();
    test_reset_clears_window();
    test_resource_stats();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  SKIP: %d\n", g_skip);
    printf("  Total: %d\n", g_pass + g_fail + g_skip);
    printf("  Result: %s\n", g_fail == 0 ? "ALL PASS" : "FAILURES");

    return g_fail == 0 ? 0 : 1;
}
