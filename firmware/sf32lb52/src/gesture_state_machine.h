#ifndef MB_GESTURE_STATE_MACHINE_H
#define MB_GESTURE_STATE_MACHINE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MB_GESTURE_SM_DIR_NONE  0
#define MB_GESTURE_SM_DIR_UP    1
#define MB_GESTURE_SM_DIR_DOWN  2
#define MB_GESTURE_SM_DIR_LEFT  3
#define MB_GESTURE_SM_DIR_RIGHT 4

#define MB_GESTURE_SM_MAX_GAP_MS 10000u

/*
 * 事件队列容量。
 *
 * 分析：两个确认事件的最小间隔 = release(200) + cooldown(300) + confirm(150) = 650ms。
 * 推理周期约 21ms，BLE 通知间隔 20-50ms，正常消费远快于生产。
 * 容量 8 覆盖约 5.2 秒 BLE 中断（8 * 650ms），RAM 开销 8 * 20 = 160 bytes。
 * 队列满时丢弃新事件并计入 queue_overflows，不覆盖未消费事件。
 */
#define MB_GESTURE_SM_EVENT_QUEUE_SIZE 8u

typedef enum {
    MB_GESTURE_SM_STATE_WAIT_NEUTRAL = 0,
    MB_GESTURE_SM_STATE_ARMED        = 1,
    MB_GESTURE_SM_STATE_CANDIDATE    = 2,
    MB_GESTURE_SM_STATE_LATCHED      = 3
} mb_gesture_sm_state_t;

typedef struct {
    uint32_t arm_duration_ms;
    uint32_t confirm_duration_ms;
    uint32_t release_duration_ms;
    uint32_t cooldown_ms;
} mb_gesture_sm_config_t;

/*
 * 事件结构。
 * event_timestamp_ms:           事件确认时刻的推理时间戳（窗口末尾样本时间戳）。
 * source_window_timestamp_ms:   触发事件的推理窗口末尾样本时间戳。
 * 当前实现中两者相同，均取自触发推理的最后一个样本的设备采样时间戳。
 */
typedef struct {
    int      direction;
    uint32_t event_timestamp_ms;
    uint32_t source_window_timestamp_ms;
    float    confidence;
    uint32_t sequence;
} mb_gesture_event_t;

typedef struct {
    uint32_t state_transitions;
    uint32_t candidate_count;
    uint32_t confirmed_count;
    uint32_t cancelled_count;
    uint32_t release_count;
    uint32_t cooldown_rejects;
    uint32_t duplicate_blocks;       /* LATCHED 下同方向重复预测 */
    uint32_t blocked_directions;     /* LATCHED 下不同方向被阻止 */
    uint32_t time_anomalies;
    uint32_t invalid_predictions;
    uint32_t queue_overflows;        /* 事件队列满时丢弃计数 */
    uint32_t event_counts[4];
} mb_gesture_sm_diag_t;

typedef struct {
    mb_gesture_sm_config_t config;
    mb_gesture_sm_state_t  state;

    int      candidate_direction;
    uint32_t candidate_start_ms;

    int      latched_direction;
    uint32_t latched_event_ms;

    uint32_t none_start_ms;
    uint8_t  have_none_start;

    uint32_t last_infer_ts_ms;
    uint8_t  have_last_infer_ts;

    /* 固定容量环形事件队列 */
    mb_gesture_event_t event_queue[MB_GESTURE_SM_EVENT_QUEUE_SIZE];
    uint8_t  event_head;              /* 出队位置 */
    uint8_t  event_count;             /* 当前队列中事件数 */

    uint32_t event_sequence;          /* 单调递增，uint32_t 自然回绕 */

    mb_gesture_sm_diag_t diag;
} mb_gesture_sm_ctx_t;

void mb_gesture_sm_default_config(mb_gesture_sm_config_t *config);

void mb_gesture_sm_init(mb_gesture_sm_ctx_t *ctx,
                        const mb_gesture_sm_config_t *config);

void mb_gesture_sm_update(mb_gesture_sm_ctx_t *ctx,
                          int class_id,
                          float confidence,
                          uint32_t infer_ts_ms,
                          int valid);

int mb_gesture_sm_poll_event(mb_gesture_sm_ctx_t *ctx,
                             mb_gesture_event_t *event);

/*
 * 查看队首事件但不删除（peek 语义）。
 * 返回 1 表示有事件可读，0 表示队列空。
 * 与 mb_gesture_sm_consume_event 配合使用：
 *   先 peek 读取，发送成功后 consume 删除。
 */
int mb_gesture_sm_peek_event(const mb_gesture_sm_ctx_t *ctx,
                             mb_gesture_event_t *event);

/*
 * 消费（删除）队首事件。
 * 返回 1 表示成功删除，0 表示队列空。
 * 仅在 BLE 发送成功后调用，保证发送失败时事件不丢失。
 */
int mb_gesture_sm_consume_event(mb_gesture_sm_ctx_t *ctx);

/*
 * 状态机运行状态 reset。
 * 清除运行状态和事件队列，保留 config、diag 和 event_sequence。
 * event_sequence 保留以支持 BLE 端跨 reset 去重。
 */
void mb_gesture_sm_reset(mb_gesture_sm_ctx_t *ctx);

/*
 * 诊断统计 reset。
 * 仅清零 diag 计数器，不影响运行状态、事件队列和 event_sequence。
 */
void mb_gesture_sm_reset_diag(mb_gesture_sm_ctx_t *ctx);

mb_gesture_sm_state_t mb_gesture_sm_get_state(const mb_gesture_sm_ctx_t *ctx);

void mb_gesture_sm_get_diag(const mb_gesture_sm_ctx_t *ctx,
                            mb_gesture_sm_diag_t *diag);

/* 返回当前事件队列中待消费事件数 */
uint8_t mb_gesture_sm_get_queue_count(const mb_gesture_sm_ctx_t *ctx);

#ifdef __cplusplus
}
#endif
#endif
