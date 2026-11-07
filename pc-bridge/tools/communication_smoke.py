"""Measure simulated transport and recovery. Never computes game scores."""

import argparse
import asyncio
import json
from pathlib import Path
import time

from bridge.ble_scanner import DeviceScanner
from bridge.config import BridgeConfig
from bridge.device_manager import DeviceManager
from bridge.protocol import GameState, SetState
from bridge.simulator import SimulatedRadio


async def run(seconds, cycles, report_path):
    config = BridgeConfig(log_path="", scan_seconds=.01)
    radio = SimulatedRadio(2)
    events = []
    sample_counts = {}
    def observed(name, data, critical):
        if name == "imu.sample":
            identity = data["device_id"]
            sample_counts[identity] = sample_counts.get(identity, 0) + 1
        elif critical:
            events.append((name, data))
    manager = DeviceManager(config, scanner=DeviceScanner(scanner_factory=radio.scanner_factory),
                            client_factory=radio.client_factory, publish=observed)
    durations = []
    try:
        manager.attach("communication-smoke")
        await manager.snapshot(0, {})
        found = await manager.scan()
        devices = [await manager.connect(d["discovery_id"]) for d in found]
        targets = {d["device_id"]: SetState(1, 0, GameState.PLAYING, True, i + 1)
                   for i, d in enumerate(devices)}
        await manager.snapshot(1, targets)
        await asyncio.sleep(seconds)
        first = devices[0]["device_id"]
        other = devices[1]["device_id"]
        for cycle in range(cycles):
            generation = manager.get(first).generation
            other_count = sample_counts.get(other, 0)
            started = time.monotonic()
            await radio.watches[0].power(False)
            while manager.get(first).ready:
                await asyncio.sleep(.01)
            await radio.watches[0].power(True, reboot=cycle % 2 == 0)
            async with asyncio.timeout(config.reconnect_window_s + 1):
                while not manager.get(first).ready or manager.get(first).generation == generation:
                    await asyncio.sleep(.01)
            if sample_counts.get(other, 0) <= other_count:
                raise AssertionError("other player did not continue receiving")
            durations.append((time.monotonic() - started) * 1000)
            print(f"RECONNECT {cycle + 1}/{cycles}: {durations[-1]:.1f} ms", flush=True)
        result = {"scope": "D communication only", "environment": "simulated BLE",
                  "continuous_seconds": seconds, "reconnect_cycles": cycles,
                  "reconnect_successes": len(durations), "reconnect_ms": durations,
                  "sample_counts": sample_counts,
                  "devices": [manager.get(d["device_id"]).public() for d in devices]}
        path = Path(report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        print(f"REPORT={path.resolve()}", flush=True)
        return result
    finally:
        await manager.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--reconnect-cycles", type=int, default=2)
    parser.add_argument("--report", default="logs/simulated_metrics.json")
    args = parser.parse_args()
    if not 0 < args.seconds <= 86400 or not 0 <= args.reconnect_cycles <= 1000:
        parser.error("seconds must be in (0,86400], reconnect-cycles in [0,1000]")
    asyncio.run(run(args.seconds, args.reconnect_cycles, args.report))


if __name__ == "__main__":
    main()
