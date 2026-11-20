/*
 * MotionBeat 协议编解码与业务时序（B 侧实现）
 *
 * 规范：pc-bridge/docs/protocol_v1.md
 *   - 帧固定 20 字节，小端，头 8 字节 + 载荷 12 字节，无长度字段无 CRC
 *   - ver_type 高 4 位版本(=1)、低 4 位类型
 *   - flags bit0 = ACK_REQUIRED，其余位必须为 0
 *   - 全部上行帧共用一个发送序号；IMU 与 STATUS 不补发
 *   - 板端缓存最近 64 个已执行请求的 ACK，重复请求只回原 ACK，重建连接时清空
 *
 * 线程模型：协议栈回调里只做「记 t2 + 入队」，所有编码与发送在 mbproto 线程，
 * 避免在蓝牙任务里做业务（SDK 例程同样要求 "should not call in original ble task"）。
 */

#include <rtthread.h>
#include <string.h>

#include "bf0_ble_gap.h"
#include "bf0_ble_common.h"
#include "bf0_sibles_nvds.h"

#include "mb_ble.h"
#include "mb_proto.h"
#include "mb_fx.h"

#define MB_LOG(...) rt_kprintf("[MB-PROTO] " __VA_ARGS__)

/* 采样率可配置范围。上限受两次 I2C 事务 + 串口打印 + Notify 的实测预算限制，
   超过这个数周期会抖动，宁可拒绝也不假装能做到。 */
#define MB_SAMPLE_HZ_MIN    10
#define MB_SAMPLE_HZ_MAX    200
#define MB_SAMPLE_HZ_DEFAULT 50

/* 去重缓存深度，规范定为 64 */
#define MB_DEDUP_SLOTS      64

/* CONFIG.range_profile 的枚举 D/C 还没定义。
   0 = 收到非 0 一律回 UNSUPPORTED，不假装配置生效（默认，诚实优先）
   1 = 收到非 0 也接受，但硬件量程不动，只记录
   打开 1 只是为了联调不被卡住，量程决策权仍在 C，见 adr/0003。 */
#ifndef MB_CFG_IGNORE_RANGE_PROFILE
#define MB_CFG_IGNORE_RANGE_PROFILE 0
#endif

#define MB_RXQ_DEPTH        8
#define MB_WORKER_STACK     2048
#define MB_WORKER_PRIO      10
#define MB_STATUS_PERIOD_MS 1000
#define MB_POLL_MS          100

/* 启动计数器在 BLE KVDB 里的键名。协议栈自己用 SIF_STACK / SIF_APP / SIF_CM
   这些键，不冲突。 */
#define MB_NVDS_KEY_BOOT    "MB_BOOT_CNT"

/* ------------------------------------------------------------------ */
/* 会话状态                                                            */
/* ------------------------------------------------------------------ */

typedef struct
{
    rt_uint16_t sample_hz;
    rt_uint16_t period_ms;
    rt_uint8_t  mode;
    rt_uint8_t  range_profile;

    rt_uint32_t round_id;
    rt_uint16_t play_epoch;
    rt_uint8_t  state;
    rt_uint8_t  stream;
    rt_uint16_t player_id;
    rt_uint16_t error;

    rt_uint16_t tx_seq;          /* 全部上行帧共用 */
    rt_uint32_t last_status_ms;

    rt_uint32_t cnt_imu, cnt_status, cnt_ack, cnt_sync, cnt_feedback;
    rt_uint32_t cnt_dup, cnt_reject, cnt_drop, cnt_busy;
    rt_uint32_t cnt_action_try, cnt_action_ok, cnt_action_fail;
    rt_uint32_t cnt_action_no_link, cnt_action_bad_dir, cnt_action_no_ctx;
} mb_ctx_t;

static mb_ctx_t g_ctx;

typedef struct
{
    rt_uint8_t  used;
    rt_uint16_t req_seq;
    rt_uint8_t  ack[MB_PROTO_FRAME_LEN];
} mb_dedup_t;

static mb_dedup_t g_dedup[MB_DEDUP_SLOTS];
static rt_uint8_t g_dedup_next;

static rt_uint8_t g_device_id[8];
static rt_uint8_t g_device_id_ok;
static rt_uint32_t g_boot_id;

static rt_mq_t g_rxq;

typedef struct
{
    rt_uint8_t  frame[MB_PROTO_FRAME_LEN];
    rt_uint32_t t2_ms;
} mb_rx_item_t;

/* ------------------------------------------------------------------ */
/* 小工具                                                              */
/* ------------------------------------------------------------------ */

static void put16(rt_uint8_t *p, rt_uint16_t v) { p[0] = v & 0xFF; p[1] = v >> 8; }
static void put32(rt_uint8_t *p, rt_uint32_t v)
{
    p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; p[2] = (v >> 16) & 0xFF; p[3] = v >> 24;
}
static rt_uint16_t get16(const rt_uint8_t *p) { return (rt_uint16_t)(p[0] | (p[1] << 8)); }
static rt_uint32_t get32(const rt_uint8_t *p)
{
    return (rt_uint32_t)p[0] | ((rt_uint32_t)p[1] << 8) |
           ((rt_uint32_t)p[2] << 16) | ((rt_uint32_t)p[3] << 24);
}

rt_uint32_t mb_proto_now_ms(void)
{
    /* rt_tick_get() 是 32 位，先乘 1000 会在 tick > 4294967（约 71.6 分钟）
       处溢出回绕，让 BLE 帧头时钟跳回 0 并打断 PC 时间同步。
       先升到 64 位再折算；与 main.c:mb_now_ms() 保持同一实现。 */
    rt_tick_t tick = rt_tick_get();
    rt_uint32_t hz = RT_TICK_PER_SECOND;
    if (hz == 1000)
        return (rt_uint32_t)tick;
    return (rt_uint32_t)((rt_uint64_t)tick * 1000u / hz);
}

/* 填帧头并把载荷清零；seq 由调用方给，保证「发送时刻」才取号 */
static void pack(rt_uint8_t *f, rt_uint8_t type, rt_uint8_t flags,
                 rt_uint16_t seq, rt_uint32_t tick_ms)
{
    f[0] = (rt_uint8_t)((MB_PROTO_VERSION << 4) | (type & 0x0F));
    f[1] = flags;
    put16(f + 2, seq);
    put32(f + 4, tick_ms);
    memset(f + MB_PROTO_HDR_LEN, 0, MB_PROTO_PAYLOAD_LEN);
}

static int tx(rt_uint8_t *f)
{
    int r = mb_ble_send(f, MB_PROTO_FRAME_LEN);
    if (r == MB_BLE_ERR_BUSY)
        g_ctx.cnt_busy++;
    return r;
}

/* 取号与发送必须原子。
   实测踩到的问题：IMU_SAMPLE 在采样线程发、STATUS/ACK/SYNC_RESP 在工作线程发，
   共用一个 tx_seq。若"先取号、再排队发送"，两个线程可能让 seq 大的先上天线，
   PC 侧按到达顺序做缺口检测就会把乱序误判成"丢一帧 + 重复一帧"。
   所以从 g_ctx.tx_seq++ 到 tx() 返回之间必须持锁。
   锁序固定 g_seq_lock -> mb_ble 的 g_tx_lock，单向不成环。 */
#define MB_SEQ_LOCK_MS 50

static rt_mutex_t g_seq_lock;

static int seq_begin(void)
{
    if (!g_seq_lock)
        return 1;                 /* 自检在建锁之前跑，此时只有一个线程 */
    if (rt_mutex_take(g_seq_lock, rt_tick_from_millisecond(MB_SEQ_LOCK_MS)) == RT_EOK)
        return 1;
    g_ctx.cnt_busy++;             /* 拿不到锁就整帧不发，绝不发出一个跳号的帧 */
    return 0;
}

static void seq_end(void)
{
    if (g_seq_lock)
        rt_mutex_release(g_seq_lock);
}

/* ------------------------------------------------------------------ */
/* 上行帧                                                              */
/* ------------------------------------------------------------------ */

static void send_status(void)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (!mb_ble_subscribed())
        return;

    if (!seq_begin())
        return;

    pack(f, MB_T_STATUS, 0, g_ctx.tx_seq++, mb_proto_now_ms());
    put32(f + 8, g_ctx.round_id);
    put16(f + 12, g_ctx.play_epoch);
    f[14] = g_ctx.state;
    f[15] = g_ctx.stream;
    put16(f + 16, g_ctx.error);

    if (tx(f) == MB_BLE_OK)
    {
        g_ctx.cnt_status++;
        g_ctx.last_status_ms = mb_proto_now_ms();
    }
    seq_end();
}

/* result/detail 按规范填，ACK 自身绝不带 ACK_REQUIRED */
static void build_ack(rt_uint8_t *f, rt_uint16_t req_seq, rt_uint8_t result, rt_uint8_t detail)
{
    pack(f, MB_T_ACK, 0, g_ctx.tx_seq++, mb_proto_now_ms());
    put16(f + 8, req_seq);
    f[10] = result;
    f[11] = detail;
    put32(f + 12, g_ctx.round_id);
    put16(f + 16, g_ctx.play_epoch);
}

static void dedup_put(rt_uint16_t req_seq, const rt_uint8_t *ack)
{
    mb_dedup_t *slot = &g_dedup[g_dedup_next];
    g_dedup_next = (rt_uint8_t)((g_dedup_next + 1) % MB_DEDUP_SLOTS);
    slot->used = 1;
    slot->req_seq = req_seq;
    memcpy(slot->ack, ack, MB_PROTO_FRAME_LEN);
}

static const mb_dedup_t *dedup_find(rt_uint16_t req_seq)
{
    for (int i = 0; i < MB_DEDUP_SLOTS; i++)
        if (g_dedup[i].used && g_dedup[i].req_seq == req_seq)
            return &g_dedup[i];
    return RT_NULL;
}

/* 回 ACK；need_cache=1 时把这条 ACK 存进去重缓存 */
static void send_ack(rt_uint16_t req_seq, rt_uint8_t result, rt_uint8_t detail, int need_cache)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (!mb_ble_subscribed())
        return;

    if (!seq_begin())
        return;

    build_ack(f, req_seq, result, detail);
    if (tx(f) == MB_BLE_OK)
    {
        g_ctx.cnt_ack++;
        if (need_cache)
            dedup_put(req_seq, f);
    }
    seq_end();
}

int mb_proto_send_imu(rt_uint32_t tick_ms,
                      rt_int16_t ax_mg, rt_int16_t ay_mg, rt_int16_t az_mg,
                      rt_int16_t gx, rt_int16_t gy, rt_int16_t gz)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (!mb_proto_streaming())
        return MB_BLE_ERR_STATE;

    if (!seq_begin())
        return MB_BLE_ERR_BUSY;

    /* tick_ms 是采样时刻，不是这里的出队时刻 */
    pack(f, MB_T_IMU_SAMPLE, 0, g_ctx.tx_seq++, tick_ms);
    put16(f + 8,  (rt_uint16_t)ax_mg);
    put16(f + 10, (rt_uint16_t)ay_mg);
    put16(f + 12, (rt_uint16_t)az_mg);
    put16(f + 14, (rt_uint16_t)gx);
    put16(f + 16, (rt_uint16_t)gy);
    put16(f + 18, (rt_uint16_t)gz);

    if (tx(f) == MB_BLE_OK)
    {
        g_ctx.cnt_imu++;
        seq_end();
        return MB_BLE_OK;
    }
    seq_end();
    return MB_BLE_ERR_BUSY;
}

int mb_proto_send_action_event(rt_uint32_t event_timestamp_ms,
                               rt_uint16_t event_id,
                               rt_uint8_t action,
                               rt_uint8_t confidence)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (action < 1 || action > 4)
    {
        g_ctx.cnt_action_bad_dir++;
        return MB_BLE_ERR_PARAM;
    }
    if (confidence > 100)
        confidence = 100;

    if (!mb_proto_action_streaming())
    {
        g_ctx.cnt_action_no_link++;
        return MB_BLE_ERR_STATE;
    }

    g_ctx.cnt_action_try++;

    if (!seq_begin())
    {
        g_ctx.cnt_action_fail++;
        return MB_BLE_ERR_BUSY;
    }

    /* tick_ms 用事件发生时刻，不是出队时刻 */
    pack(f, MB_T_ACTION_EVENT, 0, g_ctx.tx_seq++, event_timestamp_ms);
    put32(f + 8, g_ctx.round_id);
    put16(f + 12, g_ctx.play_epoch);
    put16(f + 14, event_id);
    f[16] = action;
    f[17] = confidence;
    /* f[18..19] 预留，pack 已清零 */

    if (tx(f) == MB_BLE_OK)
    {
        g_ctx.cnt_action_ok++;
        seq_end();
        return MB_BLE_OK;
    }
    g_ctx.cnt_action_fail++;
    seq_end();
    return MB_BLE_ERR_BUSY;
}

void mb_proto_get_game_context(rt_uint32_t *round_id,
                               rt_uint16_t *play_epoch,
                               rt_uint8_t *state,
                               rt_uint8_t *stream)
{
    if (!seq_begin())
    {
        /* 拿不到锁：返回零值，调用方按无上下文处理 */
        if (round_id)   *round_id = 0;
        if (play_epoch) *play_epoch = 0;
        if (state)      *state = 0;
        if (stream)     *stream = 0;
        g_ctx.cnt_action_no_ctx++;
        return;
    }
    if (round_id)   *round_id = g_ctx.round_id;
    if (play_epoch) *play_epoch = g_ctx.play_epoch;
    if (state)      *state = g_ctx.state;
    if (stream)     *stream = g_ctx.stream;
    seq_end();
}

/* device_id 解析。
   规范：device_id 是 8 个原始字节，按原顺序显示为 16 位十六进制。
   板子没有别的稳定唯一标识（SDK 里没有芯片 UID 接口），取 BLE public
   address 的 6 字节原序、高位补两个 0。这 6 字节与广播名后缀同源
   （名字用的是 addr[1]:addr[0]），PC 侧可交叉核对。
   在 init 里做一次，INFO 读回调就不必再碰 flash。 */
static void resolve_device_id(void)
{
    bd_addr_t addr;

    if (g_device_id_ok)
        return;

    if (ble_get_public_address(&addr) != HL_ERR_NO_ERROR)
    {
        MB_LOG("no public address, device_id stays zero\n");
        return;
    }

    memcpy(g_device_id, addr.addr, 6);
    g_device_id[6] = 0;
    g_device_id[7] = 0;
    g_device_id_ok = 1;

    MB_LOG("device_id %02X%02X%02X%02X%02X%02X%02X%02X\n",
           g_device_id[0], g_device_id[1], g_device_id[2], g_device_id[3],
           g_device_id[4], g_device_id[5], g_device_id[6], g_device_id[7]);
}

void mb_proto_build_hello(rt_uint8_t out[MB_PROTO_FRAME_LEN])
{
    resolve_device_id();

    /* INFO 是「读」不是 Notify，不进上行通知流，所以固定 seq=0 且不占号：
       否则 PC 在通知流上算缺口时会把 HELLO 用掉的号当成丢帧。
       这是对规范「共用一个发送序号」的边界解释，已在 docs 里向 D 报备。 */
    pack(out, MB_T_HELLO, 0, 0, mb_proto_now_ms());
    memcpy(out + 8, g_device_id, 8);
    put32(out + 16, g_boot_id);
}

void mb_proto_get_diag(mb_proto_diag_t *out)
{
    int locked = seq_begin();
    out->mode  = g_ctx.mode;
    out->state = g_ctx.state;
    out->stream = g_ctx.stream;
    out->cnt_imu   = g_ctx.cnt_imu;
    out->cnt_status = g_ctx.cnt_status;
    out->cnt_ack   = g_ctx.cnt_ack;
    out->cnt_dup   = g_ctx.cnt_dup;
    out->cnt_drop  = g_ctx.cnt_drop;
    out->cnt_action_try     = g_ctx.cnt_action_try;
    out->cnt_action_ok      = g_ctx.cnt_action_ok;
    out->cnt_action_fail    = g_ctx.cnt_action_fail;
    out->cnt_action_no_link = g_ctx.cnt_action_no_link;
    out->cnt_action_bad_dir = g_ctx.cnt_action_bad_dir;
    out->cnt_action_no_ctx  = g_ctx.cnt_action_no_ctx;
    if (locked)
        seq_end();
}

/* ------------------------------------------------------------------ */
/* 下行解析与校验                                                      */
/* ------------------------------------------------------------------ */

typedef struct
{
    rt_uint8_t  type;
    rt_uint8_t  flags;
    rt_uint16_t seq;
    rt_uint32_t tick;

    /* CONFIG */
    rt_uint16_t sample_hz;
    rt_uint8_t  mode;
    rt_uint8_t  range_profile;

    /* SET_STATE */
    rt_uint32_t round_id;
    rt_uint16_t play_epoch;
    rt_uint8_t  state;
    rt_uint8_t  stream;
    rt_uint16_t player_id;

    /* SYNC_REQ */
    rt_uint16_t sync_id;
    rt_uint32_t pc_t1;

    /* FEEDBACK */
    rt_uint16_t feedback_id;
    rt_uint8_t  grade;
    rt_uint16_t score;
} mb_msg_t;

enum
{
    MB_PARSE_OK = 0,
    MB_PARSE_LEN,        /* 长度不对：连头都不可信，只能丢 */
    MB_PARSE_VERSION,    /* 主版本不认识：我们回的 ACK 它也未必认，只能丢 */
    MB_PARSE_FLAGS,      /* 预留标志位非 0 */
    MB_PARSE_TYPE,       /* 类型编号超出 0x0..0xA */
    MB_PARSE_RESERVED,   /* 载荷预留字节非 0 */
    MB_PARSE_ENUM,       /* 枚举非法 */
    MB_PARSE_NOT_FOR_US  /* 类型合法但方向不对（上行消息发到下行） */
};

static int reserved_zero(const rt_uint8_t *p, int from, int to)
{
    for (int i = from; i <= to; i++)
        if (p[i])
            return 0;
    return 1;
}

static int parse_down(const rt_uint8_t *f, rt_uint16_t len, mb_msg_t *m)
{
    const rt_uint8_t *pl = f + MB_PROTO_HDR_LEN;

    memset(m, 0, sizeof(*m));

    if (len != MB_PROTO_FRAME_LEN)
        return MB_PARSE_LEN;
    if ((f[0] >> 4) != MB_PROTO_VERSION)
        return MB_PARSE_VERSION;
    if (f[1] & ~MB_F_ACK_REQUIRED)
        return MB_PARSE_FLAGS;

    m->type  = f[0] & 0x0F;
    m->flags = f[1];
    m->seq   = get16(f + 2);
    m->tick  = get32(f + 4);

    if (m->type > MB_T_CONFIG)
        return MB_PARSE_TYPE;

    switch (m->type)
    {
    case MB_T_CONFIG:
        m->sample_hz     = get16(pl);
        m->mode          = pl[2];
        m->range_profile = pl[3];
        if (!reserved_zero(pl, 4, 11))
            return MB_PARSE_RESERVED;
        if (m->mode > MB_MODE_ACTION_EVENTS)
            return MB_PARSE_ENUM;
        break;

    case MB_T_SET_STATE:
        m->round_id   = get32(pl);
        m->play_epoch = get16(pl + 4);
        m->state      = pl[6];
        m->stream     = pl[7];
        m->player_id  = get16(pl + 8);
        if (!reserved_zero(pl, 10, 11))
            return MB_PARSE_RESERVED;
        if (m->state > MB_ST_RESULT)
            return MB_PARSE_ENUM;
        if (m->stream > 1)          /* 线上仅允许 0/1 */
            return MB_PARSE_ENUM;
        break;

    case MB_T_SYNC_REQ:
        m->sync_id = get16(pl);
        m->pc_t1   = get32(pl + 2);
        if (!reserved_zero(pl, 6, 11))
            return MB_PARSE_RESERVED;
        break;

    case MB_T_FEEDBACK:
        m->round_id    = get32(pl);
        m->play_epoch  = get16(pl + 4);
        m->feedback_id = get16(pl + 6);
        m->grade       = pl[8];
        m->score       = get16(pl + 9);
        if (pl[11])
            return MB_PARSE_RESERVED;
        if (m->grade > 3)
            return MB_PARSE_ENUM;
        break;

    case MB_T_PLAYER_OP:
        m->round_id   = get32(pl);
        m->play_epoch = get16(pl + 4);
        if (pl[6] < 1 || pl[6] > 7)
            return MB_PARSE_ENUM;
        if (!reserved_zero(pl, 7, 11))
            return MB_PARSE_RESERVED;
        break;

    /* 以下都是设备上行消息，出现在下行方向说明对端搞错了 */
    case MB_T_HELLO:
    case MB_T_IMU_SAMPLE:
    case MB_T_ACTION_EVENT:
    /* 下行 ACK 在 v1 里不被接受：本固件没有需要 PC 确认的上行消息
       （PLAYER_OP 上报尚未实现，其余上行帧 flags 恒为 0），PC 侧的
       DeviceSession.reply 因此不会被触发。将来实现手表按键上报时，
       必须同时在这里接收 ACK 并配合重传，不能只改 PC 侧。
       见 pc-bridge/docs/protocol_v1.md「ACK 方向（v1 现状）」。 */
    case MB_T_ACK:
    case MB_T_SYNC_RESP:
    case MB_T_STATUS:
    default:
        return MB_PARSE_NOT_FOR_US;
    }

    return MB_PARSE_OK;
}

/* ------------------------------------------------------------------ */
/* 业务处理                                                            */
/* ------------------------------------------------------------------ */

static void handle_config(const mb_msg_t *m)
{
    rt_uint8_t result = MB_R_OK;

    if (m->sample_hz < MB_SAMPLE_HZ_MIN || m->sample_hz > MB_SAMPLE_HZ_MAX)
    {
        result = MB_R_BAD_PAYLOAD;
    }
#if !MB_CFG_IGNORE_RANGE_PROFILE
    else if (m->range_profile != 0)
    {
        /* range_profile 的枚举还没定义，不接受「假装生效」 */
        result = MB_R_UNSUPPORTED;
    }
#endif

    if (result != MB_R_OK)
    {
        MB_LOG("CONFIG rejected result=%d hz=%d mode=%d range=%d\n",
               result, m->sample_hz, m->mode, m->range_profile);
        if (m->flags & MB_F_ACK_REQUIRED)
            send_ack(m->seq, result, 0, 1);
        return;
    }

    g_ctx.sample_hz     = m->sample_hz;
    g_ctx.period_ms     = (rt_uint16_t)(1000 / m->sample_hz);
    g_ctx.mode          = m->mode;
    g_ctx.range_profile = m->range_profile;
    if (g_ctx.period_ms == 0)
        g_ctx.period_ms = 1;

    MB_LOG("CONFIG ok hz=%d period=%dms mode=%d range=%d\n",
           g_ctx.sample_hz, g_ctx.period_ms, g_ctx.mode, g_ctx.range_profile);

    if (m->flags & MB_F_ACK_REQUIRED)
        send_ack(m->seq, MB_R_OK, 0, 1);
}

static void handle_set_state(const mb_msg_t *m)
{
    rt_uint32_t prev_round;
    rt_uint16_t prev_epoch;
    rt_uint8_t  prev_state;
    int is_new_round = 0;

    /* 上下文更新必须与 ACTION_EVENT/STATUS 的读取互斥，否则并发线程可能
       读到新 round_id + 旧 play_epoch 的不一致快照（P1-1）。
       锁内只做过期判断与字段赋值；send_ack/send_status/mb_fx 自取锁，
       不能在本锁内调用（rt_mutex 非递归）。 */
    if (!seq_begin())
    {
        MB_LOG("SET_STATE busy: seq_lock timeout\n");
        if (m->flags & MB_F_ACK_REQUIRED)
            send_ack(m->seq, MB_R_BUSY, 0, 1);
        return;
    }

    /* 过期上下文：epoch 小，或同 epoch 下 round 更小 */
    if (m->play_epoch < g_ctx.play_epoch ||
        (m->play_epoch == g_ctx.play_epoch && m->round_id < g_ctx.round_id))
    {
        seq_end();
        MB_LOG("SET_STATE stale epoch=%d round=%d (cur epoch=%d round=%d)\n",
               m->play_epoch, m->round_id, g_ctx.play_epoch, g_ctx.round_id);
        if (m->flags & MB_F_ACK_REQUIRED)
            send_ack(m->seq, MB_R_STALE_CONTEXT, 0, 1);
        return;
    }

    prev_round = g_ctx.round_id;
    prev_epoch = g_ctx.play_epoch;
    prev_state = g_ctx.state;

    g_ctx.round_id   = m->round_id;
    g_ctx.play_epoch = m->play_epoch;
    g_ctx.state      = m->state;
    g_ctx.stream     = m->stream;
    g_ctx.player_id  = m->player_id;
    g_ctx.error      = 0;

    if (m->state == MB_ST_PLAYING &&
        (prev_round != m->round_id || prev_epoch != m->play_epoch ||
         prev_state != MB_ST_PLAYING))
        is_new_round = 1;

    seq_end();

    MB_LOG("SET_STATE round=%d epoch=%d state=%d stream=%d player=%d\n",
           m->round_id, m->play_epoch, m->state, m->stream, m->player_id);

    if (is_new_round)
        mb_fx_on_round_start();

    if (m->flags & MB_F_ACK_REQUIRED)
        send_ack(m->seq, MB_R_OK, 0, 1);

    /* 规范：SET_STATE 执行后立即发一条匹配状态的 STATUS */
    send_status();
}

static void handle_sync_req(const mb_msg_t *m, rt_uint32_t t2_ms)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (!mb_ble_subscribed())
        return;

    /* dev_t2 = 收到 SYNC_REQ 的时刻（协议栈回调里取的）
       头 tick = 本帧实际发送时刻 t3 */
    if (!seq_begin())
        return;

    pack(f, MB_T_SYNC_RESP, 0, g_ctx.tx_seq++, mb_proto_now_ms());
    put16(f + 8, m->sync_id);
    put32(f + 10, m->pc_t1);
    put32(f + 14, t2_ms);

    if (tx(f) == MB_BLE_OK)
        g_ctx.cnt_sync++;
    seq_end();
}

static void handle_feedback(const mb_msg_t *m)
{
    /* 呈现方式（灯/声/屏）在 B 的范围外，这里只确认收到并计数，
       等 A 定了反馈形态再接。 */
    g_ctx.cnt_feedback++;
    MB_LOG("FEEDBACK id=%d grade=%d score=%d\n", m->feedback_id, m->grade, m->score);

    /* 屏幕动效：连击由设备侧维护，判分仍是 PC 的权威。
       音效已按产品决定移除（听感会盖掉音乐本身的节奏），需要时见 git 历史。 */
    mb_fx_on_feedback(m->grade, m->score);

    if (m->flags & MB_F_ACK_REQUIRED)
        send_ack(m->seq, MB_R_OK, 0, 1);
}

static void handle_item(const mb_rx_item_t *it)
{
    mb_msg_t m;
    int r = parse_down(it->frame, MB_PROTO_FRAME_LEN, &m);

    if (r != MB_PARSE_OK)
    {
        g_ctx.cnt_reject++;
        MB_LOG("reject reason=%d type=0x%x seq=%d\n", r,
               it->frame[0] & 0x0F, get16(it->frame + 2));

        /* 长度/版本不对时头都不可信，不回 ACK（回了它也不认）；
           其余情况若对端要求 ACK，就明确告诉它错在哪。 */
        if (r != MB_PARSE_LEN && r != MB_PARSE_VERSION &&
            (it->frame[1] & MB_F_ACK_REQUIRED))
        {
            rt_uint8_t result = (r == MB_PARSE_TYPE || r == MB_PARSE_NOT_FOR_US)
                                ? MB_R_UNSUPPORTED : MB_R_BAD_PAYLOAD;
            send_ack(get16(it->frame + 2), result, (rt_uint8_t)r, 0);
        }
        return;
    }

    /* 重复请求：只回缓存里的原 ACK，不重复执行 */
    if (m.flags & MB_F_ACK_REQUIRED)
    {
        const mb_dedup_t *hit = dedup_find(m.seq);
        if (hit)
        {
            g_ctx.cnt_dup++;
            MB_LOG("dup seq=%d, replay cached ACK\n", m.seq);
            /* 重放也是一条真发出去的 ACK，必须计入 cnt_ack：
               否则 link down 的 imu+status+ack+sync 会比 PC 实收帧数少 dup 那么多，
               这条对账不变量就废了（实测差 1，正好是 dup=1）。 */
            if (tx((rt_uint8_t *)hit->ack) == MB_BLE_OK)
                g_ctx.cnt_ack++;
            return;
        }
    }

    switch (m.type)
    {
    case MB_T_CONFIG:    handle_config(&m); break;
    case MB_T_SET_STATE: handle_set_state(&m); break;
    case MB_T_SYNC_REQ:  handle_sync_req(&m, it->t2_ms); break;
    case MB_T_FEEDBACK:  handle_feedback(&m); break;

    case MB_T_PLAYER_OP:
        /* PLAYER_OP 是手表按键的上行消息，PC 不该往下发 */
        if (m.flags & MB_F_ACK_REQUIRED)
            send_ack(m.seq, MB_R_UNSUPPORTED, 0, 1);
        break;

    default:
        if (m.flags & MB_F_ACK_REQUIRED)
            send_ack(m.seq, MB_R_UNSUPPORTED, 0, 1);
        break;
    }
}

static void mb_proto_worker(void *param)
{
    mb_rx_item_t it;
    (void)param;

    for (;;)
    {
        if (rt_mq_recv(g_rxq, &it, sizeof(it), MB_POLL_MS) == RT_EOK)
        {
            handle_item(&it);
        }

        /* STATUS 默认每秒一条；只在已订阅时发得出去 */
        if (mb_ble_subscribed() &&
            (rt_int32_t)(mb_proto_now_ms() - g_ctx.last_status_ms) >= MB_STATUS_PERIOD_MS)
            send_status();
    }
}

/* ------------------------------------------------------------------ */
/* 生命周期                                                            */
/* ------------------------------------------------------------------ */

static void ctx_reset(int full)
{
    g_ctx.stream = 0;
    g_ctx.mode = MB_MODE_STOPPED;
    g_ctx.tx_seq = 0;
    g_ctx.last_status_ms = mb_proto_now_ms();

    if (full)
    {
        g_ctx.sample_hz     = MB_SAMPLE_HZ_DEFAULT;
        g_ctx.period_ms     = 1000 / MB_SAMPLE_HZ_DEFAULT;
        g_ctx.range_profile = 0;
        g_ctx.round_id      = 0;
        g_ctx.play_epoch    = 0;
        g_ctx.state         = MB_ST_LOBBY;
        g_ctx.player_id     = 0;
        g_ctx.error         = 0;
        memset(g_dedup, 0, sizeof(g_dedup));
        g_dedup_next = 0;
    }
}

int mb_proto_streaming(void)
{
    return (g_ctx.stream == 1 && g_ctx.mode == MB_MODE_RAW_IMU && mb_ble_subscribed());
}

int mb_proto_action_streaming(void)
{
    return (g_ctx.stream == 1 && g_ctx.mode == MB_MODE_ACTION_EVENTS && mb_ble_subscribed());
}

rt_uint16_t mb_proto_sample_period_ms(void)
{
    return g_ctx.period_ms ? g_ctx.period_ms : (1000 / MB_SAMPLE_HZ_DEFAULT);
}

void mb_proto_on_rx(const rt_uint8_t *frame, rt_uint16_t len, rt_uint32_t t2_ms)
{
    mb_rx_item_t it;

    if (!frame || len != MB_PROTO_FRAME_LEN)
    {
        g_ctx.cnt_drop++;
        MB_LOG("drop: len=%d (need %d)\n", len, MB_PROTO_FRAME_LEN);
        return;
    }

    memcpy(it.frame, frame, MB_PROTO_FRAME_LEN);
    it.t2_ms = t2_ms;

    if (g_rxq && rt_mq_send(g_rxq, &it, sizeof(it)) != RT_EOK)
    {
        g_ctx.cnt_drop++;
        MB_LOG("drop: rx queue full\n");
    }
}

void mb_proto_on_disconnect(void)
{
    MB_LOG("link down: imu=%u status=%u ack=%u sync=%u dup=%u reject=%u busy=%u "
           "act_try=%u act_ok=%u act_fail=%u act_no_link=%u act_bad_dir=%u act_no_ctx=%u\n",
           g_ctx.cnt_imu, g_ctx.cnt_status, g_ctx.cnt_ack, g_ctx.cnt_sync,
           g_ctx.cnt_dup, g_ctx.cnt_reject, g_ctx.cnt_busy,
           g_ctx.cnt_action_try, g_ctx.cnt_action_ok, g_ctx.cnt_action_fail,
           g_ctx.cnt_action_no_link, g_ctx.cnt_action_bad_dir, g_ctx.cnt_action_no_ctx);

    /* ctx_reset 触及 round_id/play_epoch/tx_seq 等并发读字段，
       加锁与发送侧互斥（P1-1 同类）。断连后必须重置，拿不到锁也尽力而为。 */
    {
        int locked = seq_begin();
        ctx_reset(1);
        if (locked)
            seq_end();
    }
}

void mb_proto_on_unsubscribe(void)
{
    ctx_reset(0);
}

void mb_proto_init(void)
{
    /* boot_id 先置 0（＝尚未解析）。真实值等蓝牙核起来、NVDS 可用之后由
       mb_proto_on_ble_ready() 从 flash 的启动计数器取；那之前 GATT 服务还没
       注册，PC 读不到 INFO，所以不存在「读到 0」的窗口。

       为什么不用 RTC：实测连续两次复位 time(NULL) 都返回 946684800
       （2000-01-01T00:00:00Z），RTC 每次上电被重新初始化成默认纪元、不跨
       复位保持，拿它当 boot_id 会让 PC 永远看不出设备重启过。 */
    g_boot_id = 0;

    /* 取号锁必须在工作线程建起来之前就绪，否则第一条 STATUS 可能裸奔 */
    if (!g_seq_lock)
        g_seq_lock = rt_mutex_create("mb_seq", RT_IPC_FLAG_PRIO);

    ctx_reset(1);

    g_rxq = rt_mq_create("mbproto", sizeof(mb_rx_item_t), MB_RXQ_DEPTH, RT_IPC_FLAG_FIFO);
    if (!g_rxq)
    {
        MB_LOG("rx queue create failed\n");
        return;
    }

    rt_thread_t tid = rt_thread_create("mbproto", mb_proto_worker, RT_NULL,
                                       MB_WORKER_STACK, MB_WORKER_PRIO, 10);
    if (tid)
        rt_thread_startup(tid);
    else
        MB_LOG("worker create failed\n");

    MB_LOG("init: period=%dms hz=%d (boot_id 待蓝牙核就绪)\n",
           g_ctx.period_ms, g_ctx.sample_hz);
}

/* 蓝牙核已上电、NVDS 已初始化，但 GATT 服务还没注册、广播还没开始。
   这是唯一能同时保证「flash 可写」和「PC 还读不到 INFO」的时机。 */
void mb_proto_on_ble_ready(void)
{
    rt_uint32_t cnt = 0;

    resolve_device_id();

    /* 启动计数器存在 BLE 的 KVDB 里（key 与协议栈自用的 SIF_STACK/SIF_APP
       不冲突）。规范要求 boot_id 重启更新，用持久计数器而不是时间戳，
       是为了让「重启过」这件事可判定，而不是靠运气。 */
    if (sifli_nvds_flash_read(MB_NVDS_KEY_BOOT, &cnt, sizeof(cnt)) == sizeof(cnt))
        cnt++;
    else
        cnt = 1;

    if (sifli_nvds_flash_write(MB_NVDS_KEY_BOOT, &cnt, sizeof(cnt)) != NVDS_OK)
    {
        /* 写失败就退化成 tick，并明确打出来：这时 boot_id 只在本次上电内唯一 */
        cnt = 0x80000000u | (rt_uint32_t)rt_tick_get();
        MB_LOG("boot counter write FAILED, fallback boot_id=%u\n", cnt);
    }

    g_boot_id = cnt;
    MB_LOG("boot_id=%u (第 %u 次启动)\n", g_boot_id, g_boot_id & 0x7FFFFFFFu);
}

/* ------------------------------------------------------------------ */
/* 板上自检：拿规范里的黄金帧逐字节对，再验拒绝路径                     */
/* ------------------------------------------------------------------ */

static int g_st_fail;

static void st_check(const char *name, int ok)
{
    rt_kprintf("[MB-ST] %-28s %s\n", name, ok ? "PASS" : "FAIL");
    if (!ok)
        g_st_fail++;
}

static int bytes_eq(const rt_uint8_t *a, const rt_uint8_t *b, int n)
{
    for (int i = 0; i < n; i++)
        if (a[i] != b[i])
            return 0;
    return 1;
}

int mb_proto_selftest(void)
{
    /* 规范黄金帧：IMU_SAMPLE seq=42 tick=1000 acc_mg=[100,-200,1000]
       gyro_dps=[0,12.3,-4.5] -> [0,123,-45] */
    static const rt_uint8_t golden[MB_PROTO_FRAME_LEN] =
    {
        0x11, 0x00, 0x2A, 0x00, 0xE8, 0x03, 0x00, 0x00,
        0x64, 0x00, 0x38, 0xFF, 0xE8, 0x03, 0x00, 0x00, 0x7B, 0x00, 0xD3, 0xFF
    };
    rt_uint8_t f[MB_PROTO_FRAME_LEN];
    mb_msg_t m;
    rt_uint16_t saved_seq = g_ctx.tx_seq;

    g_st_fail = 0;

    pack(f, MB_T_IMU_SAMPLE, 0, 42, 1000);
    put16(f + 8, (rt_uint16_t)(rt_int16_t)100);
    put16(f + 10, (rt_uint16_t)(rt_int16_t)-200);
    put16(f + 12, (rt_uint16_t)(rt_int16_t)1000);
    put16(f + 14, 0);
    put16(f + 16, (rt_uint16_t)(rt_int16_t)123);
    put16(f + 18, (rt_uint16_t)(rt_int16_t)-45);
    st_check("golden IMU_SAMPLE", bytes_eq(f, golden, MB_PROTO_FRAME_LEN));

    /* 黄金帧本身必须能被解析器接受（自洽） */
    st_check("golden parses back", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_NOT_FOR_US);

    /* CONFIG 正常帧 */
    pack(f, MB_T_CONFIG, MB_F_ACK_REQUIRED, 7, 5000);
    put16(f + 8, 50); f[10] = MB_MODE_RAW_IMU; f[11] = 0;
    st_check("CONFIG decode", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_OK &&
             m.sample_hz == 50 && m.mode == 1 && m.seq == 7 &&
             (m.flags & MB_F_ACK_REQUIRED));

    /* CONFIG 预留字节非 0 必须拒 */
    f[8 + 11] = 0x5A;
    st_check("CONFIG reserved!=0 reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_RESERVED);
    f[8 + 11] = 0;

    /* CONFIG mode 非法枚举 */
    f[10] = 9;
    st_check("CONFIG bad mode reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_ENUM);

    /* SET_STATE */
    pack(f, MB_T_SET_STATE, MB_F_ACK_REQUIRED, 9, 6000);
    put32(f + 8, 3); put16(f + 12, 2); f[14] = MB_ST_PLAYING; f[15] = 1; put16(f + 16, 11);
    st_check("SET_STATE decode", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_OK &&
             m.round_id == 3 && m.play_epoch == 2 && m.state == 2 &&
             m.stream == 1 && m.player_id == 11);

    f[15] = 2;   /* stream 只允许 0/1 */
    st_check("SET_STATE stream=2 reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_ENUM);

    /* SYNC_REQ */
    pack(f, MB_T_SYNC_REQ, 0, 3, 7000);
    put16(f + 8, 0xBEEF); put32(f + 10, 0xDEADBEEFu);
    st_check("SYNC_REQ decode", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_OK &&
             m.sync_id == 0xBEEF && m.pc_t1 == 0xDEADBEEFu);

    /* ACTION_EVENT 编码：round_id=0x01020304 play_epoch=0x0506 event_id=0x0708
       action=3(LEFT) confidence=92 → 载荷 04030201 0605 0807 03 5c 0000
       与 Python test_protocol.py 黄金帧向量逐字节一致 */
    {
        static const rt_uint8_t ae_golden[MB_PROTO_PAYLOAD_LEN] =
            {0x04,0x03,0x02,0x01, 0x06,0x05, 0x08,0x07, 0x03, 0x5c, 0x00, 0x00};
        pack(f, MB_T_ACTION_EVENT, 0, 42, 1000);
        put32(f + 8, 0x01020304u);
        put16(f + 12, 0x0506);
        put16(f + 14, 0x0708);
        f[16] = 3;   /* LEFT */
        f[17] = 92;
        st_check("ACTION_EVENT encode", bytes_eq(f + 8, ae_golden, MB_PROTO_PAYLOAD_LEN));
        st_check("ACTION_EVENT type", (f[0] & 0x0F) == MB_T_ACTION_EVENT);
        st_check("ACTION_EVENT flags", f[1] == 0);
        st_check("ACTION_EVENT uplink-only",
                 parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_NOT_FOR_US);
    }

    /* 长度、版本、标志位、类型 */
    pack(f, MB_T_SYNC_REQ, 0, 3, 7000);
    st_check("bad length reject", parse_down(f, 19, &m) == MB_PARSE_LEN);
    f[0] = (2 << 4) | MB_T_SYNC_REQ;
    st_check("bad version reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_VERSION);
    f[0] = (MB_PROTO_VERSION << 4) | MB_T_SYNC_REQ;
    f[1] = 0x02;
    st_check("reserved flag reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_FLAGS);
    f[1] = 0;
    f[0] = (MB_PROTO_VERSION << 4) | 0x0B;
    st_check("unknown type reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_TYPE);
    f[0] = (MB_PROTO_VERSION << 4) | MB_T_IMU_SAMPLE;
    st_check("uplink-on-downlink reject", parse_down(f, MB_PROTO_FRAME_LEN, &m) == MB_PARSE_NOT_FOR_US);

    /* HELLO 布局：device_id[8] + boot_id u32 正好填满 12 字节载荷 */
    mb_proto_build_hello(f);
    st_check("HELLO layout", (f[0] == ((MB_PROTO_VERSION << 4) | MB_T_HELLO)) &&
             f[1] == 0 && f[2] == 0 && f[3] == 0 &&
             get32(f + 16) == g_boot_id);

    /* ACK 不得带 ACK_REQUIRED */
    build_ack(f, 1234, MB_R_OK, 0);
    st_check("ACK no ACK_REQUIRED", f[1] == 0 && get16(f + 8) == 1234 &&
             (f[0] == ((MB_PROTO_VERSION << 4) | MB_T_ACK)));

    g_ctx.tx_seq = saved_seq;   /* 自检不许污染真实序号 */

    rt_kprintf("[MB-ST] %s (%d failed)\n", g_st_fail ? "FAIL" : "ALL PASS", g_st_fail);
    return g_st_fail ? -1 : 0;
}
