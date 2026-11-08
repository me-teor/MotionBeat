from contextlib import redirect_stdout, redirect_stderr
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bridge.__main__ import _run_ble, main
from bridge.ble_common import BleError
from bridge.ble_scanner import DiscoveredDevice
from bridge.protocol import Ack, AckResult, Hello


class CliTests(unittest.TestCase):
    def test_demo_displays_physical_units(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["demo"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["message"]["gyro_dps"], [0, 12.3, -4.5])
        self.assertEqual(result["frame"]["message_type"]["name"], "IMU_SAMPLE")

    def test_decode_valid_frame(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["decode", "11 00 2a 00 e8 03 00 00 64 00 38 ff e8 03 00 00 7b 00 d3 ff"]), 0)
        self.assertEqual(json.loads(output.getvalue())["frame"]["seq"], 42)

    def test_decode_invalid_input_exits_with_error(self):
        for value in ("not hex", "11 00"):
            with self.subTest(value=value):
                errors = io.StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit) as raised:
                    main(["decode", value])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("protocol error:", errors.getvalue())

    def test_invalid_ble_arguments_fail_before_accessing_bluetooth(self):
        cases = [["scan", "--scan-seconds", "nan"], ["listen", "--seconds", "0"],
                 ["listen", "--sample-hz", "65536"]]
        for arguments in cases:
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    main(arguments)
                self.assertEqual(error.exception.code, 2)

    def test_ble_environment_errors_use_clean_exit(self):
        with patch("bridge.__main__._run_ble", new=AsyncMock(side_effect=BleError("no adapter"))):
            errors = io.StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit) as error:
                main(["scan"])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("BLE error: no adapter", errors.getvalue())


class BleCliTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.record = DiscoveredDevice("scan-01", "AA:BB", "Watch", -50, object())
        self.args = SimpleNamespace(command="listen", scan_seconds=1, address=None,
                                    configure=False, sample_hz=50, seconds=1)

    async def test_scan_prints_only_public_device_information(self):
        self.args.command = "scan"
        with patch("bridge.__main__.DeviceScanner") as scanner:
            scanner.return_value.scan = AsyncMock(return_value=[self.record])
            output = io.StringIO()
            with redirect_stdout(output):
                await _run_ble(self.args)
        result = json.loads(output.getvalue())
        self.assertEqual(result["count"], 1)
        self.assertNotIn("device", result["devices"][0])

    async def test_empty_or_ambiguous_scans_never_connect(self):
        for records in ([], [self.record, self.record]):
            with self.subTest(records=records):
                with patch("bridge.__main__.DeviceScanner") as scanner, patch("bridge.__main__.DeviceSession") as sessions:
                    scanner.return_value.scan = AsyncMock(return_value=records)
                    with self.assertRaises(BleError):
                        await _run_ble(self.args)
                    sessions.assert_not_called()

    async def test_listen_selects_discovered_object_and_configures_only_on_request(self):
        self.args.address = "aa:bb"
        self.args.configure = True
        session = SimpleNamespace(hello=Hello(bytes(8), 1), invalid_frames=0,
                                  dropped_frames=0, unexpected_acks=0,
                                  send=AsyncMock(return_value=Ack(0, AckResult.OK, 0, 0, 0)),
                                  receive=AsyncMock(side_effect=TimeoutError))
        with patch("bridge.__main__.DeviceScanner") as scanner, patch("bridge.__main__.DeviceSession") as sessions:
            scanner.return_value.scan = AsyncMock(return_value=[self.record])
            sessions.return_value.__aenter__.return_value = session
            output = io.StringIO()
            with redirect_stdout(output):
                await _run_ble(self.args)
            sessions.assert_called_once_with(self.record)
            session.send.assert_awaited_once()
        events = [json.loads(line)["event"] for line in output.getvalue().splitlines()]
        self.assertEqual(events, ["link.verified", "config.ack", "summary"])
