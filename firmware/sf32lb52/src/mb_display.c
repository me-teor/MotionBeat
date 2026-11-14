/*
 * MotionBeat 设备端固件 —— 板载屏幕（CO5300 390x450，QSPI，RGB565）
 *
 * 见 mb_display.h 顶部的设计说明。
 */

#include <rtthread.h>
#include <rtdevice.h>
#include <board.h>
#include <string.h>

#include "drv_lcd.h"
#include "mem_section.h"
#include "bf0_hal.h"

#include "mb_display.h"

#define DBG_TAG "MB-DISP"
#define DBG_LVL DBG_INFO
#include <rtdbg.h>

#define MB_DISP_MAX_W   LCD_HOR_RES_MAX      /* 390 */
#define MB_DISP_MAX_H   LCD_VER_RES_MAX      /* 450 */

/* 351 KB，链接脚本把它放进 PSRAM 的 non-ret 段 */
L2_NON_RET_BSS_SECT_BEGIN(mb_disp_fb)
L2_NON_RET_BSS_SECT(mb_disp_fb,
                    ALIGN(64) static rt_uint16_t g_fb[MB_DISP_MAX_W * MB_DISP_MAX_H]);
L2_NON_RET_BSS_SECT_END

static rt_device_t g_lcd = RT_NULL;
static rt_uint16_t g_w = MB_DISP_MAX_W;
static rt_uint16_t g_h = MB_DISP_MAX_H;
static rt_uint8_t  g_brightness = 0;
static rt_bool_t   g_ready = RT_FALSE;
static rt_uint32_t g_present_ms = 0;

/* ------------------------------------------------------------------ */
/* 颜色                                                                */
/* ------------------------------------------------------------------ */

static rt_uint16_t rgb565(rt_uint32_t rgb888)
{
    rt_uint16_t r = (rgb888 >> 16) & 0xFF;
    rt_uint16_t g = (rgb888 >> 8) & 0xFF;
    rt_uint16_t b = rgb888 & 0xFF;
    return (rt_uint16_t)(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | ((b & 0xF8) >> 3));
}

/* ------------------------------------------------------------------ */
/* 访问器                                                              */
/* ------------------------------------------------------------------ */

rt_uint16_t *mb_display_fb(void)
{
    return g_fb;
}

rt_uint16_t mb_display_width(void)
{
    return g_w;
}

rt_uint16_t mb_display_height(void)
{
    return g_h;
}

int mb_display_ready(void)
{
    return g_ready;
}

rt_uint32_t mb_display_last_present_ms(void)
{
    return g_present_ms;
}

/* ------------------------------------------------------------------ */
/* 提交整屏                                                            */
/* ------------------------------------------------------------------ */

void mb_display_present(void)
{
    rt_tick_t t0;

    if (!g_ready)
        return;

    /* PSRAM 是回写缓存，DMA 之前把脏行刷回物理内存。 */
    mpu_dcache_clean(g_fb, (rt_uint32_t)(g_w * g_h * sizeof(rt_uint16_t)));

    t0 = rt_tick_get();

    rt_graphix_ops(g_lcd)->set_window(0, 0, g_w - 1, g_h - 1);
    rt_graphix_ops(g_lcd)->draw_rect((const char *)g_fb, 0, 0, g_w - 1, g_h - 1);

    g_present_ms = (rt_uint32_t)((rt_tick_get() - t0) * 1000 / RT_TICK_PER_SECOND);

    if (g_present_ms > 80)
        LOG_W("slow present %ums", g_present_ms);
}

/* ------------------------------------------------------------------ */
/* 整屏填充                                                            */
/* ------------------------------------------------------------------ */

void mb_display_fill(rt_uint32_t rgb888)
{
    rt_uint16_t color = rgb565(rgb888);
    rt_uint32_t word = ((rt_uint32_t)color << 16) | color;   /* 两个像素一次写 */
    rt_size_t   words = (rt_size_t)g_w * g_h / 2;
    rt_uint32_t *p = (rt_uint32_t *)g_fb;

    if (!g_ready)
        return;

    for (rt_size_t i = 0; i < words; i++)
        p[i] = word;

    mb_display_present();
}

/* ------------------------------------------------------------------ */
/* 亮度                                                                */
/* ------------------------------------------------------------------ */

void mb_display_set_brightness(rt_uint8_t percent)
{
    rt_device_t light;

    if (percent > 100)
        percent = 100;

    if (g_lcd != RT_NULL)
        rt_device_control(g_lcd, RTGRAPHIC_CTRL_SET_BRIGHTNESS, &percent);

    /* 背光 PWM 在本板上没真的接到 PA01（板级把它当 GPIO 使能脚拉了高），
       有 lcdlight 设备就顺手设一下，没有也不算错。 */
    light = rt_device_find("lcdlight");
    if (light != RT_NULL)
        rt_device_write(light, 0, &percent, 1);

    g_brightness = percent;
}

/* ------------------------------------------------------------------ */
/* 初始化                                                              */
/* ------------------------------------------------------------------ */

static rt_err_t wait_initialized(void)
{
    /* open 是异步的：面板驱动里有 SLEEP_OUT 120 ms + DISPLAY_ON 70 ms 的等待。 */
    for (int i = 0; i < 200; i++)
    {
        LCD_DrvStatusTypeDef st = LCD_STATUS_NONE;

        if (rt_device_control(g_lcd, RTGRAPHIC_CTRL_GET_STATE, &st) != RT_EOK)
            break;
        if (st == LCD_STATUS_INITIALIZED || st == LCD_STATUS_DISPLAY_ON)
            return RT_EOK;
        if (st == LCD_STATUS_NOT_FIND_LCD)
            return -RT_ERROR;

        rt_thread_mdelay(5);
    }
    return -RT_ETIMEOUT;
}

rt_err_t mb_display_init(void)
{
    struct rt_device_graphic_info info;
    rt_uint16_t fmt = RTGRAPHIC_PIXEL_FORMAT_RGB565;

    g_lcd = rt_device_find("lcd");
    if (g_lcd == RT_NULL)
    {
        LOG_W("no 'lcd' device, display disabled");
        return -RT_ERROR;
    }

    if (rt_device_open(g_lcd, RT_DEVICE_OFLAG_RDWR) != RT_EOK)
    {
        LOG_E("open 'lcd' failed");
        g_lcd = RT_NULL;
        return -RT_ERROR;
    }

    if (rt_device_control(g_lcd, RTGRAPHIC_CTRL_POWERON, RT_NULL) != RT_EOK)
        LOG_W("POWERON returned error");

    if (wait_initialized() != RT_EOK)
    {
        LOG_E("panel did not finish init");
        rt_device_close(g_lcd);
        g_lcd = RT_NULL;
        return -RT_ERROR;
    }

    memset(&info, 0, sizeof(info));
    if (rt_device_control(g_lcd, RTGRAPHIC_CTRL_GET_INFO, &info) == RT_EOK)
    {
        if (info.width > 0 && info.height > 0 &&
            info.width <= MB_DISP_MAX_W && info.height <= MB_DISP_MAX_H)
        {
            g_w = info.width;
            g_h = info.height;
        }
        LOG_I("lcd %ux%u bpp=%u align=%u", info.width, info.height,
              info.bits_per_pixel, info.draw_align);
    }

    rt_device_control(g_lcd, RTGRAPHIC_CTRL_SET_BUF_FORMAT, &fmt);

    /* 关键时刻：驱动默认在 draw 超时时 RT_ASSERT(0)，整机停在那里，既不刷屏
       也不回 BLE，表现为「手表突然全无响应」。改成重试 + 超限才放弃屏幕，
       屏幕坏掉不该带走整局游戏。 */
    rt_device_control(g_lcd, SF_GRAPHIC_CTRL_ASSERT_IF_DRAWTIMEOUT, (void *)0);

    g_ready = RT_TRUE;

    /* 先清成黑并提交：第一次 draw 覆盖到最后一行时，驱动才会把 display 打开。 */
    mb_display_fill(0x000000);
    mb_display_set_brightness(60);

    LOG_I("display ready %ux%u present=%ums", g_w, g_h, g_present_ms);
    return RT_EOK;
}

/* ------------------------------------------------------------------ */
/* 自检：四色轮播                                                      */
/* ------------------------------------------------------------------ */

void mb_display_selftest(void)
{
    static const struct
    {
        const char *name;
        rt_uint32_t rgb;
    } steps[] =
    {
        { "red",   0xFF0000 },
        { "green", 0x00FF00 },
        { "blue",  0x0000FF },
        { "white", 0xFFFFFF },
    };

    if (!g_ready)
    {
        LOG_W("selftest skipped: display not ready");
        return;
    }

    for (rt_size_t i = 0; i < sizeof(steps) / sizeof(steps[0]); i++)
    {
        rt_tick_t t0 = rt_tick_get();

        mb_display_fill(steps[i].rgb);
        LOG_I("selftest %s: present=%ums total=%ums", steps[i].name,
              g_present_ms,
              (rt_uint32_t)((rt_tick_get() - t0) * 1000 / RT_TICK_PER_SECOND));
        rt_thread_mdelay(600);
    }
    /* 停在白色：让「屏幕是黑的」和「屏幕根本没亮」能一眼分开 */
    LOG_I("selftest done (holding white)");
}
