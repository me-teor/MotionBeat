#!/usr/bin/env python3
"""真机手势采集：直接连 BLE，全屏终端提示，输出可喂给 C 组离线适配器的录制。

用法（在 pc-bridge 目录下或任意目录均可）：

    python3 tools/board-test/mb_gesture_capture.py --out recordings/gesture-01

产物：
    session.jsonl  d_tcp_v1 事件流，可直接给 algorithms/tools/dc_offline_adapter.py
    cues.json      每次动作在“进程单调时钟”上的起点，以及方向/组号
    timing.json    每条 IMU 样本的 (单调时钟, 设备毫秒) 对，用来把 cue 映射到设备时钟
    meta.json      佩戴方向、参数、设备 ID

提示与数据在同一个进程里生成，不存在音画不同步的问题。
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pc-bridge"))

from bridge.ble_scanner import DeviceScanner          # noqa: E402
from bridge.config import BridgeConfig                # noqa: E402
from bridge.device_manager import DeviceManager        # noqa: E402
from bridge.protocol import GameState, SetState        # noqa: E402
from bridge.validation import device_id                # noqa: E402

CLEAR = "\033[2J\033[H"
RESET = "\033[0m"
BOLD = "\033[1m"
GREEN = "\033[92m"
DIM = "\033[90m"
BLUE = "\033[94m"
YELLOW = "\033[93m"


def render(lines):
    sys.stdout.write(CLEAR + "\n".join(lines) + "\n")
    sys.stdout.flush()


def screen(header, big, sub, color):
    cols = 60
    return [
        "",
        " " * 2 + DIM + header + RESET,
        "",
        BOLD + color + big.center(cols) + RESET,
        "",
        " " * 2 + DIM + sub + RESET,
        "",
    ]


async def capture(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    events = []
    timing = []

    def publish(name, data, critical):
        events.append((time.monotonic(), name, data))
        if name == "imu.sample":
            timing.append((time.monotonic(), data["device_ms"]))

    manager = DeviceManager(BridgeConfig(log_path="", scan_seconds=args.scan),
                            scanner=DeviceScanner(), publish=publish)

    render(screen("MotionBeat 手势采集", "连接中…", "正在扫描手环", BLUE))
    manager.attach("b-gesture-capture")
    found = await manager.scan()
    if not found:
        render(screen("MotionBeat 手势采集", "没找到设备", "确认板子已上电并在广播", YELLOW))
        return 2
    conn = await manager.connect(found[0]["discovery_id"])
    ident = device_id(conn["device_id"])

    render(screen("已连接", "准备", f"设备 {conn['device_id']} · 按 Enter 开始", GREEN))
    input()

    for n in ("3", "2", "1"):
        render(screen("准备", n, "绿色字出现时做动作", YELLOW))
        await asyncio.sleep(1.0)

    await manager.snapshot(1, {ident: SetState(args.round_id, 1, GameState.PLAYING, True, 1)})

    cues = []
    t0 = time.monotonic()
    total_reps = len(args.blocks) * args.reps
    done = 0
    try:
        for bi, direction in enumerate(args.blocks, 1):
            render(screen(f"第 {bi}/{len(args.blocks)} 组", f"接下来：{direction}",
                          f"共 {args.reps} 次 · 等绿色出现再做", BLUE))
            await asyncio.sleep(args.block_lead)
            for rep in range(1, args.reps + 1):
                cues.append({"t": time.monotonic(), "rel": round(time.monotonic() - t0, 3),
                             "label": direction, "rep": rep, "block": bi})
                render(screen(f"第 {bi}/{len(args.blocks)} 组 · 第 {rep}/{args.reps} 次",
                              direction, "现在做动作", GREEN))
                await asyncio.sleep(args.action)
                render(screen(f"第 {bi}/{len(args.blocks)} 组 · 第 {rep}/{args.reps} 次",
                              direction, "停住，保持不动", DIM))
                await asyncio.sleep(args.period - args.action)
                done += 1
            render(screen(f"第 {bi}/{len(args.blocks)} 组完成", "停",
                          "准备下一组", BLUE))
            await asyncio.sleep(args.block_gap)
    except KeyboardInterrupt:
        sys.stdout.write("\n中断，保存已采集数据\n")

    render(screen("收尾", "保存中…", f"已记录 {len(timing)} 帧", BLUE))
    await manager.snapshot(2, {ident: SetState(args.round_id, 1, GameState.LOBBY, False, 1)})
    await asyncio.sleep(0.8)

    with open(out / "session.jsonl", "w", encoding="utf-8") as f:
        for _, name, data in events:
            f.write(json.dumps({"v": 1, "kind": "event", "name": name, "data": data},
                               ensure_ascii=True, allow_nan=False) + "\n")
    json.dump({"cues": cues, "action": args.action, "period": args.period},
              open(out / "cues.json", "w"), ensure_ascii=False, indent=1)
    json.dump(timing, open(out / "timing.json", "w"))
    json.dump({"device_id": conn["device_id"], "orientation": args.orientation,
               "blocks": args.blocks, "reps": args.reps, "action_s": args.action,
               "period_s": args.period, "samples": len(timing),
               "actions_planned": total_reps, "actions_done": done},
              open(out / "meta.json", "w"), ensure_ascii=False, indent=1)

    render(screen("完成", f"{len(timing)} 帧",
                  f"{done}/{total_reps} 次动作 · 已保存到 {out}", GREEN))
    return 0


def main():
    ap = argparse.ArgumentParser(description="真机手势采集（终端提示 + BLE 录制）")
    ap.add_argument("--out", default="recordings/gesture")
    ap.add_argument("--blocks", nargs="+", default=["上", "下", "左", "右"])
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--action", type=float, default=0.8)
    ap.add_argument("--period", type=float, default=2.0)
    ap.add_argument("--block-lead", type=float, default=2.5)
    ap.add_argument("--block-gap", type=float, default=3.0)
    ap.add_argument("--scan", type=float, default=3.0)
    ap.add_argument("--round-id", type=int, default=400)
    ap.add_argument("--orientation", default="left hand, screen to palm, charging port down")
    args = ap.parse_args()
    try:
        sys.exit(asyncio.run(capture(args)))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
