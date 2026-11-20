# Phase 5.0 BLE ACTION_EVENT 协议审计与设计报告

| 项目 | 值 |
|------|-----|
| 阶段 | Phase 5.0 |
| 分支 | feat/watch-ml-gesture4 |
| HEAD | 3a385d0 |
| 日期 | 2026-11-20 |
| 状态 | PASS — 审计完成，设计就绪 |
| 修改生产代码 | 无（严格只读） |
| 交付文件 | 本报告 |

---

## 目录

1. [5.0-01 现有 BLE 协议审计](#5-0-01-现有-ble-协议审计)
2. [5.0-02 手表端事件生产者审计](#5-0-02-手表端事件生产者审计)
3. [5.0-03 PC Bridge 接收端审计](#5-0-03-pc-bridge-接收端审计)
4. [5.0-04 ACTION_EVENT 协议设计](#5-0-04-action_event-协议设计)
5. [5.0-05 事件可靠性设计](#5-0-05-事件可靠性设计)
6. [5.0-06 多设备和并发设计](#5-0-06-多设备和并发设计)
7. [5.0-07 PC 模拟测试设计](#5-0-07-pc-模拟测试设计)
8. [Phase 5.1 实施任务书](#phase-51-实施任务书)
9. [审计结论与限制](#审计结论与限制)

---

## 5.0-01 现有 BLE 协议审计

### 1.1 协议版本与权威文档

| 项目 | 值 |
|------|-----|
| 协议版本 | v1（冻结日期 2026-10-31） |
| 权威规范 | `pc-bridge/docs/protocol_v1.md` |
| BLE 传输规则 | `pc-bridge/docs/B4_ble_transport_v1.md` |
| 旧文档指针 | `docs/protocol/ble-protocol.md`（指向权威版本，非正文） |
| 控制 API | `pc-bridge/docs/controller_api.md` |
| BLE 联调 | `pc-bridge/docs/ble_setup.md` |

`docs/protocol/ble-protocol.md` 明确声明"本页不再是规范正文"，权威版本在 `pc-bridge/docs/protocol_v1.md`。无第二份冲突规范。

### 1.2 帧格式

固定 20 字节，小端序，无 CRC，无长度字段，不分片不聚合。

```
偏移  大小  字段      规则
0     1     ver_type  高4位版本(=1)，低4位类型
1     1     flags     bit0=ACK_REQUIRED，其余必须为0
2     2     seq       uint16，发送方向独立递增回绕
4     4     tick_ms   uint32 单调毫秒
8     12    payload   消息载荷，预留字节必须为0
```

Python struct 格式：`<BBHI12s`（`protocol.py:20`）

### 1.3 消息类型（11 种）

| 类型 | 编号 | 方向 | 默认 ACK_REQUIRED | 固件实现 | PC 实现 |
|------|------|------|-------------------|----------|---------|
| HELLO | 0x0 | 设备→PC (INFO Read) | 否 | ✅ `mb_proto_build_hello` | ✅ 解码 |
| IMU_SAMPLE | 0x1 | 设备→PC (Notify) | 否 | ✅ `mb_proto_send_imu` | ✅ 解码+分发 |
| ACTION_EVENT | 0x2 | 设备→PC (Notify) | 否 | ❌ **仅定义常量，无发送代码** | ✅ 解码+分发 |
| PLAYER_OP | 0x3 | 设备→PC (Notify) | 是 | ❌ 未实现上行 | ✅ 解码+裁决 |
| SET_STATE | 0x4 | PC→设备 (Write) | 是 | ✅ `handle_set_state` | ✅ 编码+发送 |
| FEEDBACK | 0x5 | PC→设备 (Write) | 是 | ✅ `handle_feedback` | ✅ 编码+发送 |
| ACK | 0x6 | 设备→PC (Notify) | 永不 | ✅ `build_ack` | ✅ 解码+匹配 |
| SYNC_REQ | 0x7 | PC→设备 (Write) | 否 | ✅ `handle_sync_req` | ✅ 编码+发送 |
| SYNC_RESP | 0x8 | 设备→PC (Notify) | 否 | ✅ `handle_sync_req` 内 | ✅ 解码+匹配 |
| STATUS | 0x9 | 设备→PC (Notify) | 否 | ✅ `send_status` | ✅ 解码+分发 |
| CONFIG | 0xA | PC→设备 (Write) | 是 | ✅ `handle_config` | ✅ 编码+发送 |

**关键发现**：ACTION_EVENT (0x2) 在协议规范和 PC Bridge 编解码中已完整定义，但固件 **从不发送** ACTION_EVENT 帧。`handle_config` 对 `mode=ACTION_EVENTS(2)` 返回 `UNSUPPORTED`（`mb_proto.c:482-486`）。

### 1.4 GATT Service 与特征

| 名称 | UUID | 属性 | 长度 |
|------|------|------|------|
| Service | `7d2c1000-4b65-4d42-8c10-48b5c93a0100` | 自定义服务 | — |
| TX | `7d2c1001-4b65-4d42-8c10-48b5c93a0100` | Notify | 20 字节 |
| RX | `7d2c1002-4b65-4d42-8c10-48b5c93a0100` | Write with response | 20 字节 |
| INFO | `7d2c1003-4b65-4d42-8c10-48b5c93a0100` | Read | 20 字节 HELLO |

UUID 在固件中以 LSB-first 存储（`mb_ble.c:42-46`），PC 侧以标准字符串形式定义（`ble_common.py:3-6`）。已验证一致。

### 1.5 MTU 与传输规则

| 项目 | 值 |
|------|-----|
| MTU 基线 | 23（可用 20 字节 = ATT_MTU - 3） |
| 聚合 | 禁止，一次 Notify 恰好一帧 |
| 分片 | 禁止 |
| PC 角色 | Central / GATT Client |
| 设备角色 | Peripheral / GATT Server |
| 广播间隔 | 30 ms（48 × 0.625 ms） |
| 自动重广播 | 是 |

### 1.6 ACTION_EVENT 载荷布局（v1 现有定义）

```
偏移  大小  字段         类型   范围
0     4     round_id     u32    0..4294967295
4     2     play_epoch   u16    0..65535
6     2     event_id     u16    0..65535
8     1     action       u8     1..10
9     1     confidence   u8     0..100
10    2     reserved     —      必须为 0
```

Python struct 格式：`<IHHBB2x`（`protocol.py:234`）

### 1.7 action 枚举

| 值 | 名称 | 固件手势模型支持 |
|----|------|-----------------|
| 1 | UP | ✅ (class_id=1) |
| 2 | DOWN | ✅ (class_id=2) |
| 3 | LEFT | ✅ (class_id=3) |
| 4 | RIGHT | ✅ (class_id=4) |
| 5 | UP_LEFT | ❌ 模型不支持 |
| 6 | UP_RIGHT | ❌ 模型不支持 |
| 7 | DOWN_LEFT | ❌ 模型不支持 |
| 8 | DOWN_RIGHT | ❌ 模型不支持 |
| 9 | CIRCLE_CW | ❌ 模型不支持 |
| 10 | CIRCLE_CCW | ❌ 模型不支持 |

固件手势模型为 5 分类（NONE/UP/DOWN/LEFT/RIGHT），仅使用 action 值 1-4。

### 1.8 序号空间

- **全部上行帧共用一个 uint16 发送序号**（`mb_proto.c:73` `tx_seq`）
- HELLO 通过 INFO Read 发送，使用 seq=0，不占用通知流序号（`mb_proto.c:321`）
- 序号在取号时递增，受 `g_seq_lock` 互斥锁保护（`mb_proto.c:159-175`）
- PC 侧 `SequenceWindow`（`time_sync.py:75-110`）跟踪完整通知流，检测 gap/duplicate/old/reordered

### 1.9 设备身份

| 字段 | 来源 | 更新时机 |
|------|------|----------|
| device_id | BLE public address 前 6 字节 + 2 个 0 字节 | `mb_proto_on_ble_ready` 时一次性解析 |
| boot_id | NVDS flash 持久计数器 | 每次上电递增 |
| connection_gen | PC 维护 | 每次重连递增，不占帧字节 |

boot_id 写失败时退化为 `0x80000000 | rt_tick_get()`（`mb_proto.c:802`），仅本次上电内唯一。

### 1.10 时间语义

- `tick_ms`：uint32 毫秒，单调递增，上电起算
- IMU_SAMPLE：采样时刻（`main.c:267` 在 I2C 事务前取）
- ACTION_EVENT：事件发生时刻（设计要求，当前未实现）
- 64 位中间运算避免 `rt_tick_get() * 1000` 溢出（`mb_proto.c:120-130`）

### 1.11 去重缓存

- **固件**：64 槽（`MB_DEDUP_SLOTS=64`），key=req_seq，缓存完整 ACK 帧（`mb_proto.c:82-90`）
- **PC**：`SequenceWindow` 位图跟踪最近 64 个序号，区分 duplicate/old/reordered
- **PC op_cache**：`OrderedDict`，key=frame.seq，缓存最近 64 个 PLAYER_OP（`device_manager.py:54`）

### 1.12 ACK 方向

- v1 ACK 仅用于 **设备→PC**（设备确认 PC 下行命令）
- PC→设备 ACK 路径存在（`DeviceSession.reply`）但 **当前无固件上行消息需要 PC 确认**
- 固件将下行 ACK 归类为 `MB_PARSE_NOT_FOR_US` 静默丢弃（`mb_proto.c:464`）
- ACTION_EVENT 默认 **不设置 ACK_REQUIRED**（`protocol.py:251-254`，ACTION_EVENT 不在 `_RELIABLE_TYPES` 中）

### 1.13 协议审计结论

| 检查项 | 结果 |
|--------|------|
| 协议版本明确 | ✅ v1，冻结 2026-10-31 |
| 帧格式一致（文档/固件/PC） | ✅ 20 字节小端，黄金帧互验 |
| UUID 一致（固件/PC） | ✅ LSB-first 存储，文本形式一致 |
| 11 种消息类型完整定义 | ✅ 编解码双向覆盖 |
| ACTION_EVENT 协议字段已定义 | ✅ round_id/play_epoch/event_id/action/confidence |
| 固件发送 ACTION_EVENT | ❌ **无发送代码** |
| PC Bridge 接收 ACTION_EVENT | ✅ 解码+验证+分发已实现 |
| 模拟器支持 ACTION_EVENT | ❌ 模拟器也拒绝 mode=ACTION_EVENTS |
| 权威文档唯一 | ✅ protocol_v1.md，无第二份冲突 |

---

## 5.0-02 手表端事件生产者审计

### 2.1 手势识别管线

```
IMU 采样 (main.c:437)
    ↓
mb_gesture_rt_push_raw() (main.c:453)     ← 推送 mg/0.1dps 原始样本
    ↓
mb_gesture_rt_poll() (main.c:456)         ← 轮询推理结果 (class_id, confidence)
    ↓
mb_gesture_sm_update() (main.c:462)       ← 推送结果到状态机
    ↓
mb_gesture_sm_poll_event() (main.c:470)   ← 轮询动作事件
    ↓
rt_kprintf 日志输出 (main.c:475)          ← 仅日志，不发送 BLE
```

### 2.2 事件结构体

```c
// gesture_state_machine.h:48-54
typedef struct {
    int      direction;                    // 0=NONE, 1=UP, 2=DOWN, 3=LEFT, 4=RIGHT
    uint32_t event_timestamp_ms;           // 事件确认时刻的推理时间戳
    uint32_t source_window_timestamp_ms;   // 触发事件的推理窗口末尾样本时间戳
    float    confidence;                   // 0.0..1.0
    uint32_t sequence;                     // 单调递增，uint32 自然回绕
} mb_gesture_event_t;
```

- `event_timestamp_ms` 与 `source_window_timestamp_ms` 当前实现中相同
- `sequence` 在 push 前递增，push 失败（队列满）时序号仍前进 → 可通过间隙检测丢弃
- `direction` 范围 0-4，事件仅产生 direction 1-4（NONE 不产生事件）

### 2.3 事件队列

| 属性 | 值 |
|------|-----|
| 容量 | 8（`MB_GESTURE_SM_EVENT_QUEUE_SIZE`） |
| 结构 | 环形缓冲区（`event_queue[8]` + `event_head` + `event_count`） |
| 满策略 | 丢弃新事件，`queue_overflows++` |
| 消费 | `mb_gesture_sm_poll_event()` FIFO 出队 |
| reset | `sm_go_wait_neutral()` 清空队列；`mb_gesture_sm_reset()` 保留 `event_sequence` |

### 2.4 当前事件处理代码（main.c:468-478）

```c
mb_gesture_event_t sm_ev;
if (mb_gesture_sm_poll_event(&g_gesture_sm_ctx, &sm_ev))
{
    static const char *sm_dir_names[] = {"NONE", "UP", "DOWN", "LEFT", "RIGHT"};
    const char *dname = (sm_ev.direction >= 0 && sm_ev.direction <= 4)
                        ? sm_dir_names[sm_ev.direction] : "?";
    rt_kprintf("[GestureSM] EVENT: dir=%s seq=%u ts=%u conf=%.2f\n",
               dname, sm_ev.sequence,
               sm_ev.event_timestamp_ms, sm_ev.confidence);
}
```

**仅日志输出，无 BLE 发送。** 这是 Phase 5.1 的核心改造点。

### 2.5 事件生产者审计结论

| 检查项 | 结果 |
|--------|------|
| 事件结构体完整 | ✅ direction/timestamp/confidence/sequence |
| 事件队列可靠 | ✅ 环形 FIFO，满时丢新并计数 |
| 事件序号单调 | ✅ push 前递增，间隙可检测 |
| 事件连接到 BLE | ❌ **仅日志，不发送 ACTION_EVENT** |
| stream/mode 门控 | ❌ **无论 stream/mode 状态都产生事件** |
| round_id/play_epoch 来源 | ❌ **事件中无游戏上下文** |

---

## 5.0-03 PC Bridge 接收端审计

### 3.1 接收管线

```
BLE Notify 回调
    ↓
DeviceSession._notified() (device_session.py:154)
    ├── decode_frame(data)              ← 帧解码
    ├── decode_payload(type, payload)   ← 载荷解码
    ├── SequenceWindow.observe(seq)     ← 序号跟踪
    └── 路由到队列
        ├── ImuSample/ActionEvent → data queue (128)
        └── 其他 → control queue (32)
    ↓
DeviceManager._pump() (device_manager.py:437)
    ├── 验证（controller_enabled/ready/state_applied/stream/clock/sequence）
    ├── 时间验证（age in [-50, 500] ms）
    ├── 上下文验证（round_id/play_epoch 匹配）
    └── emit("action.event", data)      ← 发布到 Unity
```

### 3.2 ACTION_EVENT 接收路径（device_manager.py:470-476）

```python
elif isinstance(message, ActionEvent) and r.config.mode == DataMode.ACTION_EVENTS:
    if (message.round_id, message.play_epoch) != (r.target.round_id, r.target.play_epoch):
        r.rejected_samples += 1
        continue
    data.update(round_id=message.round_id, play_epoch=message.play_epoch,
                event_id=message.event_id, action=message.action.name, confidence=message.confidence)
    name = "action.event"
```

**PC Bridge 已完整支持 ACTION_EVENT 接收**，但需要 `config.mode == DataMode.ACTION_EVENTS`。当前设备配置为 `RAW_IMU`，此路径不激活。

### 3.3 PC 侧手势识别（替代路径）

PC Bridge 还有一条 **PC 端手势识别** 路径（`device_manager.py:494-563`）：

```
IMU_SAMPLE → _feed_gesture() → GestureLink 子进程 → on_event 回调 → emit("action.event")
```

- `GestureLink`（`gesture_link.py`）启动 C++ 手势服务子进程
- 输入：`device_id sequence timestamp_ms ax ay az gx gy gz`
- 输出：`event <label> <start_ms> <end_ms> <peak_ms> <confidence>`
- 标签映射：Up→UP, Down→DOWN, Left→LEFT, Right→RIGHT

**两条路径互斥**：
- 路径 A（设备端）：`mode=ACTION_EVENTS` + 固件发送 ACTION_EVENT 帧
- 路径 B（PC 端）：`mode=RAW_IMU` + `gesture_service` 配置 + IMU_SAMPLE 转发

Phase 5.1 实现路径 A，路径 B 保持不变（可配置切换）。

### 3.4 验证条件汇总（_pump 中的门控）

| 条件 | 代码位置 | 含义 |
|------|----------|------|
| controller_enabled | :455 | Unity 已 attach 并提交快照 |
| r.ready | :455 | 设备完成配置+同步+状态确认 |
| r.state_applied | :455 | SET_STATE 已确认 |
| r.target.stream | :455 | 当前状态允许数据流 |
| r.clock.valid() | :455 | 时间同步有效 |
| sequence_status | :456 | 非 duplicate/old/reordered |
| pc_ms >= valid_after_ms | :461 | 不早于状态生效时刻 |
| age in [-50, 500] ms | :461 | 时效窗口 |
| mode == ACTION_EVENTS | :470 | 配置为动作事件模式 |
| round_id/play_epoch 匹配 | :471 | 游戏上下文一致 |

### 3.5 队列管理

| 队列 | 容量 | 满策略 | 用途 |
|------|------|--------|------|
| data queue | 128 | 丢最旧，`dropped_frames++` | IMU/ActionEvent |
| control queue | 32 | **关闭连接** | Status/Ack/SyncResp/PlayerOp |
| command queue | 配置 | BUSY 错误 | PC→设备命令 |

### 3.6 多设备管理

- `DeviceManager.devices`：dict，key=device_id（16 位十六进制字符串）
- 每设备独立：session, clock, sequence window, op_cache, gesture link, latencies
- `connection_gen`：每设备独立递增，重连时 +1
- `boot_id` 变化 → `ConnectionLost("boot_id changed")`（`device_manager.py:451`）
- 最大设备数：`config.max_players`

### 3.7 PC Bridge 接收端审计结论

| 检查项 | 结果 |
|--------|------|
| ACTION_EVENT 解码 | ✅ protocol.py 完整实现 |
| ACTION_EVENT 分发 | ✅ _pump 已实现 |
| ACTION_EVENT 验证 | ✅ 10 项门控 |
| 多设备支持 | ✅ 独立 session/clock/sequence |
| 时间同步 | ✅ 四时间戳 + 时效窗口 |
| 序号跟踪 | ✅ SequenceWindow |
| 模拟器支持 | ❌ 模拟器不产生 ACTION_EVENT |

---

## 5.0-04 ACTION_EVENT 协议设计

### 4.1 设计决策：复用 v1 ACTION_EVENT 载荷

**结论：不修改协议，直接复用 v1 ACTION_EVENT 载荷格式。**

**理由**：
1. v1 ACTION_EVENT 载荷已包含所有必需字段（round_id, play_epoch, event_id, action, confidence）
2. PC Bridge 编解码已完整实现并测试
3. PC Bridge device_manager 已实现接收+验证+分发
4. 修改载荷布局会破坏 v1 兼容性，需协议版本升级
5. 固件仅需添加发送代码，不改协议

### 4.2 字段映射（固件手势事件 → 协议 ACTION_EVENT）

| 协议字段 | 偏移 | 类型 | 来源 | 映射规则 |
|----------|------|------|------|----------|
| round_id | 0 | u32 | `mb_proto g_ctx.round_id` | 直接，由 SET_STATE 设置 |
| play_epoch | 4 | u16 | `mb_proto g_ctx.play_epoch` | 直接，由 SET_STATE 设置 |
| event_id | 6 | u16 | `gesture_event.sequence` | 截断 `& 0xFFFF` |
| action | 8 | u8 | `gesture_event.direction` | 直接（1=UP, 2=DOWN, 3=LEFT, 4=RIGHT） |
| confidence | 9 | u8 | `gesture_event.confidence` | `round(conf * 100)`，clamp [0, 100] |
| reserved | 10-11 | 2B | — | 必须为 0 |
| tick_ms (帧头) | 4 | u32 | `gesture_event.event_timestamp_ms` | 直接 |

### 4.3 event_id 截断分析

- `gesture_event.sequence`：uint32，单调递增，自然回绕
- 协议 `event_id`：uint16
- 截断：`event_id = sequence & 0xFFFF`
- **回绕周期**：默认配置下最小事件间隔 650ms，65536 × 0.65s ≈ 42589s ≈ 11.8 小时
- **PC 侧无需展开**：event_id 仅用于应用层语义去重，不用于序号窗口（序号窗口用帧头 seq）
- **回绕安全**：PC 侧通过帧头 seq 检测丢失，event_id 回绕不影响序号窗口

### 4.4 source_window_timestamp_ms 处理

- 手势事件中有 `source_window_timestamp_ms`，但 v1 ACTION_EVENT 载荷无对应字段
- **决策：不放入协议**。理由：
  1. 仅 2 字节预留空间，不足以存 uint32 时间戳
  2. 当前实现中 `event_timestamp_ms == source_window_timestamp_ms`
  3. 该字段为诊断用途，不影响游戏逻辑
  4. 如未来需要，定义 v2 协议扩展

### 4.5 字节序与编码

- 小端序，与 v1 所有消息一致
- 固件编码函数：`put16`/`put32`（`mb_proto.c:108-112`），已有小端实现
- Python 解码：`struct.Struct("<IHHBB2x")`（`protocol.py:234`），已验证

### 4.6 兼容性

| 组件 | 需要修改 | 说明 |
|------|----------|------|
| BLE 协议规范 | 否 | v1 ACTION_EVENT 已定义 |
| PC Bridge protocol.py | 否 | 编解码已实现 |
| PC Bridge device_manager.py | 否 | 接收+分发已实现 |
| 固件 mb_proto.c | **是** | 添加 ACTION_EVENT 发送函数 |
| 固件 main.c | **是** | 连接手势事件到 ACTION_EVENT 发送 |
| 固件 handle_config | **是** | 接受 mode=ACTION_EVENTS |
| 模拟器 simulator.py | 可选 | 可添加 ACTION_EVENT 模拟以支持测试 |

### 4.7 黄金帧

v1 ACTION_EVENT 测试向量（`pc-bridge/tests/test_protocol.py:19-20`）：

```python
ActionEvent(0x01020304, 0x0506, 0x0708, Action.LEFT, 92)
→ 载荷字节: "0403020106050807035c0000"
```

分解：
```
04 03 02 01  ← round_id=0x01020304 小端
06 05        ← play_epoch=0x0506 小端
08 07        ← event_id=0x0708 小端
03           ← action=3 (LEFT)
5c           ← confidence=92
00 00        ← reserved
```

---

## 5.0-05 事件可靠性设计

### 5.1 事件去重

| 层次 | 机制 | 说明 |
|------|------|------|
| BLE 帧层 | 帧头 seq (uint16) | PC SequenceWindow 跟踪所有上行帧，duplicate/old/reordered 被拒 |
| 应用层 | event_id (uint16) | PC 可通过 event_id 间隙检测事件丢失（队列满或 BLE busy） |
| 固件层 | gesture_event.sequence (uint32) | 单调递增，push 前递增，丢帧时序号有间隙 |

**PC 侧去重**：帧头 seq 已由 SequenceWindow 处理，无需额外应用层去重。event_id 间隙仅用于诊断。

### 5.2 丢失检测

```
固件事件丢失路径：
  队列满 → queue_overflows++，event_sequence 仍递增 → event_id 间隙
  BLE busy → cnt_busy++，帧未发送 → 帧头 seq 无间隙（取号在发送前）

PC 侧检测：
  帧头 seq 间隙 → SequenceWindow.missing += delta - 1 → emit("data.gap")
  event_id 间隙 → 应用层可检测（当前未实现自动报告）
```

**关键**：BLE busy 时帧头 seq 已递增但帧未发送，PC 会检测到 seq 间隙。这是正确行为——PC 知道有东西丢了。

### 5.3 ACK 策略

| 消息 | ACK_REQUIRED | 理由 |
|------|---------------|------|
| ACTION_EVENT | **否** | 事件时效性强，重传产生过期事件；与 IMU_SAMPLE 一致 |
| IMU_SAMPLE | 否 | 同上 |
| STATUS | 否 | 每秒自动重发 |
| PLAYER_OP | 是 | 玩家操作必须确认 |

**设计决策**：ACTION_EVENT 不设 ACK_REQUIRED，与 v1 默认一致。丢失由 seq 间隙检测，不重传。

### 5.4 过期事件策略

PC 侧时效窗口（`device_manager.py:461`）：

```python
age = received.received_pc_ms - pc_ms
if pc_ms < r.valid_after_ms or age < -50 or age > 500:
    r.rejected_samples += 1
    continue
```

- `age > 500ms`：事件从设备到 PC 超过 500ms，过期拒绝
- `age < -50ms`：事件时间在未来超过 50ms（时钟误差容忍），拒绝
- `pc_ms < valid_after_ms`：事件早于当前游戏状态生效时刻，拒绝

**固件侧无需额外过期处理**：手势状态机的 cooldown 机制已保证事件不会过密。

### 5.5 队列满策略评估

| 队列 | 容量 | 满策略 | 评估 |
|------|------|--------|------|
| 固件手势 SM 队列 | 8 | 丢新事件 | ✅ 合理：默认 650ms 间隔 × 8 = 5.2s 缓冲 |
| 固件 BLE tx | — | 返回 BUSY | ⚠️ 需处理：事件已从 SM 队列出队，BUSY 则丢失 |
| PC data queue | 128 | 丢最旧 | ✅ 合理：IMU 50/s × 2.56s 缓冲 |

**Phase 5.1 关键设计**：ACTION_EVENT 发送失败（BLE BUSY）时，**不弹出事件**，保留在 SM 队列中下次重试。或发送成功后才弹出。这需要修改 `mb_gesture_sm_poll_event` 的调用时机。

**推荐方案**：先 poll 事件到临时变量，发送成功后才确认消费。如果 BLE busy，事件留在队列中，下一周期重试。队列满时旧事件被新事件挤掉（已有机制）。

---

## 5.0-06 多设备和并发设计

### 6.1 多设备事件区分

- 每设备独立 `mb_gesture_sm_ctx_t`（固件当前单设备，但结构体独立）
- 每设备独立 `event_sequence`（uint32，从 0 开始）
- PC 通过 `device_id`（HELLO 中的 8 字节）区分设备
- `connection_gen` 跟踪重连，`boot_id` 跟踪重启

### 6.2 设备重启与 event_sequence

**问题**：设备重启后 `event_sequence` 从 0 开始，PC 无法区分重启与回绕。

**v1 现有机制**：
- `boot_id` 在 HELLO 中上报，重启时递增
- PC 检测 `boot_id` 变化 → `ConnectionLost("boot_id changed")` → 重建所有历史
- 重连后重新握手、配置、同步、设置状态

**结论**：`boot_id` 已解决重启识别问题。`event_sequence` 从 0 开始不影响正确性，因为 PC 在 `boot_id` 变化时已清空历史。**Phase 5.1 无需额外 session ID**。

### 6.3 固件线程模型

```
线程名        优先级  栈    职责
main()        —      —     IMU 采样、手势 RT、手势 SM、事件 poll
mbproto       10     2048  RX 处理、STATUS/ACK/SYNC_RESP 发送
mb_ble        12     2048  GATT 服务注册、广播
BLE 协议栈    SDK    SDK   GATT 回调（set_cbk/get_cbk/disconnect）
```

### 6.4 共享状态访问分析

| 状态 | 访问者 | 当前保护 | Phase 5.1 新访问 | 风险 |
|------|--------|----------|-----------------|------|
| `g_gesture_sm_ctx` | main() | 无（单线程） | main() 读事件 | ✅ 无风险 |
| `g_ctx.tx_seq` | main()(send_imu) + mbproto worker | `g_seq_lock` | main()(send_action) | ✅ 已保护 |
| `g_ctx.round_id` | mbproto worker (SET_STATE) | 无 | main() 读 | ⚠️ **需保护** |
| `g_ctx.play_epoch` | mbproto worker (SET_STATE) | 无 | main() 读 | ⚠️ **需保护** |
| `g_ctx.state/stream` | mbproto worker | 无 | main() 读（门控） | ⚠️ **需保护** |
| `g_mb_ble` | BLE 回调 + mb_ble_send | `g_tx_lock`(部分) | main()(send_action) | ✅ 已保护 |

### 6.5 临界区设计

**问题**：main() 读取 `g_ctx.round_id`/`play_epoch` 时，mbproto worker 可能正在执行 SET_STATE 更新这些字段。

**方案 A（最小改动）**：添加 `mb_proto_get_game_context(round_id*, play_epoch*, state*, stream*)` API，内部加 `g_seq_lock`。

**方案 B（独立锁）**：新增 `g_ctx_lock` 互斥锁，保护 round_id/play_epoch/state/stream 的读写。

**推荐方案 A**：
- 复用已有 `g_seq_lock`，无新锁开销
- `g_seq_lock` 持锁时间短（50ms 超时）
- API 清晰，不暴露内部字段

```c
// Phase 5.1 新增 API（设计，不实现）
void mb_proto_get_game_context(uint32_t *round_id, uint16_t *play_epoch,
                                uint8_t *state, uint8_t *stream);
// 实现内部加 g_seq_lock，读取 g_ctx 对应字段
```

### 6.6 ACTION_EVENT 发送线程安全

```
main() 线程:
  1. mb_gesture_sm_poll_event() → 获得事件（单线程，安全）
  2. mb_proto_get_game_context() → 获得游戏上下文（加 g_seq_lock，安全）
  3. mb_proto_send_action_event() → 编码+发送（加 g_seq_lock，安全）
```

`mb_proto_send_action_event` 内部：
- 加 `g_seq_lock`（与 `send_status`/`send_ack`/`send_imu` 互斥）
- 读取 `g_ctx.tx_seq++`
- 调用 `mb_ble_send`（内部加 `g_tx_lock`）
- 释放 `g_seq_lock`

锁序：`g_seq_lock` → `g_tx_lock`，单向，无死锁风险。

### 6.7 PC 侧并发

- asyncio 单线程事件循环，无真并行
- `DeviceSession._command_lock`：串行化每设备的命令
- `DeviceManager._connect_lock`：串行化连接建立
- **Phase 5.1 无需 PC 侧并发修改**

---

## 5.0-07 PC 模拟测试设计

### 7.1 测试架构

```
C99 编码器 (固件测试)           Python 解码器 (PC Bridge)
    encode ACTION_EVENT    ←→    decode ACTION_EVENT
           ↓                          ↓
    字节向量对比 (黄金帧互验)
           ↑                          ↑
    decode ACTION_EVENT    ←→    encode ACTION_EVENT
```

### 7.2 测试场景（14 项）

| # | 场景 | C99 侧 | Python 侧 | 验证 |
|---|------|--------|-----------|------|
| 1 | 黄金帧 roundtrip | 编码 ActionEvent(0x01020304, 0x0506, 0x0708, LEFT, 92) | 解码同一字节 | 字节一致 |
| 2 | 方向 UP | action=1 | decode → Action.UP | 值一致 |
| 3 | 方向 DOWN | action=2 | decode → Action.DOWN | 值一致 |
| 4 | 方向 LEFT | action=3 | decode → Action.LEFT | 值一致 |
| 5 | 方向 RIGHT | action=4 | decode → Action.RIGHT | 值一致 |
| 6 | confidence 边界 0 | conf=0 | decode → 0 | 值一致 |
| 7 | confidence 边界 100 | conf=100 | decode → 100 | 值一致 |
| 8 | event_id 回绕 | seq=0xFFFF → event_id=0xFFFF | decode → 65535 | 值一致 |
| 9 | 预留字节非 0 | payload[10]=1 | decode → ProtocolError | 拒绝 |
| 10 | 非法 action=0 | action=0 | decode → ProtocolError | 拒绝 |
| 11 | 非法 action=11 | action=11 | decode → ProtocolError | 拒绝 |
| 12 | 非法 confidence=101 | conf=101 | encode → ProtocolError | 拒绝 |
| 13 | 帧长 19 字节 | len=19 | decode_frame → ProtocolError | 拒绝 |
| 14 | 版本=2 | ver_type=0x22 | decode_frame → ProtocolError | 拒绝 |

### 7.3 实施计划

**C99 测试**（固件侧）：
- 新建 `tests/pc_gesture/test_action_event_codec.c`
- 实现 `encode_action_event()` 参照 `mb_proto.c` 的 `pack`/`put16`/`put32`
- 与 `test_protocol.py:19-20` 的黄金帧字节向量逐字节对比
- 构建脚本 `build_and_run_action_event.sh`

**Python 测试**（PC 侧）：
- `pc-bridge/tests/test_protocol.py` 已覆盖场景 1, 9-12, 13-14
- 需补充场景 2-8（各方向 + 边界值）的显式断言

**跨语言验证**：
- C99 编码的字节与 Python `encode_payload(ActionEvent(...))` 的字节逐字节对比
- C99 解码 Python 编码的字节，验证字段一致

### 7.4 模拟器扩展建议

当前 `simulator.py` 的 `VirtualWatch` 不产生 ACTION_EVENT。Phase 5.1 可选扩展：
- 添加 `VirtualWatch.emit_action()` 方法
- 在 `_produce()` 中按 mode=ACTION_EVENTS 产生模拟事件
- 支持端到端测试（模拟器 → DeviceSession → DeviceManager → action.event 发布）

---

## Phase 5.1 实施任务书

### 目标

将固件手势状态机产生的动作事件通过 BLE ACTION_EVENT 帧发送到 PC Bridge，实现端到端的手势识别链路。

### 范围

- 修改 `mb_proto.c`/`.h`：添加 ACTION_EVENT 发送 API + 接受 mode=ACTION_EVENTS
- 修改 `main.c`：连接手势事件到 ACTION_EVENT 发送
- 新增测试：ACTION_EVENT 编解码测试
- **不修改**：协议规范、PC Bridge 代码、手势模型、状态机逻辑

### 任务列表

#### 5.1-01：mb_proto 添加 ACTION_EVENT 发送 API

**文件**：`firmware/sf32lb52/src/mb_proto.h` + `mb_proto.c`

**新增 API**：
```c
// mb_proto.h
int mb_proto_send_action_event(uint32_t event_timestamp_ms,
                               uint16_t event_id,
                               uint8_t action,
                               uint8_t confidence);
// 返回 MB_BLE_OK / MB_BLE_ERR_STATE / MB_BLE_ERR_BUSY / MB_BLE_ERR_PARAM

void mb_proto_get_game_context(uint32_t *round_id, uint16_t *play_epoch,
                                uint8_t *state, uint8_t *stream);
```

**实现要点**：
- `mb_proto_send_action_event`：
  - 检查 `mb_ble_subscribed()` 和 `g_ctx.mode == MB_MODE_ACTION_EVENTS`
  - 加 `g_seq_lock`
  - `pack(f, MB_T_ACTION_EVENT, 0, g_ctx.tx_seq++, event_timestamp_ms)`
  - 填入 `round_id`/`play_epoch`/`event_id`/`action`/`confidence`
  - 调用 `tx(f)`
  - 释放 `g_seq_lock`
- `mb_proto_get_game_context`：
  - 加 `g_seq_lock`（或独立锁）
  - 读取 `g_ctx.round_id`/`play_epoch`/`state`/`stream`
  - 释放锁

**验证**：
- `mb_proto_selftest` 添加 ACTION_EVENT 编码断言
- 与 `test_protocol.py` 黄金帧字节对比

#### 5.1-02：handle_config 接受 mode=ACTION_EVENTS

**文件**：`firmware/sf32lb52/src/mb_proto.c`

**修改**：`handle_config` 中移除 `mode == MB_MODE_ACTION_EVENTS → UNSUPPORTED` 的判断。

**注意**：
- `mb_proto_streaming()` 需更新：`stream=1 && mode==RAW_IMU` 才发 IMU
- 新增 `mb_proto_action_streaming()`：`stream=1 && mode==ACTION_EVENTS` 才发事件
- 或复用 `mb_proto_streaming()` 并在 main.c 中按 mode 分支

#### 5.1-03：main.c 连接手势事件到 BLE 发送

**文件**：`firmware/sf32lb52/src/main.c`

**修改**：在 `mb_gesture_sm_poll_event` 成功后，替换日志输出为 BLE 发送：

```c
mb_gesture_event_t sm_ev;
if (mb_gesture_sm_poll_event(&g_gesture_sm_ctx, &sm_ev))
{
    if (sm_ev.direction >= 1 && sm_ev.direction <= 4)
    {
        uint8_t action = (uint8_t)sm_ev.direction;
        uint8_t conf = (uint8_t)(sm_ev.confidence * 100.0f + 0.5f);
        if (conf > 100) conf = 100;
        uint16_t event_id = (uint16_t)(sm_ev.sequence & 0xFFFF);

        int r = mb_proto_send_action_event(sm_ev.event_timestamp_ms,
                                            event_id, action, conf);
        if (r != MB_BLE_OK)
            rt_kprintf("[GestureSM] ACTION send fail: r=%d dir=%u\n", r, action);
    }
}
```

**门控**：仅在 `mb_proto_action_streaming()` 时发送，否则仅日志。

#### 5.1-04：ACTION_EVENT 编解码测试

**文件**：`firmware/sf32lb52/tests/pc_gesture/test_action_event_codec.c`（新建）

**内容**：
- 14 项场景的 C99 侧实现
- 与 Python 黄金帧字节向量对比
- 构建+运行脚本

#### 5.1-05：模拟器扩展（可选）

**文件**：`pc-bridge/bridge/simulator.py`

**内容**：
- `VirtualWatch` 添加 ACTION_EVENT 模拟发送
- `_produce()` 中按 mode=ACTION_EVENTS 产生模拟事件
- 端到端测试：模拟器 → DeviceSession → action.event 发布

### 验证标准

| 检查项 | 标准 |
|--------|------|
| 现有 545 项测试 | 全部 PASS，无回归 |
| 新增 ACTION_EVENT 编解码测试 | 14 项全部 PASS |
| mb_proto_selftest | 包含 ACTION_EVENT 编码断言，PASS |
| 资源测量 | ACTION_EVENT 发送函数代码量 < 100 字节 text |
| 协议兼容 | PC Bridge test_protocol.py 全部 PASS，无修改 |

### 不做

- 不修改协议规范（`protocol_v1.md`）
- 不修改 PC Bridge 代码（`protocol.py`/`device_manager.py`/`device_session.py`）
- 不修改手势模型/特征/状态机逻辑
- 不实现 ACTION_EVENT ACK/重传
- 不实现 source_window_timestamp_ms 协议字段

---

## 审计结论与限制

### 审计结论

| 任务 | 结论 |
|------|------|
| 5.0-01 BLE 协议审计 | ✅ v1 协议完整，ACTION_EVENT 已定义，固件未发送 |
| 5.0-02 事件生产者审计 | ✅ 手势事件完整，仅缺 BLE 发送连接 |
| 5.0-03 PC Bridge 接收端审计 | ✅ ACTION_EVENT 接收路径已完整实现 |
| 5.0-04 协议设计 | ✅ 复用 v1 ACTION_EVENT，无需协议修改 |
| 5.0-05 可靠性设计 | ✅ 帧头 seq 去重 + 时效窗口 + 无 ACK（与 IMU 一致） |
| 5.0-06 多设备并发 | ✅ boot_id 解决重启识别，g_seq_lock 解决并发读 |
| 5.0-07 测试设计 | ✅ 14 项场景，C99+Python 跨语言验证 |

### 关键发现

1. **协议已就绪**：v1 ACTION_EVENT 在规范、PC 编解码、PC 分发中已完整实现
2. **固件是缺口**：仅需在固件添加 ACTION_EVENT 发送代码 + 接受 mode=ACTION_EVENTS
3. **无协议变更**：Phase 5.1 不修改任何协议文件或 PC Bridge 代码
4. **并发可解决**：复用 g_seq_lock 保护游戏上下文读取，无新锁
5. **可靠性充分**：帧头 seq 去重 + PC 时效窗口 + 固件队列满计数

### 限制

| 限制 | 说明 | 影响 |
|------|------|------|
| 真机 BLE 吞吐量未验证 | 队列容量 8 基于理论分析 | 需真机测试确认 |
| event_id uint16 截断 | 11.8 小时回绕 | 单局足够，跨局由 round_id 区分 |
| source_window_timestamp_ms 未传 | v1 协议无对应字段 | 仅诊断影响，不影响游戏逻辑 |
| 模拟器不支持 ACTION_EVENT | simulator.py 不产生事件 | Phase 5.1 可选扩展 |
| SDK 不可用 | 本机无法编译固件 | 代码修改需真机验证 |
| BLE busy 时事件保留策略 | 需在 5.1-03 中实现 | 发送成功后才消费事件 |

### Phase 5.1 就绪条件

- ✅ 协议设计完成
- ✅ 字段映射明确
- ✅ 并发方案确定
- ✅ 测试方案制定
- ✅ 任务分解完成
- ⬜ 人工审核本报告
- ⬜ 执行 Phase 5.1

---

*报告生成时间：2026-11-20*
*分支：feat/watch-ml-gesture4*
*HEAD：3a385d0*
