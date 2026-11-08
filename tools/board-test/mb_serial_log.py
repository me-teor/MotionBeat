#!/usr/bin/env python3
"""MotionBeat 串口证据采集器

烧录后板子不会自己重启出日志，必须拉一次 RTS 复位；关掉串口也会让板子停止
输出，所以每次采集都要重新复位。本工具做三件事：复位、按行落盘、原样回显。

用法：
    python3 tools/mb_serial_log.py --seconds 20 --out evidence/raw/xxx.log
    python3 tools/mb_serial_log.py --seconds 60 --out ... &   # 后台跑，供 BLE 测试并发取证
"""

import argparse
import sys
import time

import serial

DEFAULT_PORT = "/dev/cu.usbserial-110"
DEFAULT_BAUD = 1000000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=DEFAULT_PORT)
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD)
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-reset", action="store_true", help="不拉 RTS，接着当前输出读")
    ap.add_argument("--quiet", action="store_true", help="不回显，只落盘")
    a = ap.parse_args()

    try:
        p = serial.Serial(a.port, a.baud, timeout=0.1)
    except serial.SerialException as e:
        print(f"[mb_serial_log] 打不开 {a.port}: {e}", file=sys.stderr)
        return 2

    if not a.no_reset:
        # CH340 上 RTS 接板子复位；DTR 保持 False 免得进 bootloader
        p.setDTR(False)
        p.setRTS(True)
        time.sleep(0.15)
        p.setRTS(False)

    t_start = time.time()
    fh = open(a.out, "wb") if a.out else None
    total = 0
    pending = bytearray()      # 跨 read 的行缓冲：串口块不保证按行对齐
    try:
        while time.time() - t_start < a.seconds:
            d = p.read(8192)
            if not d:
                continue
            total += len(d)
            pending += d
            while b"\n" in pending:
                line, _, pending = pending.partition(b"\n")
                if not line.strip(b"\r"):
                    continue
                # 每行打上收到时的墙钟偏移，方便和设备 tick 对时
                rec = f"[{time.time() - t_start:8.3f}] ".encode() + line.rstrip(b"\r") + b"\n"
                if fh:
                    fh.write(rec)
                if not a.quiet:
                    sys.stdout.write(rec.decode("utf-8", "replace"))
                    sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if pending and fh:
            fh.write(pending + b"\n")
        if fh:
            fh.close()
        p.close()

    print(f"[mb_serial_log] {a.port} 采集 {a.seconds:.1f}s，共 {total} 字节"
          + (f" -> {a.out}" if a.out else ""), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
