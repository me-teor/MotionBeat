import asyncio
from dataclasses import replace
import json
import time
import unittest

from bridge.ble_scanner import DeviceScanner
from bridge.config import BridgeConfig
from bridge.device_manager import DeviceManager
from bridge.protocol import AckResult, Feedback, GameState, Grade, ImuSample, PlayerOp, SetState, decode_frame
from bridge.simulator import SimulatedRadio
from bridge.tcp_server import BridgeServer, parse_line
from bridge.time_sync import SequenceWindow, TimeSynchronizer, unwrap32


async def eventually(predicate, timeout=3):
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= end:
            raise AssertionError("condition did not become true")
        await asyncio.sleep(.01)


def test_config(**changes):
    return replace(BridgeConfig(log_path="", tcp_port=0, scan_seconds=.001,
                               ack_timeout_ms=30, sync_samples=3, reconnect_window_s=3), **changes)


class ClockTests(unittest.TestCase):
    def test_offset_and_sample_mapping(self):
        clock = TimeSynchronizer()
        clock.add_exchange(1000, 1105, 1107, 1012)
        self.assertEqual(clock.estimate.offset_ms, 100)
        self.assertEqual(clock.estimate.rtt_ms, 10)
        self.assertEqual(clock.to_pc(1120), (1120, 1020))

    def test_lowest_rtt_and_fresh_burst(self):
        clock = TimeSynchronizer()
        clock.add_exchange(1000, 1105, 1107, 1012)
        clock.add_exchange(1020, 1121, 1121, 1022)
        self.assertEqual(clock.estimate.rtt_ms, 2)
        clock.start_burst()
        clock.add_exchange(1040, 1145, 1145, 1050)
        self.assertEqual(clock.estimate.rtt_ms, 10)

    def test_clock_wrap_and_invalid_exchanges(self):
        self.assertEqual(unwrap32(3, (1 << 32) - 2), (1 << 32) + 3)
        self.assertEqual(unwrap32((1 << 32) - 2, (1 << 32) + 3), (1 << 32) - 2)
        clock = TimeSynchronizer()
        for sample in ((10, 100, 99, 12), (10, 100, 110, 12), (10, 100, 100, 200)):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                clock.add_exchange(*sample)
        clock.add_exchange(10, 100, 100, 12)
        self.assertTrue(clock.valid(20))
        self.assertFalse(clock.valid(40000))

    def test_sequence_window_handles_wrap_duplicates_and_reorder(self):
        window = SequenceWindow()
        self.assertEqual([window.observe(n) for n in (65534, 65535, 0, 2, 1, 1)],
                         ["new", "new", "new", "gap", "reordered", "duplicate"])
        self.assertEqual(window.missing, 1)

    def test_config_and_json_boundary_validation(self):
        for changes in ({"tcp_host": "0.0.0.0"}, {"max_players": True}, {"sync_period_s": float("nan")}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(BridgeConfig(), **changes)
        for raw in (b'[]\n', b'{"x":NaN}\n', b'{"x":1,"x":2}\n', b'{}', b'\xff\n'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_line(raw, 100)


class ManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.radio = SimulatedRadio(2)
        self.events = []
        self.manager = DeviceManager(test_config(),
            scanner=DeviceScanner(scanner_factory=self.radio.scanner_factory),
            client_factory=self.radio.client_factory,
            publish=lambda name, data, critical: self.events.append((name, data)))
        self.manager.attach("test-controller")
        await self.manager.snapshot(0, {})
        found = await self.manager.scan()
        self.first = await self.manager.connect(found[0]["discovery_id"])
        self.second = await self.manager.connect(found[1]["discovery_id"])
        self.ids = [self.first["device_id"], self.second["device_id"]]

    async def asyncTearDown(self):
        await self.manager.close()

    async def start_both(self):
        targets = {identity: SetState(1, 0, GameState.PLAYING, True, i + 1)
                   for i, identity in enumerate(self.ids)}
        await self.manager.snapshot(1, targets)

    async def test_two_devices_sync_and_route_without_crossing_identity(self):
        self.assertTrue(all(self.manager.get(i).clock.valid() for i in self.ids))
        await self.start_both()
        await eventually(lambda: all(self.manager.get(i).accepted_samples >= 3 for i in self.ids))
        samples = [d for name, d in self.events if name == "imu.sample"]
        self.assertEqual({d["device_id"] for d in samples}, set(self.ids))
        self.assertTrue(all(d["player_id"] == self.ids.index(d["device_id"]) + 1 for d in samples))

    async def test_feedback_is_targeted_and_retried_without_duplicate_effect(self):
        await self.start_both()
        self.radio.watches[0].drop_ack_count = 1
        await self.manager.feedback(self.ids[0], Feedback(1, 0, 1, Grade.PERFECT, 100))
        self.assertEqual(len(self.radio.watches[0].feedback), 1)
        self.assertEqual(len(self.radio.watches[1].feedback), 0)

    async def test_controller_loss_stops_streams(self):
        await self.start_both()
        await self.manager.suspend()
        self.assertFalse(self.manager.controller_enabled)
        self.assertTrue(all(not w.state.stream for w in self.radio.watches))

    async def test_player_op_is_forwarded_for_external_decision(self):
        def decide(name, data, critical):
            self.events.append((name, data))
            if name == "player.op":
                self.manager.operation_result(data["operation_id"], AckResult.OK, 0, 0)
        self.manager.publish = decide
        ack = await self.radio.watches[0].press(PlayerOp.JOIN)
        self.assertEqual(ack.result, AckResult.OK)
        self.assertEqual(sum(name == "player.op" for name, _ in self.events), 1)

    async def test_reboot_recovers_identity_and_other_player_continues(self):
        await self.start_both()
        before = self.manager.get(self.ids[0]).generation
        other = self.manager.get(self.ids[1])
        count = other.accepted_samples
        await self.radio.watches[0].power(False)
        await eventually(lambda: not self.manager.get(self.ids[0]).ready)
        await self.radio.watches[0].power(True, reboot=True)
        await eventually(lambda: self.manager.get(self.ids[0]).ready, timeout=4)
        restored = self.manager.get(self.ids[0])
        self.assertGreater(restored.generation, before)
        self.assertEqual(restored.boot_id, 2)
        self.assertGreater(other.accepted_samples, count)
        self.assertTrue(restored.target.stream)

    async def test_duplicate_device_identity_is_rejected_without_overwriting_player(self):
        first = self.manager.get(self.ids[0])
        await self.manager.disconnect(self.ids[1])
        self.radio.watches[1].device_id = self.radio.watches[0].device_id
        found = await self.manager.scan()
        with self.assertRaisesRegex(Exception, "DUPLICATE_DEVICE_ID"):
            await self.manager.connect(found[0]["discovery_id"])
        self.assertIs(self.manager.get(self.ids[0]), first)
        self.assertTrue(first.ready)

    async def test_old_samples_and_stale_feedback_are_filtered(self):
        await self.start_both()
        watch = self.radio.watches[0]
        old_tick = (watch.tick() - 10000) & 0xFFFFFFFF
        watch.emit(ImuSample((32767, 123, 456), (0, 0, 0)), tick=old_tick)
        await asyncio.sleep(.05)
        self.assertFalse(any(name == "imu.sample" and data["acc_mg"][0] == 32767 for name, data in self.events))
        with self.assertRaisesRegex(Exception, "stale feedback"):
            await self.manager.feedback(self.ids[0], Feedback(99, 0, 1, Grade.GOOD, 100))
        self.assertEqual(watch.feedback, [])

    async def test_duplicate_upstream_op_is_decided_once(self):
        def decide(name, data, critical):
            self.events.append((name, data))
            if name == "player.op":
                self.manager.operation_result(data["operation_id"], AckResult.OK, 0, 0)
        self.manager.publish = decide
        client = self.radio.watches[0].client
        original = client.callback
        captured = []
        def capture(characteristic, raw):
            if decode_frame(raw).message_type.name == "PLAYER_OP":
                captured.append(bytes(raw))
            original(characteristic, raw)
        client.callback = capture
        await self.radio.watches[0].press(PlayerOp.JOIN)
        for _ in range(3):
            original(client.tx, captured[0])
        await asyncio.sleep(.05)
        self.assertEqual(sum(name == "player.op" for name, _ in self.events), 1)

    async def test_silent_device_is_probed_then_marked_offline(self):
        self.manager.config = replace(self.manager.config, silent_probe_ms=30, probe_grace_ms=40)
        self.radio.watches[0].client.callback = None
        await eventually(lambda: not self.manager.get(self.ids[0]).ready, timeout=1)
        self.assertTrue(self.manager.get(self.ids[1]).ready)

    async def test_stale_snapshot_does_not_replace_current_state(self):
        await self.start_both()
        with self.assertRaisesRegex(ValueError, "stale"):
            await self.manager.snapshot(1, {})
        self.assertTrue(self.manager.get(self.ids[0]).target.stream)

    async def test_manual_scan_can_be_stopped(self):
        scanning = asyncio.create_task(self.manager.scan(2))
        await eventually(lambda: self.manager._scan_task is not None)
        await self.manager.stop_scan()
        self.assertEqual(await scanning, [])

    async def test_expired_reconnect_does_not_restore_old_stream_on_manual_join(self):
        await self.start_both()
        self.manager.config = replace(self.manager.config, reconnect_window_s=.05)
        await self.radio.watches[0].power(False)
        await eventually(lambda: self.manager.devices[self.ids[0]].closed)
        self.assertNotIn(self.ids[0], self.manager._targets)
        await self.radio.watches[0].power(True)
        found = await self.manager.scan()
        restored = await self.manager.connect(found[0]["discovery_id"])
        self.assertEqual(restored["device_id"], self.ids[0])
        self.assertFalse(self.manager.get(self.ids[0]).target.stream)
        self.assertTrue(self.manager.get(self.ids[1]).ready)


class TcpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = BridgeServer(test_config())
        await self.server.start()
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        await self.reader.readline()

    async def asyncTearDown(self):
        self.writer.close()
        await self.writer.wait_closed()
        await self.server.close()

    async def result(self, request_id):
        while True:
            value = json.loads(await asyncio.wait_for(self.reader.readline(), 1))
            if value.get("id") == request_id and value.get("stage") == "result":
                return value

    def request(self, identity, method="clock.sync", params=None):
        return json.dumps({"v": 1, "kind": "request", "id": identity, "method": method,
                           "params": params or {"client_t1": 123}}).encode() + b"\n"

    async def test_fragmented_and_coalesced_lines(self):
        one, two = self.request("one"), self.request("two")
        self.writer.write(one[:10])
        await self.writer.drain()
        self.writer.write(one[10:] + two)
        await self.writer.drain()
        seen = set()
        while len(seen) < 2:
            msg = json.loads(await self.reader.readline())
            if msg.get("stage") == "result":
                self.assertTrue(msg["ok"])
                seen.add(msg["id"])
        self.assertEqual(seen, {"one", "two"})

    async def test_scan_start_deadline_covers_scan_duration(self):
        # 请求级 deadline 默认 0.2s；扫描类请求按其时长放宽，其它方法不放宽。
        server = BridgeServer(test_config(request_timeout_s=.2))
        await server.start()

        async def slow_dispatch(method, params, connection, received_ms):
            await asyncio.sleep(.4)
            return {"slow": True}

        server.dispatch = slow_dispatch
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        try:
            await reader.readline()
            writer.write(self.request("scan", "scan.start", {"seconds": .6}))
            await writer.drain()
            while True:
                msg = json.loads(await asyncio.wait_for(reader.readline(), 5))
                if msg.get("id") == "scan" and msg.get("stage") == "result":
                    break
            self.assertTrue(msg["ok"], msg)

            writer.write(self.request("clock", "clock.sync", {"client_t1": 1}))
            await writer.drain()
            while True:
                msg = json.loads(await asyncio.wait_for(reader.readline(), 5))
                if msg.get("id") == "clock" and msg.get("stage") == "result":
                    break
            self.assertFalse(msg["ok"], msg)
            self.assertEqual(msg["error"]["code"], "TIMEOUT")
        finally:
            writer.close()
            await writer.wait_closed()
            await server.close()

    async def test_second_controller_gets_busy(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        response = json.loads(await reader.readline())
        self.assertEqual(response["error"]["code"], "BUSY")
        writer.close()
        await writer.wait_closed()

    async def test_duplicate_request_id_does_not_repeat_attach(self):
        raw = self.request("attach", "controller.attach", {"controller_id": "same"})
        self.writer.write(raw)
        self.assertTrue((await self.result("attach"))["ok"])
        self.writer.write(raw)
        self.assertTrue((await self.result("attach"))["ok"])
        self.writer.write(self.request("attach", "controller.attach", {"controller_id": "different"}))
        self.assertEqual((await self.result("attach"))["error"]["code"], "ID_REUSED")

    async def test_oversize_line_disconnects(self):
        self.writer.write(b"x" * (self.server.config.json_line_limit + 2) + b"\n")
        await self.writer.drain()
        self.assertEqual(await asyncio.wait_for(self.reader.read(), 1), b"")
