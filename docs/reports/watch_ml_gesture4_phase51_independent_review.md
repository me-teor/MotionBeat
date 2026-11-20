# Phase 5.1-R 独立验收报告：BLE ACTION_EVENT 发送链路

| 项目 | 值 |
|------|-----|
| 验收日期 | 2026-11-20 |
| 分支 | `feat/watch-ml-gesture4` |
| HEAD SHA | `3a385d0133e427a175a9dde46868485c551fa66e` |
| 验收性质 | 严格只读，不修改生产代码、测试代码、PC Bridge |
| 最终结论 | **PASS_WITH_LIMITATIONS** |

---

## 1. Git 保护情况

| 检查项 | 结果 |
|--------|------|
| 当前分支 | `feat/watch-ml-gesture4` ✅ |
| 非 main/master | ✅ |
| HEAD SHA | `3a385d0` ✅ |
| 未执行 commit/push/merge | ✅ |
| 未修改生产代码 | ✅ |
| 未修改测试代码 | ✅ |

Git 工作区状态（只读确认）：
- 已修改（M）：`.gitignore`、`main.c`、`mb_proto.c`、`mb_proto.h`
- 未跟踪（??）：`gesture_*.c/h`、`tests/`、`docs/reports/`

---

## 2. BLE 协议一致性

### 2.1 逐字段对比（C 端 mb_proto.c vs Python 端 protocol.py）

| 检查项 | C 端 (mb_proto.c/h) | Python 端 (protocol.py) | 一致 |
|--------|---------------------|------------------------|------|
| 消息类型编号 | `MB_T_ACTION_EVENT = 0x2` (h:22) | `MessageType.ACTION_EVENT = 0x2` (py:30) | ✅ |
| 帧总长度 | `MB_PROTO_FRAME_LEN = 20` (h:14) | `FRAME_SIZE = 20` (py:15) | ✅ |
| 头长度 | `MB_PROTO_HDR_LEN = 8` (h:15) | `_FRAME = struct.Struct("<BBHI12s")` 头 8B | ✅ |
| 载荷长度 | `MB_PROTO_PAYLOAD_LEN = 12` (h:16) | `PAYLOAD_SIZE = 12` (py:16) | ✅ |
| 版本 | `MB_PROTO_VERSION = 1` (h:17), 高 4 位 | `PROTOCOL_VERSION = 1` (py:14) | ✅ |
| 字节序 | `put16/put32` 小端 (c:110-114) | `struct.Struct("<...")` 小端 (py:234) | ✅ |
| round_id | `put32(f+8, g_ctx.round_id)` (c:319) u32 LE offset 0 | `<I` u32 LE offset 0 (py:234) | ✅ |
| play_epoch | `put16(f+12, g_ctx.play_epoch)` (c:320) u16 LE offset 4 | `<H` u16 LE offset 4 (py:234) | ✅ |
| event_id | `put16(f+14, event_id)` (c:321) u16 LE offset 6 | `<H` u16 LE offset 6 (py:234) | ✅ |
| action | `f[16] = action` (c:322) u8 offset 8 | `B` u8 offset 8 (py:234) | ✅ |
| confidence | `f[17] = confidence` (c:323) u8 offset 9 | `B` u8 offset 9 (py:234) | ✅ |
| 预留字节 | `pack` 清零 f[18..19] (c:142) | `2x` padding (py:234), decode 检查零 (py:354) | ✅ |
| 帧头 seq | `put16(f+2, g_ctx.tx_seq++)` (c:318) | `H` u16 offset 2 (py:20) | ✅ |
| 帧头 tick_ms | `put32(f+4, event_timestamp_ms)` (c:318) | `I` u32 offset 4 (py:20) | ✅ |
| flags | `0` (c:318) | `FrameFlags.NONE = 0` | ✅ |
| CRC/校验 | 无 (协议无 CRC) | 无 | ✅ |

### 2.2 GATT Characteristic

| 检查项 | C 端 (mb_ble.c) | 规范 (protocol_v1.md) | 一致 |
|--------|-----------------|---------------------|------|
| Service UUID | `7d2c1000-...` (c:43) | `7d2c1000-...` (md:13) | ✅ |
| TX (Notify) | `7d2c1001-...` (c:44), NOTIFY_ENABLE (c:77) | `7d2c1001-...` Notify (md:14) | ✅ |
| RX (Write) | `7d2c1002-...` (c:45), WRITE_REQ (c:87) | `7d2c1002-...` Write (md:15) | ✅ |
| INFO (Read) | `7d2c1003-...` (c:46), READ_ENABLE (c:93) | `7d2c1003-...` Read (md:16) | ✅ |
| 每帧 20 字节 | `MB_BLE_FRAME_LEN = 20` (c:18) | 固定 20 字节 (md:22) | ✅ |

### 2.3 黄金帧逐字节交叉验证

**C 端 selftest** (mb_proto.c:966-983):
```
ActionEvent(round_id=0x01020304, play_epoch=0x0506, event_id=0x0708, action=LEFT=3, confidence=92)
→ 载荷: 04 03 02 01 06 05 08 07 03 5c 00 00
```

**Python 端 test_protocol.py:19-20**:
```
ActionEvent(0x01020304, 0x0506, 0x0708, Action.LEFT, 92)
→ "0403020106050807035c0000"
```

**逐字节一致** ✅

### 2.4 边界值检查

| 检查项 | C 端行为 | Python 端行为 | 一致 |
|--------|----------|--------------|------|
| action 范围 | 拒绝 action<1 或 action>4 (c:295) | Action enum 1-10 (py:46-56) | ⚠️ 设计差异（固件四方向，协议预留扩展） |
| confidence 范围 | clamp 到 100 (c:300-301) | 拒绝 >100 (py:318) | ⚠️ clamp vs reject（见 P2-1） |
| confidence 下限 | 不检查 <0（uint8 不可能为负） | 拒绝 <0 (py:318) | ✅ |
| 预留字节 | pack 清零 (c:142) | decode 检查零 (py:354) | ✅ |
| flags | 固定 0 (c:318) | 检查 reserved bits (py:391) | ✅ |
| 版本 | 固定 1 (c:138) | 拒绝 ≠1 (py:388) | ✅ |

**协议一致性结论**：**通过**。编码逐字节一致，黄金帧匹配。action 范围差异是设计决策（固件四方向模型，协议预留八方向扩展），confidence clamp vs reject 是 P2 级差异。

---

## 3. ACTION_EVENT 编码审计

### 3.1 编码实现 (mb_proto.c:288-335)

| 步骤 | 代码位置 | 审计结果 |
|------|----------|----------|
| action 参数校验 | c:295-299 拒绝 <1 或 >4 | ✅ |
| confidence 钳位 | c:300-301 clamp 到 100 | ✅（但与 Python reject 策略不同，P2-1） |
| 流控检查 | c:303-307 action_streaming() | ✅ |
| seq 锁获取 | c:311-315 seq_begin() | ✅ |
| 帧头编码 | c:318 pack() | ✅ |
| round_id 写入 | c:319 put32(f+8, ...) | ✅ |
| play_epoch 写入 | c:320 put16(f+12, ...) | ✅ |
| event_id 写入 | c:321 put16(f+14, ...) | ✅ |
| action 写入 | c:322 f[16] = action | ✅ |
| confidence 写入 | c:323 f[17] = confidence | ✅ |
| 预留字节 | c:324 注释"pack 已清零" | ✅ |
| BLE 发送 | c:326 tx(f) | ✅ |
| 发送成功 | c:327-330 cnt_action_ok++, seq_end() | ✅ |
| 发送失败 | c:332-334 cnt_action_fail++, seq_end() | ✅ |

### 3.2 selftest 断言 (mb_proto.c:966-983)

| 断言 | 验证内容 | 结果 |
|------|----------|------|
| ACTION_EVENT encode | 载荷与黄金帧逐字节一致 | ✅ |
| ACTION_EVENT type | 低 4 位 = 0x2 | ✅ |
| ACTION_EVENT flags | flags = 0 | ✅ |
| ACTION_EVENT uplink-only | parse_down 返回 NOT_FOR_US | ✅ |

**编码审计结论**：**通过**。编码实现与协议规范完全一致，selftest 覆盖黄金帧验证。

---

## 4. 事件队列消费安全

### 4.1 peek/consume API (gesture_state_machine.c:243-258)

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| peek 不删除 | c:247-248 只读 event_queue[event_head]，不改 event_count | ✅ |
| consume 删除队首 | c:256-257 event_head 前移，event_count-- | ✅ |
| 空队列保护 | peek c:247, consume c:255 检查 event_count==0 | ✅ |
| NULL 安全 | peek c:246, consume c:254 检查 ctx==0 | ✅ |
| FIFO 顺序 | peek/consume 均操作 event_head | ✅ |

### 4.2 main.c 消费循环 (main.c:468-508)

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| peek → send → consume 模式 | c:475 peek, c:491 send, c:495 consume | ✅ |
| 发送成功 → consume | c:494-495 r==MB_BLE_OK → consume | ✅ |
| 发送失败 → break 保留 | c:496-497 else → break | ✅ |
| 非法方向 → consume 丢弃 | c:478-481 direction<1 或 >4 → consume + continue | ✅ |
| 非 ACTION_EVENTS → consume + 日志 | c:499-507 else 分支 | ✅ |
| 批量上界 | c:472 ev_max = get_queue_count() | ✅ 防止无限循环 |
| 新入队不在本轮处理 | ev_max 在循环前取快照 | ✅ |

### 4.3 重复消费风险

| 场景 | 行为 | 风险 |
|------|------|------|
| peek 两次不 consume | 读同一事件，不删除 | 无风险 |
| consume 两次 | 第一次删除，第二次 event_count==0 返回 0 | 无风险 |
| peek 后 send 失败 → 再 peek | 读同一事件 | 无风险（设计如此） |
| peek 后 send 成功 → consume → 再 peek | 读下一条 | 无风险 |

### 4.4 并发访问

- `g_gesture_sm_ctx` 仅在 main.c 单线程中访问（update + peek + consume）
- mb_proto worker 线程不访问事件队列
- **无并发问题** ✅

**事件队列消费安全结论**：**通过**。peek/consume 语义正确，发送失败保留事件，FIFO 顺序保证，无重复消费风险。

---

## 5. 异步发送缓冲区生命周期

### 5.1 关键路径

```
mb_proto_send_action_event (mb_proto.c:293)
  → rt_uint8_t f[20] 栈变量
  → pack(f, ...) 填充 f
  → tx(f) (mb_proto.c:326)
    → mb_ble_send(f, 20) (mb_proto.c:147)
      → value.value = (uint8_t*)data (mb_ble.c:364)
      → sibles_write_value(conn_idx, &value) (mb_ble.c:374)
      → 检查返回值 (mb_ble.c:375)
      → rt_mutex_release(g_tx_lock) (mb_ble.c:378)
      → return MB_BLE_OK
  → seq_end() (mb_proto.c:329)
  → return MB_BLE_OK
  → f 出栈销毁
```

### 5.2 关键问题

`sibles_write_value` 是 SiFli SDK API。**无法确认**：
- 是否在调用时立即拷贝 `value.value` 指向的数据到内部发送缓存
- 还是异步引用 `value.value` 指针，在稍后的协议栈任务中读取

如果 SDK 异步引用指针，`f` 在 `mb_proto_send_action_event` 返回后出栈销毁，SDK 会读到无效数据。

### 5.3 推断依据

1. mb_ble.c:116 注释："sibles_write_value 内部要改发送窗口与缓存链表"——暗示 SDK 内部有缓存
2. `sibles_write_value` 返回值被检查（返回 len 表示成功）——暗示同步接受
3. IMU_SAMPLE 使用相同模式（mb_proto.c:270-278 栈变量 f），且已在实际使用中工作
4. `g_tx_lock` 互斥保护——确保同一时刻只有一个发送方访问 SDK

### 5.4 结论

**推断安全但未验证**。IMU_SAMPLE 的既有工作模式证明 SDK 很可能同步拷贝。但严格来说，没有 SDK 文档确认，这是一个假设。

标记为 **P2-2**。不阻止 Phase 5.2（IMU_SAMPLE 已验证此模式），但应在真机测试时确认。

---

## 6. 断线和重连处理

### 6.1 BLE 断连时事件队列处理

| 步骤 | 代码位置 | 行为 |
|------|----------|------|
| BLE 断连回调 | mb_ble.c:280-289 | `connected=0, subscribed=0` |
| mb_proto_on_disconnect | mb_proto.c:808-817 | `ctx_reset(1)`: stream=0, mode=STOPPED, tx_seq=0, round_id=0... |
| 手势状态机事件队列 | **未清理** | `g_gesture_sm_ctx` 不受 mb_proto_on_disconnect 影响 |
| 下次 main.c 循环 | main.c:484 | `mb_proto_action_streaming()` 返回 false（subscribed=0） |
| 事件处理 | main.c:499-507 | else 分支：consume + 日志输出 |

**断连后事件队列中的事件被 consume + 日志输出，不会积压。**

### 6.2 重连后行为

| 步骤 | 行为 |
|------|------|
| BLE 重连 | mb_ble.c:250-261: connected=1, subscribed=0 |
| PC Bridge 重连 | device_manager.py:277-284: 重新 CONFIG + SET_STATE |
| 固件收到 CONFIG | handle_config: 设置 mode/stream |
| 固件收到 SET_STATE | handle_set_state: 设置 round_id/play_epoch |
| 事件队列 | 断连期间已清空（consume + 日志），新事件从空队列开始 |

**断线前的事件不会重发** ✅（设计如此，不补发）

### 6.3 潜在问题

**断连期间产生的事件被丢弃**：断连后 `action_streaming()` 为 false，事件走 else 分支被 consume + 日志。这些事件没有通过 BLE 发送，丢失了。但从用户体验看，断连期间的手势事件丢失是合理的（游戏可能已暂停）。

**无积压风险**：事件被持续 consume，队列不会满。

---

## 7. 事件过期机制

### 7.1 PC Bridge 500ms 时效检查 (device_manager.py:459-463)

```python
device_ms, pc_ms = r.clock.to_pc(received.frame.tick_ms)
age = received.received_pc_ms - pc_ms
if pc_ms < r.valid_after_ms or age < -50 or age > 500:
    r.rejected_samples += 1
    continue
```

| 条件 | 含义 |
|------|------|
| `pc_ms < r.valid_after_ms` | 事件时间戳在当前游戏状态生效之前，拒绝 |
| `age < -50` | 事件 PC 估计时刻在未来超过 50ms，拒绝 |
| `age > 500` | 事件延迟超过 500ms，拒绝 |

时间转换通过 `TimeSynchronizer.to_pc()`（time_sync.py:61-65），使用四时间戳偏移估计，**不假设两端时钟一致** ✅

### 7.2 PC Bridge round_id/play_epoch 检查 (device_manager.py:471-473)

```python
if (message.round_id, message.play_epoch) != (r.target.round_id, r.target.play_epoch):
    r.rejected_samples += 1
    continue
```

**PC Bridge 拒绝 round_id/play_epoch 不匹配的事件** ✅

### 7.3 固件端过期检查

**固件端不检查事件年龄，不主动丢弃过期事件。**

| 场景 | 固件行为 | PC Bridge 行为 | 影响 |
|------|----------|---------------|------|
| BLE 忙，旧事件保留队首 | 保留，下次重试 | — | 可能阻塞新事件 |
| 事件延迟 >500ms 到达 PC | 发送 | 拒绝（age>500） | 浪费 BLE 带宽 |
| SET_STATE 更新 round_id 后旧事件发送 | 用新 round_id 发送 | 检查 round_id 匹配 | 可能接受或拒绝 |
| 断连后重连 | 事件已 consume | — | 事件丢失 |

**固件端缺少事件过期检查**，标记为 **P2-3**。PC Bridge 有 500ms 时效保护，不会导致过期事件被执行，但固件发送过期事件浪费带宽。

### 7.4 过期事件阻塞队首

如果 BLE 持续忙（`sibles_write_value` 返回窗口满），旧事件一直保留在队首（`break` 不 consume）。新事件入队，队列可能满（容量 8），丢新事件并计 `queue_overflows`。

但 BLE 忙是暂时的（发送窗口会清空），下一个采样周期会重试。且断连后事件被 consume。**不会长期阻塞**，但极端情况下可能丢失新事件。

---

## 8. 游戏上下文一致性

### 8.1 mb_proto_get_game_context (mb_proto.c:337-357)

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| 加锁 | c:342 seq_begin() | ✅ |
| 拿不到锁返回零值 | c:343-350 | ✅ |
| 读取 round_id | c:352 | ✅ |
| 读取 play_epoch | c:353 | ✅ |
| 释放锁 | c:356 seq_end() | ✅ |
| NULL 参数支持 | c:345-348, 352-355 检查指针 | ✅ |

### 8.2 handle_set_state 线程安全 (mb_proto.c:590-628)

**关键发现**：`handle_set_state` 直接修改 `g_ctx.round_id`、`g_ctx.play_epoch`、`g_ctx.state`、`g_ctx.stream`、`g_ctx.player_id`（c:607-611），**不调用 `seq_begin()`/`seq_end()`，不加 `g_seq_lock`**。

而 `mb_proto_send_action_event` 在 `seq_begin()` 后读 `g_ctx.round_id` 和 `g_ctx.play_epoch`（c:319-320）。

**这是数据竞争**：
- worker 线程：`handle_set_state` 无锁写 round_id, play_epoch
- main 线程：`mb_proto_send_action_event` 有锁读 round_id, play_epoch
- 锁只保护 against 其他 `seq_begin()` 持有者（send_status, send_ack, mb_proto_send_imu），**不保护 against handle_set_state**

可能读到不一致快照：
- 新 round_id + 旧 play_epoch
- 旧 round_id + 新 play_epoch

标记为 **P1-1**。

### 8.3 锁序与死锁

| 锁 | 用途 | 获取顺序 |
|----|------|----------|
| `g_seq_lock` | 序号与上下文保护 | 1（先取） |
| `g_tx_lock` | BLE 发送互斥 | 2（后取） |

锁序固定 `g_seq_lock → g_tx_lock`，单向不成环。**无死锁风险** ✅

### 8.4 mb_proto_get_game_context 使用情况

**main.c 未调用 `mb_proto_get_game_context`**。main.c 直接调用 `mb_proto_send_action_event`，后者内部直接读 `g_ctx.round_id`/`g_ctx.play_epoch`。

`mb_proto_get_game_context` 是一个**未被使用的 API**，其线程安全声称因 P1-1 而不准确。标记为 **P2-8**。

---

## 9. event_id 和 boot ID

### 9.1 event_id 映射

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| event_sequence 递增 | gesture_state_machine.c:183 `ctx->event_sequence++` | ✅ 单调递增 |
| event_id 截断 | main.c:489 `(rt_uint16_t)(sm_ev.sequence & 0xFFFF)` | ✅ uint32 → uint16 |
| 截断回绕 | 65536 → 0, 65537 → 1 | ✅ 协议定义如此 |
| event_id 在帧中 | mb_proto.c:321 `put16(f+14, event_id)` | ✅ |

### 9.2 手表重启后 event_id 重复

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| event_sequence 初始化 | gesture_state_machine.c:85 `memset(ctx, 0, ...)` | 重启后从 0 开始 |
| event_id 重复 | 第一次事件 event_id=1 | **重启后重复** |
| boot_id 区分会话 | mb_proto.c:870-883 持久启动计数器 | ✅ |
| PC Bridge 检查 boot_id | device_manager.py:450-451 `boot_id != r.boot_id → ConnectionLost` | ✅ |
| HELLO 帧携带 boot_id | mb_proto.c:397 `put32(out+16, g_boot_id)` | ✅ |

**重启后 event_id 重复，但 PC Bridge 通过 boot_id 区分会话，重连后重新同步** ✅

### 9.3 boot_id 持久化

| 场景 | 行为 | 风险 |
|------|------|------|
| flash 读写正常 | 持久计数器递增 (c:870-872) | ✅ |
| flash 读失败 | cnt=1 (c:872-873) | ✅ 首次启动 |
| flash 写失败 | `boot_id = 0x80000000u \| rt_tick_get()` (c:878) | ⚠️ 同一 tick 重启可能重复（P2-5） |

**boot_id 机制存在，能区分不同设备启动会话** ✅，但 flash 写失败时退化为 tick 值，标记为 **P2-5**。

### 9.4 设备不具备随机数生成

固件不依赖随机数生成。boot_id 来自持久启动计数器（flash KVDB），device_id 来自 BLE public address。**不假设设备有 RNG** ✅

---

## 10. CONFIG 工作模式

### 10.1 handle_config (mb_proto.c:551-588)

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| ACTION_EVENTS 接受 | c:482 `mode > MB_MODE_ACTION_EVENTS` → reject | ✅ mode=2 接受 |
| ACK 返回 | c:586-587 `send_ack(m->seq, MB_R_OK, 0, 1)` | ✅ |
| IMU_SAMPLE 保持 | c:482 mode=1 ≤ 2 → 接受 | ✅ |
| sample_hz 超范围 | c:555-558 BAD_PAYLOAD | ✅ |
| range_profile≠0 | c:560-564 UNSUPPORTED | ✅ |
| mode>2 拒绝 | c:482-483 MB_PARSE_ENUM | ✅ |
| 预留字节非0 | c:480-481 MB_PARSE_RESERVED | ✅ |

### 10.2 模式切换

| 场景 | 行为 | 审计结果 |
|------|------|----------|
| ACTION_EVENTS → RAW_IMU | mode 改变，action_streaming()=false，事件走 else 分支 consume+日志 | ✅ 无残留 |
| RAW_IMU → ACTION_EVENTS | mode 改变，streaming()=false 停 IMU，action_streaming()=true 开始发事件 | ✅ |
| → STOPPED | stream=0，两个 streaming() 都 false | ✅ |

### 10.3 断连后重新配置

| 步骤 | 行为 |
|------|------|
| mb_proto_on_disconnect | ctx_reset(1): mode=STOPPED, stream=0 |
| PC Bridge _live | device_manager.py:277-284 重新 CONFIG + SET_STATE |
| 固件收到新 CONFIG | handle_config 恢复 mode |
| 固件收到新 SET_STATE | handle_set_state 恢复 round_id/play_epoch/stream |

**需要重新配置，PC Bridge 自动处理** ✅

### 10.4 错误模式下发送 ACTION_EVENT

`mb_proto_send_action_event` 首先检查 `mb_proto_action_streaming()`（c:303），即 `stream==1 && mode==ACTION_EVENTS && subscribed`。不满足则返回 `MB_BLE_ERR_STATE`，不发送。

**不会在错误模式下发送** ✅

---

## 11. IMU 实时性影响

### 11.1 main.c 执行顺序 (main.c:435-562)

```
1. mb_sample()              — I2C 读传感器（~2ms）
2. mb_proto_send_imu()      — BLE 发送 IMU（仅 RAW_IMU 模式）
3. mb_emit()                — 串口输出（~0.5ms @1Mbaud）
4. mb_gesture_rt_push_raw() — 推入推理窗口
5. mb_gesture_rt_poll()     — 轮询推理结果（~0.1ms，73 样本窗口满才推理）
6. mb_gesture_sm_update()   — 状态机更新
7. 事件队列处理             — peek → send → consume
8. mb_wait_next_tick()      — 绝对 tick 对齐
```

### 11.2 影响分析

| 检查项 | 代码位置 | 审计结果 |
|--------|----------|----------|
| BLE 发送阻塞采样 | mb_ble.c:368 等锁超时 20ms | ⚠️ 有超时保护，但 sibles_write_value 阻塞时间未知（P2-6） |
| 忙等待 | main.c:496-497 发送失败 break，不重试 | ✅ 无忙等待 |
| 采样率下降 | mb_wait_next_tick 绝对对齐 (c:341-353) | ⚠️ 可能单次下降，不累积 |
| 长时间持锁 | g_seq_lock 超时 50ms, g_tx_lock 超时 20ms | ✅ 有超时 |
| 中断上下文 | main.c 主循环，非中断 | ✅ |
| 事件频率限制 | 事件最小间隔 650ms（release+cooldown+confirm） | ✅ 远低于 BLE 带宽 |
| 发送失败影响推理 | 推理在发送之前（步骤 5-6 先于 7） | ✅ 不影响 |

### 11.3 结论

**BLE 发送可能阻塞采样**（P2-6），但有 20ms 等锁超时保护。`sibles_write_value` 的阻塞时间取决于 SDK，无法在 PC 环境验证。需真机测试确认。

**没有真机数据，不声称实时性能已通过。**

---

## 12. 测试真实性与完整性

### 12.1 C 测试统计

| 测试套件 | 测试函数数 | 断言数 | FAIL | 结果 |
|----------|-----------|--------|------|------|
| test_gesture_pc | 5 | 86 | 0 | ALL PASS |
| test_gesture_rt | 多个 | 204 | 0 | ALL PASS |
| test_gesture_state_machine | 36 | 113 | 0 | ALL PASS |
| test_gesture_sm_boundary | 15 | 57 | 0 | ALL PASS |
| test_gesture_sm_reliability | 20 | 85 | 0 | ALL PASS |
| **test_action_event** | **22** | **84** | **0** | **ALL PASS** |
| **C 合计** | — | **629** | **0** | **ALL PASS** |

### 12.2 Python 测试统计

| 测试 | test cases | subtests | 结果 |
|------|-----------|----------|------|
| test_protocol.py | 31 | 102 | 31 passed, 102 subtests passed |

**不混淆测试用例、断言和 subtests**：
- C 端 "断言" = `CHECK`/`TEST` 宏计数（g_pass + g_fail）
- Python 端 "test cases" = unittest 测试方法数，"subtests" = `with self.subTest()` 块数

### 12.3 原有 545 项测试完整性

| 套件 | 预期断言 | 实际断言 | 完整 |
|------|----------|----------|------|
| test_gesture_pc | 86 | 86 | ✅ |
| test_gesture_rt | 204 | 204 | ✅ |
| test_gesture_state_machine | 113 | 113 | ✅ |
| test_gesture_sm_boundary | 57 | 57 | ✅ |
| test_gesture_sm_reliability | 85 | 85 | ✅ |
| **合计** | **545** | **545** | **✅** |

**原有 545 项测试完整保留，无回归。**

### 12.4 test_action_event.c 覆盖分析

| 测试项 | 覆盖 | 真实 API | 备注 |
|--------|------|----------|------|
| ACTION_EVENT 编码 | ✅ | ❌ 复刻编码逻辑 | P2-7：未调用 mb_proto_send_action_event |
| 四方向映射 | ✅ | ❌ 复刻 | |
| 非法方向 | ✅ | ❌ 复刻 | |
| confidence 边界 | ✅ | ❌ 复刻 | |
| event_id 回绕 | ✅ | ❌ 复刻 | |
| 预留字节 | ✅ | ❌ 复刻 | |
| 帧长/版本/小端 | ✅ | ❌ 复刻 | |
| peek/consume | ✅ | ✅ 真实 API | gesture_state_machine.c 可 PC 编译 |
| FIFO 顺序 | ✅ | ✅ 真实 API | |
| 发送失败保留 | ✅ | ⚠️ 模拟 | 模拟 peek 不 consume，未调用真实 send |
| 多事件批量 | ✅ | ✅ 真实 API | |
| CONFIG ACTION_EVENTS | ✅ | ❌ 逻辑验证 | 仅验证 mode 值，未调用 handle_config |
| IMU_SAMPLE 回归 | ✅ | ❌ 复刻 | |

### 12.5 测试缺失项

| 缺失项 | 影响 | 级别 |
|--------|------|------|
| 未调用真实 mb_proto_send_action_event | 编码逻辑正确但 API 行为未验证 | P2-7 |
| 未测试 mb_proto_get_game_context | API 未被使用，但声称线程安全 | P2-8 |
| 未测试断连后事件队列行为 | 断连 consume+日志路径未覆盖 | P2-9 |
| 未测试模式切换后事件队列行为 | 切换时 consume+日志路径未覆盖 | P2-9 |
| 未测试 round_id/play_epoch 一致性 | 需要模拟并发，P1-1 未被测试覆盖 | P2-9 |
| 未测试 CONFIG/ACK/STATUS 回归 | selftest 覆盖，但独立测试未覆盖 | P2-9 |

### 12.6 测试真实性结论

- **编码逻辑正确**：复刻的编码逻辑与 mb_proto.c 一致，黄金帧匹配
- **peek/consume 真实**：调用真实 gesture_state_machine API
- **发送行为模拟**：未调用真实 BLE 发送，模拟 peek/consume 语义
- **固件 selftest 覆盖**：mb_proto.c:966-983 在固件上验证真实编码，但需 SDK

**测试真实性**：**部分真实**。编码逻辑和 peek/consume 验证充分，但真实 BLE 发送路径未测试（需 SDK）。

---

## 13. 问题分级

### P0 问题（无）

### P1 问题

#### P1-1: handle_set_state 修改游戏上下文时不加 g_seq_lock

| 项目 | 内容 |
|------|------|
| 问题编号 | P1-1 |
| 严重程度 | P1 |
| 对应文件 | `firmware/sf32lb52/src/mb_proto.c` |
| 具体代码位置 | 第 607-611 行，`handle_set_state` 中 `g_ctx.round_id = m->round_id` 等赋值 |
| 产生原因 | `handle_set_state` 在 mb_proto worker 线程中执行，直接修改 `g_ctx.round_id`/`play_epoch`/`state`/`stream`/`player_id`，不调用 `seq_begin()`/`seq_end()`，不加 `g_seq_lock` |
| 复现条件 | worker 线程处理 SET_STATE 帧时，main 线程同时调用 `mb_proto_send_action_event` 读取 `g_ctx.round_id`/`play_epoch` |
| 对系统的影响 | ACTION_EVENT 帧可能携带不一致的 round_id/play_epoch 快照（新 round_id + 旧 play_epoch 或反之），PC Bridge 拒绝该帧（device_manager.py:471-473），手势事件丢失 |
| 推荐修复方法 | 在 `handle_set_state` 修改 `g_ctx` 字段时加 `g_seq_lock`：`if (seq_begin()) { g_ctx.round_id = ...; seq_end(); }` |
| 是否阻止 Phase 5.2 | **否**。竞争窗口极小（两条赋值语句之间），仅在 SET_STATE 处理期间触发（低频），PC Bridge 拒绝是 graceful 降级（rejected_samples++），不会导致错误执行或数据损坏。此问题在 Phase 5.1 之前已存在（IMU_SAMPLE/STATUS 同样受影响），不是 Phase 5.1 引入的回归 |

### P2 问题

#### P2-1: confidence clamp vs reject 策略不一致

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-1 |
| 严重程度 | P2 |
| 对应文件 | `mb_proto.c:300-301` vs `protocol.py:318` |
| 代码位置 | C 端 clamp `if (confidence > 100) confidence = 100`，Python 端 reject `_integer(payload.confidence, "confidence", 0, 100)` |
| 产生原因 | C 端对超范围 confidence 静默钳位，Python 端拒绝 |
| 复现条件 | confidence > 100（理论上不会发生：main.c:487 `conf = (uint8_t)(sm_ev.confidence * 100.0f + 0.5f)`，confidence ∈ [0,1] → conf ∈ [0,100]） |
| 对系统的影响 | 理论上不会触发。如果因浮点精度问题 conf=101，C 端发送 100，Python 端接受 |
| 推荐修复方法 | 统一策略（建议 C 端也 reject，或 Python 端也 clamp） |
| 是否阻止 Phase 5.2 | 否 |

#### P2-2: 异步发送缓冲区生命周期未验证

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-2 |
| 严重程度 | P2 |
| 对应文件 | `firmware/sf32lb52/src/mb_ble.c:374` |
| 代码位置 | `sibles_write_value(g_mb_ble.conn_idx, &value)`，`value.value` 指向栈变量 |
| 产生原因 | 无法确认 SDK 是否同步拷贝 data 还是异步引用指针 |
| 复现条件 | SDK 异步引用 `value.value` 指针，在 `mb_proto_send_action_event` 返回后读取 |
| 对系统的影响 | 栈变量 f 出栈销毁，SDK 读到无效数据，发送 corruption 帧 |
| 推荐修复方法 | 查阅 SDK 文档确认 `sibles_write_value` 语义；IMU_SAMPLE 使用相同模式且已工作，推断安全 |
| 是否阻止 Phase 5.2 | 否（IMU_SAMPLE 已验证此模式） |

#### P2-3: 固件端缺少事件过期检查

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-3 |
| 严重程度 | P2 |
| 对应文件 | `firmware/sf32lb52/src/main.c:468-508` |
| 代码位置 | 事件处理循环不检查事件年龄 |
| 产生原因 | 固件不检查 `event_timestamp_ms` 与当前时间的差值，不主动丢弃过期事件 |
| 复现条件 | BLE 持续忙，旧事件保留队首，延迟 >500ms 后到达 PC |
| 对系统的影响 | PC Bridge 拒绝过期事件（age>500），固件浪费 BLE 带宽发送注定被拒的帧 |
| 推荐修复方法 | peek 时检查 `mb_proto_now_ms() - sm_ev.event_timestamp_ms > 阈值`，超阈值则 consume 丢弃 |
| 是否阻止 Phase 5.2 | 否 |

#### P2-4: 事件不绑定 round_id，发送时用当前 round_id

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-4 |
| 严重程度 | P2 |
| 对应文件 | `mb_proto.c:319-320`，`gesture_state_machine.h:48-54` |
| 代码位置 | `mb_proto_send_action_event` 从 `g_ctx` 读取 round_id/play_epoch，事件结构不存储这些字段 |
| 产生原因 | 事件入队时只存 direction/timestamp/confidence/sequence，不快照 round_id/play_epoch |
| 复现条件 | 事件入队后，SET_STATE 更新 round_id，事件发送时用新 round_id |
| 对系统的影响 | 旧手势事件被标记为新 round_id，PC Bridge 可能接受（如果 round_id 匹配当前 target）或拒绝 |
| 推荐修复方法 | 事件入队时快照 round_id/play_epoch（需增加 mb_gesture_event_t 字段） |
| 是否阻止 Phase 5.2 | 否 |

#### P2-5: boot_id flash 写失败时退化为 tick

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-5 |
| 严重程度 | P2 |
| 对应文件 | `mb_proto.c:878` |
| 代码位置 | `cnt = 0x80000000u \| (rt_uint32_t)rt_tick_get()` |
| 产生原因 | flash 写失败时用 tick 值作为 boot_id |
| 复现条件 | flash 写失败 + 同一 tick 时刻重启 |
| 对系统的影响 | boot_id 重复，PC&PC Bridge 无法区分两次启动会话 |
| 推荐修复方法 | 使用 RTC 或其他持久存储；或记录写失败标志，PC Bridge 降级处理 |
| 是否阻止 Phase 5.2 | 否（flash 写失败是极端情况） |

#### P2-6: BLE 发送可能阻塞采样

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-6 |
| 严重程度 | P2 |
| 对应文件 | `mb_ble.c:374` |
| 代码位置 | `sibles_write_value` SDK API 阻塞时间未知 |
| 产生原因 | SDK API 的阻塞时间无文档确认 |
| 复现条件 | SDK 内部发送窗口满时阻塞 |
| 对系统的影响 | 采样率下降（单次，不累积，因 mb_wait_next_tick 绝对对齐） |
| 推荐修复方法 | 真机测试测量 sibles_write_value 延迟；已有 20ms 等锁超时保护 |
| 是否阻止 Phase 5.2 | 否（需真机验证，但不阻止进入硬件验证阶段） |

#### P2-7: test_action_event.c 复刻编码逻辑而非调用真实 API

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-7 |
| 严重程度 | P2 |
| 对应文件 | `firmware/sf32lb52/tests/pc_gesture/test_action_event.c:43-81` |
| 代码位置 | `ae_pack`/`ae_build_frame`/`ae_put16`/`ae_put32` 复刻 mb_proto.c 编码 |
| 产生原因 | `mb_proto_send_action_event` 依赖 SDK 头文件，PC GCC 无法编译 |
| 复现条件 | PC 测试环境 |
| 对系统的影响 | 测试验证编码逻辑正确性，不验证真实固件 API 行为（如锁、流控、计数器） |
| 推荐修复方法 | SDK 环境下运行 mb_proto_selftest（c:966-983 验证真实编码） |
| 是否阻止 Phase 5.2 | 否 |

#### P2-8: mb_proto_get_game_context 未被使用且线程安全声称不准确

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-8 |
| 严重程度 | P2 |
| 对应文件 | `mb_proto.h:92-98`，`mb_proto.c:337-357` |
| 代码位置 | API 声称"加锁保证一致快照"，但 handle_set_state 不加锁（P1-1） |
| 产生原因 | API 文档声称线程安全，但写入端不加锁 |
| 复现条件 | 未来使用此 API 时 |
| 对系统的影响 | 如果未来使用此 API，可能读到不一致快照 |
| 推荐修复方法 | 修复 P1-1（handle_set_state 加锁），或修正 API 文档 |
| 是否阻止 Phase 5.2 | 否 |

#### P2-9: 测试覆盖不完整

| 项目 | 内容 |
|------|------|
| 问题编号 | P2-9 |
| 严重程度 | P2 |
| 对应文件 | `firmware/sf32lb52/tests/pc_gesture/test_action_event.c` |
| 代码位置 | 缺失测试项见 §12.5 |
| 产生原因 | 部分场景需要 mock SDK 或模拟并发 |
| 复现条件 | — |
| 对系统的影响 | 断连后行为、模式切换、round_id 一致性等边界场景未覆盖 |
| 推荐修复方法 | 补充测试（部分需 SDK 环境） |
| 是否阻止 Phase 5.2 | 否 |

---

## 14. Phase 5.2 准入建议

### 14.1 准入条件检查

| 条件 | 状态 | 说明 |
|------|------|------|
| BLE 协议一致性 | ✅ 通过 | 逐字段一致，黄金帧匹配 |
| ACTION_EVENT 编码 | ✅ 通过 | C/Python 交叉验证 |
| 事件队列消费安全 | ✅ 通过 | peek/consume 语义正确 |
| CONFIG ACTION_EVENTS 模式 | ✅ 通过 | 接受/拒绝/切换正确 |
| 原有测试无回归 | ✅ 通过 | 545/545 PASS |
| 新增测试通过 | ✅ 通过 | 84 PASS + Python 31 PASS |
| P0 问题 | ✅ 0 个 | — |
| P1 问题 | ⚠️ 1 个 | P1-1 不阻止 Phase 5.2（PC Bridge 有拒绝保护） |
| 固件构建 | ⛔ BLOCKED | SDK 不可用 |
| 真机验证 | ⛔ 未执行 | 需 SDK + 开发板 |

### 14.2 准入建议

**建议准入 Phase 5.2（硬件验证阶段）**，条件如下：

1. **必须**：安装 SF32LB52 SDK + SCons + arm-none-eabi-gcc，完成固件构建
2. **必须**：真机端到端测试（手表手势 → BLE → PC Bridge → pc-game）
3. **建议**：在 Phase 5.2 中修复 P1-1（handle_set_state 加锁），消除数据竞争
4. **建议**：真机测试时验证 P2-2（sibles_write_value 缓冲区生命周期）
5. **建议**：真机测试时验证 P2-6（BLE 发送对采样率的影响）

### 14.3 最终结论

**PASS_WITH_LIMITATIONS**

理由：
- ✅ BLE 协议编码与 Python 端逐字节一致，黄金帧交叉验证通过
- ✅ 事件队列 peek/consume 消费安全，发送失败保留事件
- ✅ CONFIG ACTION_EVENTS 模式正确，IMU_SAMPLE 无回归
- ✅ boot_id 机制存在，能区分设备启动会话
- ✅ 全部 629 C 断言 + 31 Python test cases（102 subtests）通过
- ⚠️ 1 个 P1（handle_set_state 数据竞争），不阻止 Phase 5.2，有 PC 侧拒绝保护
- ⚠️ 9 个 P2（可靠性/可维护性改进），不阻止 Phase 5.2
- ⛔ 固件构建 BLOCKED（SDK 不可用），真机验证未执行
- ⛔ 不声称实时性能已通过（无真机数据）

**限制条件**：
1. 本验收基于 PC 环境源码审计和测试，未在真机环境验证
2. 固件构建未执行（SDK 不可用），编译期问题未覆盖
3. BLE 发送的实际行为（阻塞时间、缓冲区生命周期）未验证
4. P1-1 数据竞争在真机上的实际影响未评估
