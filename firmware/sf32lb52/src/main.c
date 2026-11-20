/*
 * MotionBeat 设备端固件 —— 传感器数据出口
 *
 * 职责边界（见 README 的模块分工）：
 *   本文件只负责把六轴 IMU 读数打包成定长二进制帧，交给下游管道。
 *   不做动作识别、不做评分、不做滤波、不做谱面。
 *
 * 帧格式见 docs/01-接口契约.md，实现必须与文档逐字节一致。
 */

#include <rtthread.h>
#include <rtdevice.h>
#include <board.h>
#include <string.h>

#include "bf0_hal.h"
#include "drv_io.h"
#include "drivers/rt_drv_pwm.h"

#include "st_lsm6dsl_sensor_v1.h"
#include "mb_ble.h"
#include "mb_proto.h"
#include "mb_display.h"
#include "mb_fx.h"
#include "gesture_rt.h"
#include "gesture_state_machine.h"

/* ------------------------------------------------------------------ */
/* 可配置项                                                            */
/* ------------------------------------------------------------------ */

/*
 * 量程与 ODR 的决策权在算法侧（C），不在 B 侧。
 * 两项均写 0 = 不修改，沿用 SDK 驱动默认值：
 *   LSM6DSL_Init() 内置 acc_odr = 104Hz、加速度满量程 ±2g、陀螺满量程 ±2000dps
 * C 若实测认为满量程不足（挥臂动作会把加速度顶到 ±2g 削平），
 * 把 MB_ACC_RANGE_MG 改成 4000 / 8000 / 16000 即可，无需改动其他代码。
 */
#define MB_ACC_RANGE_MG     0       /* 0 = 不修改；否则 2000/4000/8000/16000 */
#define MB_ACC_ODR_HZ       0       /* 0 = 不修改；否则 26/104/208/416/833/1660 */

/* 采样周期。50Hz 名义值；实际间隔受调度与 I2C 事务影响，
 * 按裁决不做等间隔保证，时间戳如实反映读取时刻。 */
#define MB_SAMPLE_PERIOD_MS 20

/* 连续读取失败多少次后判定传感器异常并上报 */
#define MB_FAIL_LIMIT       10

/* 开机跑一次四色轮播，确认面板通路（黑屏排查用）。
   确认过之后改成 0，屏幕就只显示业务内容。 */
#define MB_DISPLAY_BOOT_TEST 0

/* 手势识别：采样间隔超过此值（ms）则窗口失效，需重新收集 73 个连续样本 */
#define MB_GESTURE_MAX_GAP_MS    50
/* 诊断汇总周期：每 N 帧打印一次统计，避免影响采样时序 */
#define MB_GESTURE_DIAG_PERIOD   1000

/* ------------------------------------------------------------------ */
/* 帧结构（24 字节，小端）                                             */
/* ------------------------------------------------------------------ */

#define MB_FRAME_MAGIC      0x4D42u     /* 内存字节序 'B','M' */
#define MB_FRAME_VERSION    1u
#define MB_FRAME_TYPE_IMU   0x01u
#define MB_FRAME_LEN        24

#pragma pack(push, 1)
typedef struct
{
    rt_uint16_t magic;      /* +0  固定 0x4D42 */
    rt_uint8_t  version;    /* +2  帧版本，当前 1 */
    rt_uint8_t  type;       /* +3  0x01 = IMU 数据帧 */
    rt_uint16_t seq;        /* +4  自增序号，回绕；用于丢包统计 */
    rt_uint32_t t_ms;       /* +6  设备单调毫秒时基，上电起算 */
    rt_int16_t  ax;         /* +10 单位 0.001 g */
    rt_int16_t  ay;         /* +12 */
    rt_int16_t  az;         /* +14 */
    rt_int16_t  gx;         /* +16 单位 0.1 dps */
    rt_int16_t  gy;         /* +18 */
    rt_int16_t  gz;         /* +20 */
    rt_uint16_t crc16;      /* +22 覆盖 +0..+21，CRC-16/CCITT-FALSE */
} mb_frame_t;
#pragma pack(pop)

/* 编译期确认帧长没被填充字节撑大 */
typedef char mb_frame_size_check[(sizeof(mb_frame_t) == MB_FRAME_LEN) ? 1 : -1];

/* ------------------------------------------------------------------ */
/* 内部状态                                                            */
/* ------------------------------------------------------------------ */

static rt_device_t g_acc_dev = RT_NULL;
static rt_device_t g_gyro_dev = RT_NULL;
static rt_uint16_t g_seq = 0;
static rt_uint32_t g_tick_ms = 0;   /* 本帧时间戳，由采集处写入 */

/* 手势识别上下文和最新结果 */
static mb_gesture_rt_ctx_t g_gesture_ctx;
static mb_gesture_result_t g_gesture_result;
static int g_gesture_have_result = 0;

/* 手势动作状态机上下文 */
static mb_gesture_sm_ctx_t g_gesture_sm_ctx;

/* ------------------------------------------------------------------ */
/* CRC-16/CCITT-FALSE：poly 0x1021, init 0xFFFF, 不反射, 不异或输出     */
/* ------------------------------------------------------------------ */

static rt_uint16_t mb_crc16(const rt_uint8_t *buf, rt_size_t len)
{
    rt_uint16_t crc = 0xFFFFu;
    for (rt_size_t i = 0; i < len; i++)
    {
        crc ^= (rt_uint16_t)buf[i] << 8;
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x8000u) ? (rt_uint16_t)((crc << 1) ^ 0x1021u) : (rt_uint16_t)(crc << 1);
    }
    return crc;
}

/* ------------------------------------------------------------------ */
/* 标量裁剪                                                            */
/* ------------------------------------------------------------------ */

static rt_int16_t sat_i16(rt_int32_t v)
{
    if (v > 32767)
        return 32767;
    if (v < -32768)
        return -32768;
    return (rt_int16_t)v;
}

/*
 * 陀螺原始单位是 mdps（LSM6DSL 满量程 2000dps 时灵敏度 70.000 mdps/LSB）。
 * 帧内用 0.1dps，除以 100，±2000dps 映射到 ±20000，未溢出。
 */
static rt_int16_t mdps_to_i16(rt_int32_t mdps)
{
    return sat_i16(mdps / 100);
}

/* ------------------------------------------------------------------ */
/* 时基                                                                */
/* ------------------------------------------------------------------ */

/*
 * 用 rt_tick_get() 折算毫秒。RT_TICK_PER_SECOND=1000 时可直接当作毫秒用，
 * 但保留折算以防 tick 频率被改。时间戳在读取传感器之前取，语义是
 * "本次采样发生的时刻"，不是发送时刻。
 */
static rt_uint32_t mb_now_ms(void)
{
    rt_tick_t tick = rt_tick_get();
    rt_uint32_t hz = RT_TICK_PER_SECOND;
    if (hz == 1000)
        return (rt_uint32_t)tick;
    return (rt_uint32_t)((rt_uint64_t)tick * 1000u / hz);
}

/* 手势推理耗时计时：基于 rt_tick_get 折算微秒 */
static uint32_t mb_gesture_tick_us_fw(void)
{
    rt_tick_t tick = rt_tick_get();
    rt_uint32_t hz = RT_TICK_PER_SECOND;
    return (uint32_t)((rt_uint64_t)tick * 1000000u / hz);
}

/* ------------------------------------------------------------------ */
/* 传感器                                                              */
/* ------------------------------------------------------------------ */

static rt_err_t mb_sensors_init(void)
{
    struct rt_sensor_config cfg;
    rt_memset(&cfg, 0, sizeof(cfg));

    HAL_PIN_Set(PAD_PA40, I2C3_SCL, PIN_PULLUP, 1);
    HAL_PIN_Set(PAD_PA39, I2C3_SDA, PIN_PULLUP, 1);

    cfg.intf.dev_name = "i2c3";
    cfg.intf.user_data = (void *)LSM6DSL_ADDR_DEFAULT;
    cfg.irq_pin.pin = RT_PIN_NONE;

    if (rt_hw_lsm6dsl_init("lsm6d", &cfg) != RT_EOK)
    {
        rt_kprintf("[IMU] init failed: rt_hw_lsm6dsl_init\n");
        return -RT_ERROR;
    }

    g_acc_dev = rt_device_find("acce_lsm");
    g_gyro_dev = rt_device_find("gyro_lsm");
    if (g_acc_dev == RT_NULL || g_gyro_dev == RT_NULL)
    {
        rt_kprintf("[IMU] device not found: acce=%p gyro=%p\n", g_acc_dev, g_gyro_dev);
        return -RT_ERROR;
    }

    if (rt_device_open(g_acc_dev, RT_DEVICE_FLAG_RDONLY) != RT_EOK ||
        rt_device_open(g_gyro_dev, RT_DEVICE_FLAG_RDONLY) != RT_EOK)
    {
        rt_kprintf("[IMU] open failed\n");
        return -RT_ERROR;
    }

    rt_device_control(g_acc_dev, RT_SENSOR_CTRL_SET_POWER, (void *)RT_SENSOR_POWER_NORMAL);
    rt_device_control(g_gyro_dev, RT_SENSOR_CTRL_SET_POWER, (void *)RT_SENSOR_POWER_NORMAL);

    if (MB_ACC_ODR_HZ > 0)
    {
        rt_device_control(g_acc_dev, RT_SENSOR_CTRL_SET_ODR, (void *)(rt_ubase_t)MB_ACC_ODR_HZ);
        rt_device_control(g_gyro_dev, RT_SENSOR_CTRL_SET_ODR, (void *)(rt_ubase_t)MB_ACC_ODR_HZ);
    }

    if (MB_ACC_RANGE_MG > 0)
        rt_device_control(g_acc_dev, RT_SENSOR_CTRL_SET_RANGE, (void *)(rt_ubase_t)MB_ACC_RANGE_MG);

    /* 读回传感器 info 作为基线参考（注意：SET_RANGE 只改硬件寄存器，
       不改 rt_sensor_info 里的 range_max/min，它们始终是初始化时的默认值）。 */
    {
        struct rt_sensor_info info;
        rt_memset(&info, 0, sizeof(info));
        if (rt_device_control(g_acc_dev, RT_SENSOR_CTRL_GET_INFO, &info) == RT_EOK)
            rt_kprintf("[IMU] acce info: model=%s range=[%d,%d] unit=%d\n",
                       info.model ? info.model : "?",
                       (int)info.range_min, (int)info.range_max, info.unit);
        rt_kprintf("[IMU] requested range=%d mg. Static noise will confirm HW setting.\n",
                   MB_ACC_RANGE_MG);
    }

    return RT_EOK;
}

/* ------------------------------------------------------------------ */
/* 一帧采样：读六轴，填帧                                              */
/* ------------------------------------------------------------------ */

static rt_err_t mb_sample(mb_frame_t *f)
{
    struct rt_sensor_data acc, gyr;

    /* 时间戳在总线事务之前取：宁可略早，不要晚于实际采样点。 */
    g_tick_ms = mb_now_ms();

    if (rt_device_read(g_acc_dev, 0, &acc, 1) != 1)
        return -RT_ERROR;
    if (rt_device_read(g_gyro_dev, 0, &gyr, 1) != 1)
        return -RT_ERROR;

    f->magic   = MB_FRAME_MAGIC;
    f->version = MB_FRAME_VERSION;
    f->type    = MB_FRAME_TYPE_IMU;
    f->seq     = g_seq++;
    f->t_ms    = g_tick_ms;

    /* acce 单位 mg（0.001 g），直接进 int16 */
    f->ax = sat_i16(acc.data.acce.x);
    f->ay = sat_i16(acc.data.acce.y);
    f->az = sat_i16(acc.data.acce.z);

    /* gyro 单位 mdps，转为 0.1 dps */
    f->gx = mdps_to_i16(gyr.data.gyro.x);
    f->gy = mdps_to_i16(gyr.data.gyro.y);
    f->gz = mdps_to_i16(gyr.data.gyro.z);

    f->crc16 = mb_crc16((const rt_uint8_t *)f, MB_FRAME_LEN - 2);
    return RT_EOK;
}

/* ------------------------------------------------------------------ */
/* 出口：当前阶段走串口，BLE 落地后替换此函数体                        */
/*                                                                     */
/* 串口行格式见 docs/01-接口契约.md §4：`MB <48 位十六进制>`           */
/* 这样 PC 端在 BLE 还没接通时就能先验证帧解析，契约与传输解耦。        */
/* ------------------------------------------------------------------ */

static void mb_emit(const mb_frame_t *f)
{
    const rt_uint8_t *p = (const rt_uint8_t *)f;
    char line[3 + MB_FRAME_LEN * 2 + 2];
    static const char hex[] = "0123456789abcdef";
    rt_size_t n = 0;

    line[n++] = 'M';
    line[n++] = 'B';
    line[n++] = ' ';
    for (rt_size_t i = 0; i < MB_FRAME_LEN; i++)
    {
        line[n++] = hex[(p[i] >> 4) & 0x0F];
        line[n++] = hex[p[i] & 0x0F];
    }
    line[n++] = '\n';
    line[n] = '\0';

    rt_kprintf("%s", line);
}

/* ------------------------------------------------------------------ */
/* 状态指示（无屏幕，用板载 RGB）                                      */
/* ------------------------------------------------------------------ */

#define MB_RGBLED_NAME  "rgbled"

static struct rt_device *g_rgb_dev = RT_NULL;

static void mb_led_init(void)
{
#ifdef SF32LB52X
    HAL_PIN_Set(PAD_PA32, GPTIM2_CH1, PIN_NOPULL, 1);            /* pwmt2_cc1 */
    HAL_PMU_ConfigPeriLdo(PMU_PERI_LDO3_3V3, true, true);        /* RGB 灯供电 */
#endif
    g_rgb_dev = rt_device_find(MB_RGBLED_NAME);
    if (g_rgb_dev == RT_NULL)
        rt_kprintf("[MotionBeat] WARN: rgbled not found, status led disabled\n");
}

static void mb_led(rt_uint32_t color_rgb)
{
    struct rt_rgbled_configuration cfg;

    if (g_rgb_dev == RT_NULL)
        return;
    cfg.color_rgb = color_rgb;
    rt_device_control(g_rgb_dev, PWM_CMD_SET_COLOR, &cfg);
}

#define MB_LED_BOOT   0x000020u     /* 蓝：初始化中 */
#define MB_LED_OK     0x002000u     /* 绿：采集中 */
#define MB_LED_FAIL   0x200000u     /* 红：传感器初始化失败 */
#define MB_LED_WARN   0x201000u     /* 琥珀：连续读失败 */

/* ------------------------------------------------------------------ */
/* 周期性延时：用绝对 tick 对齐                                         */
/*                                                                     */
/* 实测 rt_thread_mdelay(20) 只能保证「至少睡 20 ms」，循环体本身的     */
/* 执行时间（两次 I2C 事务 + 打印）会累积进周期，实测稳定在 21 ms，     */
/* 即 47.62 Hz 而非 50 Hz。按帧号推算时间会累积 5% 误差，故改为按绝对   */
/* tick 对齐：目标是恒定的时间栅格，单次超时则重新对齐而不补睡。        */
/* ------------------------------------------------------------------ */

static void mb_wait_next_tick(rt_tick_t *next_tick)
{
    rt_tick_t now;

    /* 周期来自协议层：CONFIG 改了采样率就立刻按新栅格对齐，不用重启 */
    *next_tick += rt_tick_from_millisecond(mb_proto_sample_period_ms());
    now = rt_tick_get();

    if ((rt_int32_t)(*next_tick - now) > 0)
        rt_thread_delay(*next_tick - now);
    else
        *next_tick = now;   /* 已经落后，重新对齐，不试图追赶 */
}

/* ------------------------------------------------------------------ */
/* 主循环                                                              */
/* ------------------------------------------------------------------ */

int main(void)
{
    rt_kprintf("\n[MotionBeat] device firmware start\n");
    rt_kprintf("[MotionBeat] serial frame = %d bytes, ble frame = %d bytes\n",
               MB_FRAME_LEN, MB_PROTO_FRAME_LEN);
    rt_kprintf("[MotionBeat] sample period = %d ms (CONFIG 可改)\n",
               MB_SAMPLE_PERIOD_MS);

    mb_led_init();
    mb_led(MB_LED_BOOT);

    /* 屏幕：失败不阻塞主链路，只打日志。 */
    if (mb_display_init() == RT_EOK)
    {
#if MB_DISPLAY_BOOT_TEST
        mb_display_selftest();
#endif
        mb_fx_init();
    }
    else
    {
        rt_kprintf("[MotionBeat] WARN: display unavailable, continuing headless\n");
    }

    if (mb_sensors_init() != RT_EOK)
    {
        mb_led(MB_LED_FAIL);
        rt_kprintf("[MotionBeat] SENSOR INIT FAIL\n");
        while (1)
            rt_thread_mdelay(1000);
    }

    rt_kprintf("[MotionBeat] SENSOR INIT PASS\n");
    mb_led(MB_LED_OK);

    /* 手势识别初始化：使用固件计时函数，采样间隔超 50ms 则窗口失效 */
    {
        mb_gesture_rt_config_t gcfg;
        mb_gesture_rt_default_config(&gcfg);
        gcfg.max_gap_ms  = MB_GESTURE_MAX_GAP_MS;
        gcfg.tick_us_fn  = mb_gesture_tick_us_fw;
        mb_gesture_rt_init(&g_gesture_ctx, &gcfg);
        rt_kprintf("[Gesture] init: max_gap=%u ms, window=%d, hz=%.2f\n",
                   gcfg.max_gap_ms, MB_GESTURE_WINDOW_SIZE, gcfg.sample_hz);
    }

    /* 手势动作状态机初始化：默认参数 arm=300 confirm=150 release=200 cooldown=300 */
    {
        mb_gesture_sm_config_t sm_cfg;
        mb_gesture_sm_default_config(&sm_cfg);
        mb_gesture_sm_init(&g_gesture_sm_ctx, &sm_cfg);
        rt_kprintf("[GestureSM] init: arm=%u confirm=%u release=%u cooldown=%u ms\n",
                   sm_cfg.arm_duration_ms, sm_cfg.confirm_duration_ms,
                   sm_cfg.release_duration_ms, sm_cfg.cooldown_ms);
    }

    /* BLE 传输层：广播 + GATT 服务。服务注册与广播在协议栈初始完成后
       由 mb_ble 自己触发，这里只负责把模块拉起来。 */
    mb_ble_init();

    /* 协议层：20 字节帧编解码 + 业务时序（CONFIG/SET_STATE/SYNC/STATUS/ACK）。
       自检只在栈上算字节，不触发任何发送，所以放在 BLE 上电之前也安全。 */
    mb_proto_init();
    if (mb_proto_selftest() != 0)
    {
        mb_led(MB_LED_FAIL);
        rt_kprintf("[MotionBeat] PROTOCOL SELFTEST FAIL\n");
        while (1)
            rt_thread_mdelay(1000);
    }

    mb_frame_t frame;
    rt_uint32_t frames = 0;
    rt_uint32_t fail_run = 0;
    rt_tick_t next_tick = rt_tick_get() + rt_tick_from_millisecond(MB_SAMPLE_PERIOD_MS);

    while (1)
    {
        if (mb_sample(&frame) == RT_EOK)
        {
            fail_run = 0;
            frames++;

            /* 规范第⑤条：stream=1 且 mode=RAW_IMU 时每个样本一帧、尽快 Notify。
               tick_ms 用采样时刻 frame.t_ms，不是这里的出队时刻。
               BLE 排在串口前面：串口一行 52 字符 ≈ 0.5 ms @1Mbaud 且是阻塞输出，
               放在前面会把这 0.5 ms 直接算进端到端延迟。 */
            if (mb_proto_streaming())
                mb_proto_send_imu(frame.t_ms, frame.ax, frame.ay, frame.az,
                                  frame.gx, frame.gy, frame.gz);

            mb_emit(&frame);

            /* 手势识别：推送原始 IMU 样本（mg / 0.1dps），轮询推理结果 */
            mb_gesture_rt_push_raw(&g_gesture_ctx, frame.t_ms,
                                   frame.ax, frame.ay, frame.az,
                                   frame.gx, frame.gy, frame.gz);
            if (mb_gesture_rt_poll(&g_gesture_ctx, &g_gesture_result))
            {
                g_gesture_have_result = 1;

                /* 推送推理结果到手势动作状态机。
                   infer_ts_ms 用触发推理的最后一个样本时间戳。 */
                mb_gesture_sm_update(&g_gesture_sm_ctx,
                                     g_gesture_result.class_id,
                                     g_gesture_result.confidence,
                                     mb_gesture_rt_get_last_infer_ms(&g_gesture_ctx),
                                     1);

                /* 处理动作事件队列：peek → send → consume 模式。
                   发送失败时保留队首事件，下次采样周期重试。
                   不在 ACTION_EVENTS 模式时消费并日志输出。 */
                mb_gesture_event_t sm_ev;
                uint8_t ev_max = mb_gesture_sm_get_queue_count(&g_gesture_sm_ctx);
                for (uint8_t ei = 0; ei < ev_max; ei++)
                {
                    if (!mb_gesture_sm_peek_event(&g_gesture_sm_ctx, &sm_ev))
                        break;

                    if (sm_ev.direction < 1 || sm_ev.direction > 4)
                    {
                        mb_gesture_sm_consume_event(&g_gesture_sm_ctx);
                        continue;
                    }

                    if (mb_proto_action_streaming())
                    {
                        rt_uint8_t action = (rt_uint8_t)sm_ev.direction;
                        rt_uint8_t conf = (rt_uint8_t)(sm_ev.confidence * 100.0f + 0.5f);
                        if (conf > 100) conf = 100;
                        rt_uint16_t event_id = (rt_uint16_t)(sm_ev.sequence & 0xFFFF);

                        int r = mb_proto_send_action_event(
                            sm_ev.event_timestamp_ms, event_id, action, conf);

                        if (r == MB_BLE_OK)
                            mb_gesture_sm_consume_event(&g_gesture_sm_ctx);
                        else
                            break;
                    }
                    else
                    {
                        static const char *sm_dir_names[] = {"NONE","UP","DOWN","LEFT","RIGHT"};
                        const char *dname = sm_dir_names[sm_ev.direction];
                        rt_kprintf("[GestureSM] EVENT: dir=%s seq=%u ts=%u conf=%.2f\n",
                                   dname, sm_ev.sequence,
                                   sm_ev.event_timestamp_ms, sm_ev.confidence);
                        mb_gesture_sm_consume_event(&g_gesture_sm_ctx);
                    }
                }
            }

            /* 周期性诊断汇总：不影响采样时序 */
            if (frames % MB_GESTURE_DIAG_PERIOD == 0)
            {
                mb_gesture_rt_diag_t gd;
                mb_gesture_rt_get_diag(&g_gesture_ctx, &gd);
                rt_kprintf("[Gesture] samples=%u inferences=%u "
                           "NONE=%u UP=%u DOWN=%u LEFT=%u RIGHT=%u "
                           "gaps=%u disc=%u lost=%u resets=%u "
                           "infer_avg=%lluus max=%uus "
                           "fill=%u valid=%u\n",
                           gd.total_samples, gd.total_inferences,
                           gd.pred_counts[0], gd.pred_counts[1],
                           gd.pred_counts[2], gd.pred_counts[3],
                           gd.pred_counts[4],
                           gd.sample_gaps, gd.discontinuities,
                           gd.estimated_lost_samples, gd.window_resets,
                           (unsigned long long)gd.infer_total_us,
                           gd.infer_max_us,
                           gd.window_fill, gd.window_valid);

                mb_gesture_sm_diag_t sm_diag;
                mb_gesture_sm_get_diag(&g_gesture_sm_ctx, &sm_diag);
                rt_kprintf("[GestureSM] state=%u trans=%u cand=%u confirm=%u "
                           "cancel=%u release=%u cd_reject=%u dup=%u blocked=%u "
                           "anomaly=%u invalid=%u q_ovf=%u q_cnt=%u "
                           "ev[UP=%u DOWN=%u LEFT=%u RIGHT=%u]\n",
                           (unsigned)mb_gesture_sm_get_state(&g_gesture_sm_ctx),
                           sm_diag.state_transitions, sm_diag.candidate_count,
                           sm_diag.confirmed_count, sm_diag.cancelled_count,
                           sm_diag.release_count, sm_diag.cooldown_rejects,
                           sm_diag.duplicate_blocks, sm_diag.blocked_directions,
                           sm_diag.time_anomalies, sm_diag.invalid_predictions,
                           sm_diag.queue_overflows,
                           (unsigned)mb_gesture_sm_get_queue_count(&g_gesture_sm_ctx),
                           sm_diag.event_counts[0], sm_diag.event_counts[1],
                           sm_diag.event_counts[2], sm_diag.event_counts[3]);

                mb_proto_diag_t pd;
                mb_proto_get_diag(&pd);
                rt_kprintf("[BLE] conn=%d sub=%d mode=%u state=%u stream=%u "
                           "sent=%u busy=%u "
                           "act_try=%u ok=%u fail=%u no_link=%u bad_dir=%u no_ctx=%u\n",
                           mb_ble_connected(), mb_ble_subscribed(),
                           (unsigned)pd.mode, (unsigned)pd.state, (unsigned)pd.stream,
                           (unsigned)mb_ble_sent_cnt(), (unsigned)mb_ble_busy_cnt(),
                           pd.cnt_action_try, pd.cnt_action_ok, pd.cnt_action_fail,
                           pd.cnt_action_no_link, pd.cnt_action_bad_dir,
                           pd.cnt_action_no_ctx);
            }
        }
        else
        {
            fail_run++;
            if (fail_run >= MB_FAIL_LIMIT)
            {
                mb_led(MB_LED_WARN);
                rt_kprintf("[MotionBeat] SENSOR READ FAIL x%u, frames=%u\n",
                           fail_run, frames);
                fail_run = 0;
            }
        }

        mb_wait_next_tick(&next_tick);
    }

    return 0;
}
