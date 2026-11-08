"""Virtual BLE radio using the real v1 bytes and GATT/session code paths."""

import asyncio
from collections import OrderedDict
from contextlib import suppress
import math
from types import SimpleNamespace
import time

from .ble_common import SERVICE_UUID, TX_UUID, RX_UUID, INFO_UUID, BleError
from .protocol import (
    Ack, AckResult, Config, DataMode, Feedback, FrameFlags, GameState, Hello,
    ImuSample, PlayerOp, PlayerOperation, SetState, Status, SyncRequest, SyncResponse,
    decode_frame, decode_payload, encode_frame, make_frame,
)


class VirtualWatch:
    def __init__(self, index):
        self.index = index
        self.device_id = index.to_bytes(8, "big")
        self.address = f"SIM:{index:012X}"
        self.name = f"MotionBeat Simulator {index}"
        self.boot_id = 1
        self._boot = time.monotonic()
        self._seq = 0
        self.powered = True
        self.client = None
        self.config = Config(50, DataMode.RAW_IMU)
        self.state = SetState(0, 0, GameState.LOBBY, False, 0)
        self.commands = OrderedDict()
        self.feedback = []
        self.drop_ack_count = 0
        self._pending_ops = {}

    def tick(self):
        return (int((time.monotonic() - self._boot) * 1000) + 5000 * self.index) & 0xFFFFFFFF

    def frame(self, payload, tick=None):
        result = make_frame(payload, seq=self._seq, tick_ms=self.tick() if tick is None else tick)
        self._seq = (self._seq + 1) & 0xFFFF
        return result

    def emit(self, payload, tick=None):
        frame = self.frame(payload, tick)
        if self.client and self.client.is_connected and self.client.callback:
            self.client.callback(self.client.tx, encode_frame(frame))
        return frame

    def status(self):
        s = self.state
        self.emit(Status(s.round_id, s.play_epoch, s.state, s.stream))

    async def press(self, op):
        if not self.client or not self.client.is_connected:
            raise BleError("virtual watch is not connected")
        r, e = (0, 0) if op == PlayerOp.JOIN else (self.state.round_id, self.state.play_epoch)
        frame = self.frame(PlayerOperation(r, e, op))
        raw = encode_frame(frame)
        future = asyncio.get_running_loop().create_future()
        self._pending_ops[frame.seq] = future
        try:
            for attempt in range(3):
                self.client.callback(self.client.tx, raw)
                try:
                    return await asyncio.wait_for(asyncio.shield(future), 0.3)
                except TimeoutError:
                    if attempt == 2:
                        raise BleError("virtual player operation did not receive an ACK")
        finally:
            self._pending_ops.pop(frame.seq, None)
            if not future.done():
                future.cancel()

    async def power(self, on, reboot=False):
        self.powered = on
        if self.client:
            await self.client.disconnect()
        if on and reboot:
            self.boot_id += 1
            self._boot = time.monotonic()
            self._seq = 0
            self.commands.clear()
            self.state = SetState(0, 0, GameState.LOBBY, False, 0)


class VirtualClient:
    def __init__(self, device, *, disconnected_callback, timeout):
        self.watch = device.watch
        self._disconnected = disconnected_callback
        self.is_connected = False
        self.callback = None
        self._producer = None
        self.tx = SimpleNamespace(uuid=TX_UUID, properties=["notify"])
        chars = [self.tx, SimpleNamespace(uuid=RX_UUID, properties=["write"]),
                 SimpleNamespace(uuid=INFO_UUID, properties=["read"])]
        self.services = SimpleNamespace(get_service=lambda uuid: (
            SimpleNamespace(characteristics=chars) if uuid == SERVICE_UUID else None))

    async def connect(self):
        if not self.watch.powered or (self.watch.client and self.watch.client.is_connected):
            raise BleError("virtual watch unavailable")
        self.is_connected = True
        self.watch.client = self
        self.watch.commands.clear()  # Reliable seq/cache scope is one BLE connection.

    async def disconnect(self):
        was_connected = self.is_connected
        self.is_connected = False
        if self._producer:
            self._producer.cancel()
            with suppress(asyncio.CancelledError):
                await self._producer
            self._producer = None
        if self.watch.client is self:
            self.watch.client = None
        if was_connected:
            self._disconnected(self)

    async def start_notify(self, characteristic, callback):
        self.callback = callback
        self._producer = asyncio.create_task(self._produce())

    async def stop_notify(self, characteristic):
        self.callback = None

    async def read_gatt_char(self, characteristic, *, use_cached=False):
        return encode_frame(make_frame(Hello(self.watch.device_id, self.watch.boot_id), seq=0,
                                       tick_ms=self.watch.tick()))

    async def _produce(self):
        next_status = time.monotonic()
        next_sample = next_status
        while self.is_connected:
            now = time.monotonic()
            if now >= next_status:
                self.watch.status()
                next_status = now + 1
            if (self.watch.state.stream and self.watch.config.mode == DataMode.RAW_IMU
                    and now >= next_sample):
                angle = now * 4 + self.watch.index
                self.watch.emit(ImuSample((int(math.sin(angle) * 400), self.watch.index * 10, 1000),
                                          (0, int(math.cos(angle) * 100), 0)))
                next_sample = now + 1 / max(1, self.watch.config.sample_hz)
            await asyncio.sleep(min(0.02, 1 / max(1, self.watch.config.sample_hz)))

    async def write_gatt_char(self, characteristic, raw, *, response=True):
        if not self.is_connected:
            raise BleError("virtual device disconnected")
        frame = decode_frame(raw)
        payload = decode_payload(frame.message_type, frame.payload)
        w = self.watch
        if isinstance(payload, SyncRequest):
            t2 = w.tick()
            w.emit(SyncResponse(payload.sync_id, payload.pc_t1, t2))
            return
        if isinstance(payload, Ack):
            future = w._pending_ops.get(payload.ack_seq)
            if future is not None and not future.done():
                future.set_result(payload)
            return
        result = AckResult.OK
        previous = w.commands.get(frame.seq)
        if previous:
            result = previous[1] if previous[0] == bytes(raw) else AckResult.BAD_PAYLOAD
        else:
            if isinstance(payload, Config):
                if payload.mode == DataMode.ACTION_EVENTS:
                    result = AckResult.UNSUPPORTED
                else:
                    w.config = payload
            elif isinstance(payload, SetState):
                w.state = payload
            elif isinstance(payload, Feedback):
                if (payload.round_id, payload.play_epoch) != (w.state.round_id, w.state.play_epoch):
                    result = AckResult.STALE_CONTEXT
                elif not any((p.round_id, p.play_epoch, p.feedback_id) ==
                             (payload.round_id, payload.play_epoch, payload.feedback_id) for p in w.feedback):
                    w.feedback.append(payload)
                    w.feedback = w.feedback[-100:]
            else:
                result = AckResult.UNSUPPORTED
            w.commands[frame.seq] = (bytes(raw), result)
            while len(w.commands) > 64:
                w.commands.popitem(last=False)
        if frame.flags & FrameFlags.ACK_REQUIRED:
            if w.drop_ack_count:
                w.drop_ack_count -= 1
            else:
                w.emit(Ack(frame.seq, result, 0, w.state.round_id, w.state.play_epoch))
        if isinstance(payload, SetState):
            w.status()


class SimulatedRadio:
    def __init__(self, count=2):
        self.watches = [VirtualWatch(i + 1) for i in range(count)]

    def scanner_factory(self, *, detection_callback, service_uuids):
        watches = self.watches

        class Scanner:
            async def __aenter__(self):
                for watch in watches:
                    if watch.powered and not (watch.client and watch.client.is_connected):
                        detection_callback(SimpleNamespace(address=watch.address, name=watch.name, watch=watch),
                                           SimpleNamespace(local_name=watch.name, rssi=-40,
                                                           service_uuids=[SERVICE_UUID]))
                return self

            async def __aexit__(self, *args):
                pass

        return Scanner()

    client_factory = VirtualClient

    def get(self, device_id):
        for watch in self.watches:
            if watch.device_id.hex().upper() == device_id.upper():
                return watch
        raise ValueError("unknown virtual device_id")
