/*
 * 52x 芯片（Rev < A4）的 LCPU 镜像安装。
 *
 * SDK 把这份实现放在 middleware/bluetooth/patch/sf32lb52/lcpu_install.c，
 * 但那个目录不在任何 SConscript 的编译列表里，而且整文件编进来会与
 * drivers/cmsis/sf32lb52x/lcpu_patch.c 抢 lcpu_patch_install / g_lcpu_patch_bin
 * 等符号（重复定义）。这里只取其中唯一缺的那一块：g_lcpu_bin 的搬运。
 *
 * drivers/cmsis/sf32lb52x/bf0_lcpu_init.c 里 lcpu_img_install 是 __WEAK 空函数，
 * 本文件给出强定义覆盖它，否则蓝牙核拿不到代码，BLE 永远等不到 POWER_ON。
 */

#include "rtconfig.h"
#include <string.h>
#include <stdint.h>

#include "bf0_hal.h"
#include "mem_map.h"
#include "sf32lb52_lcpu.h"

void lcpu_img_install(void)
{
    if (__HAL_SYSCFG_GET_REVID() < HAL_CHIP_REV_ID_A4)
        memcpy((void *)(HCPU_LCPU_CODE_START_ADDR), g_lcpu_bin, sizeof(g_lcpu_bin));
}
