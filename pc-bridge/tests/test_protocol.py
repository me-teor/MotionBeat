from dataclasses import replace
import unittest

from bridge.protocol import (
    Ack, AckResult, Action, ActionEvent, Config, DataMode, Feedback, Frame,
    FrameFlags, GameState, Grade, Hello, ImuSample, MessageType,
    PlayerOp, PlayerOperation, ProtocolError, SetState, Status,
    SyncRequest, SyncResponse, decode_frame, decode_payload,
    encode_frame, encode_payload, make_frame,
)


# Independently specified byte vectors shared with the firmware implementer.
VECTORS = [
    (Hello(bytes.fromhex("0102030405060708"), 0x11223344),
     MessageType.HELLO, "010203040506070844332211"),
    (ImuSample((100, -200, 1000), (0, 123, -45)),
     MessageType.IMU_SAMPLE, "640038ffe80300007b00d3ff"),
    (ActionEvent(0x01020304, 0x0506, 0x0708, Action.LEFT, 92),
     MessageType.ACTION_EVENT, "0403020106050807035c0000"),
    (PlayerOperation(1, 2, PlayerOp.PAUSE),
     MessageType.PLAYER_OP, "010000000200050000000000"),
    (SetState(1, 2, GameState.PLAYING, True, 3),
     MessageType.SET_STATE, "010000000200020103000000"),
    (Feedback(1, 2, 3, Grade.PERFECT, 100),
     MessageType.FEEDBACK, "010000000200030003640000"),
    (Ack(42, AckResult.OK, 0, 1, 2),
     MessageType.ACK, "2a0000000100000002000000"),
    (SyncRequest(7, 1000), MessageType.SYNC_REQ, "0700e8030000000000000000"),
    (SyncResponse(7, 1000, 1100), MessageType.SYNC_RESP, "0700e80300004c0400000000"),
    (Status(1, 2, GameState.PAUSED, False, 5),
     MessageType.STATUS, "010000000200030005000000"),
    (Config(50, DataMode.RAW_IMU), MessageType.CONFIG, "320001000000000000000000"),
]
GOLDEN_FRAME = bytes.fromhex(
    "11 00 2A 00 E8 03 00 00 64 00 38 FF E8 03 00 00 7B 00 D3 FF"
)


class PayloadVectorTests(unittest.TestCase):
    def test_all_message_types_have_vectors(self):
        self.assertEqual({kind for _, kind, _ in VECTORS}, set(MessageType))

    def test_encode_matches_independent_vectors(self):
        for payload, kind, expected in VECTORS:
            with self.subTest(kind=kind):
                self.assertEqual(encode_payload(payload), bytes.fromhex(expected))

    def test_decode_matches_independent_vectors(self):
        for expected, kind, data in VECTORS:
            with self.subTest(kind=kind):
                self.assertEqual(decode_payload(kind, bytes.fromhex(data)), expected)

    def test_all_message_frames_round_trip(self):
        for payload, kind, _ in VECTORS:
            with self.subTest(kind=kind):
                frame = make_frame(payload, seq=65535, tick_ms=4294967295)
                wire = encode_frame(frame)
                self.assertEqual(len(wire), 20)
                self.assertEqual(decode_frame(wire), frame)
                self.assertEqual(decode_payload(kind, decode_frame(wire).payload), payload)

    def test_reserved_bytes_rejected_for_each_padded_type(self):
        unpadded = {MessageType.HELLO, MessageType.IMU_SAMPLE}
        for _, kind, data in VECTORS:
            if kind in unpadded:
                continue
            with self.subTest(kind=kind):
                raw = bytearray.fromhex(data)
                raw[-1] = 1
                with self.assertRaisesRegex(ProtocolError, "reserved bytes"):
                    decode_payload(kind, raw)

    def test_unknown_payload_class(self):
        with self.assertRaisesRegex(ProtocolError, "unsupported payload"):
            encode_payload(object())


class FrameValidationTests(unittest.TestCase):
    def setUp(self):
        self.frame = decode_frame(GOLDEN_FRAME)

    def test_golden_frame(self):
        self.assertEqual(self.frame.seq, 42)
        self.assertEqual(self.frame.tick_ms, 1000)
        sample = decode_payload(self.frame.message_type, self.frame.payload)
        self.assertEqual(sample.acc_mg, (100, -200, 1000))
        self.assertEqual(sample.gyro_dps, (0, 12.3, -4.5))
        self.assertEqual(encode_frame(self.frame), GOLDEN_FRAME)

    def test_physical_units_generate_golden_frame(self):
        sample = ImuSample.from_physical((100, -200, 1000), (0, 12.3, -4.5))
        self.assertEqual(encode_frame(make_frame(sample, seq=42, tick_ms=1000)), GOLDEN_FRAME)

    def test_invalid_frame_lengths(self):
        for size in (0, 1, 8, 19, 21, 40):
            with self.subTest(size=size), self.assertRaises(ProtocolError):
                decode_frame(bytes(size))

    def test_bytes_like_inputs(self):
        self.assertEqual(decode_frame(bytearray(GOLDEN_FRAME)), self.frame)
        self.assertEqual(decode_frame(memoryview(GOLDEN_FRAME)), self.frame)

    def test_text_is_not_wire_data(self):
        with self.assertRaises(ProtocolError):
            decode_frame(GOLDEN_FRAME.hex())

    def test_unknown_protocol_versions(self):
        for version in (0, 2, 15):
            raw = bytearray(GOLDEN_FRAME)
            raw[0] = (version << 4) | 1
            with self.subTest(version=version), self.assertRaisesRegex(ProtocolError, "version"):
                decode_frame(raw)

    def test_unknown_message_type(self):
        raw = bytearray(GOLDEN_FRAME)
        raw[0] = 0x1F
        with self.assertRaisesRegex(ProtocolError, "message_type"):
            decode_frame(raw)

    def test_reserved_flag_bits(self):
        for flag in (2, 4, 128, 255):
            raw = bytearray(GOLDEN_FRAME)
            raw[1] = flag
            with self.subTest(flag=flag), self.assertRaisesRegex(ProtocolError, "flag"):
                decode_frame(raw)

    def test_encode_rejects_out_of_range_and_wrong_integer_types(self):
        for field, values in {"seq": (-1, 65536, True, 1.5),
                              "tick_ms": (-1, 4294967296, False, "1000")}.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ProtocolError):
                    encode_frame(replace(self.frame, **{field: value}))

    def test_header_integer_boundaries(self):
        for seq, tick in ((0, 0), (65535, 4294967295)):
            frame = replace(self.frame, seq=seq, tick_ms=tick)
            self.assertEqual(decode_frame(encode_frame(frame)), frame)

    def test_encode_rejects_bad_payload(self):
        with self.assertRaisesRegex(ProtocolError, "12 bytes"):
            encode_frame(replace(self.frame, payload=bytes(13)))

    def test_reliable_message_defaults(self):
        reliable = {MessageType.CONFIG, MessageType.SET_STATE,
                    MessageType.FEEDBACK, MessageType.PLAYER_OP}
        for payload, kind, _ in VECTORS:
            with self.subTest(kind=kind):
                frame = make_frame(payload, seq=1, tick_ms=2)
                self.assertEqual(bool(frame.flags & FrameFlags.ACK_REQUIRED), kind in reliable)

    def test_ack_cannot_request_ack(self):
        with self.assertRaisesRegex(ProtocolError, "ACK must not"):
            make_frame(Ack(1, AckResult.OK, 0, 0, 0), seq=2, tick_ms=3, ack_required=True)

    def test_invalid_payload_is_rejected_at_frame_boundary(self):
        raw = bytearray(encode_frame(make_frame(Config(50, DataMode.RAW_IMU), seq=1, tick_ms=2)))
        raw[10] = 255  # CONFIG mode, not an enum defined by v1.
        with self.assertRaisesRegex(ProtocolError, "mode"):
            decode_frame(raw)


class PayloadValidationTests(unittest.TestCase):
    def test_imu_axis_boundaries(self):
        sample = ImuSample((-32768, 0, 32767), (32767, 0, -32768))
        self.assertEqual(decode_payload(MessageType.IMU_SAMPLE, encode_payload(sample)), sample)

    def test_imu_wrong_axis_count_or_range(self):
        for axes in ((1, 2), (1, 2, 3, 4), (0, 0, 32768), (0, -32769, 0), (True, 0, 0)):
            with self.subTest(axes=axes), self.assertRaises(ProtocolError):
                encode_payload(ImuSample(axes, (0, 0, 0)))

    def test_physical_units_reject_precision_loss_nonfinite_and_overflow(self):
        for value in (0.05, float("nan"), float("inf"), -3276.9, 3276.8, True, "invalid"):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                ImuSample.from_physical((0, 0, 0), (value, 0, 0))

    def test_physical_units_reject_wrong_axis_count(self):
        with self.assertRaises(ProtocolError):
            ImuSample.from_physical((0, 0, 0), (0, 0))

    def test_confidence_range_on_encode_and_decode(self):
        for value in (-1, 101):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                encode_payload(ActionEvent(1, 0, 0, Action.UP, value))
        raw = bytearray(encode_payload(ActionEvent(1, 0, 0, Action.UP, 100)))
        raw[9] = 101
        with self.assertRaisesRegex(ProtocolError, "confidence"):
            decode_payload(MessageType.ACTION_EVENT, raw)

    def test_invalid_payload_enums(self):
        for message in (ActionEvent(1, 0, 0, 99, 50), PlayerOperation(0, 0, 99),
                        SetState(1, 0, 99, False, 1), Feedback(1, 0, 1, 99, 100),
                        Ack(1, 99, 0, 0, 0), Status(1, 0, 99, False), Config(50, 99)):
            with self.subTest(message=message), self.assertRaises(ProtocolError):
                encode_payload(message)

    def test_join_context_must_be_zero(self):
        for round_id, epoch in ((1, 0), (0, 1)):
            with self.subTest(round_id=round_id, epoch=epoch), self.assertRaisesRegex(ProtocolError, "JOIN"):
                encode_payload(PlayerOperation(round_id, epoch, PlayerOp.JOIN))
        data = encode_payload(PlayerOperation(0, 0, PlayerOp.JOIN))
        self.assertEqual(decode_payload(MessageType.PLAYER_OP, data).op, PlayerOp.JOIN)

    def test_stream_is_strict_bool(self):
        with self.assertRaisesRegex(ProtocolError, "stream"):
            encode_payload(SetState(1, 0, GameState.PLAYING, 1, 1))
        for kind in (MessageType.SET_STATE, MessageType.STATUS):
            raw = bytearray(12)
            raw[7] = 2
            with self.subTest(kind=kind), self.assertRaisesRegex(ProtocolError, "stream"):
                decode_payload(kind, raw)

    def test_hello_id_has_exact_length(self):
        for data in (bytes(7), bytes(9), "0102030405060708"):
            with self.subTest(data=data), self.assertRaises(ProtocolError):
                encode_payload(Hello(data, 1))

    def test_uint16_score_rejects_overflow(self):
        with self.assertRaisesRegex(ProtocolError, "score"):
            encode_payload(Feedback(1, 0, 1, Grade.GOOD, 65536))

    def test_zero_header_and_valid_hello_are_accepted(self):
        frame = make_frame(Hello(bytes(8), 0), seq=0, tick_ms=0)
        self.assertEqual(decode_frame(encode_frame(frame)), frame)


if __name__ == "__main__":
    unittest.main()
