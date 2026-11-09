"""One verified BLE link with bounded notifications and serialized commands.

A session is single use: create a new instance after disconnect. Link verified
does not mean DEVICE_READY: clock synchronization and room state come later.
"""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
import time

from .ble_common import BleError, SERVICE_UUID, TX_UUID, RX_UUID, INFO_UUID, load_bleak
from .ble_scanner import DiscoveredDevice, positive_seconds
from .protocol import (
    Ack, AckResult, Frame, FrameFlags, Hello, MessageType, Payload, ProtocolError, SyncRequest, SyncResponse,
    decode_frame, decode_payload, encode_frame, make_frame,
)
from .time_sync import SequenceWindow


class ConnectionLost(BleError):
    pass


class AckTimeout(BleError):
    pass


class CommandRejected(BleError):
    def __init__(self, ack: Ack):
        self.ack = ack
        super().__init__(f"device rejected seq={ack.ack_seq}: {ack.result.name}, detail={ack.detail}")


@dataclass(frozen=True, slots=True)
class ReceivedMessage:
    frame: Frame
    message: Payload
    received_pc_ms: float
    sequence_status: str = "new"


class DeviceSession:
    def __init__(self, discovered: DiscoveredDevice, *, client_factory=None,
                 operation_timeout=5.0, ack_timeout=0.3, max_retries=2, queue_size=128, control_size=32):
        if not isinstance(discovered, DiscoveredDevice):
            raise TypeError("pass a DiscoveredDevice, not a Bluetooth address")
        self.discovered = discovered
        self.operation_timeout = positive_seconds(operation_timeout)
        self.ack_timeout = positive_seconds(ack_timeout)
        if type(max_retries) is not int or max_retries < 0:
            raise ValueError("max_retries must be a nonnegative integer")
        if type(queue_size) is not int or queue_size < 1:
            raise ValueError("queue_size must be a positive integer")
        if type(control_size) is not int or control_size < 1:
            raise ValueError("control_size must be a positive integer")
        self.max_retries = max_retries
        self._factory = client_factory
        self._queue = asyncio.Queue(maxsize=queue_size)
        self._controls = asyncio.Queue(maxsize=control_size)
        self._available = asyncio.Event()
        self._closed_event = asyncio.Event()
        self._command_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()
        self._client = None
        self._tx = self._rx = None
        self._accepting = False
        self._used = False
        self._closing = False
        self._seq = 0
        self._pending = None
        self._sync_pending = None
        self.hello: Hello | None = None
        self.invalid_frames = 0
        self.dropped_frames = 0
        self.unexpected_acks = 0
        self.sequence = SequenceWindow()
        self.last_valid_pc_ms = time.monotonic() * 1000
        self.failure_reason = "disconnected"

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is None:
            await self.close()
        else:
            with suppress(BleError):
                await self.close()

    async def connect(self):
        if self._used or self._closing:
            raise BleError("session is single use; create a new DeviceSession")
        self._used = True
        factory = self._factory or load_bleak()[1]
        try:
            self._client = factory(self.discovered.device, disconnected_callback=self._disconnected,
                                   timeout=self.operation_timeout)
            async with asyncio.timeout(self.operation_timeout):
                await self._client.connect()
            self._check_link()
            service = self._client.services.get_service(SERVICE_UUID)
            if service is None:
                raise BleError("MotionBeat GATT service is missing")
            chars = {}
            for uuid, prop in ((TX_UUID, "notify"), (RX_UUID, "write"), (INFO_UUID, "read")):
                matching = [c for c in service.characteristics if c.uuid.lower() == uuid]
                if len(matching) != 1 or prop not in matching[0].properties:
                    raise BleError(f"missing, ambiguous or incompatible characteristic: {uuid} ({prop})")
                chars[uuid] = matching[0]
            self._tx, self._rx = chars[TX_UUID], chars[RX_UUID]
            self._accepting = True
            async with asyncio.timeout(self.operation_timeout):
                await self._client.start_notify(self._tx, self._notified)
            async with asyncio.timeout(self.operation_timeout):
                raw = await self._client.read_gatt_char(chars[INFO_UUID], use_cached=False)
            frame = decode_frame(raw)
            if frame.message_type != MessageType.HELLO:
                raise BleError("INFO must contain a HELLO frame")
            self.hello = decode_payload(frame.message_type, frame.payload)
            self._check_link()
        except BaseException as exc:
            with suppress(BleError):
                await self.close()
            if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, BleError)):
                raise
            raise BleError(f"BLE handshake failed: {exc}") from exc
        return self.hello

    def _check_link(self):
        if self._closing or self._closed_event.is_set() or not self._client or not self._client.is_connected:
            raise ConnectionLost("BLE link is closed or disconnected")

    def _clear_queue(self):
        while not self._queue.empty():
            self._queue.get_nowait()
        while not self._controls.empty():
            self._controls.get_nowait()
        self._available.clear()

    def _disconnected(self, client):
        if client is not self._client:
            return
        self._accepting = False
        self._closed_event.set()
        self._clear_queue()
        if self._pending is not None and not self._pending[1].done():
            self._pending[1].set_exception(ConnectionLost("device disconnected while awaiting ACK"))
        if self._sync_pending is not None and not self._sync_pending[2].done():
            self._sync_pending[2].set_exception(ConnectionLost("device disconnected during time sync"))

    def _notified(self, characteristic, data):
        received_ms = time.monotonic() * 1000
        if not self._accepting or self._closing or self._closed_event.is_set():
            return
        try:
            frame = decode_frame(data)
            message = decode_payload(frame.message_type, frame.payload)
        except ProtocolError:
            self.invalid_frames += 1
            return
        self.last_valid_pc_ms = received_ms
        seq_status = self.sequence.observe(frame.seq)
        received = ReceivedMessage(frame, message, received_ms, seq_status)
        if isinstance(message, SyncResponse) and self._sync_pending is not None:
            sync_id, t1, future = self._sync_pending
            if message.sync_id == sync_id and message.pc_t1 == (t1 & 0xFFFFFFFF) and not future.done():
                future.set_result(received)
                return
        if isinstance(message, Ack):
            pending = self._pending
            if pending is not None and message.ack_seq == pending[0] and not pending[1].done():
                expected_context = pending[2]
                context = (message.round_id, message.play_epoch)
                if message.result == AckResult.OK and expected_context is not None and context != expected_context:
                    self.unexpected_acks += 1
                else:
                    pending[1].set_result(message)
            else:
                self.unexpected_acks += 1
        from .protocol import ImuSample, ActionEvent
        queue = self._queue if isinstance(message, (ImuSample, ActionEvent)) else self._controls
        if queue.full():
            if queue is self._controls:
                self.failure_reason = "control queue overflow"
                self._disconnected(self._client)
                return
            queue.get_nowait()
            self.dropped_frames += 1
        queue.put_nowait(received)
        self._available.set()

    async def receive(self, timeout=None) -> ReceivedMessage:
        self._check_link()
        if timeout is not None:
            timeout = positive_seconds(timeout)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            self._check_link()
            for queue in (self._controls, self._queue):
                if not queue.empty():
                    return queue.get_nowait()
            self._available.clear()
            data_task = asyncio.create_task(self._available.wait())
            closed_task = asyncio.create_task(self._closed_event.wait())
            try:
                remaining = None if deadline is None else max(0, deadline - time.monotonic())
                done, _ = await asyncio.wait((data_task, closed_task), timeout=remaining,
                                             return_when=asyncio.FIRST_COMPLETED)
                if closed_task in done:
                    raise ConnectionLost(self.failure_reason)
                if not done:
                    raise TimeoutError("no notification before receive timeout")
            finally:
                for task in (data_task, closed_task):
                    task.cancel()
                await asyncio.gather(data_task, closed_task, return_exceptions=True)

    def _build(self, payload, tick):
        frame = make_frame(payload, seq=self._seq, tick_ms=tick & 0xFFFFFFFF)
        self._seq = (self._seq + 1) & 0xFFFF
        return frame, encode_frame(frame)

    async def _write(self, raw):
        async with self._write_lock:
            self._check_link()
            # asyncio.timeout 而不是 wait_for：3.11 的 wait_for 在内层 awaitable
            # 恰好已完成时会吞掉外层 CancelledError，导致「已取消的命令仍被下发」。
            async with asyncio.timeout(self.operation_timeout):
                await self._client.write_gatt_char(self._rx, raw, response=True)

    async def reply(self, ack: Ack):
        """ACK an upstream operation even while a downstream command awaits ACK."""
        if not isinstance(ack, Ack):
            raise TypeError("reply accepts only Ack")
        self._check_link()
        _, raw = self._build(ack, int(time.monotonic() * 1000))
        await self._write(raw)

    async def exchange_sync(self, sync_id: int, timeout=None):
        async with self._sync_lock:
            self._check_link()
            t1 = int(time.monotonic() * 1000)
            _, raw = self._build(SyncRequest(sync_id, t1 & 0xFFFFFFFF), t1)
            future = asyncio.get_running_loop().create_future()
            self._sync_pending = (sync_id, t1, future)
            try:
                await self._write(raw)
                async with asyncio.timeout(timeout or self.operation_timeout):
                    received = await asyncio.shield(future)
                return t1, received
            finally:
                self._sync_pending = None
                if not future.done():
                    future.cancel()
                elif not future.cancelled():
                    future.exception()

    async def send(self, payload: Payload) -> Ack | None:
        """Serialize writes, retry identical bytes, and wait for application ACK."""
        async with self._command_lock:
            self._check_link()
            if self.hello is None:
                raise BleError("HELLO handshake has not completed")
            tick = int(time.monotonic() * 1000) & 0xFFFFFFFF
            frame, raw = self._build(payload, tick)
            future = None
            if frame.flags & FrameFlags.ACK_REQUIRED:
                future = asyncio.get_running_loop().create_future()
                context = ((payload.round_id, payload.play_epoch)
                           if hasattr(payload, "round_id") else None)
                self._pending = (frame.seq, future, context)
            try:
                for attempt in range(self.max_retries + 1):
                    self._check_link()
                    try:
                        await self._write(raw)
                    except Exception as exc:
                        raise BleError(f"GATT write failed for seq={frame.seq}: {exc}") from exc
                    if future is None:
                        return None
                    self._check_link()
                    try:
                        async with asyncio.timeout(self.ack_timeout):
                            ack = await asyncio.shield(future)
                    except TimeoutError:
                        self._check_link()
                        if attempt < self.max_retries:
                            continue
                        raise AckTimeout(f"no application ACK for seq={frame.seq} after {attempt + 1} writes")
                    if ack.result != AckResult.OK:
                        raise CommandRejected(ack)
                    return ack
            finally:
                self._pending = None
                if future is not None:
                    if not future.done():
                        future.cancel()
                    elif not future.cancelled():
                        future.exception()  # Retrieve errors even if the write failed first.

    async def close(self):
        if self._closing:
            return
        self._closing = True
        self._accepting = False
        self._closed_event.set()
        self._clear_queue()
        if self._pending is not None and not self._pending[1].done():
            self._pending[1].set_exception(ConnectionLost("session closed while awaiting ACK"))
        if self._sync_pending is not None and not self._sync_pending[2].done():
            self._sync_pending[2].set_exception(ConnectionLost("session closed during time sync"))
        errors = []
        if self._client is not None:
            # 清理阶段仍用 wait_for：这里要的是「尽力而为地关掉」，让取消穿透到
            # 一半的 close() 反而会留下半关的连接；操作路径见 _write/send。
            try:
                if self._tx is not None and self._client.is_connected:
                    await asyncio.wait_for(self._client.stop_notify(self._tx), self.operation_timeout)
            except Exception as exc:
                errors.append(exc)
            try:
                await asyncio.wait_for(self._client.disconnect(), self.operation_timeout)
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise BleError("BLE cleanup failed: " + "; ".join(str(exc) for exc in errors))
