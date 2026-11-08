"""R2 busy 路径实测探针

目的：让 SDK 的 TX 窗口（MAX_NUM_OF_TX_PKT=8）与缓存队列
（SIBLES_MAX_WR_NODE=20）同时打满，触发 mb_ble_send 返回
MB_BLE_ERR_BUSY，验证板端 cnt_busy 计数正确、且丢帧后 seq
仍然连续（seq_begin/seq_end 保证「拿不到锁就整帧不发」）。

策略：
1. 正常握手 + 订阅 notify（保持链路健康）。
2. CONFIG 切到 200 Hz + SET_STATE stream=1。
3. PC 侧以 50 Hz 持续下发 SYNC_REQ/CONFIG，制造 worker 线程
   与采样线程对 g_tx_lock / g_seq_lock 的竞争。
4. 同时故意**不消费**上行通知（不调 _on_notify 的帧处理），
   让 SDK 的 notify 确认堆积、TX 窗口耗尽。
5. 持续 10 s 后优雅断开，读串口 link-down 行的 busy= 值。

预期：busy > 0；PC 侧收到的帧 seq 无缺口；板端不崩、不重启、
断连后仍可重连。
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mb_protocol as P
from mb_ble_test import Link, Fail, pc_ms, SVC_UUID, NAME_PREFIX, TX_UUID, INFO_UUID
from mb_ble_test import scan_for_watch
from bleak import BleakClient

PROBE_SECONDS = 10
DOWNLINK_HZ = 50
SAMPLE_HZ = 200


def log(msg):
    print(f"[{time.monotonic():.2f}] {msg}", flush=True)


async def run_probe():
    link = Link(verbose=True)

    # --- 手动连接（复用 scan_for_watch，但跳过 start_notify）---
    class Args:
        scan_timeout = 10
    args = Args()

    dev, dev_adv, n_cand, rounds = await scan_for_watch(link, args)
    log(f"命中 {dev.address} name={dev.name!r} rssi={dev_adv.rssi}")

    link.client = BleakClient(dev.address, timeout=20.0,
                              disconnected_callback=link._on_disc)
    await link.client.connect()
    log(f"已连接 mtu={link.client.mtu_size}")

    # 读 HELLO 确认链路正常
    raw = bytes(await link.client.read_gatt_char(INFO_UUID))
    m = P.parse_frame(raw)
    log(f"HELLO boot_id={m['boot_id']} device_id={m['device_id']}")

    # **订阅 notify 但丢弃所有帧**：让 SDK 认为有人在听，
    # 但 PC 侧不做任何 ACK/解析，模拟"消费慢"的客户端。
    discard_count = 0

    def discard_notify(_sender, data):
        nonlocal discard_count
        discard_count += 1
        # 故意不调 link._on_notify → pending futures 不会被满足，
        # 但 SDK 已经发出了 notify，窗口被占用。

    await link.client.start_notify(TX_UUID, discard_notify)
    log("已订阅 TX notify（丢弃模式，不消费帧）")

    # CONFIG 200 Hz
    seq = link.next_seq()
    cfg_frame = P.make_frame(P.T_CONFIG, seq, pc_ms() & 0xFFFFFFFF,
                             P.payload_config(SAMPLE_HZ, 1), True)
    await link.write_raw(cfg_frame)
    log(f"CONFIG hz={SAMPLE_HZ} sent")
    await asyncio.sleep(0.1)

    # SET_STATE state=PLAYING(2) stream=1（参数顺序：round, epoch, state, stream, player）
    seq = link.next_seq()
    ss_frame = P.make_frame(P.T_SET_STATE, seq, pc_ms() & 0xFFFFFFFF,
                            P.payload_set_state(1, 1, 2, 1, 0), True)
    await link.write_raw(ss_frame)
    log("SET_STATE PLAYING stream=1 sent")
    await asyncio.sleep(0.3)

    # 持续下发命令制造竞争
    downlink_interval = 1.0 / DOWNLINK_HZ
    deadline = time.monotonic() + PROBE_SECONDS
    sent = 0
    timeouts = 0
    write_errors = 0
    while time.monotonic() < deadline:
        try:
            seq = link.next_seq()
            if sent % 2 == 0:
                frame = P.make_frame(P.T_SYNC_REQ, seq, pc_ms() & 0xFFFFFFFF,
                                     b'\x00' * 12, True)
            else:
                frame = P.make_frame(P.T_CONFIG, seq, pc_ms() & 0xFFFFFFFF,
                                     P.payload_config(SAMPLE_HZ, 1), True)
            await asyncio.wait_for(
                link.client.write_gatt_char(
                    "7d2c1002-4b65-4d42-8c10-48b5c93a0100",
                    frame, response=True),
                timeout=0.2)
            sent += 1
        except asyncio.TimeoutError:
            timeouts += 1
        except Exception as e:
            write_errors += 1
            if write_errors <= 3:
                log(f"下行异常 #{write_errors}: {e}")
        await asyncio.sleep(max(0, downlink_interval - 0.002))

    log(f"== 探针结束: {PROBE_SECONDS}s ==")
    log(f"   下行发送: {sent} 条, 超时: {timeouts}, 错误: {write_errors}")
    log(f"   PC 侧丢弃的上行帧: {discard_count}")
    log(f"   link.frames (应为 0): {len(link.frames)}")
    log(f"   link.errors: {len(link.errors)}")

    # 优雅收尾：停流 + 断开
    try:
        seq = link.next_seq()
        stop_frame = P.make_frame(P.T_SET_STATE, seq, pc_ms() & 0xFFFFFFFF,
                                  P.payload_set_state(1, 1, 0, 0, 0), True)
        await asyncio.wait_for(
            link.client.write_gatt_char(
                "7d2c1002-4b65-4d42-8c10-48b5c93a0100",
                stop_frame, response=True),
            timeout=1.0)
        log("SET_STATE stream=0 sent")
    except Exception as e:
        log(f"收尾写失败（可接受）: {e}")

    await asyncio.sleep(0.5)
    link.closing = True
    await link.client.disconnect()
    log("探针完成。请读串口日志中的 'link down:' 行获取 busy= 值。")


if __name__ == "__main__":
    asyncio.run(run_probe())
