/*
 * MotionBeat 协议编解码与业务时序（B 侧）
 * 规范来源：docs/protocol_v1.md（D 冻结）+ docs/B4_ble_transport_v1.md
 *
 * 本模块只做「按规范编解码 + 按规范回 ACK/STATUS/SYNC_RESP + 开关数据流」，
 * 不解释动作语义，不做识别与评分。
 */

#ifndef MB_PROTO_H
#define MB_PROTO_H

#include <rtthread.h>

#define MB_PROTO_FRAME_LEN   20      /* 线上固定 20 字节，不聚合不分片 */
#define MB_PROTO_HDR_LEN      8
#define MB_PROTO_PAYLOAD_LEN 12
#define MB_PROTO_VERSION      1

/* ver_type 低 4 位：消息类型 */
#define MB_T_HELLO          0x0
#define MB_T_IMU_SAMPLE     0x1
#define MB_T_ACTION_EVENT   0x2
#define MB_T_PLAYER_OP      0x3
#define MB_T_SET_STATE      0x4
#define MB_T_FEEDBACK       0x5
#define MB_T_ACK            0x6
#define MB_T_SYNC_REQ       0x7
#define MB_T_SYNC_RESP      0x8
#define MB_T_STATUS         0x9
#define MB_T_CONFIG         0xA

/* flags bit0 */
#define MB_F_ACK_REQUIRED   0x01

/* ACK.result */
#define MB_R_OK             0
#define MB_R_BAD_STATE      1
#define MB_R_BAD_PAYLOAD    2
#define MB_R_UNSUPPORTED    3
#define MB_R_STALE_CONTEXT  4
#define MB_R_BUSY           5

/* CONFIG.mode */
#define MB_MODE_STOPPED        0
#define MB_MODE_RAW_IMU        1
#define MB_MODE_ACTION_EVENTS  2   /* 识别在 PC 端，板端不支持，见 adr/0001 */

/* SET_STATE.state */
#define MB_ST_LOBBY    0
#define MB_ST_READY    1
#define MB_ST_PLAYING  2
#define MB_ST_PAUSED   3
#define MB_ST_RESULT   4

void     mb_proto_init(void);
int      mb_proto_selftest(void);

/* 蓝牙核上电、NVDS 就绪之后，注册 GATT 服务之前调用一次：
   解析 device_id（public address 这时才写进 NVDS）并推进持久启动计数器得到
   boot_id。由 mb_ble 的工作线程触发。 */
void     mb_proto_on_ble_ready(void);

/* 由 mb_ble 的 set_cbk 调用；t2_ms 必须是「收到这一帧的时刻」，在协议栈
   回调里当场取，不能等到本模块的线程里再取。 */
void     mb_proto_on_rx(const rt_uint8_t *frame, rt_uint16_t len, rt_uint32_t t2_ms);

/* 连接断开：清去重缓存、关流、序号历史归零（重连后重新握手，不补发） */
void     mb_proto_on_disconnect(void);
/* 只是取消订阅：关流，但保留会话上下文 */
void     mb_proto_on_unsubscribe(void);

/* 采样线程调用：仅当 stream=1 且 mode=RAW_IMU 才真的发 */
int      mb_proto_send_imu(rt_uint32_t tick_ms,
                           rt_int16_t ax_mg, rt_int16_t ay_mg, rt_int16_t az_mg,
                           rt_int16_t gx_dps10, rt_int16_t gy_dps10, rt_int16_t gz_dps10);

int      mb_proto_streaming(void);
rt_uint16_t mb_proto_sample_period_ms(void);
rt_uint32_t mb_proto_now_ms(void);

/* 供 mb_ble 的 INFO 特征读取：填一条完整 HELLO 帧（20 字节） */
void     mb_proto_build_hello(rt_uint8_t out[MB_PROTO_FRAME_LEN]);

#endif /* MB_PROTO_H */
