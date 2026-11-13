"""D-owned connection registry, synchronized telemetry, routing and recovery.

Game state is supplied by the controller. No recognition, score accumulation,
music playback or game UI lives in this module.
"""

import asyncio
import os
from collections import OrderedDict, deque
from contextlib import suppress
from dataclasses import dataclass, field
import itertools
import json
import random
import time

from .ble_common import BleError
from .ble_scanner import DeviceScanner
from .config import BridgeConfig
from .device_session import ConnectionLost, DeviceSession
from .protocol import (Ack, AckResult, ActionEvent, Config, DataMode, Feedback, GameState,
                       Hello, ImuSample, PlayerOperation, SetState, Status)
from .time_sync import TimeSynchronizer


def now_ms():
    return time.monotonic() * 1000


@dataclass(eq=False)
class ManagedDevice:
    discovered: object
    initial: asyncio.Future
    device_id: str = ""
    generation: int = 0
    boot_id: int = 0
    session: DeviceSession | None = None
    task: asyncio.Task | None = None
    ready: bool = False
    closed: bool = False
    close_reason: str = "manual"
    state_applied: bool = False
    valid_after_ms: float = float("inf")
    offline_since_ms: float | None = None
    target: SetState = field(default_factory=lambda: SetState(0, 0, GameState.LOBBY, False, 0))
    config: Config = field(default_factory=lambda: Config(50, DataMode.RAW_IMU))
    clock: TimeSynchronizer = field(default_factory=TimeSynchronizer)
    commands: asyncio.PriorityQueue = field(default_factory=asyncio.PriorityQueue)
    status_event: asyncio.Event = field(default_factory=asyncio.Event)
    state_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    state_serial: int = 0
    last_status: tuple | None = None
    active_command: tuple | None = None
    op_cache: OrderedDict = field(default_factory=OrderedDict)
    op_tasks: set = field(default_factory=set)
    accepted_samples: int = 0
    rejected_samples: int = 0
    data_gaps: int = 0
    latencies: deque = field(default_factory=lambda: deque(maxlen=4096))

    def public(self):
        session = self.session
        values = sorted(self.latencies)
        return {"device_id": self.device_id, "name": self.discovered.name,
                "connection_gen": self.generation, "boot_id": self.boot_id,
                "ready": self.ready, "closed": self.closed, "player_id": self.target.player_id,
                "state_applied": self.state_applied, "offline_since_ms": self.offline_since_ms or 0,
                "sync": self.clock.public(), "accepted_samples": self.accepted_samples,
                "rejected_samples": self.rejected_samples, "data_gaps": self.data_gaps,
                "latency_samples": len(values),
                "latency_p95_ms": values[min(len(values) - 1, int(len(values) * .95))] if values else 0,
                "invalid_frames": session.invalid_frames if session else 0,
                "dropped_frames": session.dropped_frames if session else 0,
                "sequence_missing": session.sequence.missing if session else 0}


class DeviceManager:
    def __init__(self, config=None, *, scanner=None, client_factory=None, publish=None, log=None,
                 gesture_service=None, gesture_coordinate_config=None):
        self.config = config or BridgeConfig()
        self.scanner = scanner or DeviceScanner()
        self.client_factory = client_factory
        self.publish = publish or (lambda name, data, critical=True: None)
        self.log = log
        self.devices = {}
        self._records = set()
        self._generations = {}
        self._connect_lock = asyncio.Lock()
        self._order = itertools.count()
        self._sync_id = itertools.count()
        self._ops = {}
        self._targets = {}
        self.controller_id = None
        self.controller_enabled = False
        self.snapshot_revision = -1
        self._closed = False
        self._scan_task = None
        self.gesture_service = gesture_service
        self.gesture_coordinate_config = gesture_coordinate_config
        self._links = {}
        self._links_round = {}

    def emit(self, name, data, critical=True):
        if self.log and critical:
            self.log.write(name, **data)
        self.publish(name, data, critical)

    async def scan(self, timeout=None):
        async with self._connect_lock:
            task = asyncio.create_task(self.scanner.scan(timeout or self.config.scan_seconds))
            self._scan_task = task
            try:
                records = await task
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                records = []
            finally:
                if self._scan_task is task:
                    self._scan_task = None
        for record in records:
            self.emit("device.found", record.public())
        return [r.public() for r in records]

    async def stop_scan(self):
        task = self._scan_task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return {"stopped": True}

    async def connect(self, discovery_id):
        record = self.scanner.resolve(discovery_id)
        for existing in self._records:
            if not existing.closed and existing.discovered.address.casefold() == record.address.casefold():
                raise BleError("device is already connecting or connected")
        if sum(not r.closed for r in self._records) >= self.config.max_players:
            raise BleError("configured device limit reached")
        initial = asyncio.get_running_loop().create_future()
        managed = ManagedDevice(record, initial)
        managed.config = Config(self.config.sample_hz, DataMode.RAW_IMU)
        managed.commands = asyncio.PriorityQueue(self.config.command_queue_size)
        self._records.add(managed)
        managed.task = asyncio.create_task(self._supervise(managed))
        try:
            return await asyncio.shield(initial)
        except BaseException:
            await self._stop(managed)
            if initial.done() and not initial.cancelled():
                initial.exception()
            else:
                initial.cancel()
            raise

    def get(self, identity):
        managed = self.devices.get(identity)
        if managed is None or managed.closed:
            raise BleError("unknown or closed device")
        return managed

    def _next_generation(self, r):
        self._generations[r.device_id] = self._generations.get(r.device_id, 0) + 1
        r.generation = self._generations[r.device_id]

    async def _open(self, r, reconnect_deadline):
        async with self._connect_lock:
            if reconnect_deadline is None:
                candidates = [r.discovered]
            else:
                remaining = reconnect_deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("reconnect deadline expired")
                candidates = await self.scanner.scan(min(self.config.scan_seconds, remaining))
                active = {x.discovered.address.casefold() for x in self._records if x is not r and x.ready}
                candidates = [x for x in candidates if x.address.casefold() not in active]
                candidates.sort(key=lambda x: x.address.casefold() != r.discovered.address.casefold())
            for candidate in candidates:
                session = DeviceSession(candidate, client_factory=self.client_factory,
                                        operation_timeout=self.config.connect_timeout_s,
                                        ack_timeout=self.config.ack_timeout_ms / 1000,
                                        max_retries=self.config.max_retries,
                                        queue_size=self.config.imu_queue_size,
                                        control_size=self.config.command_queue_size)
                try:
                    await session.connect()
                    identity = session.hello.device_id.hex().upper()
                    if r.device_id and identity != r.device_id:
                        await session.close()
                        continue
                    other = self.devices.get(identity)
                    if other is not None and other is not r and not other.closed:
                        raise BleError("DUPLICATE_DEVICE_ID")
                    if other is not None and other is not r and other.closed:
                        r.offline_since_ms = other.offline_since_ms
                    r.device_id, r.boot_id, r.session, r.discovered = identity, session.hello.boot_id, session, candidate
                    self.devices[identity] = r
                    self._next_generation(r)
                    return
                except BaseException:
                    with suppress(BleError):
                        await session.close()
                    raise
        raise BleError("expected device not currently advertising")

    async def _supervise(self, r):
        ever_ready = False
        deadline = None
        attempt = 0
        try:
            while not self._closed:
                try:
                    if deadline is None:
                        await self._open(r, None)
                    else:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            r.close_reason = "reconnect expired"
                            break
                        delay = min((1, 2, 4, 8, 8)[min(attempt, 4)] + random.uniform(0, .3), remaining)
                        await asyncio.sleep(delay)
                        async with asyncio.timeout(max(.001, deadline - time.monotonic())):
                            await self._open(r, deadline)
                        attempt += 1
                    await self._live(r, recovered=ever_ready, deadline=deadline)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    r.ready = r.state_applied = False
                    r.valid_after_ms = float("inf")
                    if not r.initial.done():
                        r.close_reason = "connection failed"
                        r.initial.set_exception(BleError(str(exc) or type(exc).__name__))
                        return
                    if not ever_ready:
                        ever_ready = True  # Initial future completed inside _live.
                    if deadline is None or r.offline_since_ms is None:
                        r.offline_since_ms = now_ms()
                        deadline = time.monotonic() + self.config.reconnect_window_s
                        attempt = 0
                        self._next_generation(r)
                        self.emit("device.offline", {**r.public(), "reason": str(exc)})
                    if r.session:
                        with suppress(BleError):
                            await r.session.close()
                    if "version" in str(exc).lower() or "DUPLICATE_DEVICE_ID" in str(exc):
                        r.close_reason = "incompatible device"
                        break
                    self.emit("device.reconnect_wait", {"device_id": r.device_id, "attempt": attempt,
                                                        "reason": str(exc)})
                    continue
                # _live runs until an error. A successful restoration resets its deadline.
        finally:
            r.closed = True
            r.ready = r.state_applied = False
            if r.session:
                with suppress(BleError):
                    await r.session.close()
            if not r.initial.done():
                r.initial.cancel()
            if r.device_id:
                if r.close_reason == "reconnect expired":
                    self._targets.pop(r.device_id, None)
                self.emit("device.closed", {**r.public(), "reason": r.close_reason,
                    "offline_duration_ms": now_ms() - r.offline_since_ms if r.offline_since_ms else 0})

    async def _live(self, r, recovered=False, deadline=None):
        r.clock = TimeSynchronizer(max_rtt_ms=self.config.sync_max_rtt_ms,
                                  max_age_ms=self.config.sync_period_s * 3 * 1000,
                                  window=self.config.sync_samples)
        r.last_status = None
        r.status_event.clear()
        r.op_cache.clear()
        tasks = [asyncio.create_task(self._pump(r)), asyncio.create_task(self._command_worker(r))]
        try:
            remaining = deadline - time.monotonic() if deadline else self.config.request_timeout_s
            async with asyncio.timeout(max(.001, remaining)):
                await self._command(r, r.config)
                await self._synchronize(r)
                r.target = self._targets.get(r.device_id, SetState(0, 0, GameState.LOBBY, False, 0))
                target = r.target if self.controller_enabled else SetState(
                    r.target.round_id, r.target.play_epoch, GameState.PAUSED, False, r.target.player_id)
                if r.target.round_id == 0 and not self.controller_enabled:
                    target = SetState(0, 0, GameState.LOBBY, False, 0)
                await self.set_state(r.device_id, target)
            previous_offline = r.offline_since_ms
            r.offline_since_ms = None
            r.ready = True
            self.emit("device.ready", {**r.public(), "recovered": recovered,
                                       "offline_duration_ms": now_ms() - previous_offline if previous_offline else 0})
            if not r.initial.done():
                r.initial.set_result(r.public())
            tasks.append(asyncio.create_task(self._health(r)))
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            raise ConnectionLost("device task stopped")
        finally:
            for task in tasks:
                task.cancel()
            for task in r.op_tasks:
                task.cancel()
            await asyncio.gather(*tasks, *r.op_tasks, return_exceptions=True)
            r.op_tasks.clear()
            while not r.commands.empty():
                _, _, _, _, future = r.commands.get_nowait()
                if not future.done():
                    future.set_exception(ConnectionLost("connection generation changed"))

    async def _synchronize(self, r, count=None):
        r.clock.start_burst()
        accepted = 0
        for _ in range(count or self.config.sync_samples):
            try:
                t1, received = await r.session.exchange_sync(next(self._sync_id) & 0xFFFF,
                                                            timeout=self.config.probe_grace_ms / 1000)
                message = received.message
                r.clock.add_exchange(t1, message.dev_t2, received.frame.tick_ms, received.received_pc_ms)
                accepted += 1
            except (TimeoutError, ValueError):
                continue
        if accepted == 0 or not r.clock.valid():
            raise BleError("time synchronization failed")
        self.emit("device.sync", {"device_id": r.device_id, **r.clock.public()})

    async def _health(self, r):
        next_sync = time.monotonic() + self.config.sync_period_s
        while True:
            await asyncio.sleep(.1)
            if now_ms() - r.session.last_valid_pc_ms >= self.config.silent_probe_ms:
                async with asyncio.timeout(self.config.probe_grace_ms / 1000):
                    await self._synchronize(r, count=1)
            if time.monotonic() >= next_sync:
                try:
                    await self._synchronize(r)
                except BleError:
                    r.state_applied = False
                    self.emit("device.degraded", {"device_id": r.device_id, "reason": "clock sync failed"})
                    raise
                next_sync = time.monotonic() + self.config.sync_period_s

    async def _command(self, r, payload, priority=None):
        if r.closed or r.session is None:
            raise ConnectionLost("device has no active session")
        if r.commands.full():
            raise BleError("BUSY: device command queue full")
        feedback = isinstance(payload, Feedback)
        if feedback and sum(isinstance(item[3], Feedback) for item in r.commands._queue) >= 16:
            raise BleError("BUSY: feedback queue full")
        priority = (2 if feedback else 0 if isinstance(payload, SetState) else 1) if priority is None else priority
        future = asyncio.get_running_loop().create_future()
        expires = now_ms() + self.config.feedback_ttl_ms if feedback else float("inf")
        r.commands.put_nowait((priority, next(self._order), expires, payload, future))
        if isinstance(payload, SetState) and r.active_command and isinstance(r.active_command[0], Feedback):
            r.active_command[1].cancel()
        try:
            return await asyncio.shield(future)
        finally:
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()

    async def _command_worker(self, r):
        while True:
            _, _, expires, payload, future = await r.commands.get()
            if future.done():
                continue
            if isinstance(payload, Feedback) and (not self.controller_enabled or now_ms() > expires or
                    (payload.round_id, payload.play_epoch) != (r.target.round_id, r.target.play_epoch)):
                future.set_exception(BleError("stale feedback discarded"))
                continue
            task = asyncio.create_task(r.session.send(payload))
            r.active_command = (payload, task)
            try:
                result = await task
                if not future.done():
                    future.set_result(result)
            except asyncio.CancelledError:
                if not future.done():
                    future.set_exception(BleError("command superseded or connection closed"))
                if asyncio.current_task().cancelling():
                    raise
            except Exception as exc:
                if not future.done():
                    future.set_exception(exc)
            finally:
                r.active_command = None

    async def set_state(self, identity, target):
        r = self.get(identity)
        if r.target == target and r.state_lock.locked():
            async with r.state_lock:
                if r.target == target and r.state_applied:
                    return {"device_id": identity, "state_applied": True}
        r.state_serial += 1
        serial = r.state_serial
        r.target = target
        r.state_applied = False
        async with r.state_lock:
            if serial != r.state_serial:
                raise BleError("state request superseded")
            start = now_ms()
            await self._command(r, target)
            async with asyncio.timeout(self.config.connect_timeout_s):
                while True:
                    status = r.last_status
                    if status and status[1] >= start:
                        s = status[0]
                        if (s.round_id, s.play_epoch, s.state, s.stream) == (
                                target.round_id, target.play_epoch, target.state, target.stream):
                            break
                    r.status_event.clear()
                    await r.status_event.wait()
            if serial != r.state_serial:
                raise BleError("state request superseded")
            r.state_applied = True
            r.valid_after_ms = start
            return {"device_id": identity, "state_applied": True}

    async def configure(self, identity, payload):
        r = self.get(identity)
        await self._command(r, payload)
        r.config = payload
        self.emit("data.gap", {"device_id": identity, "reason": "configuration changed"})
        return {"device_id": identity, "configured": True}

    async def feedback(self, identity, payload):
        r = self.get(identity)
        if not r.ready or not r.state_applied or not r.target.stream:
            raise BleError("feedback target is not participating")
        await self._command(r, payload)
        # 板端据此亮屏/发声；记一条便于对着设备日志排查
        self.emit("device.feedback", {"device_id": identity, "feedback_id": payload.feedback_id,
                                      "grade": int(payload.grade), "score": payload.score})
        return {"device_id": identity, "feedback_id": payload.feedback_id}

    async def _pump(self, r):
        dropped = 0
        while True:
            received = await r.session.receive()
            message = received.message
            if r.session.dropped_frames != dropped or received.sequence_status == "gap":
                dropped = r.session.dropped_frames
                r.data_gaps += 1
                self.emit("data.gap", {"device_id": r.device_id, "connection_gen": r.generation,
                                       "reason": "sample sequence or queue gap"})
            if isinstance(message, Status):
                r.last_status = (message, received.received_pc_ms)
                r.status_event.set()
            elif isinstance(message, Hello) and message.boot_id != r.boot_id:
                raise ConnectionLost("boot_id changed")
            elif isinstance(message, PlayerOperation):
                self._player_op(r, received)
            elif isinstance(message, (ImuSample, ActionEvent)):
                if (not self.controller_enabled or not r.ready or not r.state_applied or not r.target.stream
                        or not r.clock.valid() or received.sequence_status in ("duplicate", "old", "reordered")):
                    r.rejected_samples += 1
                    continue
                device_ms, pc_ms = r.clock.to_pc(received.frame.tick_ms)
                age = received.received_pc_ms - pc_ms
                if pc_ms < r.valid_after_ms or age < -50 or age > 500:
                    r.rejected_samples += 1
                    continue
                data = {"device_id": r.device_id, "connection_gen": r.generation,
                        "seq": received.frame.seq, "device_ms": device_ms, "pc_ms": pc_ms,
                        "received_pc_ms": received.received_pc_ms, "player_id": r.target.player_id}
                if isinstance(message, ImuSample) and r.config.mode == DataMode.RAW_IMU:
                    data.update(acc_mg=list(message.acc_mg), gyro_dps=list(message.gyro_dps))
                    name = "imu.sample"
                elif isinstance(message, ActionEvent) and r.config.mode == DataMode.ACTION_EVENTS:
                    if (message.round_id, message.play_epoch) != (r.target.round_id, r.target.play_epoch):
                        r.rejected_samples += 1
                        continue
                    data.update(round_id=message.round_id, play_epoch=message.play_epoch,
                                event_id=message.event_id, action=message.action.name, confidence=message.confidence)
                    name = "action.event"
                else:
                    continue
                r.accepted_samples += 1
                r.latencies.append(age)
                self.emit(name, data, critical=False)
                if name == "imu.sample":
                    self._imu_seen = getattr(self, "_imu_seen", 0) + 1
                    gyro = data.get("gyro_dps") or (0.0, 0.0, 0.0)
                    mag = (gyro[0] ** 2 + gyro[1] ** 2 + gyro[2] ** 2) ** 0.5
                    self._imu_peak = max(getattr(self, "_imu_peak", 0.0), mag)
                    if self.log and (self._imu_seen == 1 or self._imu_seen % 200 == 0):
                        self.log.write("imu.flow", device_id=r.device_id, count=self._imu_seen,
                                       player_id=r.target.player_id, stream=r.target.stream,
                                       peak_gyro_dps=round(self._imu_peak, 1))
                        self._imu_peak = 0.0
                    self._feed_gesture(r, data)

    def _feed_gesture(self, r, data):
        """把一个 IMU 样本转给该设备的手势服务；第一个样本到达时才启动子进程。"""
        if not self.gesture_service:
            return
        key = r.device_id
        link = self._links.get(key)
        # 每局开始时重建手势服务：上一局结束时数据是突然停的，
        # 分割器可能停在 Active 出不来，之后有数据也不再产段。
        # 局号或连接代次变化都要重建：同一局内设备重连后，
        # 旧进程的 device_ms 与新数据对不上，分割器会一直卡住。
        round_seen = self._links_round.get(key)
        current = (r.target.round_id, r.target.play_epoch, r.generation)
        if link is not None and round_seen != current:
            self._links.pop(key, None)
            asyncio.create_task(link.close())
            link = None
        if link is not None and not link.running:
            # 子进程已经退出（崩溃、被信号杀掉、管道断开）：丢掉重建，
            # 否则 feed() 会静默失败，表现为"有数据但永远没有手势"。
            self._links.pop(key, None)
            link = None
        if link is None:
            link = self._links[key] = self._make_link(r, data)
            self._links_round[key] = current
            asyncio.create_task(link.start())
        link.context = {"device_id": data["device_id"], "player_id": data.get("player_id", 0),
                        "round_id": r.target.round_id, "play_epoch": r.target.play_epoch}
        record = os.environ.get("MB_RECORD")
        if record:
            try:
                with open(record, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"seq": data["seq"], "device_ms": data["device_ms"],
                                         "acc_mg": data["acc_mg"], "gyro_dps": data["gyro_dps"]}) + "\n")
            except Exception:
                pass
        acc = [v / 1000.0 for v in data.get("acc_mg", (0, 0, 0))]
        gyro = list(data.get("gyro_dps", (0.0, 0.0, 0.0)))
        # 设备 ID 在桥接里是十六进制字符串，服务端按 uint32 解析；
        # 直接发字符串会让每一行都被判成 malformed。
        try:
            device_key = int(str(data["device_id"])[:8], 16) & 0xFFFFFFFF
        except (ValueError, TypeError):
            device_key = 1
        link.feed(device_key, data["seq"], data["device_ms"], acc, gyro)

    def _make_link(self, r, data):
        from .gesture_link import GestureLink

        def on_event(action, start_ms, end_ms, peak_ms, confidence):
            ctx = self._links.get(r.device_id)
            ctx = ctx.context if ctx else {}
            payload = {
                "device_id": ctx.get("device_id", r.device_id),
                "connection_gen": r.generation,
                "player_id": ctx.get("player_id", 0),
                "round_id": ctx.get("round_id", 0),
                "play_epoch": ctx.get("play_epoch", 0),
                "event_id": peak_ms,
                "action": action,
                "confidence": max(0, min(100, int(round(confidence * 100)))),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "peak_ms": peak_ms,
            }
            self.emit("action.event", payload, critical=False)
            if self.log:
                self.log.write("action.event", **payload)

        return GestureLink(self.gesture_service, self.gesture_coordinate_config,
                           on_event=on_event,
                           log=(lambda name, **kw: self.log.write(name, **kw)) if self.log else None)

    async def _close_gestures(self):
        links = list(self._links.values())
        self._links.clear()
        for link in links:
            try:
                await link.close()
            except Exception:
                pass

    def _player_op(self, r, received):
        key = received.frame.seq
        cached = r.op_cache.get(key)
        if cached:
            if cached[0] != received.frame:
                task = asyncio.create_task(r.session.reply(Ack(key, AckResult.BAD_PAYLOAD, 0,
                                                              r.target.round_id, r.target.play_epoch)))
            elif cached[1] is not None:
                task = asyncio.create_task(r.session.reply(cached[1]))
            else:
                return
        else:
            r.op_cache[key] = [received.frame, None]
            while len(r.op_cache) > 64:
                r.op_cache.popitem(last=False)
            task = asyncio.create_task(self._decide_op(r, received))
        r.op_tasks.add(task)
        def finished(completed):
            r.op_tasks.discard(completed)
            if not completed.cancelled():
                error = completed.exception()
                if error is not None:
                    self.emit("operation.error", {"device_id": r.device_id, "reason": str(error)})
        task.add_done_callback(finished)

    async def _decide_op(self, r, received):
        op_id = f"{r.device_id}:{r.generation}:{received.frame.seq}"
        future = asyncio.get_running_loop().create_future()
        self._ops[op_id] = future
        try:
            if not self.controller_enabled or not r.ready:
                result = (AckResult.BUSY, r.target.round_id, r.target.play_epoch)
            else:
                m = received.message
                self.emit("player.op", {"operation_id": op_id, "device_id": r.device_id,
                                        "connection_gen": r.generation, "seq": received.frame.seq,
                                        "op": m.op.name, "round_id": m.round_id, "play_epoch": m.play_epoch})
                try:
                    result = await asyncio.wait_for(future, .75)
                except TimeoutError:
                    result = (AckResult.BUSY, r.target.round_id, r.target.play_epoch)
            ack = Ack(received.frame.seq, result[0], 0, result[1], result[2])
            if received.frame.seq in r.op_cache:
                r.op_cache[received.frame.seq][1] = ack
            await r.session.reply(ack)
        finally:
            self._ops.pop(op_id, None)

    def operation_result(self, op_id, result, round_id, epoch):
        future = self._ops.get(op_id)
        if future is None or future.done():
            raise ValueError("operation is unknown, expired or already decided")
        future.set_result((result, round_id, epoch))
        return {"operation_id": op_id}

    def attach(self, controller_id):
        if self.controller_id != controller_id:
            self._targets.clear()
            self.snapshot_revision = -1
        self.controller_id = controller_id
        self.controller_enabled = False
        return {"controller_id": controller_id, "devices": [r.public() for r in self.devices.values() if not r.closed]}

    async def snapshot(self, revision, targets):
        if revision <= self.snapshot_revision:
            raise ValueError("stale snapshot revision")
        self.snapshot_revision = revision
        self._targets = targets
        self.controller_enabled = True
        results = await asyncio.gather(*(self.set_state(identity, targets.get(identity,
                    SetState(0, 0, GameState.LOBBY, False, 0)))
                    for identity, r in self.devices.items() if r.ready and not (r.state_applied and r.target ==
                        targets.get(identity, SetState(0, 0, GameState.LOBBY, False, 0)))), return_exceptions=True)
        errors = [str(value) for value in results if isinstance(value, Exception)]
        return {"revision": revision, "applied": not errors, "errors": errors}

    async def suspend(self):
        self.controller_enabled = False
        for future in self._ops.values():
            if not future.done():
                future.set_result((AckResult.BUSY, 0, 0))
        tasks = []
        for identity, r in self.devices.items():
            r.state_applied = False
            if r.ready:
                s = r.target
                tasks.append(self.set_state(identity, SetState(s.round_id, s.play_epoch,
                                            GameState.PAUSED if s.round_id else GameState.LOBBY, False, s.player_id)))
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _stop(self, r):
        if r.task and not r.task.done():
            r.task.cancel()
            await asyncio.gather(r.task, return_exceptions=True)
        r.closed = True
        # 断开时同步关闭该设备的手势服务：设备重连后数据时间会跳变，
        # 沿用旧进程会让分割器停在旧状态里，表现为“有数据但再也不出动作”。
        link = self._links.pop(r.device_id, None)
        if link is not None:
            try:
                await link.close()
            except Exception:
                pass

    async def disconnect(self, identity):
        r = self.get(identity)
        await self._stop(r)
        return {"device_id": identity, "closed": True}

    async def close(self):
        self._closed = True
        await self.stop_scan()
        await self.suspend()
        await asyncio.gather(*(self._stop(r) for r in self._records), return_exceptions=True)
        await self._close_gestures()
