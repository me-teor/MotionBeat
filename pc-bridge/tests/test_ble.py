import asyncio
from contextlib import suppress
import unittest
from unittest.mock import patch

from bridge.ble_common import BleError, SERVICE_UUID, load_bleak
from bridge.ble_scanner import DeviceScanner, DiscoveredDevice
from bridge.device_session import AckTimeout, CommandRejected, ConnectionLost, DeviceSession
from bridge.protocol import Ack, AckResult, Config, DataMode, GameState, ImuSample, SetState, SyncResponse, decode_frame, decode_payload
from tests.fake_ble import FakeClient, FakeScanner, advertisement, device


class ScannerTests(unittest.IsolatedAsyncioTestCase):
    def scanner(self, entries, sleep=None):
        self.fake = None

        def factory(**kwargs):
            self.fake = FakeScanner(**kwargs, entries=entries)
            return self.fake

        async def immediate(_):
            pass

        return DeviceScanner(scanner_factory=factory, sleep=sleep or immediate)

    async def test_service_filter_and_retained_device_object(self):
        target = device()
        scanner = self.scanner([(device("other"), advertisement(services=["180f"])),
                                (target, advertisement())])
        result = await scanner.scan()
        self.assertEqual(len(result), 1)
        self.assertIs(result[0].device, target)
        self.assertEqual(self.fake.service_uuids, [SERVICE_UUID])
        self.assertTrue(self.fake.stopped)
        self.assertIs(scanner.resolve(result[0].discovery_id), result[0])

    async def test_duplicate_advertisements_update_name_and_rssi(self):
        target = device(name=None)
        scanner = self.scanner([(target, advertisement(name=None)),
                                (target, advertisement(name="Watch 1", services=[], rssi=-40))])
        result = await scanner.scan()
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0].name, result[0].rssi), ("Watch 1", -40))
        self.assertNotIn("device", result[0].public())

    async def test_new_scan_invalidates_old_handles_and_late_callbacks(self):
        scanner = self.scanner([(device(), advertisement())])
        old = (await scanner.scan())[0]
        old_callback = self.fake.callback
        current = (await scanner.scan())[0]
        self.assertNotEqual(old.discovery_id, current.discovery_id)
        old_callback(device("late"), advertisement())
        with self.assertRaises(BleError):
            scanner.resolve(old.discovery_id)
        self.assertIs(scanner.resolve(current.discovery_id), current)

    async def test_concurrent_scan_rejected_and_cancellation_stops_scanner(self):
        gate = asyncio.Event()
        entered = asyncio.Event()

        async def block(_):
            entered.set()
            await gate.wait()

        scanner = self.scanner([(device(), advertisement())], sleep=block)
        running = asyncio.create_task(scanner.scan())
        await entered.wait()
        handle = next(iter(scanner._records))
        with self.assertRaisesRegex(BleError, "already running"):
            await scanner.scan()
        running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await running
        self.assertTrue(self.fake.stopped)
        with self.assertRaises(BleError):
            scanner.resolve(handle)

    async def test_scan_errors_are_actionable(self):
        async def fail(_):
            raise RuntimeError("Bluetooth is disabled")

        scanner = self.scanner([], sleep=fail)
        with self.assertRaisesRegex(BleError, "Bluetooth is disabled"):
            await scanner.scan()
        self.assertTrue(self.fake.stopped)

    async def test_invalid_scan_durations(self):
        scanner = self.scanner([])
        for timeout in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                await scanner.scan(timeout)


class DeviceSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sessions = []
        self.record = DiscoveredDevice("test-1", "AA:BB", "Watch", -50, device())

    async def asyncTearDown(self):
        for session in self.sessions:
            with suppress(BleError):
                await session.close()

    def session(self, mutate=None, **kwargs):
        def factory(*args, **options):
            client = FakeClient(*args, **options)
            if mutate:
                mutate(client)
            self.client = client
            return client

        result = DeviceSession(self.record, client_factory=factory, ack_timeout=0.05, **kwargs)
        self.sessions.append(result)
        return result

    async def test_handshake_uses_bledevice_and_reads_uncached_info_after_subscribing(self):
        session = self.session()
        hello = await session.connect()
        self.assertIs(self.client.device, self.record.device)
        self.assertEqual(hello.device_id.hex(), "0102030405060708")
        self.assertEqual(self.client.calls, ["connect", "start_notify", ("read_info", False)])

    async def test_v1_transfers_one_frame_at_mtu_23_or_larger(self):
        for mtu in (23, 247):
            with self.subTest(mtu=mtu):
                session = self.session(lambda c: setattr(c, "mtu_size", mtu))
                await session.connect()
                await session.send(Config(50, DataMode.RAW_IMU))
                self.assertTrue(all(len(raw) == 20 and response for raw, response in self.client.writes))
                self.assertTrue(all(len(raw) <= mtu - 3 for raw, _ in self.client.writes))
                await session.close()

    async def test_samples_arrive_by_notify_without_polling(self):
        session = self.session()
        await session.connect()
        for seq in range(3):
            self.client.emit(ImuSample((seq, 0, 1000), (0, 0, 0)), seq=seq)
            sample = await session.receive(timeout=.1)
            self.assertEqual(sample.message.acc_mg[0], seq)
        self.assertEqual(self.client.calls.count(("read_info", False)), 1)
        self.assertEqual(len([c for c in self.client.calls if isinstance(c, tuple)]), 1)

    async def test_v1_rejects_aggregated_notifications_even_with_large_mtu(self):
        from bridge.protocol import encode_frame, make_frame
        session = self.session(lambda c: setattr(c, "mtu_size", 247))
        await session.connect()
        raw = encode_frame(make_frame(ImuSample((1, 0, 1000), (0, 0, 0)), seq=0, tick_ms=100))
        for count in (2, 4):
            self.client.callback(None, raw * count)
        self.assertEqual(session.invalid_frames, 2)
        self.assertTrue(session._queue.empty())
        self.client.callback(None, raw)
        self.assertIsInstance((await session.receive(timeout=.1)).message, ImuSample)

    async def test_missing_service_disconnects(self):
        session = self.session(lambda c: setattr(c, "service", None))
        with self.assertRaisesRegex(BleError, "service is missing"):
            await session.connect()
        self.assertIn("disconnect", self.client.calls)

    async def test_wrong_gatt_properties_disconnect(self):
        session = self.session(lambda c: c.characteristics[1].properties.clear())
        with self.assertRaisesRegex(BleError, "incompatible characteristic"):
            await session.connect()
        self.assertIn("disconnect", self.client.calls)

    async def test_bad_info_is_not_accepted_as_identity(self):
        session = self.session(lambda c: setattr(c, "info", bytes(20)))
        with self.assertRaisesRegex(BleError, "handshake failed"):
            await session.connect()
        self.assertIsNone(session.hello)
        self.assertIn("disconnect", self.client.calls)

    async def test_cancelled_connect_attempt_cleans_up(self):
        gate = asyncio.Event()
        session = self.session(lambda c: setattr(c, "connect_gate", gate))
        task = asyncio.create_task(session.connect())
        await asyncio.sleep(0)
        await self.client.connect_started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIn("disconnect", self.client.calls)

    async def test_notify_decode_and_reception_timestamp(self):
        session = self.session()
        await session.connect()
        message = ImuSample((1, 2, 3), (4, 5, 6))
        self.client.emit(message, seq=7)
        received = await session.receive(timeout=0.05)
        self.assertEqual(received.message, message)
        self.assertEqual(received.frame.seq, 7)
        self.assertGreater(received.received_pc_ms, 0)

    async def test_invalid_notifications_do_not_crash_receiver(self):
        session = self.session()
        await session.connect()
        self.client.callback(None, b"bad")
        self.client.emit(ImuSample((0, 0, 0), (0, 0, 0)))
        self.assertIsInstance((await session.receive(timeout=0.05)).message, ImuSample)
        self.assertEqual(session.invalid_frames, 1)

    async def test_bounded_queue_discards_oldest_and_counts_it(self):
        session = self.session(queue_size=1)
        await session.connect()
        self.client.emit(ImuSample((1, 0, 0), (0, 0, 0)))
        self.client.emit(ImuSample((2, 0, 0), (0, 0, 0)))
        self.assertEqual((await session.receive(timeout=0.05)).message.acc_mg[0], 2)
        self.assertEqual(session.dropped_frames, 1)

    async def test_config_waits_for_business_ack_and_uses_write_response(self):
        session = self.session()
        await session.connect()
        ack = await session.send(Config(50, DataMode.RAW_IMU))
        self.assertEqual(ack.result, AckResult.OK)
        self.assertEqual(len(self.client.writes), 1)
        self.assertTrue(self.client.writes[0][1])

    async def test_retry_keeps_every_byte_identical(self):
        session = self.session()
        await session.connect()
        self.client.ack_plan = [None, AckResult.OK]
        await session.send(Config(50, DataMode.RAW_IMU))
        self.assertEqual(len(self.client.writes), 2)
        self.assertEqual(self.client.writes[0], self.client.writes[1])

    async def test_missing_ack_has_bounded_retries(self):
        session = self.session()
        await session.connect()
        self.client.ack_plan = [None, None, None]
        with self.assertRaises(AckTimeout):
            await session.send(Config(50, DataMode.RAW_IMU))
        self.assertEqual(len(self.client.writes), 3)

    async def test_rejected_command_is_not_retried(self):
        session = self.session()
        await session.connect()
        self.client.ack_plan = [AckResult.UNSUPPORTED]
        with self.assertRaises(CommandRejected) as error:
            await session.send(Config(50, DataMode.RAW_IMU))
        self.assertEqual(error.exception.ack.result, AckResult.UNSUPPORTED)
        self.assertEqual(len(self.client.writes), 1)

    async def test_wrong_ack_sequence_and_context_do_not_complete_command(self):
        session = self.session()
        await session.connect()

        def respond(frame):
            self.client.emit_ack(frame.seq + 1)
            self.client.emit_ack(frame.seq, round_id=99, epoch=1)
            self.client.emit_ack(frame.seq, round_id=1, epoch=2)

        self.client.custom_write = respond
        await session.send(SetState(1, 2, GameState.PLAYING, True, 1))
        self.assertEqual(session.unexpected_acks, 2)

    async def test_ack_resolution_survives_full_notification_queue(self):
        session = self.session(queue_size=1)
        await session.connect()
        self.client.emit(ImuSample((1, 0, 0), (0, 0, 0)))
        self.assertEqual((await session.send(Config(50, DataMode.RAW_IMU))).result, AckResult.OK)

    async def test_disconnect_wakes_blocked_receiver(self):
        session = self.session()
        await session.connect()
        task = asyncio.create_task(session.receive())
        await asyncio.sleep(0)
        self.client.drop()
        with self.assertRaises(ConnectionLost):
            await asyncio.wait_for(task, 0.1)

    async def test_disconnect_wakes_ack_waiter(self):
        session = self.session(max_retries=0)
        session.ack_timeout = 1.0  # Inject disconnect before testing any timeout behavior.
        await session.connect()
        self.client.ack_plan = [None]
        task = asyncio.create_task(session.send(Config(50, DataMode.RAW_IMU)))
        await self.client.write_started.wait()
        self.client.drop()
        with self.assertRaises(ConnectionLost):
            await task

    async def test_cancelled_command_does_not_poison_next_command(self):
        session = self.session()
        session.ack_timeout = 1.0
        await session.connect()
        self.client.ack_plan = [None]
        task = asyncio.create_task(session.send(Config(50, DataMode.RAW_IMU)))
        await self.client.write_started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual((await session.send(Config(50, DataMode.RAW_IMU))).result, AckResult.OK)

    async def test_sequence_wrap(self):
        session = self.session()
        await session.connect()
        session._seq = 65535
        await session.send(Config(50, DataMode.RAW_IMU))
        await session.send(Config(50, DataMode.RAW_IMU))
        self.assertEqual([decode_frame(raw).seq for raw, _ in self.client.writes], [65535, 0])

    async def test_close_discards_old_callbacks_and_is_idempotent(self):
        session = self.session()
        await session.connect()
        await session.close()
        await session.close()
        self.client.emit(ImuSample((1, 0, 0), (0, 0, 0)))
        self.assertTrue(session._queue.empty())
        self.assertEqual(self.client.calls.count("disconnect"), 1)
        with self.assertRaises(BleError):
            await session.connect()

    async def test_stop_notify_failure_still_disconnects(self):
        session = self.session()
        await session.connect()
        self.client.stop_error = RuntimeError("unsubscribe failed")
        with self.assertRaisesRegex(BleError, "unsubscribe failed"):
            await session.close()
        self.assertIn("disconnect", self.client.calls)

    async def test_receive_timeout(self):
        session = self.session()
        await session.connect()
        with self.assertRaises(TimeoutError):
            await session.receive(timeout=0.001)

    async def test_upstream_ack_bypasses_pending_downstream_command(self):
        session = self.session()
        session.ack_timeout = 1
        await session.connect()
        self.client.ack_plan = [None]
        command = asyncio.create_task(session.send(Config(50, DataMode.RAW_IMU)))
        await self.client.write_started.wait()
        await asyncio.wait_for(session.reply(Ack(90, AckResult.OK, 0, 0, 0)), .1)
        self.assertEqual(len(self.client.writes), 2)
        self.client.emit_ack(0)
        self.assertEqual((await command).result, AckResult.OK)

    async def test_sync_echo_and_header_share_exact_t1(self):
        session = self.session()
        await session.connect()
        def respond(frame):
            payload = decode_payload(frame.message_type, frame.payload)
            self.assertEqual(payload.pc_t1, frame.tick_ms)
            self.client.emit(SyncResponse(payload.sync_id, payload.pc_t1, 1000), tick_ms=1001)
        self.client.custom_write = respond
        t1, received = await session.exchange_sync(3)
        self.assertEqual(received.message.sync_id, 3)
        self.assertEqual(received.message.pc_t1, t1 & 0xFFFFFFFF)

    async def test_control_queue_overflow_fails_link_instead_of_losing_commands(self):
        session = self.session(control_size=1)
        await session.connect()
        self.client.emit_ack(1)
        self.client.emit_ack(2)
        with self.assertRaises(ConnectionLost):
            await session.receive()


class OptionalDependencyTests(unittest.TestCase):
    def test_missing_bleak_has_install_instruction(self):
        with patch.dict("sys.modules", {"bleak": None}):
            with self.assertRaisesRegex(BleError, "pip install"):
                load_bleak()
