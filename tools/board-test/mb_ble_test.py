#!/usr/bin/env python3
"""MotionBeat BLE 链路全流程测试（PC 侧）

按 docs/protocol_v1.md 与 docs/03-BLE传输规则-D回复.md 的时序，把 B 侧固件从
握手到数据流跑一遍，产出可入库的实测数字：

  handshake  读 INFO -> 必须是一条完整 HELLO 帧（device_id / boot_id），复读一致
  sync       SYNC_REQ x N -> 估时钟偏移 θ 与往返 δ，取 δ 最小者做延迟基准
  rejects    14 条拒绝/重放路径：非法类型、预留字节、非法枚举、越界采样率、
             过期上下文、错误版本与短帧（必须静默丢弃）、重复请求回**原** ACK
  stream     CONFIG 改采样率热切换、SET_STATE stream=1 收 IMU、
             统计共用序号缺口 + 端到端延迟分位数 + 六轴量级、stream=0 后必须停

用法：
    python3 tools/mb_ble_test.py --phase all --seconds 15 --seconds100 8 \
        --out evidence/raw/ble_test.json
    python3 tools/mb_ble_test.py --phase handshake      # 快速冒烟
"""

import argparse
import asyncio
import json
import statistics
import struct
import sys
import time
from datetime import datetime

from bleak import BleakClient, BleakScanner

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import mb_protocol as P  # noqa: E402

NAME_PREFIX = "MotionBeat"
SVC_UUID = "7d2c1000-4b65-4d42-8c10-48b5c93a0100"
TX_UUID = "7d2c1001-4b65-4d42-8c10-48b5c93a0100"
RX_UUID = "7d2c1002-4b65-4d42-8c10-48b5c93a0100"
INFO_UUID = "7d2c1003-4b65-4d42-8c10-48b5c93a0100"


def pc_ms():
    """PC 侧单调毫秒；进帧时按规范截到 u32"""
    return time.perf_counter_ns() // 1_000_000


class Fail(Exception):
    """测试断言失败"""


class Link:
    """一条到手表的 BLE 链路 + 上行帧记录 + 按条件等帧"""

    def __init__(self, verbose=True):
        self.client = None
        self.frames = []        # [(pc_ms, raw)]，全部上行帧按到达顺序
        self.pending = []       # [(pred, Future)]
        self.theta = 0.0        # 设备时钟 - PC 时钟（ms）
        self.delta = None       # 同步往返 δ（ms）
        self.verbose = verbose
        self.down_seq = 0
        self.errors = []
        self.disconnected = False
        self.closing = False      # 自己主动断开时置位，避免把收尾误报成掉电
        self._t0 = time.monotonic()

    def log(self, *a):
        """每行带上工具启动以来的秒数。

        加这个是因为整轮实测花了 16 分钟，而所有 sleep 加起来只有 45 秒——
        不带时间戳根本看不出时间耗在哪个阶段。
        """
        if self.verbose:
            print(f"[{time.monotonic() - self._t0:7.2f}s]", *a, flush=True)

    # ---------------- 上行 ----------------

    def _on_notify(self, _sender, data):
        t = pc_ms()
        raw = bytes(data)
        self.frames.append((t, raw))
        try:
            m = P.parse_frame(raw)
        except P.ProtoError as e:
            self.errors.append(f"上行帧不合规 {raw.hex()}: {e}")
            self.log(f"  !! 上行帧不合规: {e}  raw={raw.hex()}")
            return
        for pred, fut in self.pending:
            if not fut.done() and pred(m, raw):
                fut.set_result((t, m, raw))

    async def wait_for(self, pred, timeout=1.5, what="", required=True):
        """等一条满足 pred(msg, raw) 的上行帧；required=False 时超时返回 None

        只用于**主动上报**的帧（如 STATUS）。凡是「发一条、等一条」都必须用
        transact()：写响应与对端响应可能在同一个连接事件里回来，先写再挂等待
        会漏掉通知——第一版就在这里 SYNC_RESP 超时，而板端日志显示它早已发出。
        """
        fut = asyncio.get_running_loop().create_future()
        self.pending.append((pred, fut))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            if required:
                raise Fail(f"等 {what} 超时 {timeout} s")
            return None
        finally:
            self.pending = [(p, f) for p, f in self.pending if f is not fut]

    async def transact(self, frame, pred, timeout=1.5, what="", required=True):
        """先挂等待、再写、后 await；返回 (pc_ms, msg, raw)，required=False 时可 None"""
        fut = asyncio.get_running_loop().create_future()
        self.pending.append((pred, fut))
        try:
            await self.write_raw(frame)
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            if required:
                raise Fail(f"等 {what} 超时 {timeout} s（帧已写出 {frame.hex()}）")
            return None
        finally:
            self.pending = [(p, f) for p, f in self.pending if f is not fut]

    def arm(self, pred):
        """写之前就挂好等待，返回 future；配 disarm 使用。

        一条命令触发**两条**上行帧时（SET_STATE 的 ACK + 立即补发的 STATUS），
        第二条同样可能与写响应落在同一个连接事件里，等 transact 返回再挂就晚了。
        实测：这么写之前量到 "ACK -> 991 ms 后 STATUS"，其实是漏掉了那条立即
        补发的、等到了下一秒的周期 STATUS。
        """
        fut = asyncio.get_running_loop().create_future()
        self.pending.append((pred, fut))
        return fut

    def disarm(self, fut):
        self.pending = [(p, f) for p, f in self.pending if f is not fut]

    # ---------------- 下行 ----------------

    def next_seq(self):
        self.down_seq = (self.down_seq + 1) & 0xFFFF
        return self.down_seq

    WRITE_TIMEOUT_S = 5.0

    def _on_disc(self, _client):
        """板子掉电/挂死/走远都会走到这里。

        长跑那轮 USB 串口从总线上掉线（Errno 6 Device not configured），板子
        随之断电、BLE 连接同时消失。没有这个回调，客户端会一直挂在
        write_gatt_char 上等一个永远不会来的写响应——那次卡了 4 分钟。
        """
        self.disconnected = True
        if self.closing:
            return          # phase_disconnect 自己调的 disconnect，正常收尾
        self.log(f"!! [{time.monotonic() - self._t0:.2f}s] BLE 连接断开"
                 f"（板子掉电/挂死/超出范围？）")

    async def write_raw(self, frame):
        """带超时的写。

        bleak 的 write_gatt_char(response=True) 自己不等超时：对端不回写响应，
        它就永久挂起。任何 PC 端客户端都得自己包一层超时。
        """
        if self.disconnected:
            raise Fail("连接已断开，无法下发")
        try:
            await asyncio.wait_for(
                self.client.write_gatt_char(RX_UUID, frame, response=True),
                self.WRITE_TIMEOUT_S)
        except asyncio.TimeoutError:
            raise Fail(f"GATT 写 {self.WRITE_TIMEOUT_S} s 无响应（板子掉电或挂死）；"
                       f"帧 {frame.hex()}")

    async def send(self, mtype, payload, ack_required=None, seq=None, tick=None):
        if seq is None:
            seq = self.next_seq()
        f = P.make_frame(mtype, seq,
                         (pc_ms() if tick is None else tick) & 0xFFFFFFFF,
                         payload, ack_required)
        await self.write_raw(f)
        return seq, f

    async def request(self, name, mtype, payload, want_result, want_detail=None,
                      seq=None, raw_override=None, timeout=1.5):
        """发一条要求 ACK 的帧，校验 ACK 的 result/detail，返回 (ACK 原始字节, rtt)

        raw_override 用于负例：帧本身故意不合规（预留标志位、错误版本…），
        此时 seq 从原始字节里抠出来，好知道该等哪一条 ACK。
        """
        t0 = pc_ms()
        if raw_override is not None:
            f = raw_override
            seq = P.parse_lenient_seq(f)
        else:
            if seq is None:
                seq = self.next_seq()
            f = P.make_frame(mtype, seq, t0 & 0xFFFFFFFF, payload, True)
        t, m, raw = await self.transact(
            f, lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq,
            timeout, f"{name} 的 ACK")
        ok = m["result_code"] == want_result and (
            want_detail is None or m["detail"] == want_detail)
        if m["ack_required"]:
            raise Fail(f"{name}: ACK 帧带了 ACK_REQUIRED")
        want_txt = P.RESULT_NAME[want_result] + (
            f" detail={want_detail}" if want_detail is not None else "")
        self.log(f"  {name:36s} -> {m['result']:13s} detail={m['detail']:2d} "
                 f"rtt={t - t0:4d} ms  {'OK' if ok else '期望 ' + want_txt}")
        if not ok:
            raise Fail(f"{name}: 期望 {want_txt}，实际 {m['result']} detail={m['detail']}")
        return raw, (t - t0)

    async def expect_no_ack(self, name, frame, wait=0.8):
        """发一帧不该被响应的东西，确认板端静默丢弃"""
        seq = P.parse_lenient_seq(frame)
        got = await self.transact(
            frame, lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq,
            wait, f"{name} 的 ACK", required=False)
        ok = got is None
        self.log(f"  {name:36s} -> 回 ACK={not ok}  {'OK（静默丢弃）' if ok else '规范要求丢弃'}")
        if not ok:
            raise Fail(f"{name}: 板端不该回 ACK")
        return ok


# ------------------------------------------------------------------ 阶段


async def scan_for_watch(link, args, rounds=3):
    """累积式扫描：一轮扫不到就再扫，最多 rounds 轮。

    为什么不用 BleakScanner.discover()：它只回每个设备最后一次广播，
    macOS 上 128 位服务 UUID 常被放在 scan-rsp 里，一次扫描窗口内
    可能只收到 ADV_IND 而没收到 SCAN_RSP，于是 service_uuids 是空的、
    名字又回落到缓存里的 SDK 默认名 SIFLI-BLE-DEV，两个判据同时失效。
    这里用 detection_callback 把每条广播都收下来，UUID / 广播名 /
    缓存名任一命中即算候选，并保留最强 RSSI 的那条。
    """
    seen = {}

    def match(d, adv):
        if SVC_UUID in (adv.service_uuids or []):
            return True
        for n in (adv.local_name, d.name):
            if n and n.startswith(NAME_PREFIX):
                return True
        return False

    for rnd in range(1, rounds + 1):
        seen.clear()

        # bleak 会检查回调签名，必须正好两个参数，不能用默认参数塞闭包变量
        def on_adv(d, adv):
            prev = seen.get(d.address)
            if prev is None or (adv.rssi or -999) > (prev[1].rssi or -999):
                seen[d.address] = (d, adv)

        scanner = BleakScanner(detection_callback=on_adv)
        await scanner.start()
        await asyncio.sleep(args.scan_timeout)
        await scanner.stop()

        cands = [(adv.rssi or -999, addr, d, adv)
                 for addr, (d, adv) in seen.items() if match(d, adv)]
        if cands:
            if len(cands) > 1:
                link.log(f"  !! 扫到 {len(cands)} 块手表，取 RSSI 最强的一块"
                         f"（多人场景必须按 device_id 选，不能按 RSSI）")
            cands.sort(key=lambda x: -x[0])
            for rssi, addr, d, adv in cands:
                link.log(f"  候选 {addr} name={d.name!r} local={adv.local_name!r} "
                         f"rssi={rssi} uuids={adv.service_uuids}")
            return cands[0][2], cands[0][3], len(cands), rnd

        link.log(f"  第 {rnd}/{rounds} 轮没命中（收到 {len(seen)} 个设备的广播："
                 f"{[(d.name or adv.local_name, adv.service_uuids) for d, adv in list(seen.values())[:6]]}）")

    raise Fail(f"{rounds} 轮扫描都没找到 svc={SVC_UUID} 或 name={NAME_PREFIX}*；"
               f"确认板子在广播（串口应打印 advertising as \"MotionBeat-xxxx\"）")


async def phase_connect(link, args):
    """按 128 位服务 UUID 选设备，名字只作辅助。

    实测坑：macOS/CoreBluetooth 有时把本机报成 SDK 默认名 `SIFLI-BLE-DEV`，
    而不是广播里的 `MotionBeat-xxxx`（scan-rsp 未被取到时回落到缓存名），
    按名字前缀扫描会直接漏掉设备。服务 UUID 是唯一可靠判据，但它在
    scan-rsp 里，所以扫描必须累积多轮（见 scan_for_watch）。
    PC 端（A/D）也必须按 UUID 或 HELLO.device_id 选表，不能按名字。
    """
    link.log(f"== 扫描 svc={SVC_UUID[:8]}… 或 name={NAME_PREFIX}* ==")
    dev, dev_adv, n_cand, rounds = await scan_for_watch(link, args)
    link.log(f"  命中 {dev.address} name={dev.name!r} rssi={dev_adv.rssi} "
             f"（第 {rounds} 轮，候选 {n_cand} 个）")

    link.client = BleakClient(dev.address, timeout=20.0,
                              disconnected_callback=link._on_disc)
    await link.client.connect()
    link.log(f"== 已连接 {dev.address}  mtu={link.client.mtu_size} ==")
    await link.client.start_notify(TX_UUID, link._on_notify)
    link.log("  已订阅 TX notify")
    link.dev_name, link.dev_addr = dev.name, dev.address
    link.rssi = dev_adv.rssi
    return {"address": dev.address, "name_reported_by_os": dev.name,
            "name_expected_prefix": NAME_PREFIX,
            "name_matches_expected": (dev.name or "").startswith(NAME_PREFIX),
            "candidates": n_cand, "scan_rounds": rounds, "rssi": link.rssi,
            "mtu": link.client.mtu_size,
            "adv_uuids": sorted(dev_adv.service_uuids),
            "adv_local_name": dev_adv.local_name,
            "adv_tx_power": getattr(dev_adv, "tx_power", None)}


async def phase_hello(link):
    link.log("== 读 INFO：必须是一条完整 HELLO 帧 ==")
    raw = bytes(await link.client.read_gatt_char(INFO_UUID))
    m = P.parse_frame(raw)
    link.log(f"  raw       = {raw.hex(' ').upper()}")
    link.log(f"  type={m['name']} seq={m['seq']} flags={m['flags']} tick={m['tick_ms']}")
    link.log(f"  device_id = {m['device_id']}   boot_id = {m['boot_id']}")
    if not (m["type"] == P.T_HELLO and m["flags"] == 0 and m["seq"] == 0):
        raise Fail(f"INFO 不是合规 HELLO 帧: {m}")
    if m["device_id"] == "0" * 16:
        raise Fail("device_id 全 0：板端没读到 public address")

    raw2 = bytes(await link.client.read_gatt_char(INFO_UUID))
    m2 = P.parse_frame(raw2)
    if m2["boot_id"] != m["boot_id"]:
        raise Fail(f"同一次上电内 boot_id 变了 {m['boot_id']} -> {m2['boot_id']}")
    if m2["device_id"] != m["device_id"]:
        raise Fail("device_id 不稳定")
    link.log(f"  复读一致：boot_id={m2['boot_id']}  tick {m['tick_ms']} -> {m2['tick_ms']}")
    return {"raw": raw.hex(), "device_id": m["device_id"], "boot_id": m["boot_id"],
            "tick_first": m["tick_ms"], "tick_second": m2["tick_ms"],
            "seq": m["seq"], "flags": m["flags"]}


async def phase_sync(link, n=5):
    link.log(f"== 时间同步：SYNC_REQ x{n} ==")
    samples = []
    for i in range(n):
        sync_id = 0x1000 + i
        t1 = pc_ms()
        f = P.make_frame(P.T_SYNC_REQ, link.next_seq(), t1 & 0xFFFFFFFF,
                         P.payload_sync_req(sync_id, t1 & 0xFFFFFFFF), False)
        t4, m, _raw = await link.transact(
            f, lambda mm, rr: mm["type"] == P.T_SYNC_RESP and mm["sync_id"] == sync_id,
            1.5, "SYNC_RESP")
        t2, t3 = m["dev_t2"], m["dev_t3"]
        theta = ((t2 - t1) + (t3 - t4)) / 2.0
        delta = (t4 - t1) - (t3 - t2)
        if m["pc_t1"] != (t1 & 0xFFFFFFFF):
            raise Fail(f"SYNC_RESP 没有原样回显 pc_t1：{m['pc_t1']} != {t1 & 0xFFFFFFFF}")
        if t3 < t2:
            raise Fail(f"t3({t3}) < t2({t2})：设备侧时间倒流")
        samples.append({"sync_id": sync_id, "t1": t1, "t2": t2, "t3": t3, "t4": t4,
                        "theta_ms": round(theta, 2), "delta_ms": round(delta, 2),
                        "dev_proc_ms": t3 - t2})
        link.log(f"  #{i} dev_t2={t2:9d} dev_t3={t3:9d} 设备内处理={t3 - t2:3d} ms  "
                 f"δ={delta:6.1f} ms  θ={theta:9.1f} ms")
        await asyncio.sleep(0.1)

    best = min(samples, key=lambda s: s["delta_ms"])
    link.theta, link.delta = best["theta_ms"], best["delta_ms"]
    spread = max(s["theta_ms"] for s in samples) - min(s["theta_ms"] for s in samples)
    link.log(f"  取 δ 最小者为基准：θ={link.theta:.2f} ms  δ={link.delta:.2f} ms  "
             f"θ 极差={spread:.2f} ms（越小说明同步越稳）")
    return {"samples": samples, "theta_ms": link.theta, "delta_ms": link.delta,
            "theta_spread_ms": round(spread, 2),
            "dev_proc_ms": [s["dev_proc_ms"] for s in samples]}


async def phase_rejects(link):
    link.log("== 拒绝路径与重放（stream=0，链路上只有 ACK 与每秒一条 STATUS）==")
    out = []

    async def case(name, mtype, payload, want, detail=None):
        raw, rtt = await link.request(name, mtype, payload, want, detail)
        out.append({"case": name, "ack": raw.hex(), "result": P.RESULT_NAME[want],
                    "detail": detail, "rtt_ms": rtt, "pass": True})

    # 未知类型走裸帧：make_frame 自己就会拒绝，负例必须绕开它
    raw, rtt = await link.request(
        "未知类型 0x0B", None, None, P.R_UNSUPPORTED, 4,
        raw_override=P.make_raw_frame((P.VERSION << 4) | 0x0B, P.F_ACK_REQUIRED,
                                      link.next_seq(), pc_ms()))
    out.append({"case": "未知类型 0x0B", "ack": raw.hex(), "rtt_ms": rtt, "pass": True})
    await case("IMU_SAMPLE 发到下行", P.T_IMU_SAMPLE, b"\x00" * 12, P.R_UNSUPPORTED, 7)
    await case("CONFIG 预留字节非 0", P.T_CONFIG,
               struct.pack("<HBB", 50, 1, 0) + b"\x00" * 7 + b"\x5A", P.R_BAD_PAYLOAD, 5)
    await case("CONFIG mode=9", P.T_CONFIG, P.payload_config(50, 9), P.R_BAD_PAYLOAD, 6)
    await case("CONFIG mode=ACTION_EVENTS", P.T_CONFIG, P.payload_config(50, 2),
               P.R_UNSUPPORTED)
    await case("CONFIG sample_hz=500", P.T_CONFIG, P.payload_config(500, 1), P.R_BAD_PAYLOAD)
    await case("CONFIG sample_hz=1", P.T_CONFIG, P.payload_config(1, 1), P.R_BAD_PAYLOAD)
    await case("CONFIG range_profile=1", P.T_CONFIG, P.payload_config(50, 1, 1),
               P.R_UNSUPPORTED)
    await case("SET_STATE stream=2", P.T_SET_STATE,
               struct.pack("<IHBBH2x", 1, 1, 2, 2, 0), P.R_BAD_PAYLOAD, 6)

    # 预留标志位非 0
    seq = link.next_seq()
    bad = bytearray(P.make_frame(P.T_CONFIG, seq, pc_ms(), P.payload_config(50, 1), True))
    bad[1] = 0x03
    # detail=3 是板端 MB_PARSE_FLAGS（见 mb_protocol.DETAIL_NAME）；
    # 第一版我按"预留位"猜成 2，实测打脸：2 是 MB_PARSE_VERSION。
    raw, rtt = await link.request("flags 预留位非 0", None, None, P.R_BAD_PAYLOAD, 3,
                                  raw_override=bytes(bad))
    out.append({"case": "flags 预留位非 0", "ack": raw.hex(), "rtt_ms": rtt, "pass": True})

    # 主版本不认识 -> 必须静默丢弃（不回 ACK）
    seq = link.next_seq()
    bad2 = bytearray(P.make_frame(P.T_CONFIG, seq, pc_ms(), P.payload_config(50, 1), True))
    bad2[0] = (2 << 4) | P.T_CONFIG
    await link.expect_no_ack("主版本 2（不可信头）", bytes(bad2))
    out.append({"case": "主版本 2 静默丢弃", "sent": bytes(bad2).hex(), "pass": True})

    # 长度不足 20 -> 必须静默丢弃
    short = P.make_frame(P.T_CONFIG, link.next_seq(), pc_ms(), P.payload_config(50, 1),
                         True)[:19]
    await link.expect_no_ack("长度 19 字节", short)
    out.append({"case": "长度 19 静默丢弃", "sent": short.hex(), "pass": True})

    # 过期上下文
    await case("SET_STATE epoch=2 round=5（建立上下文）", P.T_SET_STATE,
               P.payload_set_state(5, 2, 0, 0, 11), P.R_OK)
    await case("SET_STATE epoch=1（过期）", P.T_SET_STATE,
               P.payload_set_state(9, 1, 0, 0, 11), P.R_STALE_CONTEXT)
    await case("SET_STATE epoch=2 round=3（round 回退）", P.T_SET_STATE,
               P.payload_set_state(3, 2, 0, 0, 11), P.R_STALE_CONTEXT)

    # 重放：同一条 CONFIG 发两次，第二次必须回字节完全相同的原 ACK
    link.log("  -- 重复请求重放 --")
    dup_seq = link.next_seq()
    first, _ = await link.request("CONFIG hz=50 首次", P.T_CONFIG,
                                  P.payload_config(50, 1), P.R_OK, seq=dup_seq)
    second, _ = await link.request("CONFIG hz=50 重发（同 seq）", P.T_CONFIG,
                                   P.payload_config(50, 1), P.R_OK, seq=dup_seq)
    link.log(f"     首次 ACK = {first.hex(' ').upper()}")
    link.log(f"     重发 ACK = {second.hex(' ').upper()}")
    same = first == second
    link.log(f"     字节完全相同（原样重放）= {same}")
    if not same:
        raise Fail("重复请求没有回原 ACK（规范要求缓存 64 条并重放）")
    out.append({"case": "重复请求回原 ACK", "first": first.hex(), "second": second.hex(),
                "pass": True})

    await case("CONFIG hz=50 mode=RAW_IMU（正常生效）", P.T_CONFIG,
               P.payload_config(50, 1), P.R_OK)
    return out


async def collect(link, seconds, label):
    link.log(f"== 采集 {label}：{seconds} s ==")
    mark = len(link.frames)
    t_start = time.monotonic()
    deadline = t_start + seconds
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if link.disconnected:
            link.log(f"!! 采集在第 {time.monotonic() - t_start:.1f} s 因断连中止"
                     f"（原定 {seconds} s）")
            break
        await asyncio.sleep(min(0.5, left))
    elapsed = round(time.monotonic() - t_start, 2)
    got = link.frames[mark:]
    by_type = {}
    for t, raw in got:
        try:
            m = P.parse_frame(raw)
        except P.ProtoError as e:
            link.errors.append(f"{label}: {e}")
            continue
        by_type.setdefault(m["name"], []).append((t, m, raw))
    # 到达顺序的解析结果。缺口/乱序必须在这一份上算：
    # by_type 按类型分组，拿它排序时同一毫秒内的并列项会保留分组顺序
    # （IMU 整组排在 STATUS 前），凭空造出"乱序"——第一版就是这么误判的。
    ordered = []
    for t, raw in got:
        try:
            ordered.append((t, P.parse_frame(raw)))
        except P.ProtoError:
            pass
    for k, v in sorted(by_type.items()):
        link.log(f"  {k:14s} {len(v):5d} 帧")
    return got, by_type, ordered, elapsed


def unwrap(seq_list):
    """把 u16 序号按到达顺序展开成单调递增序列，处理回绕"""
    out, base, prev = [], 0, None
    for s in seq_list:
        if prev is not None and s + 32768 < prev:
            base += 65536
        out.append(s + base)
        prev = s
    return out


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, int(len(sorted_vals) * p))
    return sorted_vals[i]


def analyze_imu(link, by_type, label, expect_hz, seconds, ordered=None):
    log = link.log
    imu = by_type.get("IMU_SAMPLE", [])
    res = {"label": label, "expect_hz": expect_hz, "seconds": seconds, "frames": len(imu)}
    if not imu:
        res["error"] = "一帧 IMU 都没收到"
        log("  !! 一帧 IMU 都没收到")
        return res

    # 共用序号：缺口必须在**整条上行流**上算，不能只看 IMU
    if ordered is None:   # 兜底：没有到达顺序就按时间排（同毫秒内不可信）
        ordered = sorted([(t, m) for v in by_type.values() for t, m, _r in v],
                         key=lambda x: x[0])
    every = ordered
    seqs = unwrap([m["seq"] for _t, m in every])
    # 跨度必须用 min/max，不能用 seqs[-1]-seqs[0]：到达顺序不等于 seq 顺序
    # （IMU 在采样线程发、STATUS 在工作线程发），乱序时后者会算出负的"缺失"。
    lo, hi = min(seqs), max(seqs)
    span = hi - lo + 1
    uniq = len(set(seqs))
    ooo = sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
    # 乱序明细：记下每一次"后到的帧 seq 更小"的相邻对，带类型，
    # 用来判断是跨线程竞争（IMU vs STATUS）还是协议栈发送缓存旁路。
    ooo_detail = []
    for (ta, ma), (tb, mb_), sa, sb in zip(every, every[1:], seqs, seqs[1:]):
        if sb < sa:
            ooo_detail.append({"prev_seq": sa % 65536, "prev_type": ma["name"],
                               "cur_seq": sb % 65536, "cur_type": mb_["name"],
                               "back_by": sa - sb, "gap_ms": round(tb - ta, 2)})
    res.update(seq_first=lo, seq_last=hi, seq_span=span,
               seq_received=uniq, seq_missing=span - uniq, out_of_order=ooo,
               out_of_order_detail=ooo_detail[:8],
               loss_pct=round(100.0 * (span - uniq) / span, 4) if span else 0.0)
    res["duplicated_seq"] = len(seqs) - uniq

    # 端到端延迟：设备 tick 用 θ 换算到 PC 时钟
    lat = sorted(t - m["tick_ms"] + link.theta for t, m, _r in imu)
    res["latency_ms"] = {"min": round(lat[0], 2), "p50": round(pct(lat, 0.50), 2),
                         "p95": round(pct(lat, 0.95), 2), "p99": round(pct(lat, 0.99), 2),
                         "max": round(lat[-1], 2),
                         "mean": round(statistics.fmean(lat), 2)}

    # 设备侧采样间隔（帧内 tick，不含无线抖动）
    ticks = [m["tick_ms"] for _t, m, _r in imu]
    dt = [b - a for a, b in zip(ticks, ticks[1:]) if b >= a]
    res["tick_backwards"] = len(ticks) - 1 - len(dt)
    if dt:
        ds = sorted(dt)
        res["dev_interval_ms"] = {"min": ds[0], "p50": pct(ds, 0.50), "p95": pct(ds, 0.95),
                                  "p99": pct(ds, 0.99), "max": ds[-1]}
        res["dev_hz"] = round(1000.0 / statistics.fmean(dt), 2)
    # PC 到达间隔（含蓝牙调度）
    ats = [t for t, _m, _r in imu]
    adt = [b - a for a, b in zip(ats, ats[1:])]
    if adt:
        ads = sorted(adt)
        res["pc_arrival_ms"] = {"p50": pct(ads, 0.50), "p95": pct(ads, 0.95),
                                "p99": pct(ads, 0.99), "max": ads[-1]}
        res["pc_hz"] = round(1000.0 / statistics.fmean(adt), 2)

    accs = [m["acc_mg"] for _t, m, _r in imu]
    gyrs = [m["gyro_dps10"] for _t, m, _r in imu]
    res["acc_mg_range"] = {k: (min(a[i] for a in accs), max(a[i] for a in accs))
                           for i, k in enumerate("xyz")}
    res["gyro_dps10_range"] = {k: (min(g[i] for g in gyrs), max(g[i] for g in gyrs))
                              for i, k in enumerate("xyz")}
    res["clipped_frames"] = sum(1 for a in accs if any(abs(v) >= 2000 for v in a))

    log(f"  帧数={res['frames']}（{seconds} s，期望 ≈{int(expect_hz * seconds)}）  "
        f"序号跨度={res['seq_span']}  缺失={res['seq_missing']} ({res['loss_pct']}%)  "
        f"重复={res['duplicated_seq']}  乱序={res['out_of_order']}")
    for d in res.get("out_of_order_detail", [])[:5]:
        log(f"     乱序 {d['prev_type']}(seq {d['prev_seq']}) 先到、"
            f"{d['cur_type']}(seq {d['cur_seq']}) 后到，倒退 {d['back_by']}，"
            f"两帧到达间隔 {d['gap_ms']} ms")
    lm = res["latency_ms"]
    log(f"  端到端延迟 min={lm['min']} p50={lm['p50']} p95={lm['p95']} "
        f"p99={lm['p99']} max={lm['max']} ms")
    if "dev_interval_ms" in res:
        d = res["dev_interval_ms"]
        log(f"  设备侧间隔 p50={d['p50']} p95={d['p95']} p99={d['p99']} max={d['max']} ms"
            f"  -> 实测 {res['dev_hz']} Hz（期望 {expect_hz}）  tick 回退={res['tick_backwards']}")
    if "pc_arrival_ms" in res:
        a = res["pc_arrival_ms"]
        log(f"  PC 到达间隔 p50={a['p50']} p95={a['p95']} p99={a['p99']} max={a['max']} ms"
            f"  -> {res['pc_hz']} Hz")
    log(f"  acc mg  x{res['acc_mg_range']['x']} y{res['acc_mg_range']['y']} "
        f"z{res['acc_mg_range']['z']}  削顶帧={res['clipped_frames']}")
    log(f"  gyro 0.1dps  x{res['gyro_dps10_range']['x']} y{res['gyro_dps10_range']['y']} "
        f"z{res['gyro_dps10_range']['z']}")
    return res


async def phase_stream(link, args):
    log = link.log
    out = {}

    seq = link.next_seq()
    t0 = pc_ms()
    t, m, _raw = await link.transact(
        P.make_frame(P.T_CONFIG, seq, t0 & 0xFFFFFFFF, P.payload_config(50, 1), True),
        lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq, 1.5, "CONFIG ACK")
    if m["result_code"] != P.R_OK:
        raise Fail(f"CONFIG hz=50 被拒：{m['result']}")
    log(f"== CONFIG hz=50 -> ACK {m['result']}  rtt={t - t0} ms ==")
    out["config_rtt_ms"] = t - t0

    log("== SET_STATE PLAYING stream=1：规范要求 ACK 后立即补一条 STATUS ==")
    seq = link.next_seq()
    # STATUS 必须在写之前就 arm，否则会与写响应同事件到达而被漏掉
    st_fut = link.arm(lambda mm, rr: mm["type"] == P.T_STATUS and mm["stream"] == 1
                      and mm["state"] == "PLAYING")
    try:
        t, m, _raw = await link.transact(
            P.make_frame(P.T_SET_STATE, seq, pc_ms() & 0xFFFFFFFF,
                         P.payload_set_state(1, 3, 2, 1, 11), True),
            lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq,
            1.5, "SET_STATE ACK")
        if m["result_code"] != P.R_OK:
            raise Fail(f"SET_STATE 被拒：{m['result']}")
        try:
            t2, m2, _ = await asyncio.wait_for(st_fut, 1.0)
        except asyncio.TimeoutError:
            raise Fail("SET_STATE 的 ACK 之后 1 s 内没收到 stream=1 的 STATUS")
    finally:
        link.disarm(st_fut)
    log(f"  ACK {m['result']} -> {t2 - t} ms 后 STATUS state={m2['state']} "
        f"stream={m2['stream']} round={m2['round_id']} epoch={m2['play_epoch']}")
    out["set_state_ack_to_status_ms"] = t2 - t
    out["status_after_set_state"] = {k: m2[k] for k in
                                     ("state", "stream", "round_id", "play_epoch", "error")}

    _got, by_type, ordered, elapsed = await collect(link, args.seconds, "50 Hz RAW_IMU")
    out["imu_50hz"] = analyze_imu(link, by_type, "50 Hz", 50, elapsed, ordered)
    st = by_type.get("STATUS", [])
    out["status_count_50hz"] = len(st)
    log(f"  同期 STATUS {len(st)} 条（{args.seconds} s，期望 ≈{int(args.seconds)} 条）")
    if st:
        gaps = sorted(b[1]["tick_ms"] - a[1]["tick_ms"] for a, b in zip(st, st[1:]))
        out["status_interval_ms"] = gaps
        log(f"  STATUS 间隔 {gaps}")

    if args.seconds100 > 0:
        log("== CONFIG hz=100（流不断，验证采样周期热切换）==")
        seq = link.next_seq()
        t0 = pc_ms()
        t, m, _raw = await link.transact(
            P.make_frame(P.T_CONFIG, seq, t0 & 0xFFFFFFFF, P.payload_config(100, 1), True),
            lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq, 1.5, "CONFIG ACK")
        if m["result_code"] != P.R_OK:
            raise Fail(f"CONFIG hz=100 被拒：{m['result']}")
        log(f"  ACK {m['result']}  rtt={t - t0} ms")
        _got, by_type, ordered, elapsed = await collect(
            link, args.seconds100, "100 Hz RAW_IMU")
        out["imu_100hz"] = analyze_imu(link, by_type, "100 Hz", 100, elapsed, ordered)
        out["config_100hz_rtt_ms"] = t - t0

    if args.seconds200 > 0:
        # 探上限：协议层声称支持到 MB_SAMPLE_HZ_MAX(200)，撑不住就得把上限降下来，
        # 不能嘴上支持 200、实测掉帧。
        log("== CONFIG hz=200（探上限）==")
        seq = link.next_seq()
        t, m, _raw = await link.transact(
            P.make_frame(P.T_CONFIG, seq, pc_ms() & 0xFFFFFFFF,
                         P.payload_config(200, 1), True),
            lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq, 1.5, "CONFIG ACK")
        if m["result_code"] != P.R_OK:
            raise Fail(f"CONFIG hz=200 被拒：{m['result']}"
                       f"（板端 MB_SAMPLE_HZ_MAX 与文档必须一致）")
        _got, by_type, ordered, elapsed = await collect(link, args.seconds200, "200 Hz RAW_IMU")
        out["imu_200hz"] = analyze_imu(link, by_type, "200 Hz", 200, elapsed, ordered)

    # 回到标称档：100/200 Hz 段可能被 --seconds100 0 跳过，这一次是无条件的
    log("== 回到 50 Hz ==")
    seq = link.next_seq()
    _t, m, _raw = await link.transact(
        P.make_frame(P.T_CONFIG, seq, pc_ms() & 0xFFFFFFFF, P.payload_config(50, 1), True),
        lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq, 1.5, "CONFIG ACK")
    if m["result_code"] != P.R_OK:
        raise Fail(f"CONFIG 回 50 Hz 被拒：{m['result']}")

    log("== SET_STATE stream=0：IMU 必须停，STATUS 继续每秒一条 ==")
    seq = link.next_seq()
    t, m, _raw = await link.transact(
        P.make_frame(P.T_SET_STATE, seq, pc_ms() & 0xFFFFFFFF,
                     P.payload_set_state(1, 3, 1, 0, 11), True),
        lambda mm, rr: mm["type"] == P.T_ACK and mm["ack_seq"] == seq, 1.5, "SET_STATE ACK")
    if m["result_code"] != P.R_OK:
        raise Fail(f"SET_STATE stream=0 被拒：{m['result']}")
    mark = len(link.frames)
    await asyncio.sleep(3.0)
    if link.disconnected:
        raise Fail("关流验证期间连接断开，测不到 STATUS 是否继续")
    kinds = {}
    for _t, raw in link.frames[mark:]:
        try:
            mm = P.parse_frame(raw)
            kinds[mm["name"]] = kinds.get(mm["name"], 0) + 1
        except P.ProtoError:
            pass
    log(f"  关流后 3 s 内收到：{kinds}")
    out["after_stream_off_3s"] = kinds
    if kinds.get("IMU_SAMPLE", 0) > 2:
        raise Fail(f"关流后还在发 IMU：{kinds['IMU_SAMPLE']} 帧（规范只允许极少量在途）")
    if kinds.get("STATUS", 0) < 2:
        raise Fail(f"关流后 STATUS 停了：{kinds}")
    return out


async def phase_disconnect(link):
    link.log("== 断开：板端应关流并清重放缓存 ==")
    await link.client.stop_notify(TX_UUID)
    link.log("  已关订阅（未断开）")
    await asyncio.sleep(1.5)
    link.closing = True
    await link.client.disconnect()
    link.log("  已断开")


async def run(args):
    link = Link(verbose=not args.quiet)
    report = {"started_at": datetime.now().isoformat(timespec="seconds"),
              "tool": "mb_ble_test.py", "args": vars(args), "platform": sys.platform}
    try:
        report["device"] = await phase_connect(link, args)
        report["hello"] = await phase_hello(link)
        if args.phase in ("all", "handshake", "rejects", "stream"):
            report["sync"] = await phase_sync(link, args.sync_n)
        if args.phase in ("all", "rejects"):
            report["rejects"] = await phase_rejects(link)
        if args.phase in ("all", "stream"):
            report["stream"] = await phase_stream(link, args)
        report["uplink_frames_total"] = len(link.frames)
        report["uplink_parse_errors"] = link.errors
        link.log(f"== 上行帧总数 {len(link.frames)}，解析失败 {len(link.errors)} ==")
        if link.errors:
            raise Fail(f"上行流里有 {len(link.errors)} 帧不合规：{link.errors[:3]}")
        if args.phase == "all":
            await phase_disconnect(link)
    finally:
        report["finished_at"] = datetime.now().isoformat(timespec="seconds")
        try:
            if link.client and link.client.is_connected:
                link.closing = True   # 自己收尾，别让断连回调误报成板子掉电
                await link.client.disconnect()
        except Exception:
            pass
        if args.out:
            with open(args.out, "w") as f:
                json.dump(report, f, ensure_ascii=False, indent=2, default=str)
            link.log(f"报告写入 {args.out}")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", default="all",
                    choices=["all", "handshake", "rejects", "stream"])
    ap.add_argument("--seconds", type=float, default=15.0, help="50 Hz 采集时长")
    ap.add_argument("--seconds200", type=float, default=6.0,
                    help="200 Hz 上限探测时长，0 表示跳过")
    ap.add_argument("--seconds100", type=float, default=8.0, help="100 Hz 采集时长")
    ap.add_argument("--sync-n", type=int, default=5)
    ap.add_argument("--scan-timeout", type=float, default=8.0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    try:
        asyncio.run(run(args))
    except Fail as e:
        print(f"\n!! 测试失败：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
