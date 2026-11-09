"""MotionBeat v1 wire codec. All frames are 20 bytes and little endian.

This module validates wire structure, ranges and enums. Room membership,
current round, retry state and timestamp unwrapping belong to higher layers.
Gyroscope values on the wire are signed integers in tenths of a degree/second.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import IntEnum, IntFlag
import struct
from typing import TypeAlias

PROTOCOL_VERSION = 1
FRAME_SIZE = 20
PAYLOAD_SIZE = 12
# 固件 mb_proto.c 的 MB_SAMPLE_HZ_MIN/MAX：范围外设备会回 BAD_PAYLOAD，
# 因此在 PC 侧就拒掉，避免把一定失败的 CONFIG 发上链路。
SAMPLE_HZ_RANGE = (10, 200)
_FRAME = struct.Struct("<BBHI12s")


class ProtocolError(ValueError):
    """Invalid or unsupported MotionBeat wire data."""


class MessageType(IntEnum):
    HELLO = 0x0
    IMU_SAMPLE = 0x1
    ACTION_EVENT = 0x2
    PLAYER_OP = 0x3
    SET_STATE = 0x4
    FEEDBACK = 0x5
    ACK = 0x6
    SYNC_REQ = 0x7
    SYNC_RESP = 0x8
    STATUS = 0x9
    CONFIG = 0xA


class FrameFlags(IntFlag):
    NONE = 0
    ACK_REQUIRED = 1


class Action(IntEnum):
    UP = 1
    DOWN = 2
    LEFT = 3
    RIGHT = 4
    UP_LEFT = 5
    UP_RIGHT = 6
    DOWN_LEFT = 7
    DOWN_RIGHT = 8
    CIRCLE_CW = 9
    CIRCLE_CCW = 10


class PlayerOp(IntEnum):
    JOIN = 1
    READY = 2
    UNREADY = 3
    START = 4
    PAUSE = 5
    RESUME = 6
    LEAVE = 7


class GameState(IntEnum):
    LOBBY = 0
    READY = 1
    PLAYING = 2
    PAUSED = 3
    RESULT = 4


class Grade(IntEnum):
    MISS = 0
    GOOD = 1
    GREAT = 2
    PERFECT = 3


class AckResult(IntEnum):
    OK = 0
    BAD_STATE = 1
    BAD_PAYLOAD = 2
    UNSUPPORTED = 3
    STALE_CONTEXT = 4
    BUSY = 5


class DataMode(IntEnum):
    STOPPED = 0
    RAW_IMU = 1
    ACTION_EVENTS = 2


@dataclass(frozen=True, slots=True)
class Frame:
    message_type: MessageType
    seq: int
    tick_ms: int
    payload: bytes
    flags: FrameFlags = FrameFlags.NONE
    version: int = PROTOCOL_VERSION


@dataclass(frozen=True, slots=True)
class Hello:
    device_id: bytes
    boot_id: int


@dataclass(frozen=True, slots=True)
class ImuSample:
    acc_mg: tuple[int, int, int]
    gyro_deci_dps: tuple[int, int, int]

    @property
    def gyro_dps(self) -> tuple[float, float, float]:
        return tuple(value / 10 for value in self.gyro_deci_dps)

    @classmethod
    def from_physical(cls, acc_mg, gyro_dps):
        """Convert physical units without silently rounding gyro precision."""
        acc = _axes(acc_mg, "acc_mg")
        try:
            gyro = tuple(gyro_dps)
        except TypeError as exc:
            raise ProtocolError("gyro_dps must contain three values") from exc
        if len(gyro) != 3:
            raise ProtocolError("gyro_dps must contain three values")
        scaled = []
        for value in gyro:
            if isinstance(value, bool):
                raise ProtocolError("gyro_dps must be numeric, not bool")
            try:
                number = Decimal(str(value)) * 10
            except (InvalidOperation, ValueError) as exc:
                raise ProtocolError("gyro_dps must be numeric") from exc
            if not number.is_finite() or number != number.to_integral_value():
                raise ProtocolError("gyro_dps must be finite multiples of 0.1")
            scaled.append(_integer(int(number), "gyro_deci_dps", -32768, 32767))
        return cls(acc, tuple(scaled))


@dataclass(frozen=True, slots=True)
class ActionEvent:
    round_id: int
    play_epoch: int
    event_id: int
    action: Action
    confidence: int


@dataclass(frozen=True, slots=True)
class PlayerOperation:
    round_id: int
    play_epoch: int
    op: PlayerOp


@dataclass(frozen=True, slots=True)
class SetState:
    round_id: int
    play_epoch: int
    state: GameState
    stream: bool
    player_id: int


@dataclass(frozen=True, slots=True)
class Feedback:
    round_id: int
    play_epoch: int
    feedback_id: int
    grade: Grade
    score: int


@dataclass(frozen=True, slots=True)
class Ack:
    ack_seq: int
    result: AckResult
    detail: int
    round_id: int
    play_epoch: int


@dataclass(frozen=True, slots=True)
class SyncRequest:
    sync_id: int
    pc_t1: int


@dataclass(frozen=True, slots=True)
class SyncResponse:
    sync_id: int
    pc_t1: int
    dev_t2: int


@dataclass(frozen=True, slots=True)
class Status:
    round_id: int
    play_epoch: int
    state: GameState
    stream: bool
    error: int = 0


@dataclass(frozen=True, slots=True)
class Config:
    sample_hz: int
    mode: DataMode
    range_profile: int = 0


Payload: TypeAlias = (Hello | ImuSample | ActionEvent | PlayerOperation | SetState
                      | Feedback | Ack | SyncRequest | SyncResponse | Status | Config)

_PAYLOAD_TYPES = {
    Hello: MessageType.HELLO, ImuSample: MessageType.IMU_SAMPLE,
    ActionEvent: MessageType.ACTION_EVENT, PlayerOperation: MessageType.PLAYER_OP,
    SetState: MessageType.SET_STATE, Feedback: MessageType.FEEDBACK,
    Ack: MessageType.ACK, SyncRequest: MessageType.SYNC_REQ,
    SyncResponse: MessageType.SYNC_RESP, Status: MessageType.STATUS,
    Config: MessageType.CONFIG,
}
_FORMATS = {
    MessageType.HELLO: struct.Struct("<8sI"),
    MessageType.IMU_SAMPLE: struct.Struct("<6h"),
    MessageType.ACTION_EVENT: struct.Struct("<IHHBB2x"),
    MessageType.PLAYER_OP: struct.Struct("<IHB5x"),
    MessageType.SET_STATE: struct.Struct("<IHBBH2x"),
    MessageType.FEEDBACK: struct.Struct("<IHHBH1x"),
    MessageType.ACK: struct.Struct("<HBBIH2x"),
    MessageType.SYNC_REQ: struct.Struct("<HI6x"),
    MessageType.SYNC_RESP: struct.Struct("<HII2x"),
    MessageType.STATUS: struct.Struct("<IHBBH2x"),
    MessageType.CONFIG: struct.Struct("<HBB8x"),
}
_RESERVED_START = {
    MessageType.ACTION_EVENT: 10, MessageType.PLAYER_OP: 7,
    MessageType.SET_STATE: 10, MessageType.FEEDBACK: 11,
    MessageType.ACK: 10, MessageType.SYNC_REQ: 6,
    MessageType.SYNC_RESP: 10, MessageType.STATUS: 10,
    MessageType.CONFIG: 4,
}
_RELIABLE_TYPES = {
    MessageType.PLAYER_OP, MessageType.SET_STATE,
    MessageType.FEEDBACK, MessageType.CONFIG,
}


def _integer(value, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ProtocolError(f"{name} must be in [{low}, {high}]")
    return value


def _u16(value, name):
    return _integer(value, name, 0, 65535)


def _u32(value, name):
    return _integer(value, name, 0, 4294967295)


def _enum(enum_type, value, name):
    _integer(value, name, 0, 255)
    try:
        return enum_type(value)
    except ValueError as exc:
        raise ProtocolError(f"unknown {name}: {value}") from exc


def _bool(value, name):
    if type(value) is not bool:
        raise ProtocolError(f"{name} must be bool")
    return int(value)


def _bytes(value, size, name):
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise ProtocolError(f"{name} must be bytes-like")
    result = bytes(value)
    if len(result) != size:
        raise ProtocolError(f"{name} must be {size} bytes, got {len(result)}")
    return result


def _axes(values, name):
    try:
        items = tuple(values)
    except TypeError as exc:
        raise ProtocolError(f"{name} must contain three integers") from exc
    if len(items) != 3:
        raise ProtocolError(f"{name} must contain three integers")
    return tuple(_integer(v, name, -32768, 32767) for v in items)


def encode_payload(payload: Payload) -> bytes:
    """Validate a typed message and encode its 12-byte payload."""
    kind = _PAYLOAD_TYPES.get(type(payload))
    if kind is None:
        raise ProtocolError(f"unsupported payload class: {type(payload).__name__}")
    if isinstance(payload, Hello):
        values = (_bytes(payload.device_id, 8, "device_id"), _u32(payload.boot_id, "boot_id"))
    elif isinstance(payload, ImuSample):
        values = (*_axes(payload.acc_mg, "acc_mg"), *_axes(payload.gyro_deci_dps, "gyro_deci_dps"))
    elif isinstance(payload, ActionEvent):
        values = (_u32(payload.round_id, "round_id"), _u16(payload.play_epoch, "play_epoch"),
                  _u16(payload.event_id, "event_id"), _enum(Action, payload.action, "action"),
                  _integer(payload.confidence, "confidence", 0, 100))
    elif isinstance(payload, PlayerOperation):
        op = _enum(PlayerOp, payload.op, "op")
        values = (_u32(payload.round_id, "round_id"), _u16(payload.play_epoch, "play_epoch"), op)
        if op == PlayerOp.JOIN and (payload.round_id or payload.play_epoch):
            raise ProtocolError("JOIN must use round_id=0 and play_epoch=0")
    elif isinstance(payload, (SetState, Status)):
        tail = (_u16(payload.player_id, "player_id") if isinstance(payload, SetState)
                else _u16(payload.error, "error"))
        values = (_u32(payload.round_id, "round_id"), _u16(payload.play_epoch, "play_epoch"),
                  _enum(GameState, payload.state, "state"), _bool(payload.stream, "stream"), tail)
    elif isinstance(payload, Feedback):
        values = (_u32(payload.round_id, "round_id"), _u16(payload.play_epoch, "play_epoch"),
                  _u16(payload.feedback_id, "feedback_id"), _enum(Grade, payload.grade, "grade"),
                  _u16(payload.score, "score"))
    elif isinstance(payload, Ack):
        values = (_u16(payload.ack_seq, "ack_seq"), _enum(AckResult, payload.result, "result"),
                  _integer(payload.detail, "detail", 0, 255), _u32(payload.round_id, "round_id"),
                  _u16(payload.play_epoch, "play_epoch"))
    elif isinstance(payload, SyncRequest):
        values = (_u16(payload.sync_id, "sync_id"), _u32(payload.pc_t1, "pc_t1"))
    elif isinstance(payload, SyncResponse):
        values = (_u16(payload.sync_id, "sync_id"), _u32(payload.pc_t1, "pc_t1"),
                  _u32(payload.dev_t2, "dev_t2"))
    elif isinstance(payload, Config):
        values = (_integer(payload.sample_hz, "sample_hz", *SAMPLE_HZ_RANGE),
                  _enum(DataMode, payload.mode, "mode"),
                  _integer(payload.range_profile, "range_profile", 0, 255))
    return _FORMATS[kind].pack(*values)


def decode_payload(message_type: MessageType, data: bytes) -> Payload:
    """Decode a payload, rejecting unknown enum values and nonzero padding."""
    kind = _enum(MessageType, message_type, "message_type")
    raw = _bytes(data, PAYLOAD_SIZE, "payload")
    start = _RESERVED_START.get(kind)
    if start is not None and any(raw[start:]):
        raise ProtocolError(f"{kind.name} reserved bytes must be zero")
    values = _FORMATS[kind].unpack(raw)
    if kind == MessageType.HELLO:
        result = Hello(*values)
    elif kind == MessageType.IMU_SAMPLE:
        result = ImuSample(values[:3], values[3:])
    elif kind == MessageType.ACTION_EVENT:
        result = ActionEvent(*values[:3], _enum(Action, values[3], "action"), values[4])
    elif kind == MessageType.PLAYER_OP:
        result = PlayerOperation(*values[:2], _enum(PlayerOp, values[2], "op"))
    elif kind in (MessageType.SET_STATE, MessageType.STATUS):
        if values[3] not in (0, 1):
            raise ProtocolError("stream byte must be 0 or 1")
        cls = SetState if kind == MessageType.SET_STATE else Status
        result = cls(*values[:2], _enum(GameState, values[2], "state"), bool(values[3]), values[4])
    elif kind == MessageType.FEEDBACK:
        result = Feedback(*values[:3], _enum(Grade, values[3], "grade"), values[4])
    elif kind == MessageType.ACK:
        result = Ack(values[0], _enum(AckResult, values[1], "result"), *values[2:])
    elif kind == MessageType.SYNC_REQ:
        result = SyncRequest(*values)
    elif kind == MessageType.SYNC_RESP:
        result = SyncResponse(*values)
    else:
        result = Config(values[0], _enum(DataMode, values[1], "mode"), values[2])
    encode_payload(result)  # Apply the same semantic/range rules in both directions.
    return result


def encode_frame(frame: Frame) -> bytes:
    """Validate and encode a complete application frame."""
    kind = _enum(MessageType, frame.message_type, "message_type")
    version = _integer(frame.version, "version", 0, 15)
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"unsupported protocol version: {version}")
    flags = _integer(frame.flags, "flags", 0, 255)
    if flags & ~int(FrameFlags.ACK_REQUIRED):
        raise ProtocolError("reserved flag bits must be zero")
    if kind == MessageType.ACK and flags:
        raise ProtocolError("ACK must not request another ACK")
    raw = _bytes(frame.payload, PAYLOAD_SIZE, "payload")
    decode_payload(kind, raw)
    return _FRAME.pack((version << 4) | int(kind), flags,
                       _u16(frame.seq, "seq"), _u32(frame.tick_ms, "tick_ms"), raw)


def decode_frame(data: bytes) -> Frame:
    """Decode one complete frame. Transport buffering is not performed here."""
    raw = _bytes(data, FRAME_SIZE, "frame")
    ver_type, flags, seq, tick_ms, payload = _FRAME.unpack(raw)
    frame = Frame(_enum(MessageType, ver_type & 0x0F, "message_type"),
                  seq, tick_ms, payload, FrameFlags(flags), ver_type >> 4)
    encode_frame(frame)  # Validate reserved bits, version and payload.
    return frame


def make_frame(payload: Payload, *, seq: int, tick_ms: int,
               ack_required: bool | None = None) -> Frame:
    """Build a frame with the message's default application ACK policy."""
    kind = _PAYLOAD_TYPES.get(type(payload))
    if kind is None:
        raise ProtocolError(f"unsupported payload class: {type(payload).__name__}")
    if ack_required is None:
        ack_required = kind in _RELIABLE_TYPES
    _bool(ack_required, "ack_required")
    frame = Frame(kind, seq, tick_ms, encode_payload(payload),
                  FrameFlags.ACK_REQUIRED if ack_required else FrameFlags.NONE)
    encode_frame(frame)
    return frame
