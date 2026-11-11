#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MotionBeat 设备帧解析器（PC 端）。

用途：在不接 BLE 时，先用串口输出验证帧契约；BLE 接通后同一份解析逻辑直接复用。

输入两种：
  1. 串口文本行  "MB <48 位十六进制>"   —— 固件当前默认输出
  2. 原始二进制字节流                    —— 加 --binary

用法：
    python tools/mb_parse.py capture.log
    python tools/mb_parse.py --binary capture.bin
    python tools/mb_parse.py --selftest          # 用合成帧自检解析器本身

判据见 docs/testing/test-plan.md 中「IMU 采样率与帧完整性」一行。
"""

import argparse
import struct
import sys

MAGIC = 0x4D42
FRAME_LEN = 24
FMT = "<HBBHIhhhhhhH"  # magic, version, type, seq, t_ms, ax..gz(有符号), crc16

# 加速度 int16 单位 0.001 g，陀螺 int16 单位 0.1 dps
ACC_SCALE = 0.001
GYR_SCALE = 0.1


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


class Frame:
    __slots__ = ("seq", "t_ms", "ax", "ay", "az", "gx", "gy", "gz", "version", "type")

    def __init__(self, raw: bytes):
        (magic, version, ftype, seq, t_ms,
         ax, ay, az, gx, gy, gz, crc) = struct.unpack(FMT, raw)
        if magic != MAGIC:
            raise ValueError(f"magic 错: 0x{magic:04X}")
        expect = crc16_ccitt_false(raw[:FRAME_LEN - 2])
        if crc != expect:
            raise ValueError(f"CRC 错: 帧内 0x{crc:04X} 计算 0x{expect:04X}")
        self.version = version
        self.type = ftype
        self.seq = seq
        self.t_ms = t_ms
        self.ax, self.ay, self.az = ax * ACC_SCALE, ay * ACC_SCALE, az * ACC_SCALE
        self.gx, self.gy, self.gz = gx * GYR_SCALE, gy * GYR_SCALE, gz * GYR_SCALE


def iter_frames(lines, binary=False):
    """从文本行或字节流里抽出 24 字节帧，返回 (帧, 错误列表)。"""
    buf = b""
    errors = []
    if binary:
        buf = lines
    else:
        for line in lines:
            line = line.strip()
            if not line.startswith("MB "):
                continue
            try:
                buf += bytes.fromhex(line[3:])
            except ValueError:
                errors.append(f"hex 解析失败: {line[:20]}")

    idx = 0
    while idx + FRAME_LEN <= len(buf):
        chunk = buf[idx:idx + FRAME_LEN]
        try:
            yield Frame(chunk), None
        except ValueError as exc:
            errors.append(str(exc))
            yield None, str(exc)
            idx += FRAME_LEN
            continue
        idx += FRAME_LEN

    if not binary and errors:
        for e in errors[:5]:
            print(f"[warn] {e}", file=sys.stderr)


def report(frames, errors):
    if not frames:
        print("没有解析到任何帧。")
        return 1

    seqs = [f.seq for f in frames]
    times = [f.t_ms for f in frames]

    gaps = 0
    lost = 0
    for prev, cur in zip(seqs, seqs[1:]):
        d = (cur - prev) & 0xFFFF
        if d != 1:
            gaps += 1
            lost += d - 1 if d > 1 else 0

    backward = sum(1 for a, b in zip(times, times[1:]) if b < a)
    deltas = sorted(b - a for a, b in zip(times, times[1:]) if b >= a)

    span_ms = times[-1] - times[0]
    rate = (len(frames) - 1) / (span_ms / 1000.0) if span_ms > 0 else 0.0

    def stat(name, values, unit):
        lo, hi = min(values), max(values)
        print(f"  {name:6s} min {lo:9.3f}  max {hi:9.3f}  {unit}")

    print(f"帧数        {len(frames)}")
    print(f"时长        {span_ms / 1000.0:.2f} s")
    print(f"实际采样率  {rate:.2f} Hz")
    print(f"CRC/结构错  {len(errors)}")
    print(f"seq 断档    {gaps} 处，估计丢帧 {lost}")
    print(f"时间戳回退  {backward} 次")

    if deltas:
        p50 = deltas[len(deltas) // 2]
        p99 = deltas[min(len(deltas) - 1, int(len(deltas) * 0.99))]
        print(f"帧间隔      p50 {p50} ms  p99 {p99} ms  max {deltas[-1]} ms")

    print("物理量范围：")
    stat("ax", [f.ax for f in frames], "g")
    stat("ay", [f.ay for f in frames], "g")
    stat("az", [f.az for f in frames], "g")
    stat("gx", [f.gx for f in frames], "dps")
    stat("gy", [f.gy for f in frames], "dps")
    stat("gz", [f.gz for f in frames], "dps")

    # 满量程削顶粗判：int16 极值附近成片出现说明量程不足（默认 ±2g 对应 2000 mg）
    peak_acc = max(abs(v) for f in frames for v in (f.ax, f.ay, f.az))
    print(f"加速度峰值  {peak_acc:.3f} g"
          + ("   ← 接近 ±2g 满量程，疑被削平，找 C 确认量程" if peak_acc > 1.95 else ""))

    ok = (len(errors) == 0 and backward == 0)
    print("契约校验    " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 2


def selftest():
    import math
    raw = b""
    for i in range(200):
        body = struct.pack("<HBBHIhhhhhh", MAGIC, 1, 1, i & 0xFFFF, i * 20,
                           int(1000 * math.sin(i / 10)), 0, 1000, 0, 0, 0)
        raw += body + struct.pack("<H", crc16_ccitt_false(body))
    frames = [f for f, _ in iter_frames(raw, binary=True) if f is not None]
    print("== selftest ==")
    report(frames, [])
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--binary", action="store_true", help="按原始二进制读入")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.path:
        ap.print_help()
        return 1

    if args.binary:
        with open(args.path, "rb") as fh:
            items = list(iter_frames(fh.read(), binary=True))
    else:
        with open(args.path, "r", errors="replace") as fh:
            items = list(iter_frames(fh, binary=False))

    frames = [f for f, _ in items if f]
    errors = [e for _, e in items if e]
    return report(frames, errors)


if __name__ == "__main__":
    sys.exit(main())
