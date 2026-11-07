"""Small BLE doubles. They exercise our lifecycle, not an actual radio stack."""

import asyncio
from types import SimpleNamespace

from bridge.ble_common import SERVICE_UUID, TX_UUID, RX_UUID, INFO_UUID
from bridge.protocol import Ack, AckResult, Hello, decode_frame, decode_payload, encode_frame, make_frame


def device(address="AA:BB:CC:DD:EE:01", name="MotionBeat"):
    return SimpleNamespace(address=address, name=name)


def advertisement(name="MotionBeat", services=None, rssi=-50):
    return SimpleNamespace(local_name=name, service_uuids=[SERVICE_UUID] if services is None else services,
                           rssi=rssi)


class FakeScanner:
    def __init__(self, *, detection_callback, service_uuids, entries=()):
        self.callback = detection_callback
        self.service_uuids = service_uuids
        self.entries = entries
        self.stopped = False

    async def __aenter__(self):
        for item, adv in self.entries:
            self.callback(item, adv)
        return self

    async def __aexit__(self, *args):
        self.stopped = True


class FakeClient:
    def __init__(self, device, *, disconnected_callback, timeout):
        self.device = device
        self.disconnected_callback = disconnected_callback
        self.is_connected = False
        self.calls = []
        self.writes = []
        self.callback = None
        self.ack_plan = []
        self.custom_write = None
        self.connect_gate = None
        self.connect_started = asyncio.Event()
        self.write_started = asyncio.Event()
        self.stop_error = None
        self.info = encode_frame(make_frame(Hello(bytes.fromhex("0102030405060708"), 123), seq=0, tick_ms=1))
        self.characteristics = [
            SimpleNamespace(uuid=TX_UUID, properties=["notify"]),
            SimpleNamespace(uuid=RX_UUID, properties=["write"]),
            SimpleNamespace(uuid=INFO_UUID, properties=["read"]),
        ]
        self.service = SimpleNamespace(characteristics=self.characteristics)
        self.services = SimpleNamespace(get_service=lambda uuid: self.service if uuid == SERVICE_UUID else None)

    async def connect(self):
        self.calls.append("connect")
        self.connect_started.set()
        if self.connect_gate is not None:
            await self.connect_gate.wait()
        self.is_connected = True

    async def disconnect(self):
        self.calls.append("disconnect")
        self.is_connected = False
        self.disconnected_callback(self)

    async def start_notify(self, characteristic, callback):
        self.calls.append("start_notify")
        self.callback = callback

    async def stop_notify(self, characteristic):
        self.calls.append("stop_notify")
        if self.stop_error:
            raise self.stop_error

    async def read_gatt_char(self, characteristic, *, use_cached):
        self.calls.append(("read_info", use_cached))
        return self.info

    async def write_gatt_char(self, characteristic, raw, *, response):
        self.writes.append((bytes(raw), response))
        self.write_started.set()
        frame = decode_frame(raw)
        if self.custom_write:
            self.custom_write(frame)
            return
        result = self.ack_plan.pop(0) if self.ack_plan else AckResult.OK
        if result is not None and frame.flags:
            payload = decode_payload(frame.message_type, frame.payload)
            self.emit_ack(frame.seq, result, getattr(payload, "round_id", 0),
                          getattr(payload, "play_epoch", 0))

    def emit(self, payload, seq=10, tick_ms=1000):
        raw = encode_frame(make_frame(payload, seq=seq, tick_ms=tick_ms))
        self.callback(self.characteristics[0], raw)

    def emit_ack(self, seq, result=AckResult.OK, round_id=0, epoch=0):
        self.emit(Ack(seq, result, 0, round_id, epoch))

    def drop(self):
        self.is_connected = False
        self.disconnected_callback(self)
