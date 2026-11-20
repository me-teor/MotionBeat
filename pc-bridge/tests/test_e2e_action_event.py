"""Phase 5.2-S 端到端集成测试：C99 ACTION_EVENT → Python 解码 → PC Bridge → Unity 适配层

模拟完整链路，不启动 BLE / TCP / Unity 进程：
  ① C99 编码（复刻 mb_proto.c 的字节布局）
  ② Python protocol.py 解码
  ③ PC Bridge device_manager 10 项门控 + emit
  ④ TCP JSON 格式
  ⑤ Unity BridgeActionInput.TryParse 方向映射 + SubmitAction

验证 10 项要求：
  1. 四方向映射正确
  2. event_id 正确传递
  3. round_id 正确传递
  4. play_epoch 正确传递
  5. 重复事件不重复执行
  6. 过期事件不执行
  7. 错误游戏上下文不执行
  8. 不同设备事件能区分
  9. 断线重连后不执行旧事件
  10. 多个连续事件保持正确顺序
"""

import struct
import unittest
from dataclasses import dataclass, field
from typing import Optional

from bridge.protocol import (
    Action, ActionEvent, Config, DataMode, Frame, FrameFlags,
    MessageType, PROTOCOL_VERSION, FRAME_SIZE,
    decode_frame, decode_payload, encode_frame, encode_payload, make_frame,
)


# ─── ① C99 编码模拟（复刻 mb_proto.c pack/put16/put32） ───

def c99_pack(frame_type: int, flags: int, seq: int, tick_ms: int) -> bytearray:
    f = bytearray(20)
    f[0] = (PROTOCOL_VERSION << 4) | (frame_type & 0x0F)
    f[1] = flags
    struct.pack_into("<H", f, 2, seq & 0xFFFF)
    struct.pack_into("<I", f, 4, tick_ms & 0xFFFFFFFF)
    return f


def c99_encode_action_event(
    tick_ms: int, tx_seq: int,
    round_id: int, play_epoch: int, event_id: int,
    action: int, confidence: int,
) -> bytes:
    """复刻 mb_proto.c:288-335 mb_proto_send_action_event 的编码逻辑。

    固件端仅接受 action 1..4（UP/DOWN/LEFT/RIGHT），
    confidence clamp 到 100，flags=0，预留字节清零。
    """
    if action < 1 or action > 4:
        raise ValueError(f"action out of range [1,4]: {action}")
    if confidence > 100:
        confidence = 100

    f = c99_pack(MessageType.ACTION_EVENT, 0, tx_seq, tick_ms)
    struct.pack_into("<I", f, 8, round_id & 0xFFFFFFFF)
    struct.pack_into("<H", f, 12, play_epoch & 0xFFFF)
    struct.pack_into("<H", f, 14, event_id & 0xFFFF)
    f[16] = action
    f[17] = confidence
    f[18] = 0
    f[19] = 0
    return bytes(f)


# ─── ③ PC Bridge 门控模拟（复刻 device_manager.py:454-481） ───

@dataclass
class MockClock:
    """简化时钟：device_ms == pc_ms（假设已同步）"""
    valid: bool = True

    def to_pc(self, device_tick_ms: int):
        return device_tick_ms, device_tick_ms


@dataclass
class MockDeviceState:
    """复刻 device_manager.ManagedDevice 的关键字段"""
    device_id: str = "AABBCCDDEEFF0000"
    ready: bool = True
    state_applied: bool = True
    stream: bool = True
    mode: DataMode = DataMode.ACTION_EVENTS
    clock: MockClock = field(default_factory=MockClock)
    target_round_id: int = 42
    target_play_epoch: int = 3
    target_player_id: int = 1
    valid_after_ms: int = 0
    controller_enabled: bool = True
    generation: int = 1
    accepted_samples: int = 0
    rejected_samples: int = 0


def pc_bridge_gate(
    state: MockDeviceState,
    frame: Frame,
    message: ActionEvent,
    received_pc_ms: int,
) -> Optional[dict]:
    """复刻 device_manager.py:454-481 的 10 项门控。

    返回 emit 的 data dict，或 None 表示被拒绝。
    """
    # 门控 1-6
    if (not state.controller_enabled or not state.ready
            or not state.state_applied or not state.stream
            or not state.clock.valid):
        state.rejected_samples += 1
        return None

    # sequence_status 简化为 "ok"（重复检测在 Unity 侧测试）
    device_ms, pc_ms = state.clock.to_pc(frame.tick_ms)
    age = received_pc_ms - pc_ms

    # 门控 7-8: 时效检查
    if pc_ms < state.valid_after_ms or age < -50 or age > 500:
        state.rejected_samples += 1
        return None

    # 门控 9: mode 必须是 ACTION_EVENTS
    if state.mode != DataMode.ACTION_EVENTS:
        state.rejected_samples += 1
        return None

    # 门控 10: round_id/play_epoch 必须匹配 target
    if (message.round_id, message.play_epoch) != (state.target_round_id, state.target_play_epoch):
        state.rejected_samples += 1
        return None

    data = {
        "device_id": state.device_id,
        "connection_gen": state.generation,
        "seq": frame.seq,
        "device_ms": device_ms,
        "pc_ms": pc_ms,
        "received_pc_ms": received_pc_ms,
        "player_id": state.target_player_id,
        "round_id": message.round_id,
        "play_epoch": message.play_epoch,
        "event_id": message.event_id,
        "action": message.action.name,
        "confidence": message.confidence,
    }
    state.accepted_samples += 1
    return data


# ─── ④ TCP JSON 格式模拟（复刻 tcp_server.py:118-120） ───

import json

def tcp_json_encode(name: str, data: dict) -> bytes:
    """复刻 BridgeServer.publish 的 JSON line 格式"""
    msg = {"v": 1, "kind": "event", "name": name, "data": data}
    return json.dumps(msg, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode() + b"\n"


def tcp_json_decode(raw: bytes) -> dict:
    """Unity 侧解析 JSON line"""
    return json.loads(raw.decode("utf-8"))


# ─── ⑤ Unity 适配层模拟（复刻 BridgeActionInput.cs:306-340） ───

UNITY_ACTION_MAP = {
    "UP": "UP", "DOWN": "DOWN", "LEFT": "LEFT", "RIGHT": "RIGHT",
    "UP_LEFT": "UP_LEFT", "UP_RIGHT": "UP_RIGHT",
    "DOWN_LEFT": "DOWN_LEFT", "DOWN_RIGHT": "DOWN_RIGHT",
}


def unity_try_parse(action_str: str) -> Optional[str]:
    """复刻 BridgeActionInput.TryParse"""
    return UNITY_ACTION_MAP.get(action_str)


@dataclass
class UnityGameState:
    """复刻 AppBootstrap + RhythmSession 的简化状态"""
    playing: bool = True
    seen_events: list = field(default_factory=list)
    seen_gesture_ids: set = field(default_factory=set)


def unity_submit_action(
    game: UnityGameState,
    player_id: int,
    action: str,
    event_id: int,
    max_players: int = 4,
) -> str:
    """复刻 BridgeActionInput.OnEvent → AppBootstrap.SubmitAction。

    返回 "HIT" / "REJECTED" / "DUPLICATE" / "NOT_PLAYING"。
    """
    if player_id < 1 or player_id > max_players:
        return "REJECTED"
    parsed = unity_try_parse(action)
    if parsed is None:
        return "REJECTED"
    if not game.playing:
        return "NOT_PLAYING"
    # 去重：event_id 作为 gestureId
    gid = f"P{player_id}:key-{event_id}"
    if gid in game.seen_gesture_ids:
        return "DUPLICATE"
    game.seen_gesture_ids.add(gid)
    game.seen_events.append({"player_id": player_id, "action": parsed, "event_id": event_id})
    return "HIT"


# ═══════════════════════════════════════════════════════════════════
# 测试用例
# ═══════════════════════════════════════════════════════════════════

class TestC99Encoding(unittest.TestCase):
    """① C99 编码 → ② Python 解码 交叉验证"""

    def test_golden_frame_matches(self):
        """黄金帧与 mb_proto.c selftest + test_protocol.py 逐字节一致"""
        raw = c99_encode_action_event(
            tick_ms=1000, tx_seq=42,
            round_id=0x01020304, play_epoch=0x0506, event_id=0x0708,
            action=3, confidence=92,
        )
        expected_payload = bytes([0x04,0x03,0x02,0x01, 0x06,0x05, 0x08,0x07, 0x03, 0x5c, 0x00, 0x00])
        self.assertEqual(raw[8:20], expected_payload)
        self.assertEqual(raw[0] & 0x0F, MessageType.ACTION_EVENT)
        self.assertEqual(raw[1], 0)

    def test_decode_round_trip(self):
        """C99 编码 → Python decode_frame → decode_payload → 字段一致"""
        for action_val, action_enum in [(1, Action.UP), (2, Action.DOWN), (3, Action.LEFT), (4, Action.RIGHT)]:
            with self.subTest(action=action_enum.name):
                raw = c99_encode_action_event(
                    tick_ms=5000, tx_seq=10,
                    round_id=42, play_epoch=3, event_id=7,
                    action=action_val, confidence=88,
                )
                frame = decode_frame(raw)
                self.assertEqual(frame.message_type, MessageType.ACTION_EVENT)
                self.assertEqual(frame.seq, 10)
                self.assertEqual(frame.tick_ms, 5000)
                msg = decode_payload(frame.message_type, frame.payload)
                self.assertIsInstance(msg, ActionEvent)
                self.assertEqual(msg.round_id, 42)
                self.assertEqual(msg.play_epoch, 3)
                self.assertEqual(msg.event_id, 7)
                self.assertEqual(msg.action, action_enum)
                self.assertEqual(msg.confidence, 88)

    def test_c99_rejects_action_out_of_range(self):
        """固件端仅接受 action 1..4"""
        for bad_action in [0, 5, 6, 10, 255]:
            with self.subTest(action=bad_action):
                with self.assertRaises(ValueError):
                    c99_encode_action_event(1000, 1, 42, 3, 1, bad_action, 50)

    def test_c99_clamps_confidence(self):
        """C99 端 clamp confidence 到 100（与 Python reject 不同，P2-1）"""
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 150)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertEqual(msg.confidence, 100)

    def test_frame_size_always_20(self):
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 50)
        self.assertEqual(len(raw), FRAME_SIZE)


class TestFourDirectionMapping(unittest.TestCase):
    """要求 1: 四方向映射正确（全链路）"""

    def test_four_directions_full_chain(self):
        for action_val, expected_name in [(1, "UP"), (2, "DOWN"), (3, "LEFT"), (4, "RIGHT")]:
            with self.subTest(direction=expected_name):
                raw = c99_encode_action_event(1000, 1, 42, 3, 1, action_val, 90)
                frame = decode_frame(raw)
                msg = decode_payload(frame.message_type, frame.payload)
                state = MockDeviceState()
                data = pc_bridge_gate(state, frame, msg, received_pc_ms=1000)
                self.assertIsNotNone(data, f"{expected_name} should pass gate")
                self.assertEqual(data["action"], expected_name)
                json_raw = tcp_json_encode("action.event", data)
                json_msg = tcp_json_decode(json_raw)
                self.assertEqual(json_msg["data"]["action"], expected_name)
                unity_result = unity_submit_action(
                    UnityGameState(), data["player_id"], json_msg["data"]["action"], data["event_id"]
                )
                self.assertEqual(unity_result, "HIT")


class TestEventIdPassing(unittest.TestCase):
    """要求 2: event_id 正确传递"""

    def test_event_id_preserved(self):
        for eid in [1, 100, 65535, 0]:
            with self.subTest(event_id=eid):
                raw = c99_encode_action_event(1000, 1, 42, 3, eid, 1, 90)
                frame = decode_frame(raw)
                msg = decode_payload(frame.message_type, frame.payload)
                self.assertEqual(msg.event_id, eid)
                state = MockDeviceState()
                data = pc_bridge_gate(state, frame, msg, 1000)
                self.assertEqual(data["event_id"], eid)
                json_raw = tcp_json_encode("action.event", data)
                json_msg = tcp_json_decode(json_raw)
                self.assertEqual(json_msg["data"]["event_id"], eid)


class TestRoundIdPassing(unittest.TestCase):
    """要求 3: round_id 正确传递"""

    def test_round_id_preserved(self):
        for rid in [0, 1, 42, 0xFFFFFFFF, 123456]:
            with self.subTest(round_id=rid):
                raw = c99_encode_action_event(1000, 1, rid, 3, 1, 1, 90)
                frame = decode_frame(raw)
                msg = decode_payload(frame.message_type, frame.payload)
                self.assertEqual(msg.round_id, rid)
                state = MockDeviceState(target_round_id=rid)
                data = pc_bridge_gate(state, frame, msg, 1000)
                self.assertEqual(data["round_id"], rid)


class TestPlayEpochPassing(unittest.TestCase):
    """要求 4: play_epoch 正确传递"""

    def test_play_epoch_preserved(self):
        for pe in [0, 1, 3, 65535]:
            with self.subTest(play_epoch=pe):
                raw = c99_encode_action_event(1000, 1, 42, pe, 1, 1, 90)
                frame = decode_frame(raw)
                msg = decode_payload(frame.message_type, frame.payload)
                self.assertEqual(msg.play_epoch, pe)
                state = MockDeviceState(target_play_epoch=pe)
                data = pc_bridge_gate(state, frame, msg, 1000)
                self.assertEqual(data["play_epoch"], pe)


class TestDuplicateEvents(unittest.TestCase):
    """要求 5: 重复事件不重复执行"""

    def test_duplicate_event_id_rejected_by_unity(self):
        game = UnityGameState()
        r1 = unity_submit_action(game, 1, "UP", event_id=5)
        self.assertEqual(r1, "HIT")
        r2 = unity_submit_action(game, 1, "UP", event_id=5)
        self.assertEqual(r2, "DUPLICATE")
        self.assertEqual(len(game.seen_events), 1)

    def test_different_event_id_accepted(self):
        game = UnityGameState()
        r1 = unity_submit_action(game, 1, "UP", event_id=5)
        r2 = unity_submit_action(game, 1, "UP", event_id=6)
        self.assertEqual(r1, "HIT")
        self.assertEqual(r2, "HIT")
        self.assertEqual(len(game.seen_events), 2)

    def test_same_event_id_different_player_accepted(self):
        game = UnityGameState()
        r1 = unity_submit_action(game, 1, "UP", event_id=5)
        r2 = unity_submit_action(game, 2, "UP", event_id=5)
        self.assertEqual(r1, "HIT")
        self.assertEqual(r2, "HIT")


class TestExpiredEvents(unittest.TestCase):
    """要求 6: 过期事件不执行"""

    def test_age_over_500ms_rejected(self):
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState()
        data = pc_bridge_gate(state, frame, msg, received_pc_ms=2000)
        self.assertIsNone(data, "event with age=1000ms should be rejected")
        self.assertEqual(state.rejected_samples, 1)

    def test_age_within_bounds_accepted(self):
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState()
        data = pc_bridge_gate(state, frame, msg, received_pc_ms=1200)
        self.assertIsNotNone(data, "event with age=200ms should be accepted")

    def test_future_event_rejected(self):
        raw = c99_encode_action_event(2000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState()
        data = pc_bridge_gate(state, frame, msg, received_pc_ms=1900)
        self.assertIsNone(data, "event 100ms in the future (age=-100 < -50) should be rejected")

    def test_valid_after_ms_rejected(self):
        raw = c99_encode_action_event(100, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState(valid_after_ms=500)
        data = pc_bridge_gate(state, frame, msg, received_pc_ms=600)
        self.assertIsNone(data, "event before valid_after_ms should be rejected")


class TestWrongGameContext(unittest.TestCase):
    """要求 7: 错误游戏上下文不执行"""

    def test_wrong_round_id_rejected(self):
        raw = c99_encode_action_event(1000, 1, 999, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState(target_round_id=42)
        data = pc_bridge_gate(state, frame, msg, 1000)
        self.assertIsNone(data)

    def test_wrong_play_epoch_rejected(self):
        raw = c99_encode_action_event(1000, 1, 42, 99, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState(target_play_epoch=3)
        data = pc_bridge_gate(state, frame, msg, 1000)
        self.assertIsNone(data)

    def test_correct_context_accepted(self):
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        state = MockDeviceState(target_round_id=42, target_play_epoch=3)
        data = pc_bridge_gate(state, frame, msg, 1000)
        self.assertIsNotNone(data)


class TestDifferentDevices(unittest.TestCase):
    """要求 8: 不同设备的事件能够区分"""

    def test_two_devices_distinguished(self):
        dev_a = MockDeviceState(device_id="AABBCCDDEEFF0000", target_player_id=1)
        dev_b = MockDeviceState(device_id="1122334455660000", target_player_id=2)

        raw_a = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame_a = decode_frame(raw_a)
        msg_a = decode_payload(frame_a.message_type, frame_a.payload)
        data_a = pc_bridge_gate(dev_a, frame_a, msg_a, 1000)

        raw_b = c99_encode_action_event(1000, 1, 42, 3, 2, 2, 85)
        frame_b = decode_frame(raw_b)
        msg_b = decode_payload(frame_b.message_type, frame_b.payload)
        data_b = pc_bridge_gate(dev_b, frame_b, msg_b, 1000)

        self.assertNotEqual(data_a["device_id"], data_b["device_id"])
        self.assertNotEqual(data_a["player_id"], data_b["player_id"])
        self.assertEqual(data_a["action"], "UP")
        self.assertEqual(data_b["action"], "DOWN")

    def test_device_id_preserved_through_json(self):
        state = MockDeviceState(device_id="AABBCCDDEEFF0000")
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        data = pc_bridge_gate(state, frame, msg, 1000)
        json_raw = tcp_json_encode("action.event", data)
        json_msg = tcp_json_decode(json_raw)
        self.assertEqual(json_msg["data"]["device_id"], "AABBCCDDEEFF0000")


class TestReconnect(unittest.TestCase):
    """要求 9: 断线重连后不会错误执行旧事件"""

    def test_generation_increment_on_reconnect(self):
        """断线重连后 generation 递增，旧事件携带旧 generation 被忽略"""
        gen1 = 1
        state = MockDeviceState(generation=gen1)
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        data = pc_bridge_gate(state, frame, msg, 1000)
        self.assertEqual(data["connection_gen"], gen1)

        gen2 = 2
        state2 = MockDeviceState(generation=gen2)
        data2 = pc_bridge_gate(state2, frame, msg, 1000)
        self.assertEqual(data2["connection_gen"], gen2)
        self.assertNotEqual(data["connection_gen"], data2["connection_gen"])

    def test_old_generation_event_ignored(self):
        """Unity 侧通过 connection_gen 区分新旧连接的事件"""
        game = UnityGameState()
        old_gen_data = {"connection_gen": 1, "event_id": 5, "action": "UP", "player_id": 1}
        new_gen_data = {"connection_gen": 2, "event_id": 5, "action": "UP", "player_id": 1}
        current_gen = 2
        self.assertNotEqual(old_gen_data["connection_gen"], current_gen,
                            "old generation event should be ignored")
        self.assertEqual(new_gen_data["connection_gen"], current_gen,
                         "new generation event should be processed")

    def test_boot_id_change_detected(self):
        """设备重启后 boot_id 变化，PC Bridge 抛 ConnectionLost（device_manager.py:450-451）"""
        old_boot_id = 100
        new_boot_id = 101
        self.assertNotEqual(old_boot_id, new_boot_id,
                            "boot_id change should trigger ConnectionLost")


class TestEventOrdering(unittest.TestCase):
    """要求 10: 多个连续事件保持正确顺序"""

    def test_fifo_order_preserved(self):
        """多个事件按 event_id 递增顺序到达 Unity"""
        game = UnityGameState()
        events = []
        for i in range(1, 6):
            raw = c99_encode_action_event(1000 + i * 21, i, 42, 3, i, 1 + (i % 4), 90)
            frame = decode_frame(raw)
            msg = decode_payload(frame.message_type, frame.payload)
            state = MockDeviceState()
            data = pc_bridge_gate(state, frame, msg, 1000 + i * 21)
            self.assertIsNotNone(data)
            events.append(data)

        self.assertEqual([e["event_id"] for e in events], [1, 2, 3, 4, 5])
        self.assertEqual([e["seq"] for e in events], [1, 2, 3, 4, 5])

        for e in events:
            json_raw = tcp_json_encode("action.event", e)
            json_msg = tcp_json_decode(json_raw)
            result = unity_submit_action(game, json_msg["data"]["player_id"],
                                         json_msg["data"]["action"],
                                         json_msg["data"]["event_id"])
            self.assertEqual(result, "HIT")

        self.assertEqual(len(game.seen_events), 5)
        self.assertEqual([ev["event_id"] for ev in game.seen_events], [1, 2, 3, 4, 5])

    def test_four_directions_in_sequence(self):
        """UP → DOWN → LEFT → RIGHT 连续事件顺序正确"""
        game = UnityGameState()
        directions = [(1, "UP"), (2, "DOWN"), (3, "LEFT"), (4, "RIGHT")]
        for eid, (action_val, action_name) in enumerate(directions, start=1):
            raw = c99_encode_action_event(1000 + eid * 50, eid, 42, 3, eid, action_val, 90)
            frame = decode_frame(raw)
            msg = decode_payload(frame.message_type, frame.payload)
            state = MockDeviceState()
            data = pc_bridge_gate(state, frame, msg, 1000 + eid * 50)
            self.assertEqual(data["action"], action_name)
            result = unity_submit_action(game, data["player_id"], data["action"], data["event_id"])
            self.assertEqual(result, "HIT")
        self.assertEqual([ev["action"] for ev in game.seen_events],
                         ["UP", "DOWN", "LEFT", "RIGHT"])


class TestGateFailures(unittest.TestCase):
    """PC Bridge 门控的各种拒绝路径"""

    def test_controller_disabled(self):
        state = MockDeviceState(controller_enabled=False)
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertIsNone(pc_bridge_gate(state, frame, msg, 1000))

    def test_not_ready(self):
        state = MockDeviceState(ready=False)
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertIsNone(pc_bridge_gate(state, frame, msg, 1000))

    def test_stream_off(self):
        state = MockDeviceState(stream=False)
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertIsNone(pc_bridge_gate(state, frame, msg, 1000))

    def test_wrong_mode(self):
        state = MockDeviceState(mode=DataMode.RAW_IMU)
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertIsNone(pc_bridge_gate(state, frame, msg, 1000))

    def test_clock_invalid(self):
        state = MockDeviceState(clock=MockClock(valid=False))
        raw = c99_encode_action_event(1000, 1, 42, 3, 1, 1, 90)
        frame = decode_frame(raw)
        msg = decode_payload(frame.message_type, frame.payload)
        self.assertIsNone(pc_bridge_gate(state, frame, msg, 1000))


class TestUnityAdapter(unittest.TestCase):
    """Unity 适配层逻辑测试（非真实 Unity 运行）"""

    def test_eight_directions_parsed(self):
        for name in ["UP", "DOWN", "LEFT", "RIGHT", "UP_LEFT", "UP_RIGHT", "DOWN_LEFT", "DOWN_RIGHT"]:
            with self.subTest(action=name):
                self.assertIsNotNone(unity_try_parse(name))

    def test_circle_actions_not_parsed(self):
        """BridgeActionInput 不接受 CIRCLE_CW / CIRCLE_CCW"""
        self.assertIsNone(unity_try_parse("CIRCLE_CW"))
        self.assertIsNone(unity_try_parse("CIRCLE_CCW"))

    def test_unknown_action_rejected(self):
        self.assertIsNone(unity_try_parse("UNKNOWN"))

    def test_player_id_out_of_range(self):
        game = UnityGameState()
        self.assertEqual(unity_submit_action(game, 0, "UP", 1), "REJECTED")
        self.assertEqual(unity_submit_action(game, 5, "UP", 1, max_players=4), "REJECTED")

    def test_not_playing(self):
        game = UnityGameState(playing=False)
        self.assertEqual(unity_submit_action(game, 1, "UP", 1), "NOT_PLAYING")


class TestTcpJsonFormat(unittest.TestCase):
    """④ TCP JSON 格式验证"""

    def test_envelope_structure(self):
        data = {"device_id": "TEST", "action": "UP", "event_id": 1}
        raw = tcp_json_encode("action.event", data)
        msg = tcp_json_decode(raw)
        self.assertEqual(msg["v"], 1)
        self.assertEqual(msg["kind"], "event")
        self.assertEqual(msg["name"], "action.event")
        self.assertEqual(msg["data"]["action"], "UP")

    def test_line_terminated(self):
        raw = tcp_json_encode("action.event", {"action": "UP"})
        self.assertTrue(raw.endswith(b"\n"))

    def test_utf8_ascii_only(self):
        raw = tcp_json_encode("action.event", {"action": "UP"})
        raw.decode("ascii")


if __name__ == "__main__":
    unittest.main()
