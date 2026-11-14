/*
 * MotionBeat 设备端固件 —— 板载屏幕（CO5300 390x450，QSPI，RGB565）
 *
 * 职责：只负责「把整屏像素送到屏幕」。画什么（反馈光斑、连击数）在 mb_fx 里，
 * 本模块不解释业务语义。
 *
 * 硬件事实：
 *   - 面板 CO5300，QSPI 四线，390x450，RGB565，TE 同步
 *   - 背光使能脚 PA01 由 BSP_LCD_PowerUp() 拉高；亮度走面板寄存器 0x51
 *   - 面板上电/复位在 rt_device_open("lcd") 里完成（异步，需等状态）
 *
 * 为什么是「整屏帧缓冲 + 一次提交」：
 *   实测按 32 行分条推送，每一条都要等一次 TE，整屏 15 条要 640 ms（≈1.5 fps），
 *   完全没法做动效。整屏一次 draw 只等一次 TE，实测约 40–70 ms（15–25 fps），
 *   足够做光斑扩散。
 *
 * 帧缓冲放在 PSRAM（L2_NON_RET_BSS_SECT，链接脚本落在 0x60000000 起的 8 MB）：
 *   PSRAM 是回写缓存，提交前必须 mpu_dcache_clean，否则 LCDC 的 DMA 读到的
 *   可能是旧数据。
 */

#ifndef MB_DISPLAY_H
#define MB_DISPLAY_H

#include <rtthread.h>

/* 打开屏幕：open + POWERON + 等面板初始化 + 清屏 + 开背光。
   失败返回负值，调用方应继续跑（屏幕不是功能必需）。 */
rt_err_t mb_display_init(void);

int        mb_display_ready(void);
rt_uint16_t mb_display_width(void);
rt_uint16_t mb_display_height(void);

/* 整屏帧缓冲（RGB565，行优先，w*h 个像素，小端）。调用方直接往上画。
   注意：改完之后必须调 mb_display_present() 才会出现在屏幕上。 */
rt_uint16_t *mb_display_fb(void);

/* 把帧缓冲整屏提交给面板。同步返回（DMA 已完成），耗时约 40–70 ms。 */
void     mb_display_present(void);

/* 帧缓冲填一个颜色并立即提交 */
void     mb_display_fill(rt_uint32_t rgb888);

/* 亮度 [0,100]：写面板寄存器；有 lcdlight 设备时一并写背光 PWM */
void     mb_display_set_brightness(rt_uint8_t percent);

/* 最近一次 present 的耗时（ms），用于性能观测 */
rt_uint32_t mb_display_last_present_ms(void);

/* 上电自检：红→绿→蓝→白→黑，每种 400 ms，串口逐条打印耗时 */
void     mb_display_selftest(void);

#endif /* MB_DISPLAY_H */
