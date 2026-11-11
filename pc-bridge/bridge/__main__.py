"""MotionBeat offline protocol tools and single-device BLE diagnostics."""

import argparse
import asyncio
from dataclasses import replace
from dataclasses import fields, is_dataclass
from enum import IntEnum, IntFlag
import json
import time

from .ble_common import BleError
from .ble_scanner import DeviceScanner, positive_seconds
from .device_session import DeviceSession
from .protocol import Config, DataMode, ImuSample, ProtocolError, decode_frame, decode_payload, encode_frame, make_frame


def _json_value(value):
    if isinstance(value, (IntEnum, IntFlag)):
        return {"name": value.name, "value": int(value)}
    if isinstance(value, bytes):
        return value.hex().upper()
    if is_dataclass(value):
        return {field.name: _json_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def describe(raw: bytes) -> dict:
    frame = decode_frame(raw)
    payload = decode_payload(frame.message_type, frame.payload)
    result = {"hex": raw.hex(" ").upper(), "frame": _json_value(frame),
              "message": _json_value(payload)}
    if isinstance(payload, ImuSample):
        result["message"]["gyro_dps"] = list(payload.gyro_dps)
    return result


def _positive(value):
    try:
        return positive_seconds(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _sample_hz(value):
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("sample rate must be an integer") from exc
    if not 1 <= result <= 65535:
        raise argparse.ArgumentTypeError("sample rate must be in [1, 65535]")
    return result


async def _run_ble(args):
    scanner = DeviceScanner()
    records = await scanner.scan(args.scan_seconds)
    if args.command == "scan":
        print(json.dumps({"devices": [r.public() for r in records], "count": len(records)}, indent=2))
        return
    if args.address:
        records = [r for r in records if r.address.casefold() == args.address.casefold()]
    if not records:
        raise BleError("no matching MotionBeat advertisement found; check power, UUID and advertising")
    if len(records) != 1:
        raise BleError("multiple devices found; select the address from `scan` with --address")
    async with DeviceSession(records[0]) as session:
        print(json.dumps({"event": "link.verified", "hello": _json_value(session.hello)}), flush=True)
        if args.configure:
            ack = await session.send(Config(args.sample_hz, DataMode.RAW_IMU))
            print(json.dumps({"event": "config.ack", "ack": _json_value(ack)}), flush=True)
        deadline = time.monotonic() + args.seconds
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                received = await session.receive(timeout=remaining)
            except TimeoutError:
                break
            event = {"event": "notification", "received_pc_ms": received.received_pc_ms,
                     "frame": _json_value(received.frame), "message": _json_value(received.message)}
            if isinstance(received.message, ImuSample):
                event["message"]["gyro_dps"] = list(received.message.gyro_dps)
            print(json.dumps(event), flush=True)
        print(json.dumps({"event": "summary", "invalid_frames": session.invalid_frames,
                          "dropped_frames": session.dropped_frames,
                          "unexpected_acks": session.unexpected_acks}), flush=True)


async def _serve(args):
    from .config import BridgeConfig
    from .device_manager import DeviceManager
    from .logging_config import EventLog
    from .simulator import SimulatedRadio
    from .tcp_server import BridgeServer
    config = BridgeConfig.load(args.config)
    if args.port is not None:
        config = replace(config, tcp_port=args.port)
    if args.gesture_service:
        config = replace(config, gesture_service=args.gesture_service)
    if args.gesture_coordinate_config:
        config = replace(config, gesture_coordinate_config=args.gesture_coordinate_config)
    radio = SimulatedRadio(args.devices) if args.simulate else None
    scanner = DeviceScanner(scanner_factory=radio.scanner_factory) if radio else DeviceScanner()
    log = EventLog(config.log_path)
    manager = DeviceManager(config, scanner=scanner,
                            client_factory=radio.client_factory if radio else None, log=log,
                            gesture_service=config.gesture_service,
                            gesture_coordinate_config=config.gesture_coordinate_config)
    server = BridgeServer(config, manager=manager, radio=radio)
    try:
        await server.start()
        print(json.dumps({"event": "bridge.listening", "host": config.tcp_host,
                          "port": server.port, "simulated": radio is not None}), flush=True)
        if args.duration:
            await asyncio.sleep(args.duration)
        else:
            await asyncio.Event().wait()
    finally:
        await server.close()
        log.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MotionBeat protocol and BLE diagnostics")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="encode and decode the documented IMU golden frame")
    decoder = commands.add_parser("decode", help="validate and decode one 20-byte hex frame")
    decoder.add_argument("hex", help='hex bytes, for example "11 00 2A 00 ..."')
    scan = commands.add_parser("scan", help="discover MotionBeat BLE advertisements")
    scan.add_argument("--scan-seconds", type=_positive, default=5.0)
    listener = commands.add_parser("listen", help="verify one device and print notifications")
    listener.add_argument("--address", help="select an address shown by scan; never used as a stable player ID")
    listener.add_argument("--scan-seconds", type=_positive, default=5.0)
    listener.add_argument("--seconds", type=_positive, default=10.0)
    listener.add_argument("--configure", action="store_true", help="send CONFIG and require application ACK")
    listener.add_argument("--sample-hz", type=_sample_hz, default=50)
    serve = commands.add_parser("serve", help="run the loopback Unity bridge")
    serve.add_argument("--config", help="JSON config path (defaults are built in)")
    serve.add_argument("--port", type=int, help="TCP port override; 0 selects a free test port")
    serve.add_argument("--simulate", action="store_true", help="use virtual watches, no Bluetooth required")
    serve.add_argument("--devices", type=_sample_hz, default=2, help="number of virtual watches")
    serve.add_argument("--duration", type=_positive, help="optional finite run duration in seconds")
    serve.add_argument("--gesture-service", help="path to the C++ gesture_service binary (enables action.event)")
    serve.add_argument("--gesture-coordinate-config", help="CoordinateConfig JSON passed to gesture_service")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            asyncio.run(_serve(args))
            return 0
        if args.command in ("scan", "listen"):
            asyncio.run(_run_ble(args))
            return 0
        if args.command == "demo":
            sample = ImuSample.from_physical((100, -200, 1000), (0, 12.3, -4.5))
            raw = encode_frame(make_frame(sample, seq=42, tick_ms=1000))
        else:
            raw = bytes.fromhex(args.hex)
        result = describe(raw)
    except (ProtocolError, ValueError) as exc:
        parser.exit(2, f"protocol error: {exc}\n")
    except BleError as exc:
        parser.exit(2, f"BLE error: {exc}\n")
    except OSError as exc:
        parser.exit(2, f"I/O error: {exc}\n")
    except KeyboardInterrupt:
        return 130
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
