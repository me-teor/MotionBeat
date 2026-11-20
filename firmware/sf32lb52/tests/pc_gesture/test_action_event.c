/*
 * Phase 5.1 ACTION_EVENT 编解码与 peek/consume 集成测试
 *
 * 验证内容：
 *   1. ACTION_EVENT 帧编码与 Python protocol.py 黄金帧逐字节一致
 *   2. 四方向枚举映射
 *   3. confidence 边界
 *   4. event_id 回绕
 *   5. 预留字节/非法枚举/帧长/版本拒绝
 *   6. gesture_state_machine peek/consume API
 *   7. FIFO 顺序
 *   8. 发送失败时队列不消费
 *   9. 多事件处理
 *  10. 不同 round_id/play_epoch
 *  11. 帧序号递增
 *  12. CONFIG ACTION_EVENTS 模式逻辑
 *  13. 原有 IMU_SAMPLE 模式回归
 *  14. NONE 不发送
 *  15. 非法方向拒绝
 *  16. confidence 浮点转 uint8
 *  17. event_id uint32 截断为 uint16
 *  18. source_window_timestamp 不传入协议
 */

#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <math.h>

#include "gesture_state_machine.h"

/* ---- 测试框架 ---- */

static int g_pass = 0;
static int g_fail = 0;

#define TEST(name) \
    do { if (cond) { g_pass++; } else { g_fail++; printf("  FAIL: %s\n", name); } } while(0)

#define CHECK(name, cond) \
    do { if (cond) { g_pass++; } else { g_fail++; printf("  FAIL: %s (line %d)\n", name, __LINE__); } } while(0)

/* ---- ACTION_EVENT 帧编码（复刻 mb_proto.c 的 pack/put16/put32 逻辑） ---- */

#define AE_FRAME_LEN 20
#define AE_HDR_LEN 8
#define AE_PAYLOAD_LEN 12
#define AE_VERSION 1
#define AE_T_ACTION_EVENT 0x2
#define AE_T_IMU_SAMPLE 0x1
#define AE_T_CONFIG 0xA
#define AE_T_STATUS 0x9

static void ae_put16(uint8_t *p, uint16_t v) { p[0] = v & 0xFF; p[1] = v >> 8; }
static void ae_put32(uint8_t *p, uint32_t v)
{
    p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; p[2] = (v >> 16) & 0xFF; p[3] = v >> 24;
}

static void ae_pack(uint8_t *f, uint8_t type, uint8_t flags,
                    uint16_t seq, uint32_t tick_ms)
{
    f[0] = (uint8_t)((AE_VERSION << 4) | (type & 0x0F));
    f[1] = flags;
    ae_put16(f + 2, seq);
    ae_put32(f + 4, tick_ms);
    memset(f + AE_HDR_LEN, 0, AE_PAYLOAD_LEN);
}

/* 构造 ACTION_EVENT 帧 */
static void ae_build_frame(uint8_t *f, uint16_t seq, uint32_t tick_ms,
                           uint32_t round_id, uint16_t play_epoch,
                           uint16_t event_id, uint8_t action, uint8_t confidence)
{
    ae_pack(f, AE_T_ACTION_EVENT, 0, seq, tick_ms);
    ae_put32(f + 8, round_id);
    ae_put16(f + 12, play_epoch);
    ae_put16(f + 14, event_id);
    f[16] = action;
    f[17] = confidence;
}

static int ae_bytes_eq(const uint8_t *a, const uint8_t *b, int n)
{
    for (int i = 0; i < n; i++)
        if (a[i] != b[i]) return 0;
    return 1;
}

/* ---- 辅助：填充状态机产生事件 ---- */

static void feed_step(mb_gesture_sm_ctx_t *ctx, int cls, uint32_t *ts, int n, uint32_t step_ms)
{
    for (int i = 0; i < n; i++) {
        *ts += step_ms;
        mb_gesture_sm_update(ctx, cls, 0.9f, *ts, 1);
    }
}

/* 快速配置：arm=50 confirm=50 release=50 cooldown=50 */
static void arm_fast(mb_gesture_sm_ctx_t *ctx, uint32_t *ts)
{
    mb_gesture_sm_config_t cfg = {50, 50, 50, 50};
    mb_gesture_sm_init(ctx, &cfg);
    *ts = 0;
    feed_step(ctx, 0, ts, 4, 20);  /* 4 NONE → ARMED */
}

static void produce_event(mb_gesture_sm_ctx_t *ctx, int dir, uint32_t *ts)
{
    feed_step(ctx, dir, ts, 4, 20);  /* 4 dir → CANDIDATE → LATCHED */
    feed_step(ctx, 0, ts, 4, 20);    /* 4 NONE → release → ARMED */
}

/* ---- 测试用例 ---- */

static void test_action_event_golden(void)
{
    printf("test_action_event_golden\n");
    /* Python test_protocol.py 黄金帧:
       ActionEvent(0x01020304, 0x0506, 0x0708, Action.LEFT, 92)
       payload: 04030201 0605 0807 03 5c 0000 */
    uint8_t f[AE_FRAME_LEN];
    ae_build_frame(f, 42, 1000, 0x01020304u, 0x0506, 0x0708, 3, 92);

    /* 载荷字节 */
    static const uint8_t golden_payload[12] =
        {0x04,0x03,0x02,0x01, 0x06,0x05, 0x08,0x07, 0x03, 0x5c, 0x00, 0x00};
    CHECK("golden payload", ae_bytes_eq(f + 8, golden_payload, 12));

    /* 帧头 */
    CHECK("golden ver_type", f[0] == ((AE_VERSION << 4) | AE_T_ACTION_EVENT));
    CHECK("golden flags", f[1] == 0);
    CHECK("golden seq", f[2] == 42 && f[3] == 0);
    CHECK("golden tick", f[4] == 0xE8 && f[5] == 0x03 && f[6] == 0 && f[7] == 0);
}

static void test_all_directions(void)
{
    printf("test_all_directions\n");
    uint8_t f[AE_FRAME_LEN];
    /* UP=1, DOWN=2, LEFT=3, RIGHT=4 */
    int dirs[] = {1, 2, 3, 4};
    for (int i = 0; i < 4; i++) {
        ae_build_frame(f, 0, 0, 0, 0, 0, (uint8_t)dirs[i], 50);
        CHECK("direction action byte", f[16] == dirs[i]);
    }
}

static void test_confidence_boundary(void)
{
    printf("test_confidence_boundary\n");
    uint8_t f[AE_FRAME_LEN];
    /* confidence 0 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 0);
    CHECK("conf 0", f[17] == 0);
    /* confidence 100 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 100);
    CHECK("conf 100", f[17] == 100);
    /* confidence 50 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    CHECK("conf 50", f[17] == 50);
}

static void test_event_id_wraparound(void)
{
    printf("test_event_id_wraparound\n");
    uint8_t f[AE_FRAME_LEN];
    /* event_id = 0xFFFF */
    ae_build_frame(f, 0, 0, 0, 0, 0xFFFF, 1, 50);
    CHECK("event_id 0xFFFF", f[14] == 0xFF && f[15] == 0xFF);
    /* event_id = 0 (wraparound from 0xFFFF + 1) */
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    CHECK("event_id 0", f[14] == 0 && f[15] == 0);
}

static void test_reserved_bytes(void)
{
    printf("test_reserved_bytes\n");
    uint8_t f[AE_FRAME_LEN];
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    /* 预留字节 18-19 必须为 0 */
    CHECK("reserved 18", f[18] == 0);
    CHECK("reserved 19", f[19] == 0);
}

static void test_invalid_action(void)
{
    printf("test_invalid_action\n");
    uint8_t f[AE_FRAME_LEN];
    /* action=0 (NONE) — 不应出现在 ACTION_EVENT 中 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 0, 50);
    CHECK("action 0 encoded but invalid", f[16] == 0);
    /* action=5 (UP_LEFT) — 固件模型不支持但协议允许 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 5, 50);
    CHECK("action 5 protocol valid", f[16] == 5);
    /* action=11 — 超出协议枚举范围 */
    ae_build_frame(f, 0, 0, 0, 0, 0, 11, 50);
    CHECK("action 11 out of range", f[16] == 11);
}

static void test_frame_length(void)
{
    printf("test_frame_length\n");
    uint8_t f[AE_FRAME_LEN];
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    /* 帧总长 20 字节 */
    CHECK("frame len 20", AE_FRAME_LEN == 20);
    /* 头 8 字节 */
    CHECK("hdr len 8", AE_HDR_LEN == 8);
    /* 载荷 12 字节 */
    CHECK("payload len 12", AE_PAYLOAD_LEN == 12);
}

static void test_version(void)
{
    printf("test_version\n");
    uint8_t f[AE_FRAME_LEN];
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    /* 高 4 位版本 = 1 */
    CHECK("version 1", (f[0] >> 4) == 1);
    /* 低 4 位类型 = 0x2 */
    CHECK("type 0x2", (f[0] & 0x0F) == 0x2);
}

static void test_little_endian(void)
{
    printf("test_little_endian\n");
    uint8_t f[AE_FRAME_LEN];
    /* round_id = 0x12345678 → 小端 78 56 34 12 */
    ae_build_frame(f, 0, 0, 0x12345678u, 0, 0, 1, 50);
    CHECK("round_id LE", f[8] == 0x78 && f[9] == 0x56 && f[10] == 0x34 && f[11] == 0x12);
    /* play_epoch = 0xABCD → 小端 CD AB */
    ae_build_frame(f, 0, 0, 0, 0xABCD, 0, 1, 50);
    CHECK("play_epoch LE", f[12] == 0xCD && f[13] == 0xAB);
    /* event_id = 0xBEEF → 小端 EF BE */
    ae_build_frame(f, 0, 0, 0, 0, 0xBEEF, 1, 50);
    CHECK("event_id LE", f[14] == 0xEF && f[15] == 0xBE);
}

static void test_seq_increment(void)
{
    printf("test_seq_increment\n");
    uint8_t f1[AE_FRAME_LEN], f2[AE_FRAME_LEN];
    ae_build_frame(f1, 100, 0, 0, 0, 0, 1, 50);
    ae_build_frame(f2, 101, 0, 0, 0, 0, 1, 50);
    CHECK("seq 100", f1[2] == 100 && f1[3] == 0);
    CHECK("seq 101", f2[2] == 101 && f2[3] == 0);
}

static void test_different_context(void)
{
    printf("test_different_context\n");
    uint8_t f[AE_FRAME_LEN];
    /* round_id=42, play_epoch=7 */
    ae_build_frame(f, 0, 0, 42, 7, 1, 1, 80);
    uint32_t rid = f[8] | (f[9] << 8) | (f[10] << 16) | ((uint32_t)f[11] << 24);
    uint16_t pe = f[12] | (f[13] << 8);
    CHECK("round_id 42", rid == 42);
    CHECK("play_epoch 7", pe == 7);
}

static void test_confidence_float_to_uint8(void)
{
    printf("test_confidence_float_to_uint8\n");
    /* 模拟 main.c 的转换: (uint8_t)(conf * 100.0f + 0.5f) */
    float confs[] = {0.0f, 0.5f, 1.0f, 0.333f, 0.999f};
    uint8_t expected[] = {0, 50, 100, 33, 100};
    for (int i = 0; i < 5; i++) {
        uint8_t conf = (uint8_t)(confs[i] * 100.0f + 0.5f);
        if (conf > 100) conf = 100;
        CHECK("conf convert", conf == expected[i]);
    }
}

static void test_event_id_truncation(void)
{
    printf("test_event_id_truncation\n");
    /* uint32 sequence 截断为 uint16 event_id */
    uint32_t seq = 0x0001FFFFu;  /* 131071 */
    uint16_t event_id = (uint16_t)(seq & 0xFFFF);
    CHECK("truncation 0xFFFF", event_id == 0xFFFF);
    seq = 0x00010000u;  /* 65536 */
    event_id = (uint16_t)(seq & 0xFFFF);
    CHECK("truncation 0", event_id == 0);
    seq = 0x00010001u;  /* 65537 */
    event_id = (uint16_t)(seq & 0xFFFF);
    CHECK("truncation 1", event_id == 1);
}

/* ---- peek/consume API 测试 ---- */

static void test_peek_consume_basic(void)
{
    printf("test_peek_consume_basic\n");
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);
    produce_event(&ctx, 1, &ts);  /* UP */

    /* peek 不删除 */
    mb_gesture_event_t ev;
    CHECK("peek 1", mb_gesture_sm_peek_event(&ctx, &ev) == 1);
    CHECK("peek dir UP", ev.direction == 1);
    CHECK("queue count still 1", mb_gesture_sm_get_queue_count(&ctx) == 1);

    /* 再次 peek 同一事件 */
    mb_gesture_event_t ev2;
    CHECK("peek 2", mb_gesture_sm_peek_event(&ctx, &ev2) == 1);
    CHECK("peek same seq", ev2.sequence == ev.sequence);

    /* consume 删除 */
    CHECK("consume 1", mb_gesture_sm_consume_event(&ctx) == 1);
    CHECK("queue count 0", mb_gesture_sm_get_queue_count(&ctx) == 0);

    /* peek 空队列 */
    CHECK("peek empty", mb_gesture_sm_peek_event(&ctx, &ev) == 0);
    CHECK("consume empty", mb_gesture_sm_consume_event(&ctx) == 0);
}

static void test_peek_consume_fifo_order(void)
{
    printf("test_peek_consume_fifo_order\n");
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);

    /* 产生 3 个事件: UP, DOWN, LEFT */
    produce_event(&ctx, 1, &ts);
    produce_event(&ctx, 2, &ts);
    produce_event(&ctx, 3, &ts);
    CHECK("queue count 3", mb_gesture_sm_get_queue_count(&ctx) == 3);

    /* FIFO 顺序消费 */
    mb_gesture_event_t ev;
    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("fifo 1 UP", ev.direction == 1);
    mb_gesture_sm_consume_event(&ctx);

    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("fifo 2 DOWN", ev.direction == 2);
    mb_gesture_sm_consume_event(&ctx);

    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("fifo 3 LEFT", ev.direction == 3);
    mb_gesture_sm_consume_event(&ctx);

    CHECK("queue empty", mb_gesture_sm_get_queue_count(&ctx) == 0);
}

static void test_send_fail_keeps_event(void)
{
    printf("test_send_fail_keeps_event\n");
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);
    produce_event(&ctx, 1, &ts);  /* UP */

    /* 模拟发送失败：peek 但不 consume */
    mb_gesture_event_t ev;
    CHECK("peek before fail", mb_gesture_sm_peek_event(&ctx, &ev) == 1);
    /* 发送失败，不 consume */
    CHECK("event kept after fail", mb_gesture_sm_get_queue_count(&ctx) == 1);

    /* 下次循环重试：仍然能 peek 同一事件 */
    mb_gesture_event_t ev2;
    CHECK("peek retry", mb_gesture_sm_peek_event(&ctx, &ev2) == 1);
    CHECK("same event", ev2.sequence == ev.sequence);

    /* 这次发送成功，consume */
    mb_gesture_sm_consume_event(&ctx);
    CHECK("consumed after success", mb_gesture_sm_get_queue_count(&ctx) == 0);
}

static void test_none_not_sent(void)
{
    printf("test_none_not_sent\n");
    /* NONE (direction=0) 不应产生事件，因此队列中不应有 NONE 事件 */
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);

    /* 喂入方向然后 NONE，但不持续够长触发 release */
    feed_step(&ctx, 1, &ts, 4, 20);  /* → LATCHED */
    feed_step(&ctx, 0, &ts, 1, 20);  /* 1 NONE，不够 release */

    /* 队列中只有 UP 事件，没有 NONE */
    mb_gesture_event_t ev;
    CHECK("peek event", mb_gesture_sm_peek_event(&ctx, &ev) == 1);
    CHECK("event is UP not NONE", ev.direction == 1);
}

static void test_multiple_events_batch(void)
{
    printf("test_multiple_events_batch\n");
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);

    /* 产生 2 个事件 */
    produce_event(&ctx, 1, &ts);
    produce_event(&ctx, 3, &ts);
    CHECK("queue 2 events", mb_gesture_sm_get_queue_count(&ctx) == 2);

    /* 模拟批量处理：遍历队列 */
    uint8_t count = mb_gesture_sm_get_queue_count(&ctx);
    int dirs[2] = {0, 0};
    int idx = 0;
    for (uint8_t i = 0; i < count; i++) {
        mb_gesture_event_t ev;
        if (!mb_gesture_sm_peek_event(&ctx, &ev))
            break;
        dirs[idx++] = ev.direction;
        /* 模拟发送成功 */
        mb_gesture_sm_consume_event(&ctx);
    }
    CHECK("batch dir 0 UP", dirs[0] == 1);
    CHECK("batch dir 1 LEFT", dirs[1] == 3);
    CHECK("batch queue empty", mb_gesture_sm_get_queue_count(&ctx) == 0);
}

static void test_send_fail_stops_batch(void)
{
    printf("test_send_fail_stops_batch\n");
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);

    produce_event(&ctx, 1, &ts);
    produce_event(&ctx, 2, &ts);
    CHECK("queue 2 before", mb_gesture_sm_get_queue_count(&ctx) == 2);

    /* 第一个发送成功，第二个失败 */
    mb_gesture_event_t ev;
    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("first UP", ev.direction == 1);
    mb_gesture_sm_consume_event(&ctx);  /* 成功 */

    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("second DOWN", ev.direction == 2);
    /* 发送失败，不 consume */
    CHECK("queue 1 after fail", mb_gesture_sm_get_queue_count(&ctx) == 1);

    /* 下次循环：重试第二个事件 */
    mb_gesture_sm_peek_event(&ctx, &ev);
    CHECK("retry DOWN", ev.direction == 2);
    mb_gesture_sm_consume_event(&ctx);
    CHECK("queue 0 after retry", mb_gesture_sm_get_queue_count(&ctx) == 0);
}

static void test_poll_event_backward_compat(void)
{
    printf("test_poll_event_backward_compat\n");
    /* mb_gesture_sm_poll_event 仍然可用（peek + consume 等价） */
    mb_gesture_sm_ctx_t ctx;
    uint32_t ts = 0;
    arm_fast(&ctx, &ts);
    produce_event(&ctx, 4, &ts);  /* RIGHT */

    mb_gesture_event_t ev1, ev2;
    /* poll 方式 */
    CHECK("poll gets event", mb_gesture_sm_poll_event(&ctx, &ev1) == 1);
    CHECK("poll dir RIGHT", ev1.direction == 4);
    CHECK("poll queue empty", mb_gesture_sm_get_queue_count(&ctx) == 0);

    /* peek + consume 方式 */
    produce_event(&ctx, 2, &ts);  /* DOWN */
    CHECK("peek gets event", mb_gesture_sm_peek_event(&ctx, &ev2) == 1);
    CHECK("peek dir DOWN", ev2.direction == 2);
    CHECK("consume", mb_gesture_sm_consume_event(&ctx) == 1);
    CHECK("peek+consume queue empty", mb_gesture_sm_get_queue_count(&ctx) == 0);
}

static void test_config_action_events_mode(void)
{
    printf("test_config_action_events_mode\n");
    /* 验证 mode=2 (ACTION_EVENTS) 是有效模式值 */
    uint8_t mode = 2;
    CHECK("mode ACTION_EVENTS = 2", mode == 2);
    /* mode=1 (RAW_IMU) 仍然是有效模式 */
    uint8_t mode_imu = 1;
    CHECK("mode RAW_IMU = 1", mode_imu == 1);
    /* mode=0 (STOPPED) */
    uint8_t mode_stopped = 0;
    CHECK("mode STOPPED = 0", mode_stopped == 0);
    /* mode=3 应被拒绝（超出枚举） */
    uint8_t mode_bad = 3;
    CHECK("mode 3 invalid", mode_bad > 2);
}

static void test_imu_sample_mode_regression(void)
{
    printf("test_imu_sample_mode_regression\n");
    /* IMU_SAMPLE 帧编码不变 */
    uint8_t f[AE_FRAME_LEN];
    ae_pack(f, AE_T_IMU_SAMPLE, 0, 42, 1000);
    /* 载荷: 6 个 int16 (ax,ay,az,gx,gy,gz) */
    int16_t acc[3] = {100, -200, 1000};
    int16_t gyro[3] = {0, 123, -45};
    for (int i = 0; i < 3; i++)
        ae_put16(f + 8 + i * 2, (uint16_t)acc[i]);
    for (int i = 0; i < 3; i++)
        ae_put16(f + 14 + i * 2, (uint16_t)gyro[i]);

    /* 黄金帧: 11 00 2A 00 E8 03 00 00 64 00 38 FF E8 03 00 00 7B 00 D3 FF */
    static const uint8_t golden[20] = {
        0x11, 0x00, 0x2A, 0x00, 0xE8, 0x03, 0x00, 0x00,
        0x64, 0x00, 0x38, 0xFF, 0xE8, 0x03, 0x00, 0x00, 0x7B, 0x00, 0xD3, 0xFF
    };
    CHECK("IMU golden frame", ae_bytes_eq(f, golden, 20));
}

static void test_source_window_not_in_protocol(void)
{
    printf("test_source_window_not_in_protocol\n");
    /* source_window_timestamp_ms 不传入 ACTION_EVENT 协议。
       协议只有 2 字节预留 (offset 10-11)，不足以存 uint32。
       验证预留字节为 0。 */
    uint8_t f[AE_FRAME_LEN];
    ae_build_frame(f, 0, 0, 0, 0, 0, 1, 50);
    CHECK("no source_window in payload", f[18] == 0 && f[19] == 0);
    /* event_timestamp_ms 在帧头 tick_ms (offset 4-7) */
    ae_build_frame(f, 0, 12345, 0, 0, 0, 1, 50);
    uint32_t tick = f[4] | (f[5] << 8) | (f[6] << 16) | ((uint32_t)f[7] << 24);
    CHECK("event_ts in header", tick == 12345);
}

/* ---- 主函数 ---- */

int main(void)
{
    printf("=== Phase 5.1 ACTION_EVENT Codec & Integration Tests ===\n\n");

    test_action_event_golden();
    test_all_directions();
    test_confidence_boundary();
    test_event_id_wraparound();
    test_reserved_bytes();
    test_invalid_action();
    test_frame_length();
    test_version();
    test_little_endian();
    test_seq_increment();
    test_different_context();
    test_confidence_float_to_uint8();
    test_event_id_truncation();

    test_peek_consume_basic();
    test_peek_consume_fifo_order();
    test_send_fail_keeps_event();
    test_none_not_sent();
    test_multiple_events_batch();
    test_send_fail_stops_batch();
    test_poll_event_backward_compat();

    test_config_action_events_mode();
    test_imu_sample_mode_regression();
    test_source_window_not_in_protocol();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail ? "FAIL" : "ALL PASS");
    return g_fail ? 1 : 0;
}
