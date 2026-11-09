"""Single-controller loopback JSON-line API. Game authority stays in Unity."""

import asyncio
from collections import OrderedDict, deque
from contextlib import suppress
import json
import time

from .config import BridgeConfig
from .device_manager import DeviceManager, now_ms
from .protocol import AckResult, Config, DataMode, Feedback, GameState, Grade, PlayerOp, SetState
from .validation import boolean, device_id, enum_value, integer, number


class RequestError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_line(raw, limit):
    if len(raw) > limit or not raw.endswith(b"\n"):
        raise ValueError("line too long or missing LF")
    def bad_constant(value):
        raise ValueError(f"nonfinite JSON constant: {value}")
    value = json.loads(raw.decode("utf-8"), parse_constant=bad_constant, object_pairs_hook=_object)
    if not isinstance(value, dict):
        raise ValueError("message must be a JSON object")
    return value


class ControllerConnection:
    def __init__(self, writer, config):
        self.writer, self.config = writer, config
        self.control = deque()
        self.data = deque()
        self.available = asyncio.Event()
        self.attached = False
        self.closing = False
        self.cache = OrderedDict()
        self.jobs = set()
        self.dropped = 0
        self._gap_pending = False

    def send(self, message, critical=True):
        if self.closing:
            return
        queue = self.control if critical else self.data
        capacity = self.config.control_queue_size if critical else self.config.event_queue_size
        if len(queue) >= capacity:
            if critical:
                self.close()
                return
            dropped = queue.popleft()
            self.dropped += 1
            if not self._gap_pending:
                self._gap_pending = True
                self.send({"v": 1, "kind": "event", "name": "data.gap", "data": {
                    "device_id": dropped.get("data", {}).get("device_id", ""), "reason": "TCP output backlog"}})
        queue.append(message)
        self.available.set()

    def close(self):
        self.closing = True
        self.writer.close()
        self.available.set()

    async def write_loop(self):
        while not self.closing:
            if not self.control and not self.data:
                self.available.clear()
                await self.available.wait()
                continue
            message = (self.control if self.control else self.data).popleft()
            if message.get("name") == "data.gap":
                self._gap_pending = False
            if message.get("result", {}).get("clock_reply"):
                message["result"]["server_t3"] = now_ms()
            raw = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode() + b"\n"
            if len(raw) > self.config.json_line_limit:
                raise ValueError("outgoing JSON message exceeds line limit")
            self.writer.write(raw)
            await asyncio.wait_for(self.writer.drain(), 2.0)


class BridgeServer:
    def __init__(self, config=None, *, manager=None, radio=None, log=None):
        self.config = config or BridgeConfig()
        self.manager = manager or DeviceManager(
            self.config, log=log,
            gesture_service=self.config.gesture_service,
            gesture_coordinate_config=self.config.gesture_coordinate_config)
        self.manager.publish = self.publish
        self.radio = radio
        self._listener = None
        self._client = None
        self._handlers = set()
        self._closed = False

    @property
    def port(self):
        return self._listener.sockets[0].getsockname()[1] if self._listener else None

    async def start(self):
        self._listener = await asyncio.start_server(self._handle, self.config.tcp_host,
                                                    self.config.tcp_port, limit=self.config.json_line_limit)
        return self

    def publish(self, name, data, critical=True):
        if self._client:
            self._client.send({"v": 1, "kind": "event", "name": name, "data": data}, critical)

    async def _handle(self, reader, writer):
        task = asyncio.current_task()
        self._handlers.add(task)
        if self._client is not None or self._closed:
            writer.write(b'{"v":1,"kind":"error","error":{"code":"BUSY","message":"controller already connected"}}\n')
            with suppress(Exception):
                await asyncio.wait_for(writer.drain(), 1)
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()
            self._handlers.discard(task)
            return
        connection = ControllerConnection(writer, self.config)
        self._client = connection
        write_task = asyncio.create_task(connection.write_loop())
        read_task = asyncio.create_task(self._read_loop(reader, connection))
        connection.send({"v": 1, "kind": "event", "name": "bridge.hello",
                         "data": {"simulated": self.radio is not None, "server_ms": now_ms()}})
        try:
            done, _ = await asyncio.wait((write_task, read_task), return_when=asyncio.FIRST_COMPLETED)
            for completed in done:
                completed.result()
        except (ConnectionError, ValueError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            pass
        finally:
            self.manager.controller_enabled = False
            connection.close()
            for job in connection.jobs:
                job.cancel()
            await asyncio.gather(*connection.jobs, return_exceptions=True)
            for subtask in (write_task, read_task):
                subtask.cancel()
            await asyncio.gather(write_task, read_task, return_exceptions=True)
            await self.manager.suspend()
            with suppress(Exception):
                await writer.wait_closed()
            if self._client is connection:
                self._client = None
            self._handlers.discard(task)

    async def _read_loop(self, reader, connection):
        while not connection.closing:
            raw = await reader.readuntil(b"\n")
            received_ms = now_ms()
            message = parse_line(raw, self.config.json_line_limit)
            request_id = message.get("id")
            if (message.get("v") != 1 or type(message.get("v")) is not int or message.get("kind") != "request"
                    or not isinstance(request_id, str) or not 1 <= len(request_id) <= 64
                    or not isinstance(message.get("method"), str) or not isinstance(message.get("params", {}), dict)):
                connection.send({"v": 1, "kind": "error", "error": {
                    "code": "BAD_REQUEST", "message": "invalid request envelope"}})
                continue
            fingerprint = json.dumps([message["method"], message.get("params", {})], sort_keys=True)
            cached = connection.cache.get(request_id)
            if cached:
                if cached[0] != fingerprint:
                    connection.send(self._result(request_id, error=RequestError("ID_REUSED", "request id reused with different content")))
                else:
                    connection.send(cached[1])
                continue
            if len(connection.jobs) >= 32:
                connection.send(self._result(request_id, error=RequestError("BUSY", "too many requests")))
                continue
            accepted = {"v": 1, "kind": "response", "id": request_id, "stage": "accepted"}
            connection.cache[request_id] = [fingerprint, accepted]
            connection.send(accepted)
            job = asyncio.create_task(self._request(connection, request_id, message, received_ms))
            connection.jobs.add(job)
            job.add_done_callback(connection.jobs.discard)
            self._trim_cache(connection)

    @staticmethod
    def _trim_cache(connection):
        while len(connection.cache) > 64:
            completed = next((key for key, entry in connection.cache.items() if entry[1].get("stage") == "result"), None)
            if completed is None:
                break  # In-flight requests are separately bounded to 32.
            connection.cache.pop(completed)

    def _result(self, request_id, result=None, error=None):
        value = {"v": 1, "kind": "response", "id": request_id, "stage": "result", "ok": error is None}
        if error is None:
            value["result"] = result or {}
        else:
            value["error"] = {"code": getattr(error, "code", "BAD_REQUEST" if isinstance(error, ValueError) else "DEVICE_ERROR"),
                              "message": str(error)}
        return value

    async def _request(self, connection, request_id, request, received_ms):
        method = request["method"]
        params = request.get("params") or {}
        # scan.start blocks for the requested duration, so the generic request
        # deadline would abort scans longer than request_timeout_s.
        timeout_s = self.config.request_timeout_s
        if method == "scan.start":
            seconds = params.get("seconds", self.config.scan_seconds)
            if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
                timeout_s = max(timeout_s, float(seconds) + 2.0)
        try:
            async with asyncio.timeout(timeout_s):
                result = await self.dispatch(method, params, connection, received_ms)
            response = self._result(request_id, result)
        except TimeoutError:
            response = self._result(request_id, error=RequestError("TIMEOUT", "request deadline exceeded"))
        except Exception as exc:
            response = self._result(request_id, error=exc)
        if request_id in connection.cache:
            connection.cache[request_id][1] = response
        self._trim_cache(connection)
        connection.send(response)

    async def dispatch(self, method, p, connection, received_ms):
        if method == "clock.sync":
            return {"clock_reply": True, "client_t1": number(p.get("client_t1"), "client_t1"),
                    "server_t2": received_ms, "server_t3": now_ms()}
        if method == "controller.attach":
            identity = p.get("controller_id")
            if not isinstance(identity, str) or not 1 <= len(identity) <= 64:
                raise ValueError("controller_id must be a nonempty string up to 64 characters")
            if connection.attached:
                raise ValueError("controller is already attached")
            connection.attached = True
            return self.manager.attach(identity)
        if not connection.attached:
            raise RequestError("NOT_ATTACHED", "call controller.attach first")
        if method == "scan.start":
            return {"devices": await self.manager.scan(p.get("seconds", self.config.scan_seconds))}
        if method == "scan.stop":
            return await self.manager.stop_scan()
        if method == "device.connect":
            if not isinstance(p.get("discovery_id"), str):
                raise ValueError("discovery_id required")
            return await self.manager.connect(p["discovery_id"])
        if method == "device.list":
            return {"devices": [r.public() for r in self.manager.devices.values() if not r.closed]}
        if method == "device.disconnect":
            return await self.manager.disconnect(device_id(p.get("device_id")))
        if method == "device.configure":
            config = Config(integer(p.get("sample_hz"), "sample_hz", 1, 65535),
                            enum_value(DataMode, p.get("mode", "RAW_IMU")),
                            integer(p.get("range_profile", 0), "range_profile", 0, 255))
            return await self.manager.configure(device_id(p.get("device_id")), config)
        if method == "device.set_state":
            return await self.manager.set_state(device_id(p.get("device_id")), self._state(p))
        if method == "device.feedback":
            feedback = Feedback(integer(p.get("round_id"), "round_id"),
                                integer(p.get("play_epoch"), "play_epoch", 0, 65535),
                                integer(p.get("feedback_id"), "feedback_id", 0, 65535),
                                enum_value(Grade, p.get("grade")),
                                integer(p.get("score"), "score", 0, 65535))
            return await self.manager.feedback(device_id(p.get("device_id")), feedback)
        if method == "state.snapshot":
            revision = integer(p.get("revision"), "revision", 0, (1 << 53) - 1)
            game = p.get("game")
            players = p.get("players")
            if not isinstance(game, dict) or not isinstance(players, list) or len(players) > self.config.max_players:
                raise ValueError("game object and bounded players array required")
            state = enum_value(GameState, game.get("state"))
            r = integer(game.get("round_id"), "round_id")
            e = integer(game.get("play_epoch"), "play_epoch", 0, 65535)
            targets, player_ids = {}, set()
            for player in players:
                if not isinstance(player, dict):
                    raise ValueError("player must be an object")
                identity = device_id(player.get("device_id"))
                pid = integer(player.get("player_id"), "player_id", 1, 65535)
                if identity in targets or pid in player_ids:
                    raise ValueError("duplicate device_id or player_id")
                player_ids.add(pid)
                joined = boolean(player.get("joined"), "joined")
                participation = player.get("participation")
                if participation not in ("ACTIVE", "WAITING", "OFFLINE", "LEFT"):
                    raise ValueError("invalid participation")
                stream = joined and participation == "ACTIVE" and state == GameState.PLAYING
                targets[identity] = SetState(r, e, state, stream, pid)
            return await self.manager.snapshot(revision, targets)
        if method == "op.result":
            return self.manager.operation_result(p.get("operation_id"), enum_value(AckResult, p.get("result")),
                                                 integer(p.get("round_id"), "round_id"),
                                                 integer(p.get("play_epoch"), "play_epoch", 0, 65535))
        if method.startswith("sim.") and self.radio:
            watch = self.radio.get(device_id(p.get("device_id")))
            if method == "sim.power":
                await watch.power(boolean(p.get("on"), "on"), boolean(p.get("reboot", False), "reboot"))
                return {"powered": watch.powered}
            if method == "sim.press":
                ack = await watch.press(enum_value(PlayerOp, p.get("op")))
                return {"result": ack.result.name}
            if method == "sim.drop_acks":
                watch.drop_ack_count = integer(p.get("count"), "count", 0, 10)
                return {"count": watch.drop_ack_count}
            if method == "sim.inspect":
                return {"device_id": watch.device_id.hex().upper(), "feedback_count": len(watch.feedback),
                        "boot_id": watch.boot_id, "powered": watch.powered}
        raise RequestError("UNKNOWN_METHOD", f"unknown method: {method}")

    @staticmethod
    def _state(p):
        return SetState(integer(p.get("round_id"), "round_id"),
                        integer(p.get("play_epoch"), "play_epoch", 0, 65535),
                        enum_value(GameState, p.get("state")), boolean(p.get("stream"), "stream"),
                        integer(p.get("player_id"), "player_id", 0, 65535))

    async def close(self):
        self._closed = True
        if self._listener:
            self._listener.close()
            await self._listener.wait_closed()
        if self._client:
            self._client.close()
        await asyncio.gather(*self._handlers, return_exceptions=True)
        await self.manager.close()
