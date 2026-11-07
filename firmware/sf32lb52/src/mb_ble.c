/*
 * BLE 传输层（B-4）
 *
 * 平台：SF32LB52 + SiFli sibles 协议栈
 * 规则来源：D 冻结的 docs/03-BLE传输规则-D回复.md
 *
 * 本模块只做「广播 + GATT 服务 + 20 字节定长帧收发」，
 * 不解释帧内容，不参与动作识别与评分。
 */

#include <rtthread.h>
#include <string.h>

#include "bf0_ble_gap.h"
#include "bf0_sibles.h"
#include "bf0_sibles_internal.h"
#include "bf0_sibles_advertising.h"

#include "mb_ble.h"
#include "mb_proto.h"

/* sibles 头文件里的 SERIAL_UUID_16_PRI_SERVICE 等宏展开后要调 SERIAL_UUID_16，
 * 但这个宏本身没有在头文件里定义，官方例程是在自己的 main.c 里补的。 */
#ifndef SERIAL_UUID_16
#define SERIAL_UUID_16(x) {((uint8_t)(x & 0xff)), ((uint8_t)(x >> 8))}
#endif

#define MB_BLE_LOG(...) rt_kprintf("[MB-BLE] " __VA_ARGS__)

/* 发送锁最长等待，取一个采样周期（50 Hz 基线） */
#define MB_SEND_LOCK_MS 20

/*
 * D 冻结的 128 位 UUID，写成 LSB first（ATT 线上顺序）。
 * 依据：struct attm_desc_128 的 uuid 字段注释 "128 bits UUID LSB First"，
 * 且 sibles_register_svc_128() 对 svc->uuid 直接 memcpy 不做字节反转。
 *
 * 文本形式：7d2c1000-4b65-4d42-8c10-48b5c93a0100
 * 内存形式：00 01 3a c9 b5 48 10 8c 42 4d 65 4b 00 10 2c 7d
 *                                     ↑ 0x10XX 的 XX 落在下标 12
 */
#define MB_UUID_TAIL  0x00, 0x01, 0x3a, 0xc9, 0xb5, 0x48, 0x10, 0x8c, 0x42, 0x4d, 0x65, 0x4b
#define MB_UUID_SVC   {MB_UUID_TAIL, 0x00, 0x10, 0x2c, 0x7d}   /* ...1000 */
#define MB_UUID_TX    {MB_UUID_TAIL, 0x01, 0x10, 0x2c, 0x7d}   /* ...1001 */
#define MB_UUID_RX    {MB_UUID_TAIL, 0x02, 0x10, 0x2c, 0x7d}   /* ...1002 */
#define MB_UUID_INFO  {MB_UUID_TAIL, 0x03, 0x10, 0x2c, 0x7d}   /* ...1003 */

enum
{
    MB_ATT_SVC = 0,
    MB_ATT_TX_DECL,
    MB_ATT_TX_VALUE,
    MB_ATT_TX_CCCD,
    MB_ATT_RX_DECL,
    MB_ATT_RX_VALUE,
    MB_ATT_INFO_DECL,
    MB_ATT_INFO_VALUE,
    MB_ATT_NB
};

static uint8_t g_uuid_svc[ATT_UUID_128_LEN]  = MB_UUID_SVC;

/* INFO 的返回缓冲。每次被读时由 mb_proto_build_hello() 现填一条 HELLO 帧，
   这里的初值只是占位，保证 PC 在读之前读到的是 20 字节而不是垃圾。 */
static uint8_t g_info_value[MB_BLE_FRAME_LEN] =
{
    0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

BLE_GATT_SERVICE_DEFINE_128(mb_att_db)
{
    BLE_GATT_SERVICE_DECLARE(MB_ATT_SVC, SERIAL_UUID_16_PRI_SERVICE, BLE_GATT_PERM_READ_ENABLE),

    BLE_GATT_CHAR_DECLARE(MB_ATT_TX_DECL, SERIAL_UUID_16_CHARACTERISTIC, BLE_GATT_PERM_READ_ENABLE),
    BLE_GATT_CHAR_VALUE_DECLARE(MB_ATT_TX_VALUE, MB_UUID_TX,
                                BLE_GATT_PERM_READ_ENABLE | BLE_GATT_PERM_NOTIFY_ENABLE,
                                BLE_GATT_VALUE_PERM_UUID_128 | BLE_GATT_VALUE_PERM_RI_ENABLE,
                                MB_BLE_FRAME_LEN),
    BLE_GATT_DESCRIPTOR_DECLARE(MB_ATT_TX_CCCD, SERIAL_UUID_16_CLIENT_CHAR_CFG,
                                BLE_GATT_PERM_READ_ENABLE | BLE_GATT_PERM_WRITE_REQ_ENABLE,
                                BLE_GATT_VALUE_PERM_RI_ENABLE, 2),

    BLE_GATT_CHAR_DECLARE(MB_ATT_RX_DECL, SERIAL_UUID_16_CHARACTERISTIC, BLE_GATT_PERM_READ_ENABLE),
    BLE_GATT_CHAR_VALUE_DECLARE(MB_ATT_RX_VALUE, MB_UUID_RX,
                                BLE_GATT_PERM_WRITE_REQ_ENABLE,
                                BLE_GATT_VALUE_PERM_UUID_128 | BLE_GATT_VALUE_PERM_RI_ENABLE,
                                MB_BLE_FRAME_LEN),

    BLE_GATT_CHAR_DECLARE(MB_ATT_INFO_DECL, SERIAL_UUID_16_CHARACTERISTIC, BLE_GATT_PERM_READ_ENABLE),
    BLE_GATT_CHAR_VALUE_DECLARE(MB_ATT_INFO_VALUE, MB_UUID_INFO,
                                BLE_GATT_PERM_READ_ENABLE,
                                BLE_GATT_VALUE_PERM_UUID_128 | BLE_GATT_VALUE_PERM_RI_ENABLE,
                                MB_BLE_FRAME_LEN),
};

SIBLES_ADVERTISING_CONTEXT_DECLAR(g_mb_adv_ctx);

typedef struct
{
    sibles_hdl   srv_hdl;
    rt_uint8_t   conn_idx;
    rt_uint8_t   connected;
    rt_uint8_t   subscribed;
    rt_uint16_t  mtu;
    rt_uint16_t  conn_interval;      /* 1.25 ms 单位 */
    rt_uint32_t  sent_cnt;
    rt_uint32_t  busy_cnt;
    rt_mailbox_t mb;
    mb_ble_evt_cb_t evt_cb;
} mb_ble_env_t;

static mb_ble_env_t g_mb_ble;

/* 发送互斥：IMU_SAMPLE 在采样线程发，ACK/STATUS/SYNC_RESP 在 mbproto 线程发，
   而 sibles_write_value 内部要改发送窗口与缓存链表，自身不加锁。 */
static rt_mutex_t g_tx_lock;

static void mb_ble_notify_evt(void)
{
    if (g_mb_ble.evt_cb)
        g_mb_ble.evt_cb(g_mb_ble.connected, g_mb_ble.subscribed);
}

/* ---------------- GATT 回调 ---------------- */

static uint8_t *mb_gatts_get_cbk(uint8_t conn_idx, uint8_t idx, uint16_t *len)
{
    (void)conn_idx;

    switch (idx)
    {
    case MB_ATT_INFO_VALUE:
        /* 规范要求 INFO 读回来就是一条完整的 HELLO 帧，不是 ASCII 串。
           每次读都现构，好让 tick 反映读取时刻。 */
        mb_proto_build_hello(g_info_value);
        *len = MB_BLE_FRAME_LEN;
        return g_info_value;

    default:
        *len = 0;
        return NULL;
    }
}

static uint8_t mb_gatts_set_cbk(uint8_t conn_idx, sibles_set_cbk_t *para)
{
    (void)conn_idx;

    switch (para->idx)
    {
    case MB_ATT_TX_CCCD:
        g_mb_ble.subscribed = (para->len && para->value && para->value[0]) ? 1 : 0;
        MB_BLE_LOG("cccd=%d\n", g_mb_ble.subscribed);
        /* 规范要求订阅关闭即关流：清掉 stream/mode 与序号，丢弃待发旧采样 */
        if (!g_mb_ble.subscribed)
            mb_proto_on_unsubscribe();
        mb_ble_notify_evt();
        break;

    case MB_ATT_RX_VALUE:
        /* t2 必须在这里取：它是 SYNC_RESP 里承诺的「设备接收时刻」，
           延到工作线程再取就把调度延迟算进同步误差了。
           回调跑在协议栈任务里，只做 memcpy + 入队，不做任何业务。 */
        mb_proto_on_rx(para->value, para->len, mb_proto_now_ms());
        break;

    default:
        break;
    }

    return 0;
}

/* ---------------- 广播 ---------------- */

static void mb_ble_adv_start(void)
{
    sibles_advertising_para_t para = {0};
    uint8_t ret;
    char local_name[24] = {0};
    bd_addr_t addr;

    if (ble_get_public_address(&addr) == HL_ERR_NO_ERROR)
        rt_snprintf(local_name, sizeof(local_name), "MotionBeat-%02X%02X",
                    addr.addr[1], addr.addr[0]);
    else
        rt_strncpy(local_name, "MotionBeat", sizeof(local_name) - 1);

    para.own_addr_type = GAPM_STATIC_ADDR;
    para.config.adv_mode = SIBLES_ADV_CONNECT_MODE;
    para.config.mode_config.conn_config.duration = 0x0;
    para.config.mode_config.conn_config.interval = 0x30;   /* 48 × 0.625 = 30 ms */
    para.config.max_tx_pwr = 0x7F;
    para.config.is_auto_restart = 1;                       /* 断连后自动重新广播 */

    para.rsp_data.completed_name = rt_malloc(rt_strlen(local_name) + sizeof(sibles_adv_type_name_t));
    para.rsp_data.completed_name->name_len = rt_strlen(local_name);
    rt_memcpy(para.rsp_data.completed_name->name, local_name, para.rsp_data.completed_name->name_len);

    /* 广播里带 128 位服务 UUID，PC 侧可据此过滤设备 */
    para.adv_data.completed_uuid = rt_malloc(sizeof(sibles_adv_type_srv_uuid_t) + sizeof(sibles_adv_uuid_t));
    para.adv_data.completed_uuid->count = 1;
    para.adv_data.completed_uuid->uuid_list[0].uuid_len = ATT_UUID_128_LEN;
    rt_memcpy(para.adv_data.completed_uuid->uuid_list[0].uuid.uuid_128, g_uuid_svc, ATT_UUID_128_LEN);

    ret = sibles_advertising_init(g_mb_adv_ctx, &para);
    if (ret == SIBLES_ADV_NO_ERR)
    {
        sibles_advertising_start(g_mb_adv_ctx);
        MB_BLE_LOG("advertising as \"%s\"\n", local_name);
    }
    else
    {
        MB_BLE_LOG("advertising init failed %d\n", ret);
    }

    rt_free(para.rsp_data.completed_name);
    rt_free(para.adv_data.completed_uuid);
}

static void mb_ble_service_register(void)
{
    BLE_GATT_SERVICE_INIT_128(svc, mb_att_db, MB_ATT_NB,
                              BLE_GATT_SERVICE_PERM_NOAUTH | BLE_GATT_SERVICE_PERM_UUID_128,
                              g_uuid_svc);

    g_mb_ble.srv_hdl = sibles_register_svc_128(&svc);
    if (g_mb_ble.srv_hdl)
        sibles_register_cbk(g_mb_ble.srv_hdl, mb_gatts_get_cbk, mb_gatts_set_cbk);

    MB_BLE_LOG("service %s\n", g_mb_ble.srv_hdl ? "registered" : "REGISTER FAILED");
}

/* ---------------- 协议栈事件 ---------------- */

static int mb_ble_evt_handler(uint16_t event, uint8_t *data, uint16_t len, uint32_t context)
{
    (void)len;
    (void)context;

    switch (event)
    {
    case BLE_POWER_ON_IND:
        /* 注册服务与启动广播不能在协议栈任务里直接做，转交自有线程 */
        if (g_mb_ble.mb)
            rt_mb_send(g_mb_ble.mb, 1);
        break;

    case BLE_GAP_CONNECTED_IND:
    {
        ble_gap_connect_ind_t *ind = (ble_gap_connect_ind_t *)data;
        g_mb_ble.conn_idx = ind->conn_idx;
        g_mb_ble.conn_interval = ind->con_interval;
        g_mb_ble.connected = 1;
        g_mb_ble.subscribed = 0;
        MB_BLE_LOG("connected, interval=%d (%.2f ms)\n",
                   ind->con_interval, ind->con_interval * 1.25);
        mb_ble_notify_evt();
        break;
    }

    case BLE_GAP_UPDATE_CONN_PARAM_IND:
    {
        ble_gap_update_conn_param_ind_t *ind = (ble_gap_update_conn_param_ind_t *)data;
        g_mb_ble.conn_interval = ind->con_interval;
        MB_BLE_LOG("conn interval updated=%d (%.2f ms)\n",
                   ind->con_interval, ind->con_interval * 1.25);
        break;
    }

    case SIBLES_MTU_EXCHANGE_IND:
    {
        sibles_mtu_exchange_ind_t *ind = (sibles_mtu_exchange_ind_t *)data;
        g_mb_ble.mtu = ind->mtu;
        MB_BLE_LOG("mtu=%d\n", ind->mtu);
        break;
    }

    case BLE_GAP_DISCONNECTED_IND:
    {
        ble_gap_disconnected_ind_t *ind = (ble_gap_disconnected_ind_t *)data;
        g_mb_ble.connected = 0;
        g_mb_ble.subscribed = 0;
        MB_BLE_LOG("disconnected reason=%d\n", ind->reason);
        /* 规范：重建连接时清空重放缓存与序号历史 */
        mb_proto_on_disconnect();
        mb_ble_notify_evt();
        break;
    }

    default:
        break;
    }

    return 0;
}
BLE_EVENT_REGISTER(mb_ble_evt_handler, NULL);

/* ---------------- 对外接口 ---------------- */

static void mb_ble_thread_entry(void *param)
{
    (void)param;
    rt_ubase_t msg;

    for (;;)
    {
        if (rt_mb_recv(g_mb_ble.mb, &msg, RT_WAITING_FOREVER) == RT_EOK)
        {
            /* 顺序有讲究：先让协议层拿到 device_id 与 boot_id，再注册服务、
               再开广播。反过来 PC 可能在 boot_id 还是 0 的时候就把 INFO 读走。 */
            mb_proto_on_ble_ready();
            mb_ble_service_register();
            mb_ble_adv_start();
        }
    }
}

void mb_ble_set_evt_cb(mb_ble_evt_cb_t cb)
{
    g_mb_ble.evt_cb = cb;
}

void mb_ble_init(void)
{
    rt_memset(&g_mb_ble, 0, sizeof(g_mb_ble));

    if (!g_tx_lock)
        g_tx_lock = rt_mutex_create("mb_ble_tx", RT_IPC_FLAG_PRIO);

    g_mb_ble.mb = rt_mb_create("mb_ble", 4, RT_IPC_FLAG_FIFO);
    if (!g_mb_ble.mb)
    {
        MB_BLE_LOG("mailbox create failed\n");
        return;
    }

    rt_thread_t tid = rt_thread_create("mb_ble", mb_ble_thread_entry, RT_NULL,
                                       2048, 12, 10);
    if (tid)
        rt_thread_startup(tid);
    else
        MB_BLE_LOG("thread create failed\n");

    /* 协议栈不会自己启动，必须显式使能；之后才会收到 BLE_POWER_ON_IND。 */
    sifli_ble_enable();
    MB_BLE_LOG("init, waiting power on\n");
}

int mb_ble_send(const rt_uint8_t *data, rt_uint16_t len)
{
    sibles_value_t value;
    int ret;

    if (!data || len != MB_BLE_FRAME_LEN)
        return MB_BLE_ERR_PARAM;
    if (!g_mb_ble.connected || !g_mb_ble.subscribed)
        return MB_BLE_ERR_STATE;

    value.hdl = g_mb_ble.srv_hdl;
    value.idx = MB_ATT_TX_VALUE;
    value.len = len;
    value.value = (uint8_t *)data;

    /* 等锁上限设为一个采样周期：拿不到就丢帧并计数，
       绝不让采样线程被另一个发送方拖过自己的节拍。 */
    if (!g_tx_lock || rt_mutex_take(g_tx_lock, MB_SEND_LOCK_MS) != RT_EOK)
    {
        g_mb_ble.busy_cnt++;
        return MB_BLE_ERR_BUSY;
    }

    ret = sibles_write_value(g_mb_ble.conn_idx, &value);
    if (ret == (int)len)
    {
        g_mb_ble.sent_cnt++;
        rt_mutex_release(g_tx_lock);
        return MB_BLE_OK;
    }

    /* 协议栈返回 0 表示发送窗口与内部缓存都满，帧被丢弃 */
    g_mb_ble.busy_cnt++;
    rt_mutex_release(g_tx_lock);
    return MB_BLE_ERR_BUSY;
}

int mb_ble_connected(void)
{
    return g_mb_ble.connected;
}

int mb_ble_subscribed(void)
{
    return g_mb_ble.subscribed;
}

rt_uint16_t mb_ble_mtu(void)
{
    return g_mb_ble.mtu;
}

rt_uint16_t mb_ble_conn_interval(void)
{
    return g_mb_ble.conn_interval;
}

rt_uint32_t mb_ble_sent_cnt(void)
{
    return g_mb_ble.sent_cnt;
}

rt_uint32_t mb_ble_busy_cnt(void)
{
    return g_mb_ble.busy_cnt;
}
