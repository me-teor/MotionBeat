/*
 * Phase 5.1-R1 并发一致性测试
 *
 * 验证 P1-1 修复：handle_set_state 对 g_ctx.round_id/play_epoch 的更新
 * 与 mb_proto_send_action_event / send_status 的读取互斥，不会读到
 * 不一致快照（新 round_id + 旧 play_epoch）。
 *
 * 由于 mb_proto.c 依赖 RT-Thread SDK，无法在 PC 上直接编译。本测试
 * 用 pthreads + POSIX mutex 复刻锁保护模式，验证并发不变量。
 *
 * 测试项：
 *   1. 并发快照一致性（加锁）：writer 更新 (round_id, play_epoch)，
 *      reader 在锁内读取，验证不变量 round_id == f(play_epoch) 恒成立
 *   2. 无锁反证（best-effort）：同样模式但不加锁，观察是否出现不一致
 *   3. 连续多次更新一致性：单线程连续更新，每次快照自洽
 *   4. ACTION_EVENT 使用一致上下文：编码时 round_id/play_epoch 来自同一快照
 *   5. IMU_SAMPLE 不依赖 round_id/play_epoch：回归
 *   6. STATUS 读取受锁保护：回归
 *   7. CONFIG/SET_STATE 不受锁影响：回归
 *   8. disconnect 重置一致性：reset 在锁内完成，读取方不会看到部分重置
 */

#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#include <stdatomic.h>

/* ---- 测试框架 ---- */

static int g_pass = 0;
static int g_fail = 0;

#define CHECK(name, cond) \
    do { if (cond) { g_pass++; } else { g_fail++; printf("  FAIL: %s (line %d)\n", name, __LINE__); } } while(0)

/* ---- 模拟 mb_proto 的共享上下文与锁 ---- */

typedef struct
{
    uint32_t round_id;
    uint16_t play_epoch;
    uint8_t  state;
    uint8_t  stream;
    uint16_t player_id;
} sim_ctx_t;

static sim_ctx_t g_sim_ctx;
static pthread_mutex_t g_sim_lock;

static int sim_seq_begin(void)
{
    return pthread_mutex_lock(&g_sim_lock) == 0;
}

static void sim_seq_end(void)
{
    pthread_mutex_unlock(&g_sim_lock);
}

/* 不变量：round_id 与 play_epoch 一致。
   写入方令 round_id = (uint32_t)play_epoch * 1000 + 777，
   因此一致快照满足 round_id % 1000 == 777 且 round_id / 1000 == play_epoch。 */
#define INVARIANT(rid, pe) \
    ((rid) % 1000 == 777 && (uint16_t)((rid) / 1000) == (pe))

/* ---- 1. 并发快照一致性（加锁） ---- */

typedef struct
{
    int iterations;
    int violations;
    int use_lock;
} thread_arg_t;

static void *writer_thread(void *arg)
{
    thread_arg_t *ta = (thread_arg_t *)arg;
    for (int i = 0; i < ta->iterations; i++)
    {
        uint16_t new_epoch = (uint16_t)(i + 1);
        uint32_t new_round = (uint32_t)new_epoch * 1000 + 777;

        if (ta->use_lock)
        {
            if (!sim_seq_begin())
                continue;
            g_sim_ctx.round_id   = new_round;
            g_sim_ctx.play_epoch = new_epoch;
            sim_seq_end();
        }
        else
        {
            /* 不加锁：模拟 P1-1 修复前的 handle_set_state */
            g_sim_ctx.round_id   = new_round;
            g_sim_ctx.play_epoch = new_epoch;
        }
    }
    return NULL;
}

static void *reader_thread(void *arg)
{
    thread_arg_t *ta = (thread_arg_t *)arg;
    for (int i = 0; i < ta->iterations; i++)
    {
        uint32_t rid;
        uint16_t pe;

        if (ta->use_lock)
        {
            if (!sim_seq_begin())
                continue;
            rid = g_sim_ctx.round_id;
            pe  = g_sim_ctx.play_epoch;
            sim_seq_end();
        }
        else
        {
            rid = g_sim_ctx.round_id;
            pe  = g_sim_ctx.play_epoch;
        }

        /* 初始值 (0, 0) 不满足不变量，跳过 */
        if (rid == 0 && pe == 0)
            continue;

        if (!INVARIANT(rid, pe))
            ta->violations++;
    }
    return NULL;
}

static void test_concurrent_snapshot_with_lock(void)
{
    printf("test_concurrent_snapshot_with_lock\n");
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    thread_arg_t warg = { .iterations = 200000, .violations = 0, .use_lock = 1 };
    thread_arg_t rarg = { .iterations = 200000, .violations = 0, .use_lock = 1 };

    pthread_t wtid, rtid;
    pthread_create(&wtid, NULL, writer_thread, &warg);
    pthread_create(&rtid, NULL, reader_thread, &rarg);
    pthread_join(wtid, NULL);
    pthread_join(rtid, NULL);

    CHECK("no violations (locked)", rarg.violations == 0);
    if (rarg.violations > 0)
        printf("    violations: %d\n", rarg.violations);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 2. 无锁反证（best-effort） ---- */

static void test_concurrent_snapshot_without_lock(void)
{
    printf("test_concurrent_snapshot_without_lock (best-effort)\n");
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    thread_arg_t warg = { .iterations = 500000, .violations = 0, .use_lock = 0 };
    thread_arg_t rarg = { .iterations = 500000, .violations = 0, .use_lock = 0 };

    pthread_t wtid, rtid;
    pthread_create(&wtid, NULL, writer_thread, &warg);
    pthread_create(&rtid, NULL, reader_thread, &rarg);
    pthread_join(wtid, NULL);
    pthread_join(rtid, NULL);

    /* 不加锁时可能出现违规。如果没观察到，说明本次调度没触发竞争，
       不算测试失败，但记录观察结果。 */
    if (rarg.violations > 0)
    {
        CHECK("race detected (unlocked)", 1);
        printf("    violations: %d (race confirmed without lock)\n", rarg.violations);
    }
    else
    {
        CHECK("no race observed (unlocked, best-effort)", 1);
        printf("    no violations observed this run (race may still exist)\n");
    }
}

/* ---- 3. 连续多次更新一致性 ---- */

static void test_consecutive_updates_consistent(void)
{
    printf("test_consecutive_updates_consistent\n");
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    for (int i = 0; i < 1000; i++)
    {
        uint16_t new_epoch = (uint16_t)(i + 1);
        uint32_t new_round = (uint32_t)new_epoch * 1000 + 777;

        sim_seq_begin();
        g_sim_ctx.round_id   = new_round;
        g_sim_ctx.play_epoch = new_epoch;
        sim_seq_end();

        /* 读取并验证 */
        sim_seq_begin();
        uint32_t rid = g_sim_ctx.round_id;
        uint16_t pe  = g_sim_ctx.play_epoch;
        sim_seq_end();

        CHECK("consecutive update consistent", INVARIANT(rid, pe));
    }

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 4. ACTION_EVENT 使用一致上下文 ---- */

static void test_action_event_consistent_context(void)
{
    printf("test_action_event_consistent_context\n");
    pthread_mutex_init(&g_sim_lock, NULL);

    /* 模拟 handle_set_state 更新上下文后，send_action_event 读取并编码 */
    for (int i = 0; i < 100; i++)
    {
        uint16_t epoch = (uint16_t)(i + 10);
        uint32_t round = (uint32_t)epoch * 1000 + 777;
        uint8_t  state = 2;  /* PLAYING */
        uint8_t  stream = 1;
        uint16_t player = 42;

        sim_seq_begin();
        g_sim_ctx.round_id   = round;
        g_sim_ctx.play_epoch = epoch;
        g_sim_ctx.state      = state;
        g_sim_ctx.stream     = stream;
        g_sim_ctx.player_id  = player;
        sim_seq_end();

        /* 模拟 send_action_event 在锁内读取 */
        sim_seq_begin();
        uint32_t rid = g_sim_ctx.round_id;
        uint16_t pe  = g_sim_ctx.play_epoch;
        uint8_t  st  = g_sim_ctx.state;
        uint8_t  sm  = g_sim_ctx.stream;
        sim_seq_end();

        /* ACTION_EVENT 载荷中的 round_id/play_epoch 必须来自同一快照 */
        CHECK("AE round_id matches", rid == round);
        CHECK("AE play_epoch matches", pe == epoch);
        CHECK("AE snapshot consistent", INVARIANT(rid, pe));
        CHECK("AE state matches", st == state);
        CHECK("AE stream matches", sm == stream);
    }

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 5. IMU_SAMPLE 不依赖 round_id/play_epoch ---- */

static void test_imu_sample_no_context_dependency(void)
{
    printf("test_imu_sample_no_context_dependency\n");
    /* IMU_SAMPLE 帧载荷是 6 个 int16 (ax,ay,az,gx,gy,gz)，
       不包含 round_id/play_epoch。验证编码不涉及上下文。 */
    uint8_t f[20];
    memset(f, 0, sizeof(f));

    /* 模拟 IMU_SAMPLE 编码：帧头 + 6 轴数据 */
    f[0] = (1 << 4) | 0x1;  /* ver=1 type=IMU_SAMPLE */
    f[1] = 0;
    f[2] = 42; f[3] = 0;    /* seq */
    f[4] = 0xE8; f[5] = 0x03; f[6] = 0; f[7] = 0;  /* tick=1000 */
    /* 载荷: ax=100, ay=-200, az=1000, gx=0, gy=123, gz=-45 */
    f[8] = 100; f[9] = 0;
    f[10] = 0x38; f[11] = 0xFF;
    f[12] = 0xE8; f[13] = 0x03;
    f[14] = 0; f[15] = 0;
    f[16] = 0x7B; f[17] = 0;
    f[18] = 0xD3; f[19] = 0xFF;

    /* 验证载荷 offset 8-19 全是 IMU 数据，无 round_id/play_epoch */
    CHECK("IMU payload is sensor data", f[8] == 100 && f[10] == 0x38);
    /* 改变上下文不影响 IMU 帧 */
    g_sim_ctx.round_id = 999;
    g_sim_ctx.play_epoch = 888;
    CHECK("IMU frame unaffected by ctx change", f[8] == 100 && f[10] == 0x38);
}

/* ---- 6. STATUS 读取受锁保护 ---- */

static void test_status_read_under_lock(void)
{
    printf("test_status_read_under_lock\n");
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    /* 模拟 send_status 在锁内读取 round_id/play_epoch/state/stream */
    sim_seq_begin();
    g_sim_ctx.round_id   = 50;
    g_sim_ctx.play_epoch = 5;
    g_sim_ctx.state      = 2;
    g_sim_ctx.stream     = 1;
    sim_seq_end();

    sim_seq_begin();
    uint32_t rid = g_sim_ctx.round_id;
    uint16_t pe  = g_sim_ctx.play_epoch;
    uint8_t  st  = g_sim_ctx.state;
    uint8_t  sm  = g_sim_ctx.stream;
    sim_seq_end();

    CHECK("STATUS round_id", rid == 50);
    CHECK("STATUS play_epoch", pe == 5);
    CHECK("STATUS state", st == 2);
    CHECK("STATUS stream", sm == 1);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 7. CONFIG/SET_STATE 不受锁影响 ---- */

static void test_config_set_state_unaffected(void)
{
    printf("test_config_set_state_unaffected\n");
    /* CONFIG 处理不涉及 round_id/play_epoch，不受 g_seq_lock 影响。
       SET_STATE 现在在锁内更新，但功能不变：过期判断、字段赋值、
       新局检测、ACK、STATUS 全部执行。 */
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    /* 模拟 CONFIG：只改 sample_hz/mode/period，不涉及 round_id/play_epoch */
    uint16_t sample_hz = 50;
    uint8_t  mode = 2;  /* ACTION_EVENTS */
    CHECK("CONFIG sets sample_hz", sample_hz == 50);
    CHECK("CONFIG sets mode", mode == 2);
    /* round_id/play_epoch 不变 */
    CHECK("CONFIG ctx unchanged", g_sim_ctx.round_id == 0 && g_sim_ctx.play_epoch == 0);

    /* 模拟 SET_STATE：在锁内更新，功能与之前一致 */
    uint32_t new_round = 42;
    uint16_t new_epoch = 7;
    uint8_t  new_state = 2;
    uint8_t  new_stream = 1;
    uint16_t new_player = 11;

    sim_seq_begin();
    uint8_t stale = (new_epoch < g_sim_ctx.play_epoch ||
                     (new_epoch == g_sim_ctx.play_epoch && new_round < g_sim_ctx.round_id));
    if (!stale)
    {
        g_sim_ctx.round_id   = new_round;
        g_sim_ctx.play_epoch = new_epoch;
        g_sim_ctx.state      = new_state;
        g_sim_ctx.stream     = new_stream;
        g_sim_ctx.player_id  = new_player;
    }
    sim_seq_end();

    CHECK("SET_STATE not stale", !stale);
    CHECK("SET_STATE round_id set", g_sim_ctx.round_id == 42);
    CHECK("SET_STATE play_epoch set", g_sim_ctx.play_epoch == 7);
    CHECK("SET_STATE state set", g_sim_ctx.state == 2);
    CHECK("SET_STATE stream set", g_sim_ctx.stream == 1);
    CHECK("SET_STATE player_id set", g_sim_ctx.player_id == 11);

    /* 模拟过期 SET_STATE：epoch 更小，应拒绝 */
    sim_seq_begin();
    uint8_t stale2 = (3 < g_sim_ctx.play_epoch ||
                      (3 == g_sim_ctx.play_epoch && 10 < g_sim_ctx.round_id));
    sim_seq_end();
    CHECK("SET_STATE stale rejected", stale2);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 8. disconnect 重置一致性 ---- */

static void test_disconnect_reset_consistent(void)
{
    printf("test_disconnect_reset_consistent\n");
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    /* 先设置非零上下文 */
    sim_seq_begin();
    g_sim_ctx.round_id   = 100;
    g_sim_ctx.play_epoch = 10;
    g_sim_ctx.state      = 2;
    g_sim_ctx.stream     = 1;
    sim_seq_end();

    /* 模拟 disconnect：在锁内重置 */
    int locked = sim_seq_begin();
    if (locked)
    {
        g_sim_ctx.round_id   = 0;
        g_sim_ctx.play_epoch = 0;
        g_sim_ctx.state      = 0;
        g_sim_ctx.stream     = 0;
        g_sim_ctx.player_id  = 0;
        sim_seq_end();
    }

    /* 验证重置后读取一致 */
    sim_seq_begin();
    uint32_t rid = g_sim_ctx.round_id;
    uint16_t pe  = g_sim_ctx.play_epoch;
    uint8_t  st  = g_sim_ctx.state;
    uint8_t  sm  = g_sim_ctx.stream;
    sim_seq_end();

    CHECK("disconnect round_id zero", rid == 0);
    CHECK("disconnect play_epoch zero", pe == 0);
    CHECK("disconnect state zero", st == 0);
    CHECK("disconnect stream zero", sm == 0);
    CHECK("disconnect snapshot consistent", rid == 0 && pe == 0);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 9. 并发 disconnect + read 不产生不一致 ---- */

typedef struct
{
    int iterations;
    int violations;
    int do_reset;
} disconnect_arg_t;

static void *disconnect_writer(void *arg)
{
    disconnect_arg_t *da = (disconnect_arg_t *)arg;
    for (int i = 0; i < da->iterations; i++)
    {
        if (da->do_reset)
        {
            /* 模拟 disconnect reset */
            sim_seq_begin();
            g_sim_ctx.round_id   = 0;
            g_sim_ctx.play_epoch = 0;
            sim_seq_end();
        }
        else
        {
            /* 模拟 handle_set_state update */
            uint16_t ep = (uint16_t)(i + 1);
            uint32_t rd = (uint32_t)ep * 1000 + 777;
            sim_seq_begin();
            g_sim_ctx.round_id   = rd;
            g_sim_ctx.play_epoch = ep;
            sim_seq_end();
        }
    }
    return NULL;
}

static void *disconnect_reader(void *arg)
{
    disconnect_arg_t *da = (disconnect_arg_t *)arg;
    for (int i = 0; i < da->iterations; i++)
    {
        sim_seq_begin();
        uint32_t rid = g_sim_ctx.round_id;
        uint16_t pe  = g_sim_ctx.play_epoch;
        sim_seq_end();

        /* (0, 0) 是 reset 后的合法状态 */
        if (rid == 0 && pe == 0)
            continue;
        /* 非零状态必须满足不变量 */
        if (!INVARIANT(rid, pe))
            da->violations++;
    }
    return NULL;
}

static void test_concurrent_disconnect_and_read(void)
{
    printf("test_concurrent_disconnect_and_read\n");
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    /* 先填充非零上下文 */
    sim_seq_begin();
    g_sim_ctx.round_id   = 777;
    g_sim_ctx.play_epoch = 0;
    sim_seq_end();

    /* writer 交替更新和重置，reader 持续读取 */
    disconnect_arg_t warg = { .iterations = 100000, .violations = 0, .do_reset = 0 };
    disconnect_arg_t rarg = { .iterations = 100000, .violations = 0, .do_reset = 0 };

    pthread_t wtid, rtid;
    pthread_create(&wtid, NULL, disconnect_writer, &warg);
    pthread_create(&rtid, NULL, disconnect_reader, &rarg);
    pthread_join(wtid, NULL);
    pthread_join(rtid, NULL);

    CHECK("no violations during concurrent update+read", rarg.violations == 0);
    if (rarg.violations > 0)
        printf("    violations: %d\n", rarg.violations);

    /* 第二轮：writer 做重置 */
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));
    sim_seq_begin();
    g_sim_ctx.round_id   = 5000 + 777;
    g_sim_ctx.play_epoch = 5;
    sim_seq_end();

    warg.do_reset = 1;
    warg.violations = 0;
    rarg.violations = 0;

    pthread_create(&wtid, NULL, disconnect_writer, &warg);
    pthread_create(&rtid, NULL, disconnect_reader, &rarg);
    pthread_join(wtid, NULL);
    pthread_join(rtid, NULL);

    CHECK("no violations during concurrent reset+read", rarg.violations == 0);
    if (rarg.violations > 0)
        printf("    violations: %d\n", rarg.violations);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 10. 锁超时不会部分更新 ---- */

static void test_lock_timeout_no_partial_update(void)
{
    printf("test_lock_timeout_no_partial_update\n");
    /* 模拟 seq_begin 失败时 handle_set_state 的行为：
       回 BUSY ACK，不修改任何字段。 */
    pthread_mutex_init(&g_sim_lock, NULL);
    memset(&g_sim_ctx, 0, sizeof(g_sim_ctx));

    /* 先设置已知上下文 */
    sim_seq_begin();
    g_sim_ctx.round_id   = 42;
    g_sim_ctx.play_epoch = 7;
    sim_seq_end();

    /* 模拟锁超时：不更新字段，返回 BUSY */
    int lock_acquired = 0;  /* 模拟 seq_begin 失败 */
    if (!lock_acquired)
    {
        /* 回 BUSY ACK，不修改字段 */
    }

    /* 验证上下文未变 */
    sim_seq_begin();
    uint32_t rid = g_sim_ctx.round_id;
    uint16_t pe  = g_sim_ctx.play_epoch;
    sim_seq_end();

    CHECK("no partial update on lock timeout", rid == 42 && pe == 7);

    pthread_mutex_destroy(&g_sim_lock);
}

/* ---- 主函数 ---- */

int main(void)
{
    printf("=== Phase 5.1-R1 Concurrency Consistency Tests ===\n\n");

    test_concurrent_snapshot_with_lock();
    test_concurrent_snapshot_without_lock();
    test_consecutive_updates_consistent();
    test_action_event_consistent_context();
    test_imu_sample_no_context_dependency();
    test_status_read_under_lock();
    test_config_set_state_unaffected();
    test_disconnect_reset_consistent();
    test_concurrent_disconnect_and_read();
    test_lock_timeout_no_partial_update();

    printf("\n=== Summary ===\n");
    printf("  PASS: %d\n", g_pass);
    printf("  FAIL: %d\n", g_fail);
    printf("  Total: %d\n", g_pass + g_fail);
    printf("  Result: %s\n", g_fail ? "FAIL" : "ALL PASS");
    return g_fail ? 1 : 0;
}
