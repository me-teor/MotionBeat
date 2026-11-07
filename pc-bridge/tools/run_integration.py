"""Compile C# adapters and run them against a real loopback simulated bridge."""

import argparse
import asyncio
from pathlib import Path
import shutil

from bridge.ble_scanner import DeviceScanner
from bridge.config import BridgeConfig
from bridge.device_manager import DeviceManager
from bridge.simulator import SimulatedRadio
from bridge.tcp_server import BridgeServer

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "tests" / "dotnet" / "MotionBeat.Checks.csproj"


async def process(*args, timeout=45):
    task = await asyncio.create_subprocess_exec(*args, cwd=ROOT)
    try:
        result = await asyncio.wait_for(task.wait(), timeout)
    except BaseException:
        task.kill()
        await task.wait()
        raise
    if result:
        raise RuntimeError(f"command failed with exit code {result}")


async def run(skip_build=False):
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise RuntimeError(".NET 10 SDK is required for this optional C# integration check")
    if not skip_build:
        await process(dotnet, "build", str(PROJECT), "--nologo")
    config = BridgeConfig(tcp_port=0, log_path="", scan_seconds=.01)
    radio = SimulatedRadio(2)
    manager = DeviceManager(config, scanner=DeviceScanner(scanner_factory=radio.scanner_factory),
                            client_factory=radio.client_factory)
    server = BridgeServer(config, manager=manager, radio=radio)
    try:
        await server.start()
        print(f"SIMULATED_BRIDGE_PORT={server.port}", flush=True)
        await process(dotnet, "run", "--no-build", "--project", str(PROJECT), "--", "--port", str(server.port))
    finally:
        await server.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.skip_build))


if __name__ == "__main__":
    main()
