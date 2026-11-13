/*
 * MotionBeat 设备端固件 —— 鼓点音效（PCM 直通）
 *
 * 见 mb_audio.h。
 */

#include <rtthread.h>
#include <string.h>

#include "bf0_hal.h"
#include "drv_io.h"
#include <drivers/audio.h>

#include "sifli_aw8155.h"

#include "mb_audio.h"
#include "mb_drum.h"

#define DBG_TAG "MB-AUD"
#define DBG_LVL DBG_INFO
#include <rtdbg.h>

/* 每次写多少「帧」。DMA 缓冲 bufTxSize = CFG_AUDIO_RECORD_PIPE_SIZE*2 = 640 字节，
   TxCplt 回调每半个缓冲（320 字节）来一次，queue_buf 也只给半个缓冲的空间；
   写满 640 会越过 DMA 缓冲末尾，把后面的堆写坏（实测触发过 rt_free 的
   HEAP_MAGIC 断言）。所以一次只能写 320 字节 = 160 个 int16。

   采样是单调的，而实测播放端按双声道消费（帧率 = 44.1k），所以这里按帧写、
   每帧把同一个采样塞进左右两个声道：160 个 int16 = 80 帧。 */
#define MB_AUD_CHUNK_FRAMES 80
#define MB_AUD_VOLUME  (-12)        /* dB */

static rt_device_t g_codec = RT_NULL;
static rt_device_t g_prc   = RT_NULL;
static rt_bool_t   g_ready = RT_FALSE;

static rt_sem_t    g_req_sem;
static rt_sem_t    g_tx_sem;
static rt_bool_t   g_playing = RT_FALSE;

static rt_uint32_t g_played = 0;
static rt_uint32_t g_dropped = 0;

static struct rt_thread g_thr;
static rt_uint8_t g_stack[2048];

static rt_err_t tx_done(rt_device_t dev, void *buffer)
{
    rt_sem_release(g_tx_sem);
    return RT_EOK;
}

/* ------------------------------------------------------------------ */
/* 配置与启停                                                          */
/* ------------------------------------------------------------------ */

static void audio_configure(void)
{
    struct rt_audio_caps caps;
    struct rt_audio_sr_convert cfg;

    /* DAC 输出走 AUDPRC，而不是直接吃内存 */
    rt_device_control(g_codec, AUDIO_CTL_SETOUTPUT, (void *)AUDPRC_TX_TO_CODEC);
    memset(&caps, 0, sizeof(caps));
    caps.main_type = AUDIO_TYPE_OUTPUT;
    caps.sub_type = 1 << HAL_AUDCODEC_DAC_CH0;
    caps.udata.config.channels = 2;
    caps.udata.config.samplerate = DRUM_PCM_RATE;
    caps.udata.config.samplefmt = AUDIO_FMT_PCM_S16_LE;
    if (rt_device_control(g_codec, AUDIO_CTL_CONFIGURE, &caps) != RT_EOK)
        LOG_W("codec configure failed");

    /* AUDPRC：输出到 codec，单声道原样直通 */
    rt_device_control(g_prc, AUDIO_CTL_SETOUTPUT, (void *)AUDPRC_TX_TO_CODEC);
    cfg.channel = 2;
    cfg.source_sr = DRUM_PCM_RATE;
    cfg.dest_sr = DRUM_PCM_RATE;
    rt_device_control(g_prc, AUDIO_CTL_OUTPUTSRC, &cfg);

    caps.main_type = AUDIO_TYPE_SELECTOR;
    caps.sub_type = 0xFF;
    caps.udata.value = 0x5050;
    rt_device_control(g_prc, AUDIO_CTL_CONFIGURE, &caps);

    caps.main_type = AUDIO_TYPE_MIXER;
    caps.sub_type = 0xFF;
    caps.udata.value = 0x5050;
    rt_device_control(g_prc, AUDIO_CTL_CONFIGURE, &caps);

    caps.main_type = AUDIO_TYPE_OUTPUT;
    caps.sub_type = HAL_AUDPRC_TX_CH0;
    caps.udata.config.channels = 2;
    caps.udata.config.samplerate = DRUM_PCM_RATE;
    caps.udata.config.samplefmt = AUDIO_FMT_PCM_S16_LE;
    if (rt_device_control(g_prc, AUDIO_CTL_CONFIGURE, &caps) != RT_EOK)
        LOG_W("audprc configure failed");

    rt_device_control(g_codec, AUDIO_CTL_SETVOLUME, (void *)MB_AUD_VOLUME);
}

/* 流一直开着：只写数据、不反复 start/stop。
   实测「播完就停、下次再 start」在第二段之后就拿不到 TxCplt 回调了（卡在半个
   缓冲），所以改成常开流 + 静音垫底：空闲时写零、DAC 静音、功放断电，
   命中时解除静音、开功放、把鼓点塞进去。这样既没有重启时序问题，
   也不会在空闲时一直响。 */
static void audio_stream_start(void)
{
    int stream_codec, stream_prc;

    rt_device_control(g_codec, AUDIO_CTL_MUTE, (void *)1);

    stream_codec = AUDIO_STREAM_REPLAY | ((1 << HAL_AUDCODEC_DAC_CH0) << 8);
    stream_prc = AUDIO_STREAM_REPLAY | ((1 << HAL_AUDPRC_TX_CH0) << 8);

    rt_device_control(g_codec, AUDIO_CTL_START, &stream_codec);
    rt_device_set_tx_complete(g_prc, tx_done);
    rt_device_control(g_prc, AUDIO_CTL_START, &stream_prc);
}

static void amp_on(void)
{
    sifli_aw8155_start();
    rt_thread_mdelay(5);
    rt_device_control(g_codec, AUDIO_CTL_MUTE, (void *)0);
}

static void amp_off(void)
{
    rt_device_control(g_codec, AUDIO_CTL_MUTE, (void *)1);
    sifli_aw8155_stop();
}

/* ------------------------------------------------------------------ */
/* 播放线程：每被 DMA 要走 320 字节就补一块（命中时补鼓点，空闲补静音） */
/* ------------------------------------------------------------------ */

static rt_bool_t g_playing;
static volatile rt_bool_t g_retrig;   /* 正在响的时候又来一次命中：从头再放 */
static int       g_off;               /* 当前鼓点喂到第几个采样 */

static void write_frame_chunk(int *off)
{
    short stage[MB_AUD_CHUNK_FRAMES * 2];

    if (*off < DRUM_PCM_SAMPLES)
    {
        int n = DRUM_PCM_SAMPLES - *off;

        if (n > MB_AUD_CHUNK_FRAMES)
            n = MB_AUD_CHUNK_FRAMES;

        for (int i = 0; i < n; i++)
        {
            stage[2 * i] = drum_pcm[*off + i];
            stage[2 * i + 1] = drum_pcm[*off + i];
        }

        if (rt_device_write(g_prc, 0, stage, (rt_size_t)n * 2 * sizeof(short)) == 0)
            LOG_W("audio write failed at %d", *off);

        *off += n;
        return;
    }

    /* 静音垫底 */
    memset(stage, 0, sizeof(stage));
    rt_device_write(g_prc, 0, stage, sizeof(stage));
}

static void audio_thread_entry(void *arg)
{
    (void)arg;

    for (;;)
    {
        if (!g_playing && g_req_sem && rt_sem_trytake(g_req_sem) == RT_EOK)
        {
            g_playing = RT_TRUE;
            g_off = 0;
            amp_on();
        }
        else if (g_playing && g_retrig)
        {
            /* 连击很快时（间隔 < 312 ms）不丢这一声，直接从头再放 */
            g_retrig = RT_FALSE;
            g_off = 0;
        }

        write_frame_chunk(&g_off);

        if (rt_sem_take(g_tx_sem, rt_tick_from_millisecond(100)) != RT_EOK)
            LOG_W("tx timeout, dma stopped?");

        if (g_playing && g_off >= DRUM_PCM_SAMPLES)
        {
            /* 最后一块已经进 DMA，等它播完再收功放 */
            rt_sem_take(g_tx_sem, rt_tick_from_millisecond(100));
            amp_off();
            g_playing = RT_FALSE;
            g_played++;
        }
    }
}

/* ------------------------------------------------------------------ */
/* 对外接口                                                            */
/* ------------------------------------------------------------------ */

void mb_audio_init(void)
{
    g_codec = rt_device_find("audcodec");
    g_prc = rt_device_find("audprc");
    if (g_codec == RT_NULL || g_prc == RT_NULL)
    {
        LOG_W("no audio device (audcodec=%p audprc=%p)", g_codec, g_prc);
        return;
    }

    {
        rt_err_t e1 = rt_device_open(g_codec, RT_DEVICE_OFLAG_WRONLY);
        rt_err_t e2 = rt_device_open(g_prc, RT_DEVICE_OFLAG_WRONLY);

        if (e1 != RT_EOK || e2 != RT_EOK)
        {
            LOG_E("open audio device failed (codec=%d prc=%d)", e1, e2);
            return;
        }
    }

    audio_configure();

    g_req_sem = rt_sem_create("mbaudreq", 0, RT_IPC_FLAG_FIFO);
    g_tx_sem = rt_sem_create("mbaudtx", 0, RT_IPC_FLAG_FIFO);
    if (g_req_sem == RT_NULL || g_tx_sem == RT_NULL)
    {
        LOG_E("create audio sem failed");
        return;
    }

    audio_stream_start();

    rt_thread_init(&g_thr, "mbaud", audio_thread_entry, RT_NULL,
                   g_stack, sizeof(g_stack), 22, 10);
    rt_thread_startup(&g_thr);

    g_ready = RT_TRUE;
    LOG_I("audio ready: %d Hz stereo frames, %d mono samples (%.0f ms)",
          DRUM_PCM_RATE, DRUM_PCM_SAMPLES,
          1000.0 * DRUM_PCM_SAMPLES / DRUM_PCM_RATE);
}

void mb_audio_play_drum(void)
{
    if (!g_ready)
        return;

    if (g_playing)
    {
        /* 正在响：标记重放，不丢这一声 */
        g_retrig = RT_TRUE;
        g_dropped++;
        return;
    }

    rt_sem_release(g_req_sem);
}

rt_uint32_t mb_audio_played(void)
{
    return g_played;
}

rt_uint32_t mb_audio_dropped(void)
{
    return g_dropped;
}

#include <finsh.h>

static void mbaud(int argc, char **argv)
{
    int times = argc > 1 ? atoi(argv[1]) : 1;

    if (times < 1)
        times = 1;
    if (times > 5)
        times = 5;

    for (int i = 0; i < times; i++)
    {
        rt_kprintf("[mbaud] play %d/%d (played=%u dropped=%u)\n",
                   i + 1, times, g_played, g_dropped);
        mb_audio_play_drum();
    }
    rt_thread_mdelay(500 * times + 400);
    rt_kprintf("[mbaud] played=%u dropped=%u\n", g_played, g_dropped);
}
MSH_CMD_EXPORT(mbaud, play drum: mbaud [times]);
