/*
 * MotionBeat 设备端固件 —— 鼓点音效
 *
 * 把 drum_hit.wav（44.1 kHz / 16-bit / 单声道 / 312 ms）打成 C 数组直接播，
 * 不挂文件系统、不用 mp3ctrl：本工程只放这一个音效，走 PCM 直通最省事。
 *
 * 通路：audcodec（DAC）→ AUDPRC（TX 通道，做采样率转换/混音）→ 板载 Class-D（AW8155，PA42 使能）
 * 写数据靠 tx_complete 回调节流：DMA 每吃完一块，才写下一块。
 */

#ifndef MB_AUDIO_H
#define MB_AUDIO_H

#include <rtthread.h>

/* 找到设备并配好参数（不启动播放）。失败只打日志，游戏继续。 */
void mb_audio_init(void);

/* 非阻塞：请求播一次鼓点。正在播时从头重放（连击间隔可能小于 312 ms，
   丢一声会显得漏拍）。 */
void mb_audio_play_drum(void);

/* 观测：播完的次数 / 因忙重放的次数 */
rt_uint32_t mb_audio_played(void);
rt_uint32_t mb_audio_dropped(void);

#endif /* MB_AUDIO_H */
