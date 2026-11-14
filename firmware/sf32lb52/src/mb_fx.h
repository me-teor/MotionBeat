/*
 * MotionBeat 设备端固件 —— 屏幕动效
 *
 * 输入只有 FEEDBACK（grade + score）和 SET_STATE（每局重置），输出是屏幕上的
 * 三层同心扩散环 + 中央连击数（七段风格，等宽粗笔画）。
 *
 * 为什么不用逐像素软光斑：
 *   390x450 的软光斑每帧要 17 万像素带 sqrt 的混合，M33 上跑不到 30 fps。
 *   改成「Bresenham 圆环描边 + 少量混合」后，每帧只有约 2 万像素要写，
 *   帧耗时（渲染 + 提交）能压到 20–30 ms，跟面板 15 ms 的提交时间同量级。
 *
 * 颜色：每次命中的色相随机（手感的来源），grade 决定环的圈数/亮度，
 *       MISS 固定暗红并清零连击。
 */

#ifndef MB_FX_H
#define MB_FX_H

#include <rtthread.h>

/* 在 mb_display_init() 成功之后调用一次：创建渲染线程并铺一帧静态底图 */
void mb_fx_init(void);

/* FEEDBACK 到达：grade 见 pc-bridge 的 Grade（0=MISS 1=GOOD 2=GREAT 3=PERFECT） */
void mb_fx_on_feedback(rt_uint8_t grade, rt_uint16_t score);

/* 每局开始（SET_STATE 进入 PLAYING）：清零连击、清空环 */
void mb_fx_on_round_start(void);

/* 连击数（调试/观测用） */
rt_uint16_t mb_fx_combo(void);

#endif /* MB_FX_H */
