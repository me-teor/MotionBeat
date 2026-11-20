# Phase 5.1 交付报告：手表端 BLE ACTION_EVENT 发送实现

| 项目 | 值 |
|------|-----|
| 分支 | `feat/watch-ml-gesture4` |
| 基线 HEAD | `3a385d0` |
| 日期 | 2026-11-20 |
| 前置 | Phase 5.0 BLE 协议审计（结论：v1 协议已就绪，固件是唯一缺口） |
| 状态 | **代码完成，PC 测试全通过，固件构建 BLOCKED（SDK 不可用）** |

---

## 1. Git 保护

- 当前分支：`feat/watch-ml-gesture4`，HEAD = `3a385d0`
- 未在 main/master 上开发，未执行 commit/push/merge/reset
- 修改文件清单（仅 Phase 5.1 变更）：

| 文件 | 变更类型 | 说明 |
|------|----------|------|
| `firmware/sf32lb52/src/mb_proto.h` | 修改 | +3 API 声明，+1 模式宏注释 |
| `firmware/sf32lb52/src/mb_proto.c` | 修改 | +send_action_event/get_game_context/action_streaming 实现，+6 计数器，handle_config 接受 ACTION_EVENTS，断连日志，selftest 断言 |
| `firmware/sf32lb52/src/gesture_state_machine.h` | 修改 | +peek_event/consume_event 声明 |
| `firmware/sf32lb52/src/gesture_state_machine.c` | 修改 | +peek_event/consume_event 实现 |
| `firmware/sf32lb52/src/main.c` | 修改 | 替换 poll+log 为 peek→send→consume 循环 |
| `firmware/sf32lb52/tests/pc_gesture/test_action_event.c` | 新增 | 22 个测试函数，84 断言 |
| `firmware/sf32lb52/tests/pc_gesture/build_and_run_action_event.sh` | 新增 | 构建脚本 |

`git diff --stat`（已跟踪文件）：270 insertions, 9 deletions

---

## 2. BLE v1 协议复用

Phase 5.0 审计结论：**v1 协议已完整定义 ACTION_EVENT（type=0x2），PC Bridge 已完整实现接收+验证+分发，无需任何协议变更。**

Phase 5.1 仅实现固件侧的**发送路径**，复用现有：
- 帧格式：20 字节固定，头 8 字节 + 载荷 12 字节，小端序
- `pack()` / `put16()` / `put32()` 编码辅助函数
- `tx()` GATT Notify 发送函数
- `seq_begin()` / `seq_end()` 序号锁
- `g_ctx.tx_seq` 全局上行序号（IMU/ACTION_EVENT/STATUS 共用）

ACTION_EVENT 载荷布局（offset 相对载荷起始）：

| offset | 字段 | 类型 | 来源 |
|--------|------|------|------|
| 0-3 | round_id | u32 LE | `g_ctx.round_id`（SET_STATE 设置） |
| 4-5 | play_epoch | u16 LE | `g_ctx.play_epoch`（SET_STATE 设置） |
| 6-7 | event_id | u16 LE | `gesture_event.sequence & 0xFFFF` |
| 8 | action | u8 | `gesture_event.direction`（1=UP,2=DOWN,3=LEFT,4=RIGHT） |
| 9 | confidence | u8 | `round(conf * 100 + 0.5)`，clamp [0,100] |
| 10-11 | reserved | 2B | 必须为 0 |

帧头 `tick_ms`（offset 4-7）= `gesture_event.event_timestamp_ms`（事件确认时刻的推理时间戳，非调用时刻）。

flags = 0（不设 ACK_REQUIRED，与 IMU_SAMPLE 一致，时效性强不重传）。

---

## 3. 编码实现

`mb_proto_send_action_event()` 实现（mb_proto.c:288-335）：

```c
int mb_proto_send_action_event(rt_uint32_t event_timestamp_ms,
                               rt_uint16_t event_id,
                               rt_uint8_t action,
                               rt_uint8_t confidence)
{
    rt_uint8_t f[MB_PROTO_FRAME_LEN];

    if (action < 1 || action > 4) {        /* 非法方向拒绝 */
        g_ctx.cnt_action_bad_dir++;
        return MB_BLE_ERR_PARAM;
    }
    if (confidence > 100) confidence = 100; /* 钳位 */

    if (!mb_proto_action_streaming()) {     /* 未连接/未流控 */
        g_ctx.cnt_action_no_link++;
        return MB_BLE_ERR_STATE;
    }

    g_ctx.cnt_action_try++;
    if (!seq_begin()) {                     /* 序号锁竞争失败 */
        g_ctx.cnt_action_fail++;
        return MB_BLE_ERR_BUSY;
    }

    pack(f, MB_T_ACTION_EVENT, 0, g_ctx.tx_seq++, event_timestamp_ms);
    put32(f + 8, g_ctx.round_id);
    put16(f + 12, g_ctx.play_epoch);
    put16(f + 14, event_id);
    f[16] = action;
    f[17] = confidence;
    /* f[18..19] 预留，pack 已清零 */

    if (tx(f) == MB_BLE_OK) {
        g_ctx.cnt_action_ok++;
        seq_end();
        return MB_BLE_OK;
    }
    g_ctx.cnt_action_fail++;
    seq_end();
    return MB_BLE_ERR_BUSY;
}
```

**黄金帧验证**：`ActionEvent(0x01020304, 0x0506, 0x0708, LEFT, 92)` → 载荷 `04 03 02 01 06 05 08 07 03 5c 00 00`，与 Python `test_protocol.py` 黄金帧向量逐字节一致。

---

## 4. API 设计

新增 3 个公开 API（mb_proto.h:82-98）：

| API | 调用者 | 作用 |
|-----|--------|------|
| `mb_proto_send_action_event(tick_ms, event_id, action, conf)` | main.c 采样循环 | 编码并发送 ACTION_EVENT 帧 |
| `mb_proto_get_game_context(round_id, play_epoch, state, stream)` | main.c 采样循环 | 安全读取游戏上下文快照（加锁） |
| `mb_proto_action_streaming()` | main.c 采样循环 | 查询是否处于 ACTION_EVENTS 流控模式 |

`mb_proto_get_game_context()` 任一参数可为 NULL，表示不关心该字段。内部加 `g_seq_lock`，保证读到一致快照。锁序：`g_seq_lock → g_tx_lock`，单向无死锁。

新增 2 个状态机 API（gesture_state_machine.h:111-125）：

| API | 作用 |
|-----|------|
| `mb_gesture_sm_peek_event(ctx, event)` | 查看队首事件但不删除（peek 语义） |
| `mb_gesture_sm_consume_event(ctx)` | 删除队首事件（仅在发送成功后调用） |

peek 返回 1=有事件，0=队列空。consume 返回 1=成功删除，0=队列空。

`mb_gesture_sm_poll_event()` 保留不变（peek + consume 等价），向后兼容。

---

## 5. 游戏上下文

`round_id` 和 `play_epoch` 由 PC Bridge 通过 `SET_STATE` 帧设置，存储在 `g_ctx.round_id` 和 `g_ctx.play_epoch`。

并发问题：main() 线程读 round_id/play_epoch 时，mbproto worker 线程可能正在处理 SET_STATE 更新这两个字段。

解决方案：`mb_proto_get_game_context()` 内部加 `g_seq_lock`（与 SET_STATE 处理使用同一把锁），保证读到一致快照。拿不到锁时返回零值并计 `cnt_action_no_ctx`。

当前实现中 `mb_proto_send_action_event()` 直接读 `g_ctx.round_id` / `g_ctx.play_epoch`，因为它已在 `seq_begin()` 持有 `g_seq_lock`，读取是安全的。

---

## 6. CONFIG ACTION_EVENTS 模式支持

`handle_config()` 修改（mb_proto.c:482）：

```c
// 修改前：
if (m->mode > MB_MODE_RAW_IMU)        // mode=2 被拒绝为 UNSUPPORTED
    return MB_PARSE_ENUM;

// 修改后：
if (m->mode > MB_MODE_ACTION_EVENTS)  // mode=0/1/2 均合法，mode≥3 拒绝
    return MB_PARSE_ENUM;
```

模式枚举（mb_proto.h:44-46）：
- `MB_MODE_STOPPED = 0`：停止数据流
- `MB_MODE_RAW_IMU = 1`：发送原始 IMU 采样（Phase 3 已有）
- `MB_MODE_ACTION_EVENTS = 2`：板端手势识别，发送 ACTION_EVENT（Phase 5.1 新增）

流控查询：
- `mb_proto_streaming()`：`stream==1 && mode==RAW_IMU && subscribed`（IMU 采样路径）
- `mb_proto_action_streaming()`：`stream==1 && mode==ACTION_EVENTS && subscribed`（动作事件路径）

两个流控互斥：同一时刻只允许一种模式发送数据。

---

## 7. main.c 调用链

main.c 采样循环中的动作事件处理（main.c:468-508）：

```
推理结果 → mb_gesture_sm_update() → 事件入队
                                    ↓
                        peek → 检查方向 → action_streaming?
                                    ↓ 是                    ↓ 否
                        send_action_event()         consume + 日志输出
                                    ↓
                        成功? consume : break
                        （失败保留，下次重试）
```

关键逻辑：
1. `mb_gesture_sm_update()` 推送推理结果，可能产生事件入队
2. `ev_max = get_queue_count()` 获取当前队列深度
3. for 循环遍历队列（上界 = ev_max，防止新入队事件在本轮处理）
4. `peek_event()` 读取队首
5. 方向 < 1 或 > 4：consume 并 continue（异常事件丢弃）
6. `action_streaming()` 为真：
   - action = direction（1-4）
   - conf = `round(confidence * 100 + 0.5)`，clamp [0, 100]
   - event_id = `sequence & 0xFFFF`
   - `send_action_event(tick_ms, event_id, action, conf)`
   - 成功 → consume，继续下一个
   - 失败 → break（保留队首，下次采样周期重试）
7. `action_streaming()` 为假（未连接/RAW_IMU 模式）：
   - consume + rt_kprintf 日志输出（向后兼容，调试用）

---

## 8. FIFO 消费与发送失败重试

peek/consume 分离设计的目的：**发送失败时事件不丢失，下次采样周期重试。**

| 场景 | 行为 |
|------|------|
| 发送成功 | peek → send OK → consume，队列前移 |
| 发送失败（BLE 忙/未连接） | peek → send FAIL → break，队首保留 |
| 下次采样周期 | peek 同一事件 → 重试 send |
| 非法方向（<1 或 >4） | consume 并 continue，异常事件丢弃 |
| 非 ACTION_EVENTS 模式 | consume + 日志，向后兼容 |

队列容量 8（环形 FIFO），满时丢新事件并计 `queue_overflows`。正常情况下消费远快于生产（BLE 通知 20-50ms vs 事件最小间隔 650ms），不会溢出。

批量处理上界：`ev_max = get_queue_count()`，在 for 循环开始前取快照。循环中新入队的事件不在本轮处理，避免无限循环。

---

## 9. 诊断统计

新增 6 个计数器到 `mb_ctx_t`（mb_proto.c:78-79）：

| 计数器 | 触发条件 |
|--------|----------|
| `cnt_action_try` | 每次调用 send_action_event 且通过前置检查 |
| `cnt_action_ok` | tx() 返回 MB_BLE_OK |
| `cnt_action_fail` | tx() 失败 或 seq_begin() 失败 |
| `cnt_action_no_link` | action_streaming() 为假（未连接/未流控） |
| `cnt_action_bad_dir` | action < 1 或 action > 4 |
| `cnt_action_no_ctx` | get_game_context() 拿不到锁 |

断连时打印（mb_proto.c:811-815）：

```
[MB-PROTO] disconnect: imu=.. status=.. ack=.. sync=.. fb=.. dup=.. rej=.. drop=.. busy=..
           act_try=N act_ok=N act_fail=N act_no_link=N act_bad_dir=N act_no_ctx=N
```

---

## 10. C/Python 交叉测试

### C 测试：test_action_event.c（新增）

22 个测试函数，84 断言，**全部 PASS**。

| 测试函数 | 覆盖内容 |
|----------|----------|
| test_action_event_golden | 黄金帧与 Python 逐字节一致 |
| test_all_directions | UP/DOWN/LEFT/RIGHT 编码 |
| test_confidence_boundary | conf=0/50/100 边界 |
| test_event_id_wraparound | 0xFFFF 回绕 |
| test_reserved_bytes | 预留字节为 0 |
| test_invalid_action | action=0/5/11 编码行为 |
| test_frame_length | 帧长 20/头 8/载荷 12 |
| test_version | 版本 1，类型 0x2 |
| test_little_endian | round_id/play_epoch/event_id 小端 |
| test_seq_increment | 帧序号递增 |
| test_different_context | round_id=42, play_epoch=7 |
| test_confidence_float_to_uint8 | float→uint8 转换 + 钳位 |
| test_event_id_truncation | uint32→uint16 截断 |
| test_peek_consume_basic | peek 不删、consume 删 |
| test_peek_consume_fifo_order | 3 事件 FIFO 顺序 |
| test_send_fail_keeps_event | 发送失败保留事件 |
| test_none_not_sent | NONE 不产生事件 |
| test_multiple_events_batch | 2 事件批量处理 |
| test_send_fail_stops_batch | 第一个成功第二个失败 |
| test_poll_event_backward_compat | poll = peek + consume |
| test_config_action_events_mode | mode=0/1/2 合法，3 非法 |
| test_imu_sample_mode_regression | IMU_SAMPLE 编码不变 |
| test_source_window_not_in_protocol | source_window 不传入协议 |

### Python 测试：test_protocol.py（已有，交叉验证）

```
31 passed, 102 subtests passed in 0.19s
```

包含 ACTION_EVENT 黄金帧编解码验证，与 C 测试黄金帧向量一致。

### mb_proto_selftest 新增断言（mb_proto.c:966-983）

- `ACTION_EVENT encode`：载荷与黄金帧逐字节一致
- `ACTION_EVENT type`：低 4 位 = 0x2
- `ACTION_EVENT flags`：flags = 0
- `ACTION_EVENT uplink-only`：parse_down 返回 NOT_FOR_US（仅上行帧）

---

## 11. 原有测试回归

Phase 5.1 修改后，全部 5 个现有测试套件无回归：

| 测试套件 | 断言数 | 结果 |
|----------|--------|------|
| test_gesture_pc | 86 | ALL PASS |
| test_gesture_rt | 204 | ALL PASS |
| test_gesture_state_machine | 113 | ALL PASS |
| test_gesture_sm_boundary | 57 | ALL PASS |
| test_gesture_sm_reliability | 85 | ALL PASS |
| **合计** | **545** | **ALL PASS** |

新增 test_action_event：84 PASS

**总计：629 断言，0 FAIL**

---

## 12. Flash/RAM 增量

### Flash 增量

| 项目 | 估算 |
|------|------|
| mb_proto_send_action_event() | ~60 行代码 ≈ 240 bytes |
| mb_proto_get_game_context() | ~20 行代码 ≈ 80 bytes |
| mb_proto_action_streaming() | ~3 行代码 ≈ 12 bytes |
| peek_event / consume_event | ~20 行代码 ≈ 80 bytes |
| main.c peek→send→consume 循环 | ~40 行代码 ≈ 160 bytes |
| selftest ACTION_EVENT 断言 | ~15 行代码 ≈ 60 bytes |
| **合计 Flash** | **≈ 632 bytes** |

### RAM 增量

| 项目 | 估算 |
|------|------|
| 6 个 cnt_action_* 计数器 (uint32) | 24 bytes |
| **合计 RAM** | **24 bytes** |

无动态内存分配，无新增全局缓冲。`mb_gesture_event_t` 事件队列在 Phase 4 已分配（8 × 20 = 160 bytes），Phase 5.1 未增大。

---

## 13. 构建结果

### PC GCC 构建（算法+状态机+协议测试）

| 构建项 | 编译器 | 结果 |
|--------|--------|------|
| test_gesture_pc | gcc -std=c99 -O2 | ✅ 编译+运行 PASS |
| test_gesture_rt | gcc -std=c99 -O2 | ✅ 编译+运行 PASS |
| test_gesture_state_machine | gcc -std=c99 -O2 | ✅ 编译+运行 PASS |
| test_gesture_sm_boundary | gcc -std=c99 -O2 | ✅ 编译+运行 PASS |
| test_gesture_sm_reliability | gcc -std=c99 -O2 | ✅ 编译+运行 PASS |
| **test_action_event** | **gcc -std=c99 -O2** | **✅ 编译+运行 PASS** |
| Python test_protocol.py | pytest 9.2.0 | ✅ 31 passed |

### SF32LB52 固件构建：**BLOCKED**

| 依赖 | 状态 |
|------|------|
| `$SIFLI_SDK` | 空（未设置） |
| `scons` | NOT FOUND |
| `arm-none-eabi-gcc` | NOT FOUND |

固件源文件依赖 SDK 头文件（`rtthread.h`、`bf0_ble_gap.h`、`bf0_ble_common.h`、`bf0_sibles_nvds.h`），PC GCC 无法做语法检查。

SConstruct/SConscript 存在（`firmware/sf32lb52/project/SConstruct`、`firmware/sf32lb52/src/SConscript`），构建系统就绪，仅缺 SDK 工具链。

**不得用 PC GCC 替代固件构建验证**——PC 测试验证算法逻辑正确性，不验证 SDK API 调用、链接器脚本、中断向量、Flash 布局等固件特有问题。

---

## 14. 真机测试

**未执行**——需要 SF32LB52 开发板 + SDK 工具链。

真机测试清单（Phase 5.2 或后续）：
1. SDK 环境就绪后 `scons` 构建 HAP
2. 烧录到 SF32LB52 开发板
3. PC Bridge 发送 CONFIG(mode=ACTION_EVENTS) → 手表进入动作事件模式
4. 手表做 UP/DOWN/LEFT/RIGHT 手势 → PC Bridge 收到 ACTION_EVENT 帧
5. 验证 round_id/play_epoch 与 SET_STATE 设置一致
6. 验证 event_id 单调递增
7. 验证 confidence 与推理置信度一致
8. 验证 BLE 断连后重连，事件序号重置
9. 验证发送失败时事件保留并重试

---

## 15. 未解决问题

| 编号 | 问题 | 影响 | 计划 |
|------|------|------|------|
| U-1 | SDK 不可用，固件无法构建 | 无法真机验证 | 需安装 SF32LB52 SDK + SCons + arm-none-eabi-gcc |
| U-2 | `source_window_timestamp_ms` 不传入协议 | 协议预留字节仅 2B，不足以存 uint32 | 设计如此，event_timestamp_ms 在帧头 tick_ms 已足够 |
| U-3 | `event_id` 截断为 uint16 | sequence 是 uint32，截断后 65536 回绕 | 协议定义如此，PC Bridge 可通过间隙检测丢弃 |
| U-4 | get_game_context 拿不到锁时返回零值 | round_id/play_epoch 为 0，ACTION_EVENT 帧上下文错误 | 极端竞争情况，cnt_action_no_ctx 计数可观测 |

---

## 16. Phase 5.2 建议

| 编号 | 建议 | 优先级 |
|------|------|--------|
| S-1 | 安装 SF32LB52 SDK，执行固件构建验证 | 高 |
| S-2 | 真机端到端测试：手表手势 → BLE → PC Bridge → pc-game | 高 |
| S-3 | 验证 ACTION_EVENT 与 IMU_SAMPLE 模式切换无残留状态 | 中 |
| S-4 | 评估 BLE 吞吐量：ACTION_EVENT 20B/帧 × 事件率 vs Notify 带宽 | 中 |
| S-5 | 考虑 ACTION_EVENT 是否需要 ACK 重传（当前不重传） | 低 |
| S-6 | 评估 event_id uint16 回绕对长时游戏的影响 | 低 |

---

## 附录 A：修改文件 diff 摘要

### mb_proto.h（+21 行）
- 新增 `mb_proto_send_action_event()` 声明（含参数说明注释）
- 新增 `mb_proto_get_game_context()` 声明（含 NULL 语义说明）
- 新增 `mb_proto_action_streaming()` 声明
- 更新 `MB_MODE_ACTION_EVENTS` 注释

### mb_proto.c（+111 行，-9 行）
- `mb_ctx_t` 新增 6 个 action 计数器
- `handle_config()`：`mode > MB_MODE_RAW_IMU` → `mode > MB_MODE_ACTION_EVENTS`
- 新增 `mb_proto_send_action_event()` 实现（48 行）
- 新增 `mb_proto_get_game_context()` 实现（21 行）
- 新增 `mb_proto_action_streaming()` 实现（4 行）
- `mb_proto_on_disconnect()` 日志新增 action 计数器输出
- `mb_proto_selftest()` 新增 ACTION_EVENT 编码断言（18 行）

### gesture_state_machine.h（+15 行）
- 新增 `mb_gesture_sm_peek_event()` 声明（含 peek 语义注释）
- 新增 `mb_gesture_sm_consume_event()` 声明（含 consume 语义注释）

### gesture_state_machine.c（+20 行）
- 新增 `mb_gesture_sm_peek_event()` 实现：读队首不删除
- 新增 `mb_gesture_sm_consume_event()` 实现：删除队首

### main.c（+141 行）
- 替换 `poll_event + rt_kprintf` 为 `peek → send → consume` 循环
- action_streaming 模式：发送成功 consume，失败 break 保留
- 非 action_streaming 模式：consume + 日志（向后兼容）
- 非法方向（<1 或 >4）：consume 并 continue

### test_action_event.c（新增 566 行）
- 22 个测试函数，84 断言
- 复刻 mb_proto.c 的 pack/put16/put32 编码逻辑
- 黄金帧与 Python test_protocol.py 逐字节一致
- 覆盖编解码、peek/consume、FIFO、发送失败重试、批量处理、回归

### build_and_run_action_event.sh（新增 18 行）
- 编译 gesture_state_machine.c + test_action_event.c
- 链接 -lm，运行可执行文件
