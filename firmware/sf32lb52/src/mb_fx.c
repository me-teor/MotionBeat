/*
 * MotionBeat 设备端固件 —— 屏幕动效（扩散环 + 连击数）
 *
 * 见 mb_fx.h 顶部的设计说明。
 */

#include <rtthread.h>
#include <string.h>
#include <stdlib.h>

#include "mb_display.h"
#include "mb_fx.h"

#define DBG_TAG "MB-FX"
#define DBG_LVL DBG_INFO
#include <rtdbg.h>

#define FX_FPS_PERIOD   16          /* 渲染节拍，实际受 present 限制 */

#define FX_RING_COUNT   3           /* 一次命中打三圈，错开启动 */
#define FX_RING_DELAY   110         /* 圈与圈之间的延迟 ms */
#define FX_RING_LIFE    620         /* 单圈寿命 ms */
#define FX_RING_MAX_R   215         /* 最大半径（短边的一半再大一点） */

#define FX_CORE_LIFE    260         /* 中心亮点的脉冲时长 */
#define FX_CORE_R       34

#define FX_COMBO_HOLD   4000        /* 连击数在最后一次命中后保留多久 */

/* ------------------------------------------------------------------ */
/* 像素工具                                                            */
/* ------------------------------------------------------------------ */

static rt_uint16_t g_w = 390, g_h = 450;
static rt_uint16_t *g_fb = RT_NULL;

static rt_uint16_t c565(rt_uint32_t rgb)
{
    return (rt_uint16_t)((((rgb >> 16) & 0xF8) << 8) |
                         (((rgb >> 8) & 0xFC) << 3) |
                         ((rgb & 0xF8) >> 3));
}

/* a: 0..16，16 = 完全覆盖 */
static inline rt_uint16_t mix565(rt_uint16_t bg, rt_uint16_t fg, int a)
{
    int br = (bg >> 11) & 0x1F, bgc = (bg >> 5) & 0x3F, bb = bg & 0x1F;
    int fr = (fg >> 11) & 0x1F, fgc = (fg >> 5) & 0x3F, fb = fg & 0x1F;

    br += ((fr - br) * a) >> 4;
    bgc += ((fgc - bgc) * a) >> 4;
    bb += ((fb - bb) * a) >> 4;

    return (rt_uint16_t)((br << 11) | (bgc << 5) | bb);
}

static inline void put_px(int x, int y, rt_uint16_t c, int a)
{
    if (x < 0 || y < 0 || x >= g_w || y >= g_h)
        return;
    if (a >= 16)
        g_fb[(rt_size_t)y * g_w + x] = c;
    else if (a > 0)
        g_fb[(rt_size_t)y * g_w + x] = mix565(g_fb[(rt_size_t)y * g_w + x], c, a);
}

static void fill_rect(int x0, int y0, int x1, int y1, rt_uint16_t c, int a)
{
    if (x1 < x0) { int t = x0; x0 = x1; x1 = t; }
    if (y1 < y0) { int t = y0; y0 = y1; y1 = t; }

    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++)
            put_px(x, y, c, a);
}

/* 背景：极暗的竖直渐变，避免纯黑看起来像「没开机」 */
static void draw_background(void)
{
    for (int y = 0; y < g_h; y++)
    {
        int t = y * 255 / (g_h - 1);
        int r = 10 - (t * 6 / 255);
        int g = 14 - (t * 9 / 255);
        int b = 26 - (t * 16 / 255);
        rt_uint16_t c = (rt_uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
        rt_uint16_t *row = g_fb + (rt_size_t)y * g_w;

        for (int x = 0; x < g_w; x++)
            row[x] = c;
    }
}

/* ------------------------------------------------------------------ */
/* 圆环                                                                */
/* ------------------------------------------------------------------ */

/* Bresenham 八分圆；thickness 用「多画几圈同心圆」实现 */
static void draw_circle(int cx, int cy, int r, int thickness, rt_uint16_t c, int a)
{
    for (int k = 0; k < thickness; k++, r--)
    {
        int x = 0, y = r, d = 3 - 2 * r;

        if (r <= 0)
            break;

        while (x <= y)
        {
            put_px(cx + x, cy + y, c, a);
            put_px(cx - x, cy + y, c, a);
            put_px(cx + x, cy - y, c, a);
            put_px(cx - x, cy - y, c, a);
            put_px(cx + y, cy + x, c, a);
            put_px(cx - y, cy + x, c, a);
            put_px(cx + y, cy - x, c, a);
            put_px(cx - y, cy - x, c, a);

            if (d < 0)
                d += 4 * x + 6;
            else
            {
                d += 4 * (x - y) + 10;
                y--;
            }
            x++;
        }
    }
}

static void draw_disc(int cx, int cy, int r, rt_uint16_t c, int a)
{
    for (int dy = -r; dy <= r; dy++)
    {
        int half = 0;

        /* 整数开方：r <= 40，直接逐个减 */
        while ((half + 1) * (half + 1) + dy * dy <= r * r)
            half++;

        for (int x = cx - half; x <= cx + half; x++)
            put_px(x, cy + dy, c, a);
    }
}

/* ------------------------------------------------------------------ */
/* 七段数字                                                            */
/* ------------------------------------------------------------------ */

/* 连击数用的字形：SF Compact Rounded Bold 转成的 4bpp 位图（mb_digits.h，
   由 _work/tools/gen_digits.py 生成）。比七段/点阵都更像「一块表上的数字」。 */
#include "mb_digits.h"

static void draw_glyph(int x, int y, const mb_glyph_t *g, rt_uint16_t c, int a)
{
    int stride = (g->w + 1) / 2;

    for (int row = 0; row < MB_GLYPH_H; row++)
    {
        const rt_uint8_t *p = g->bits + (rt_size_t)row * stride;

        for (int col = 0; col < g->w; col++)
        {
            rt_uint8_t v = p[col >> 1];
            int alpha = (col & 1) ? (v & 0x0F) : (v >> 4);

            if (!alpha)
                continue;
            put_px(x + col, y + row, c, alpha * a / 15);
        }
    }
}

static void draw_number(int value, int cy, rt_uint16_t c, int a)
{
    int digits = value < 10 ? 1 : (value < 100 ? 2 : 3);
    int gap = 8;
    int total = gap * (digits - 1);
    int div[3];
    int y = cy - MB_GLYPH_H / 2;
    int x;

    if (value > 999)
        value = 999;

    /* div[i] = 第 i 位的权（最左位最大） */
    div[0] = 1;
    for (int k = 1; k < digits; k++)
        div[k] = div[k - 1] * 10;

    for (int i = 0; i < digits; i++)
        total += MB_DIGITS[(value / div[digits - 1 - i]) % 10].w;

    x = (g_w - total) / 2;

    for (int i = 0; i < digits; i++)
    {
        int d = (value / div[digits - 1 - i]) % 10;

        draw_glyph(x + 2, y + 3, &MB_DIGITS[d], 0x0000, 6);    /* 很轻的暗影 */
        draw_glyph(x, y, &MB_DIGITS[d], c, a);
        x += MB_DIGITS[d].w + gap;
    }
}

/* ------------------------------------------------------------------ */
/* 状态                                                                */
/* ------------------------------------------------------------------ */

typedef struct
{
    rt_bool_t   on;
    rt_uint32_t t0;
    rt_uint16_t color;
    rt_uint16_t max_r;
} fx_ring_t;

static fx_ring_t      g_rings[FX_RING_COUNT];
static rt_uint32_t    g_core_t0;
static rt_uint16_t    g_core_color;
static rt_bool_t      g_core_on;

static rt_uint16_t    g_combo;
static rt_uint16_t    g_combo_color;
static rt_uint32_t    g_combo_t0;
static rt_uint32_t    g_now;


static struct rt_thread g_fx_thread;
static rt_uint8_t        g_fx_stack[3072];

static struct rt_mutex   g_lock;

/* 色相随机：LCG，够用且不比 rand() 差 */
static rt_uint32_t g_rand = 0x12345678;

static rt_uint32_t fx_rand(void)
{
    g_rand = g_rand * 1103515245u + 12345u;
    return (g_rand >> 16) & 0x7FFF;
}

static rt_uint16_t hue_color(rt_uint32_t hue /* 0..359 */)
{
    /* HSV(h, 1.0, 1.0) -> RGB888 */
    int h = (int)(hue % 360);
    int region = h / 60;
    int f = (h % 60) * 255 / 60;
    int r = 0, g = 0, b = 0;

    switch (region)
    {
    case 0: r = 255; g = f;   b = 0;   break;
    case 1: r = 255 - f; g = 255; b = 0; break;
    case 2: r = 0; g = 255; b = f;     break;
    case 3: r = 0; g = 255 - f; b = 255; break;
    case 4: r = f; g = 0; b = 255;     break;
    default: r = 255; g = 0; b = 255 - f; break;
    }

    return c565(((rt_uint32_t)(r & 0xFF) << 16) | ((rt_uint32_t)(g & 0xFF) << 8) | (b & 0xFF));
}

/* ------------------------------------------------------------------ */
/* 渲染                                                                */
/* ------------------------------------------------------------------ */

static rt_bool_t any_active(void)
{
    for (int i = 0; i < FX_RING_COUNT; i++)
    {
        if (!g_rings[i].on)
            continue;
        if ((rt_int32_t)(g_now - g_rings[i].t0) < FX_RING_LIFE)
            return RT_TRUE;
    }
    if (g_core_on && (rt_int32_t)(g_now - g_core_t0) < FX_CORE_LIFE)
        return RT_TRUE;
    return RT_FALSE;
}

static void draw_frame(void)
{
    int cx = g_w / 2, cy = g_h / 2;

    draw_background();

    /* 环：由内向外扩散，越外围越暗 */
    for (int i = 0; i < FX_RING_COUNT; i++)
    {
        fx_ring_t *r = &g_rings[i];
        rt_int32_t age;
        int prog, rad, alpha;

        if (!r->on)
            continue;

        age = (rt_int32_t)(g_now - r->t0);
        if (age < 0)
            continue;                       /* 还没到启动时刻 */
        if (age >= FX_RING_LIFE)
        {
            r->on = RT_FALSE;
            continue;
        }

        prog = (int)(age * 1000 / FX_RING_LIFE);          /* 0..999 */
        /* ease-out：一开始冲得快，后面慢慢停 */
        rad = r->max_r * (1000 - ((1000 - prog) * (1000 - prog) / 1000)) / 1000;
        alpha = 16 - (prog * 16 / 1000);
        alpha = alpha * alpha / 16;                        /* 尾段淡出更快 */

        draw_circle(cx, cy, rad, 3, r->color, alpha);
    }

    /* 中心脉冲 */
    if (g_core_on)
    {
        rt_int32_t age = (rt_int32_t)(g_now - g_core_t0);

        if (age < FX_CORE_LIFE)
        {
            int prog = (int)(age * 1000 / FX_CORE_LIFE);
            int rad = FX_CORE_R + prog * 30 / 1000;
            int fade = 16 - (prog * 16 / 1000);

            /* 三层同心圆堆出软一点的核心：外圈淡、内圈实，
               比一整块死色好看，也比逐像素径向渐变省得多 */
            draw_disc(cx, cy, rad, g_core_color, fade * 4 / 16);
            draw_disc(cx, cy, rad * 65 / 100, g_core_color, fade * 8 / 16);
            draw_disc(cx, cy, rad * 34 / 100, 0xFFFF, fade * 12 / 16);
        }
        else
            g_core_on = RT_FALSE;
    }

    /* 连击数 */
    if (g_combo > 0 &&
        (rt_int32_t)(g_now - g_combo_t0) < FX_COMBO_HOLD)
    {
        int age = (int)(g_now - g_combo_t0);
        int alpha = 16;

        if (age > FX_COMBO_HOLD - 600)
            alpha = (FX_COMBO_HOLD - age) * 16 / 600;

        draw_number(g_combo, cy, g_combo_color, alpha);
    }

    mb_display_present();
}

static void draw_idle(rt_uint32_t phase)
{
    int cx = g_w / 2, cy = g_h / 2;
    int tri = (int)(phase % 2000);          /* 0..1999 三角波，代替 sin */
    int breath, rad;

    if (tri > 1000)
        tri = 2000 - tri;                   /* 0..1000..0 */

    draw_background();

    /* 待机呼吸环：证明屏幕在活，不是冻在黑屏 */
    breath = 40 + tri * 46 / 1000;
    rad = 62 + tri * 18 / 1000;
    draw_circle(cx, cy, rad, 2, c565(0x1B3A66), breath > 60 ? 12 : 8);
    draw_disc(cx, cy, 5, c565(0x2A4A7A), 16);

    if (g_combo > 0)
        draw_number(g_combo, cy, g_combo_color, 6);

    mb_display_present();
}

static void fx_thread_entry(void *arg)
{
    rt_uint32_t loops = 0, worst_ms = 0, last_beat = 0;

    (void)arg;

    draw_idle(0);

    for (;;)
    {
        rt_uint32_t took, interval;
        rt_bool_t   anim;

        rt_mutex_take(&g_lock, RT_WAITING_FOREVER);
        loops++;
        g_now = (rt_uint32_t)(rt_tick_get() * 1000 / RT_TICK_PER_SECOND);

        anim = any_active();
        if (anim)
            draw_frame();
        else
            draw_idle(g_now % 2000);

        took = mb_display_last_present_ms();
        if (took > worst_ms)
            worst_ms = took;

        rt_mutex_release(&g_lock);

        /* 动画期间让 present 自己限速（一次提交 15–30 ms），待机时 10 fps */
        interval = anim ? 4 : 90;
        rt_thread_mdelay(interval);

        /* 心跳：每 10 s 一行，用来判断「屏幕卡死」发生在什么时候、当时多慢 */
        if ((rt_uint32_t)(g_now - last_beat) >= 10000)
        {
            last_beat = g_now;
            LOG_I("fx alive loops=%u worst_present=%ums", loops, worst_ms);
            worst_ms = 0;
        }
    }
}

/* ------------------------------------------------------------------ */
/* 对外接口                                                            */
/* ------------------------------------------------------------------ */

void mb_fx_init(void)
{
    if (!mb_display_ready())
    {
        LOG_W("display not ready, fx disabled");
        return;
    }

    g_fb = mb_display_fb();
    g_w = mb_display_width();
    g_h = mb_display_height();

    rt_mutex_init(&g_lock, "mbfx", RT_IPC_FLAG_FIFO);

    rt_thread_init(&g_fx_thread, "mbfx", fx_thread_entry, RT_NULL,
                   g_fx_stack, sizeof(g_fx_stack), 24, 10);
    rt_thread_startup(&g_fx_thread);

    LOG_I("fx started %ux%u", g_w, g_h);
}

void mb_fx_on_feedback(rt_uint8_t grade, rt_uint16_t score)
{
    rt_uint32_t hue;
    rt_uint16_t color;
    int max_r = FX_RING_MAX_R;

    if (!mb_display_ready())
        return;

    rt_mutex_take(&g_lock, RT_WAITING_FOREVER);

    g_now = (rt_uint32_t)(rt_tick_get() * 1000 / RT_TICK_PER_SECOND);

    switch (grade)
    {
    case 3: /* PERFECT */
        hue = fx_rand() % 360;
        color = hue_color(hue);
        max_r = FX_RING_MAX_R + 40;
        break;
    case 2: /* GREAT */
        hue = 140 + fx_rand() % 60;          /* 青绿 */
        color = hue_color(hue);
        max_r = FX_RING_MAX_R + 10;
        break;
    case 1: /* GOOD */
        hue = 200 + fx_rand() % 40;          /* 蓝 */
        color = hue_color(hue);
        break;
    default: /* MISS */
        color = c565(0x8B0000);
        max_r = FX_RING_MAX_R - 40;
        break;
    }

    if (grade == 0)
        g_combo = 0;
    else if (g_combo < 999)
        g_combo++;

    g_combo_color = color;
    g_combo_t0 = g_now;

    g_core_on = RT_TRUE;
    g_core_t0 = g_now;
    g_core_color = color;

    for (int i = 0; i < FX_RING_COUNT; i++)
    {
        g_rings[i].on = RT_TRUE;
        g_rings[i].t0 = g_now + i * FX_RING_DELAY;
        g_rings[i].color = color;
        g_rings[i].max_r = (rt_uint16_t)(max_r - i * 18);
    }

    rt_mutex_release(&g_lock);

    LOG_I("fx hit grade=%u score=%u combo=%u", grade, score, g_combo);
}

void mb_fx_on_round_start(void)
{
    if (!mb_display_ready())
        return;

    rt_mutex_take(&g_lock, RT_WAITING_FOREVER);

    g_combo = 0;
    g_combo_t0 = 0;
    g_core_on = RT_FALSE;
    for (int i = 0; i < FX_RING_COUNT; i++)
        g_rings[i].on = RT_FALSE;

    rt_mutex_release(&g_lock);

    LOG_I("fx round start, combo reset");
}

rt_uint16_t mb_fx_combo(void)
{
    return g_combo;
}

/* ------------------------------------------------------------------ */
/* 调试命令（msh）                                                     */
/*                                                                     */
/*   mbfx           打一次 PERFECT                                     */
/*   mbfx 1 5       打 5 次 GOOD                                       */
/*   mbfx 0         打一次 MISS（连击清零）                            */
/*   mbfx 9 4       每 400 ms 打一次 PERFECT，共 4 次（看动画节奏）    */
/* ------------------------------------------------------------------ */

#include <finsh.h>

static void mbfx(int argc, char **argv)
{
    int grade = argc > 1 ? atoi(argv[1]) : 3;
    int times = argc > 2 ? atoi(argv[2]) : 1;

    if (grade < 0 || grade > 3)
        grade = 3;
    if (times < 1)
        times = 1;
    if (times > 20)
        times = 20;

    for (int i = 0; i < times; i++)
    {
        mb_fx_on_feedback((rt_uint8_t)grade, (rt_uint16_t)(100 + i * 10));
        rt_kprintf("[mbfx] fired grade=%d (%d/%d) combo=%d\n", grade, i + 1, times, g_combo);
        if (i + 1 < times)
            rt_thread_mdelay(400);
    }
}
MSH_CMD_EXPORT(mbfx, trigger screen fx: mbfx [grade 0-3] [times]);

/* ------------------------------------------------------------------ */
/* 调试命令：把当前帧缓冲降采样成 ASCII，直接看布局对不对              */
/*   mbfb            48x27 灰度字符                                    */
/*   mbfb 1          打一次 PERFECT，等 120 ms 再 dump（看动画中间态）  */
/* ------------------------------------------------------------------ */

static void mbfb(int argc, char **argv)
{
    static const char ramp[] = " .:-=+*#%@";
    const int cols = argc > 2 ? atoi(argv[2]) : 64;
    const int rows = cols * 450 / 390 / 2;

    if (argc > 1 && atoi(argv[1]) != 0)
    {
        mb_fx_on_feedback(3, 0);
        rt_thread_mdelay(120);
    }

    if (!mb_display_ready())
    {
        rt_kprintf("display not ready\n");
        return;
    }

    g_fb = mb_display_fb();

    rt_kprintf("fb %ux%u present=%ums combo=%u\n", g_w, g_h,
               mb_display_last_present_ms(), g_combo);
    rt_kprintf("px(10,10)=%04x px(c)=%04x px(10,h-10)=%04x\n",
               g_fb[10 * g_w + 10],
               g_fb[(g_h / 2) * g_w + g_w / 2],
               g_fb[(g_h - 10) * g_w + 10]);

    for (int ry = 0; ry < rows; ry++)
    {
        char line[160];
        int y0 = ry * g_h / rows;
        int y1 = (ry + 1) * g_h / rows;

        if (y1 <= y0)
            y1 = y0 + 1;

        for (int rx = 0; rx < cols; rx++)
        {
            int x0 = rx * g_w / cols;
            int x1 = (rx + 1) * g_w / cols;
            int best = 0;

            if (x1 <= x0)
                x1 = x0 + 1;

            /* 取块内最大亮度：细线（2–3 px 的环）用平均值会被抹掉 */
            for (int y = y0; y < y1; y++)
                for (int x = x0; x < x1; x++)
                {
                    rt_uint16_t c = g_fb[(rt_size_t)y * g_w + x];
                    int r = (c >> 11) & 0x1F, g = (c >> 5) & 0x3F, b = c & 0x1F;
                    int lum = (r * 8 * 77 + g * 4 * 151 + b * 8 * 28) >> 8;

                    if (lum > best)
                        best = lum;
                }

            line[rx] = ramp[best * 9 / 255 > 9 ? 9 : best * 9 / 255];
        }
        line[cols] = 0;
        rt_kprintf("%s\n", line);
    }
    rt_kprintf("end\n");
}
MSH_CMD_EXPORT(mbfb, dump framebuffer as ascii: mbfb [1=fire first]);

