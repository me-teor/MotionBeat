#ifndef MB_BLE_H
#define MB_BLE_H

#include <rtthread.h>

/*
 * BLE 传输层（B-4）
 *
 * 接口规则由 D 冻结，见 docs/03-BLE传输规则-D回复.md：
 *   Service  7d2c1000-4b65-4d42-8c10-48b5c93a0100
 *   TX       7d2c1001-...  Notify，每次 20 字节
 *   RX       7d2c1002-...  Write with response，每次 20 字节
 *   INFO     7d2c1003-...  Read，返回 20 字节 HELLO
 *
 * 本模块只负责「收发 20 字节定长帧」，不理解业务语义。
 */

#define MB_BLE_FRAME_LEN 20

/* 返回值 */
#define MB_BLE_OK          0
#define MB_BLE_ERR_STATE  -1   /* 未连接或未订阅 */
#define MB_BLE_ERR_BUSY   -2   /* 协议栈发送窗口满 */
#define MB_BLE_ERR_PARAM  -3

/* 事件通知回调，供上层（main.c）决定是否开/关采样流 */
typedef void (*mb_ble_evt_cb_t)(int connected, int subscribed);

void mb_ble_set_evt_cb(mb_ble_evt_cb_t cb);
void mb_ble_init(void);

/* 发一帧 20 字节；不是 20 字节直接拒绝，不做截断或补零 */
int mb_ble_send(const rt_uint8_t *data, rt_uint16_t len);

/* RX 下行帧直接转交 mb_proto_on_rx(frame, len, t2_ms)，t2 在 GATT 写回调里当场取。
   本层不理解语义，所以没有对外暴露的 rx 回调。 */

int mb_ble_connected(void);
int mb_ble_subscribed(void);
rt_uint16_t mb_ble_mtu(void);
rt_uint16_t mb_ble_conn_interval(void);   /* 单位 1.25 ms */
rt_uint32_t mb_ble_sent_cnt(void);
rt_uint32_t mb_ble_busy_cnt(void);

#endif /* MB_BLE_H */
