"""MotionBeat 协议编解码（PC 侧参考实现）

规范：MotionBeat/docs/protocol_v1.md（D 冻结）。
帧固定 20 字节、小端、无长度字段、无 CRC；结构 `<BBHI12s`。

用途：
  1. 给 tools/mb_ble_test.py 当编解码库；
  2. 离线跑黄金帧与拒绝路径自检（`python3 tools/mb_protocol.py`），
     不接板子也能验证 PC 与固件对同一份规范的理解一致。
"""

import struct

FRAME_LEN = 20
HDR_LEN = 8
PAYLOAD_LEN = 12
VERSION = 1
HDR_FMT = "<BBHI"

# ver_type 低 4 位
T_HELLO = 0x0
T_IMU_SAMPLE = 0x1
T_ACTION_EVENT = 0x2
T_PLAYER_OP = 0x3
T_SET_STATE = 0x4
T_FEEDBACK = 0x5
T_ACK = 0x6
T_SYNC_REQ = 0x7
T_SYNC_RESP = 0x8
T_STATUS = 0x9
T_CONFIG = 0xA

TYPE_NAME = {
    T_HELLO: "HELLO", T_IMU_SAMPLE: "IMU_SAMPLE", T_ACTION_EVENT: "ACTION_EVENT",
    T_PLAYER_OP: "PLAYER_OP", T_SET_STATE: "SET_STATE", T_FEEDBACK: "FEEDBACK",
    T_ACK: "ACK", T_SYNC_REQ: "SYNC_REQ", T_SYNC_RESP: "SYNC_RESP",
    T_STATUS: "STATUS", T_CONFIG: "CONFIG",
}

F_ACK_REQUIRED = 0x01

# make_frame 的默认置位规则（规范原文）
DEFAULT_ACK_REQUIRED = {T_CONFIG, T_SET_STATE, T_PLAYER_OP, T_FEEDBACK}

# ACK.result
R_OK = 0
R_BAD_STATE = 1
R_BAD_PAYLOAD = 2
R_UNSUPPORTED = 3
R_STALE_CONTEXT = 4
R_BUSY = 5
# ACK.detail 的取值由板端定义（firmware/src/mb_proto.c 的 MB_PARSE_* 枚举），
# 规范只说 detail 是"可选补充"，没规定含义；PC 侧拿它打日志、不做判据。
DETAIL_NAME = {0: "OK", 1: "LEN(长度不对)", 2: "VERSION(主版本不认识)",
               3: "FLAGS(预留标志位非0)", 4: "TYPE(类型编号超范围)",
               5: "RESERVED(载荷预留字节非0)", 6: "ENUM(枚举非法)",
               7: "NOT_FOR_US(方向不对)"}

RESULT_NAME = {R_OK: "OK", R_BAD_STATE: "BAD_STATE", R_BAD_PAYLOAD: "BAD_PAYLOAD",
               R_UNSUPPORTED: "UNSUPPORTED", R_STALE_CONTEXT: "STALE_CONTEXT", R_BUSY: "BUSY"}

# 枚举
STATE_NAME = {0: "LOBBY", 1: "READY", 2: "PLAYING", 3: "PAUSED", 4: "RESULT"}
MODE_NAME = {0: "STOPPED", 1: "RAW_IMU", 2: "ACTION_EVENTS"}
OP_NAME = {1: "JOIN", 2: "READY", 3: "UNREADY", 4: "START", 5: "PAUSE", 6: "RESUME", 7: "LEAVE"}
GRADE_NAME = {0: "MISS", 1: "GOOD", 2: "GREAT", 3: "PERFECT"}
ACTION_NAME = {1: "UP", 2: "DOWN", 3: "LEFT", 4: "RIGHT", 5: "UP_LEFT", 6: "UP_RIGHT",
               7: "DOWN_LEFT", 8: "DOWN_RIGHT", 9: "CIRCLE_CW", 10: "CIRCLE_CCW"}


class ProtoError(ValueError):
    """帧不合规。规范要求这些情况一律拒绝，不得猜测或补零。"""


# ---------------------------------------------------------------- 编码


def make_frame(mtype, seq, tick_ms, payload=b"", ack_required=None):
    """组一帧。payload 不足 12 字节补 0，超出直接报错（不分片不聚合）。"""
    if mtype not in TYPE_NAME:
        raise ProtoError(f"unknown type {mtype:#x}")
    if ack_required is None:
        ack_required = mtype in DEFAULT_ACK_REQUIRED
    if len(payload) > PAYLOAD_LEN:
        raise ProtoError(f"payload too long: {len(payload)}")

    flags = F_ACK_REQUIRED if ack_required else 0
    hdr = struct.pack(HDR_FMT, (VERSION << 4) | mtype, flags, seq & 0xFFFF, tick_ms & 0xFFFFFFFF)
    return hdr + payload.ljust(PAYLOAD_LEN, b"\x00")


def make_raw_frame(ver_type, flags, seq, tick_ms, payload=b""):
    """不做任何校验地拼一帧，专供负例测试（未知类型、非法版本、脏标志位）。

    make_frame 会拒绝未知类型，而拒绝路径恰恰需要把未知类型发出去，
    所以留这个后门；生产代码一律用 make_frame。
    """
    hdr = struct.pack(HDR_FMT, ver_type & 0xFF, flags & 0xFF,
                      seq & 0xFFFF, tick_ms & 0xFFFFFFFF)
    return hdr + bytes(payload)[:PAYLOAD_LEN].ljust(PAYLOAD_LEN, b"\x00")


def payload_config(sample_hz, mode, range_profile=0):
    if not 0 <= sample_hz <= 0xFFFF:
        raise ProtoError("sample_hz out of u16")
    return struct.pack("<HBB8x", sample_hz, mode, range_profile)


def payload_set_state(round_id, play_epoch, state, stream, player_id=0):
    if state not in STATE_NAME:
        raise ProtoError(f"bad state {state}")
    if stream not in (0, 1):
        raise ProtoError(f"bad stream {stream}（线上仅允许 0/1）")
    return struct.pack("<IHBBH2x", round_id, play_epoch, state, stream, player_id)


def payload_sync_req(sync_id, pc_t1):
    return struct.pack("<HI6x", sync_id, pc_t1 & 0xFFFFFFFF)


def payload_player_op(round_id, play_epoch, op):
    if op not in OP_NAME:
        raise ProtoError(f"bad op {op}")
    return struct.pack("<IHB5x", round_id, play_epoch, op)


def payload_feedback(round_id, play_epoch, feedback_id, grade, score):
    if grade not in GRADE_NAME:
        raise ProtoError(f"bad grade {grade}")
    return struct.pack("<IHHBH1x", round_id, play_epoch, feedback_id, grade, score)


# ---------------------------------------------------------------- 解码


def parse_lenient_seq(buf):
    """只从头里抠 seq，不做任何校验；给「故意发非法帧」的负例用（这类帧
    parse_frame 会抛异常，但测试仍需要知道板端该用哪个 seq 回 ACK）。"""
    if len(buf) < HDR_LEN:
        return None
    return struct.unpack("<H", buf[2:4])[0]


def parse_frame(buf):
    """解析并校验一帧，返回 dict。不合规抛 ProtoError。"""
    if len(buf) != FRAME_LEN:
        raise ProtoError(f"bad length {len(buf)}")

    ver_type, flags, seq, tick = struct.unpack(HDR_FMT, buf[:HDR_LEN])
    payload = buf[HDR_LEN:]

    if (ver_type >> 4) != VERSION:
        raise ProtoError(f"bad major version {ver_type >> 4}")
    if flags & ~F_ACK_REQUIRED:
        raise ProtoError(f"reserved flag bits set: {flags:#04x}")

    mtype = ver_type & 0x0F
    if mtype not in TYPE_NAME:
        raise ProtoError(f"unknown type {mtype:#x}")

    m = {"type": mtype, "name": TYPE_NAME[mtype], "flags": flags,
         "ack_required": bool(flags & F_ACK_REQUIRED), "seq": seq,
         "tick_ms": tick, "raw": bytes(buf)}

    def reserved(lo, hi):
        if any(payload[lo:hi + 1]):
            raise ProtoError(f"reserved bytes non-zero at payload[{lo}..{hi}]")

    if mtype == T_HELLO:
        m["device_id"] = payload[0:8].hex().upper()
        m["boot_id"] = struct.unpack("<I", payload[8:12])[0]

    elif mtype == T_IMU_SAMPLE:
        ax, ay, az, gx, gy, gz = struct.unpack("<6h", payload)
        m.update(acc_mg=(ax, ay, az), gyro_dps10=(gx, gy, gz),
                 gyro_dps=tuple(v / 10.0 for v in (gx, gy, gz)))

    elif mtype == T_ACTION_EVENT:
        m["round_id"], m["play_epoch"], m["event_id"], action, conf = struct.unpack(
            "<IHHBB", payload[:10])
        reserved(10, 11)
        if action not in ACTION_NAME:
            raise ProtoError(f"bad action {action}")
        m["action"] = ACTION_NAME[action]
        if not 0 <= conf <= 100:
            raise ProtoError(f"confidence {conf} out of 0..100")
        m["confidence"] = conf

    elif mtype == T_PLAYER_OP:
        m["round_id"], m["play_epoch"], op = struct.unpack("<IHB", payload[:7])
        reserved(7, 11)
        if op not in OP_NAME:
            raise ProtoError(f"bad op {op}")
        m["op"] = OP_NAME[op]

    elif mtype == T_SET_STATE:
        m["round_id"], m["play_epoch"], state, stream, m["player_id"] = struct.unpack(
            "<IHBBH", payload[:10])
        reserved(10, 11)
        if state not in STATE_NAME:
            raise ProtoError(f"bad state {state}")
        if stream not in (0, 1):
            raise ProtoError(f"bad stream {stream}")
        m["state"] = STATE_NAME[state]
        m["stream"] = stream

    elif mtype == T_FEEDBACK:
        m["round_id"], m["play_epoch"], m["feedback_id"], grade, m["score"] = struct.unpack(
            "<IHHBH", payload[:11])
        reserved(11, 11)
        if grade not in GRADE_NAME:
            raise ProtoError(f"bad grade {grade}")
        m["grade"] = GRADE_NAME[grade]

    elif mtype == T_ACK:
        m["ack_seq"], result, m["detail"], m["round_id"], m["play_epoch"] = struct.unpack(
            "<HBBIH", payload[:10])
        reserved(10, 11)
        if result not in RESULT_NAME:
            raise ProtoError(f"bad result {result}")
        m["result"] = RESULT_NAME[result]
        m["result_code"] = result
        if m["ack_required"]:
            raise ProtoError("ACK 帧不得设置 ACK_REQUIRED")

    elif mtype == T_SYNC_REQ:
        m["sync_id"], m["pc_t1"] = struct.unpack("<HI", payload[:6])
        reserved(6, 11)

    elif mtype == T_SYNC_RESP:
        m["sync_id"], m["pc_t1"], m["dev_t2"] = struct.unpack("<HII", payload[:10])
        reserved(10, 11)
        m["dev_t3"] = tick          # 规范：SYNC_RESP 的头 tick 是实际发送时刻 t3

    elif mtype == T_STATUS:
        m["round_id"], m["play_epoch"], state, m["stream"], m["error"] = struct.unpack(
            "<IHBBH", payload[:10])
        reserved(10, 11)
        if state not in STATE_NAME:
            raise ProtoError(f"bad state {state}")
        m["state"] = STATE_NAME[state]

    elif mtype == T_CONFIG:
        m["sample_hz"], m["mode"], m["range_profile"] = struct.unpack("<HBB", payload[:4])
        reserved(4, 11)
        if m["mode"] not in MODE_NAME:
            raise ProtoError(f"bad mode {m['mode']}")
        m["mode_name"] = MODE_NAME[m["mode"]]

    return m


def from_physical(acc_g, gyro_dps):
    """物理量 -> 线上整数。规范要求 0.1 dps 必须精确可表示，否则拒绝。"""
    out = []
    for v in acc_g:
        mg = v * 1000.0
        if abs(mg - round(mg)) > 1e-6:
            raise ProtoError(f"acc {v} g 不能精确表示为 mg")
        out.append(int(round(mg)))
    for v in gyro_dps:
        d = v * 10.0
        if abs(d - round(d)) > 1e-6:
            raise ProtoError(f"gyro {v} dps 不能用 0.1 dps 精确表示")
        out.append(int(round(d)))
    return tuple(out[:3]), tuple(out[3:])


# ---------------------------------------------------------------- 离线自检

GOLDEN = bytes.fromhex("1100 2A00 E803 0000 6400 38FF E803 0000 7B00 D3FF".replace(" ", ""))


def selftest():
    fails = []

    def check(name, cond):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        if not cond:
            fails.append(name)

    print("== 黄金帧 ==")
    acc, gyr = from_physical((0.1, -0.2, 1.0), (0.0, 12.3, -4.5))
    f = make_frame(T_IMU_SAMPLE, 42, 1000,
                   struct.pack("<6h", acc[0], acc[1], acc[2], gyr[0], gyr[1], gyr[2]),
                   ack_required=False)
    check("编码 == 规范黄金帧", f == GOLDEN)
    m = parse_frame(GOLDEN)
    check("解码黄金帧", m["name"] == "IMU_SAMPLE" and m["seq"] == 42 and m["tick_ms"] == 1000)
    check("黄金帧 acc_mg", m["acc_mg"] == (100, -200, 1000))
    check("黄金帧 gyro_dps", m["gyro_dps"] == (0.0, 12.3, -4.5))
    check("黄金帧 flags=0", m["flags"] == 0)

    print("== 默认 ACK_REQUIRED 规则 ==")
    valid = {
        T_HELLO: b"", T_IMU_SAMPLE: b"", T_STATUS: b"",
        T_ACTION_EVENT: struct.pack("<IHHBB2x", 0, 0, 1, 1, 100),
        T_PLAYER_OP: payload_player_op(0, 0, 1),
        T_SET_STATE: payload_set_state(0, 0, 0, 0, 0),
        T_FEEDBACK: payload_feedback(0, 0, 1, 0, 0),
        T_ACK: struct.pack("<HBBIH2x", 0, R_OK, 0, 0, 0),
        T_SYNC_REQ: payload_sync_req(0, 0),
        T_SYNC_RESP: struct.pack("<HII2x", 0, 0, 0),
        T_CONFIG: payload_config(50, 1, 0),
    }
    for t, want in ((T_CONFIG, True), (T_SET_STATE, True), (T_PLAYER_OP, True),
                    (T_FEEDBACK, True), (T_IMU_SAMPLE, False), (T_STATUS, False),
                    (T_ACK, False), (T_HELLO, False), (T_SYNC_REQ, False),
                    (T_SYNC_RESP, False), (T_ACTION_EVENT, False)):
        got = parse_frame(make_frame(t, 1, 0, valid[t]))
        check(f"{TYPE_NAME[t]} ack_required={want}", got["ack_required"] is want)

    print("== 拒绝路径 ==")
    def bad(name, buf):
        try:
            parse_frame(buf)
        except ProtoError as e:
            check(f"{name} -> {e}", True)
            return
        check(f"{name} 应被拒绝", False)

    bad("长度 19", GOLDEN[:19])
    bad("长度 21", GOLDEN + b"\x00")
    bad("主版本 2", bytes([0x21]) + GOLDEN[1:])
    bad("未知类型 0x0B", bytes([0x1B]) + GOLDEN[1:])
    bad("预留标志位", bytes([GOLDEN[0], 0x02]) + GOLDEN[2:])
    bad("CONFIG 预留字节非 0",
        make_frame(T_CONFIG, 1, 0, struct.pack("<HBB", 50, 1, 0) + b"\x00" * 7 + b"\x5A"))
    bad("stream=2", make_frame(T_SET_STATE, 1, 0, struct.pack("<IHBBH2x", 0, 0, 2, 2, 0)))
    bad("state=9", make_frame(T_SET_STATE, 1, 0, struct.pack("<IHBBH2x", 0, 0, 9, 0, 0)))
    bad("mode=9", make_frame(T_CONFIG, 1, 0, payload_config(50, 9)))
    bad("result=7", make_frame(T_ACK, 1, 0, struct.pack("<HBBIH2x", 3, 7, 0, 0, 0), False))
    bad("ACK 带 ACK_REQUIRED",
        make_frame(T_ACK, 1, 0, struct.pack("<HBBIH2x", 3, R_OK, 0, 0, 0), ack_required=True))
    bad("confidence=101", make_frame(T_ACTION_EVENT, 1, 0,
                                     struct.pack("<IHHBB2x", 0, 0, 1, 1, 101), False))
    try:
        from_physical((0.0005,), (0.0,))
        check("from_physical 拒绝 0.0005 g", False)
    except ProtoError:
        check("from_physical 拒绝 0.0005 g", True)
    try:
        from_physical((0.0,), (0.05,))
        check("from_physical 拒绝 0.05 dps", False)
    except ProtoError:
        check("from_physical 拒绝 0.05 dps", True)

    print("== 往返 ==")
    f = make_frame(T_CONFIG, 7, 5000, payload_config(100, 1, 0))
    m = parse_frame(f)
    check("CONFIG 往返", (m["sample_hz"], m["mode"], m["range_profile"], m["seq"],
                          m["tick_ms"]) == (100, 1, 0, 7, 5000))
    f = make_frame(T_SET_STATE, 9, 6000, payload_set_state(3, 2, 2, 1, 11))
    m = parse_frame(f)
    check("SET_STATE 往返", (m["round_id"], m["play_epoch"], m["state"], m["stream"],
                             m["player_id"]) == (3, 2, "PLAYING", 1, 11))
    f = make_frame(T_SYNC_REQ, 3, 7000, payload_sync_req(0xBEEF, 0xDEADBEEF))
    m = parse_frame(f)
    check("SYNC_REQ 往返", (m["sync_id"], m["pc_t1"]) == (0xBEEF, 0xDEADBEEF))
    f = make_frame(T_FEEDBACK, 4, 8000, payload_feedback(1, 2, 77, 3, 9876))
    m = parse_frame(f)
    check("FEEDBACK 往返", (m["round_id"], m["play_epoch"], m["feedback_id"],
                            m["grade"], m["score"]) == (1, 2, 77, "PERFECT", 9876))
    f = make_frame(T_PLAYER_OP, 5, 9000, payload_player_op(1, 2, 4))
    m = parse_frame(f)
    check("PLAYER_OP 往返", (m["round_id"], m["play_epoch"], m["op"]) == (1, 2, "START"))
    f = make_frame(T_HELLO, 0, 100, bytes.fromhex("E80A11223344") + b"\x00\x00" +
                   struct.pack("<I", 0x12345678), ack_required=False)
    m = parse_frame(f)
    check("HELLO 往返", m["device_id"] == "E80A112233440000" and m["boot_id"] == 0x12345678)

    print(f"\n{'ALL PASS' if not fails else 'FAIL: ' + ', '.join(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(selftest())
