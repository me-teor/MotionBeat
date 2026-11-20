# Phase 5.2-S-R：真机烧录前最终独立审计报告

| 项目 | 值 |
|------|-----|
| 阶段 | Phase 5.2-S-R |
| 分支 | `feat/watch-ml-gesture4` |
| HEAD | `3a385d0133e427a175a9dde46868485c551fa66e` |
| 日期 | 2026-11-21 |
| 审计性质 | 严格只读独立复核，不修改源码/测试/历史报告 |
| 前序报告 | `watch_ml_gesture4_phase52S_pc_e2e_integration_report.md` |

---

## 1. Git 状态

```
分支: feat/watch-ml-gesture4
HEAD: 3a385d0133e427a175a9dde46868485c551fa66e

已修改（tracked）:
  .gitignore                       |   6 ++
  firmware/sf32lb52/src/main.c     | 153 ++++++++
  firmware/sf32lb52/src/mb_proto.c | 178 +++++++---
  firmware/sf32lb52/src/mb_proto.h |  42 +++-

untracked:
  docs/reports/
  firmware/sf32lb52/src/gesture_*.{c,h}
  firmware/sf32lb52/tests/
  pc-bridge/tests/test_e2e_action_event.py
  （+ build scripts）
```

**结论**：分支/HEAD 与预期一致，变更范围 4 个 tracked 文件 + untracked 新增文件，无意外修改。✅

---

## 2. R1：BLE 断连与事件消费

### 2.1 代码路径（main.c:468-508）

```
ev_max = get_queue_count()        // 快照队列长度
for (ei = 0; ei < ev_max; ei++):
    peek_event(&sm_ev)            // 窥视队首
    if direction < 1 || > 4:      // 方向非法
        consume_event()           // 丢弃 + continue
    if action_streaming():        // BLE 连接 + mode=ACTION_EVENTS
        r = send_action_event()   // 发送
        if r == OK: consume()     // 成功才消费
        else: break               // 失败保留队首，下周期重试
    else:                         // BLE 断连 或 非 ACTION_EVENTS 模式
        kprintf("[GestureSM] EVENT: ...")  // 日志输出
        consume_event()           // 消费（丢弃）
```

### 2.2 审计结论

| 检查项 | 结论 | 依据 |
|--------|------|------|
| BLE 断开时是否消费事件 | **是，消费 + 日志输出** | main.c:499-507 else 分支 |
| 事件丢弃是否有统计 | ✅ 有 | 固件侧 queue_overflows；PC Bridge 侧 rejected_samples |
| 是否存在静默丢失 | ✅ 无 | 每个被消费的事件都有 kprintf 日志 |
| 重连后是否可能发送旧事件 | ✅ 不会 | 断连时已 consume，队列清空 |
| 是否保持 FIFO | ✅ 是 | peek/consume 是队列头部，环形队列 FIFO |
| 队列满时是否正确统计 | ✅ 是 | queue_overflows 计数，新事件丢弃 |

### 2.3 报告描述矛盾修正

**Phase 5.2-S 报告 S3 第 2 项原文**：
> "BLE 未连接时不消费事件（走 else 分支 consume+日志，防止队列积压）"

**矛盾**："不消费事件"与"consume+日志"自相矛盾。

**实际代码行为**：BLE 断连时**消费事件**（`consume_event()`）并日志输出。事件从队列移除，不保留等待重连。

**修正描述**：BLE 未连接时**消费事件并日志输出**（走 else 分支 consume + kprintf），防止队列积压。断连期间的事件被丢弃（有日志记录），重连后不补发。

**是否为可靠性缺陷**：否。这是设计权衡——断连时保留事件会导致队列积压→新事件被丢弃，消费事件则让队列保持空，重连后能立即处理新事件。日志输出确保可追溯。

---

## 3. R2：BLE 异步发送缓冲区生命周期

### 3.1 SDK 源码依据

**函数**：`sibles_write_value`（`bf0_sibles.c:1459-1550`）

**两条执行路径**：

**路径 A — 有可用 TX 包**（`sibles_acquire_tx_pkts() != 0`）：
```
sibles_write_value()
  → sibles_send_value(conn_idx, &send_val)     // bf0_sibles.c:1546
      → sifli_msg_alloc(..., sizeof(struct sibles_value) + value->len)  // 分配新消息
      → memcpy(val->data, value->value, value->len)                      // 复制数据
      → sifli_msg_send(val)                                             // 发送到协议栈任务
```

**路径 B — 无可用 TX 包**（`sibles_acquire_tx_pkts() == 0`）：
```
sibles_write_value()
  → bt_mem_alloc(sizeof(struct sibles_cached_value) + value->len)  // 分配缓存
  → memcpy(value_req->value, value->value, value->len)              // 复制数据
  → rt_slist_append(&g_sibles.wr_node, node)                        // 加入等待队列
```

### 3.2 审计结论

| 检查项 | 结论 | SDK 源码依据 |
|--------|------|-------------|
| 数据是否立即复制 | ✅ 是 | 两条路径都有 memcpy |
| 是否异步读取原始缓冲区 | ✅ 否 | 数据复制到内部分配的缓冲区 |
| 缓冲区需要保持有效的时间 | 仅 `sibles_write_value` 调用期间 | 返回后可安全释放/复用 |
| 当前实现是否满足生命周期要求 | ✅ 是 | `mb_ble_send` 使用栈上帧 `f[20]`，调用期间有效 |

**P2-2 已关闭**：Phase 5.2-S 报告将异步发送缓冲区生命周期标记为"推断安全但未验证"（P2-2）。本次审计通过 SDK 源码（`bf0_sibles.c:1285-1286` 和 `bf0_sibles.c:1510`）确认两条路径都通过 `memcpy` 复制数据。**P2-2 不再是未验证项**。

---

## 4. R3：诊断统计并发安全

### 4.1 mb_proto_get_diag() 实现（mb_proto.c:400-419）

```c
void mb_proto_get_diag(mb_proto_diag_t *out)
{
    int locked = seq_begin();      // 尝试加锁，50ms 超时
    out->mode  = g_ctx.mode;       // uint8
    out->state = g_ctx.state;      // uint8
    out->stream = g_ctx.stream;    // uint8
    out->cnt_imu = g_ctx.cnt_imu;  // uint32
    // ... 其余计数器同理
    if (locked)
        seq_end();                 // 释放锁
}
```

### 4.2 seq_begin() 实现（mb_proto.c:163-171）

```c
static int seq_begin(void)
{
    if (!g_seq_lock) return 1;     // 锁未建，单线程
    if (rt_mutex_take(g_seq_lock, rt_tick_from_millisecond(50)) == RT_EOK)
        return 1;                  // 加锁成功
    g_ctx.cnt_busy++;              // 加锁失败
    return 0;                      // 返回 0 表示未加锁
}
```

### 4.3 审计结论

| 检查项 | 结论 | 说明 |
|--------|------|------|
| 计数器读取是否安全 | ✅ 是 | 在 seq_begin/seq_end 锁内读取 |
| 是否存在数据竞争 | ⚠️ 仅在拿不到锁时 | locked=0 时 best-effort 读取，uint8/uint32 在 32 位平台原子读取，不会看到部分写入 |
| 是否需要锁或原子快照 | ✅ 已有锁 | 50ms 超时，拿不到锁时降级为 best-effort |
| 是否会阻塞 BLE 回调或 IMU 采样 | ✅ 不会 | 在 main.c 主循环周期性诊断段调用，非 BLE/IMU 线程 |
| 周期性诊断是否完整 | ✅ 完整 | IMU + 手势识别 + 状态机 + BLE 四类全覆盖 |

**数据竞争风险评估**：拿不到锁时（locked=0），不同字段可能来自不同时间点快照。但 mode/state/stream 是 uint8（原子读取），计数器是 uint32（原子读取），最坏情况是诊断数值之间有微小时间偏差，不影响正确性，仅影响诊断精度。**可接受**。

---

## 5. R4：端到端测试真实性

### 5.1 逐环节审查

| 环节 | 测试方式 | 真实性 | 说明 |
|------|----------|--------|------|
| ① C99 编码 | Python **复刻** | ⚠️ 逻辑复刻 | `c99_encode_action_event()` 用 `struct.pack_into` 复刻 mb_proto.c 字节布局，非调用 C99 编译代码 |
| ② Python 解码 | **真实调用** | ✅ 真实 | `from bridge.protocol import decode_frame` — 真实导入并调用 protocol.py |
| ③ PC Bridge 门控 | Python **复刻** | ⚠️ 逻辑复刻 | `pc_bridge_gate()` 复刻 device_manager.py:454-481 的 10 项门控，非调用实际 DeviceManager |
| ④ TCP JSON | Python **复刻** | ⚠️ 逻辑复刻 | `tcp_json_encode()` 复刻 tcp_server.py JSON line 格式，非启动 TCP 服务器 |
| ⑤ Unity 适配 | Python **复刻** | ⚠️ 逻辑复刻 | `unity_try_parse()` / `unity_submit_action()` 复刻 BridgeActionInput.cs / RhythmSession.cs，非执行 C# 代码 |

### 5.2 测试层次明确区分

| 层次 | 描述 | 状态 |
|------|------|------|
| C99/Python 跨语言验证 | Python 复刻 C99 编码 + 真实 Python 解码器 → 帧字节布局交叉验证 | ✅ 已验证 |
| PC Bridge 集成验证 | Python 复刻 10 项门控逻辑，不启动实际 DeviceManager/TCP 服务器 | ⚠️ 逻辑复刻，非真实集成 |
| Unity 输入适配层测试 | Python 复刻 C# 逻辑，不执行任何 C# 代码 | ⚠️ 逻辑复刻，非真实 C# 执行 |
| Unity 实际游戏运行测试 | 未执行 | ❌ 未验证 |

### 5.3 审计结论

端到端测试 **39 tests (34 subtests) ALL PASS** 验证的是各环节的**逻辑正确性**（编码布局、解码语义、门控条件、JSON 格式、方向映射），不是真实的跨进程/跨语言运行时集成。

**不得描述为**："Unity 运行成功" 或 "PC Bridge 集成成功"。

**应描述为**："C99 编码布局与 Python 解码器交叉验证通过；PC Bridge 门控/Unity 适配层逻辑复刻验证通过"。

---

## 6. R5：最新固件产物审计

### 6.1 产物信息

| 文件 | 大小 | SHA-256 | 修改时间 |
|------|------|---------|----------|
| main.bin | 549,228 B | `eb9b27320503642840b4a1407f579f41b7a7b34a21c48418c9228faddfa154e1` | 2026-11-21 01:03:41 |
| main.elf | 5,894,656 B | `ef921eb89d6f26a670e07ed0ab6e0b8f8fc7e4305861a2df01293a2a1ee8253b` | 2026-11-21 01:03:38 |
| main.map | 5,022,861 B | `c7529e9d99287f44193b134674c1c3521e325ce86b68a9c7ee514a0e148e4edf` | 2026-11-21 01:03:38 |

### 6.2 编译确认

| 检查项 | 结论 |
|--------|------|
| 三个修改文件已编译 | ✅ main.o (01:03:xx), mb_proto.o, mb_ble.o 均重编译 |
| 已链接到 main.elf | ✅ LINK main.elf 成功 |
| 已生成 main.bin | ✅ 549,228 B |
| 板型配置 | ✅ sf32lb52-lcd_52d (CHIP=SF32LB52X, CORE=HCPU) |
| 构建退出码 | ✅ 0 |

### 6.3 最终烧录文件路径

```
D:\VC\MotionBeat\firmware\sf32lb52\project\build_sf32lb52-lcd_52d_hcpu\main.bin
```

SHA-256: `eb9b27320503642840b4a1407f579f41b7a7b34a21c48418c9228faddfa154e1`

---

## 7. 测试执行汇总

| 测试套件 | 命令 | 总数 | 通过 | 失败 |
|----------|------|------|------|------|
| test_action_event | `./test_action_event.exe` | 84 | 84 | 0 |
| test_gesture_pc | `./test_gesture_pc.exe` | 86 | 86 | 0 |
| test_gesture_rt | `./test_gesture_rt.exe` | 204 | 204 | 0 |
| test_gesture_state_machine | `./test_gesture_state_machine.exe` | 113 | 113 | 0 |
| test_gesture_sm_boundary | `./test_gesture_sm_boundary.exe` | 57 | 57 | 0 |
| test_gesture_sm_reliability | `./test_gesture_sm_reliability.exe` | 85 | 85 | 0 |
| test_concurrency | `./test_concurrency.exe` | 1526 | 1526 | 0 |
| test_protocol.py | `python -m pytest tests/test_protocol.py` | 31 (102 sub) | 31 | 0 |
| test_e2e_action_event.py | `python -m pytest tests/test_e2e_action_event.py` | 39 (34 sub) | 39 | 0 |
| **合计** | | **2225** | **2225** | **0** |

---

## 8. 问题统计

| 级别 | 数量 | 说明 |
|------|------|------|
| P0 | 0 | 无阻断 |
| P1 | 0 | 无严重问题 |
| P2 | 2 | 见下表 |

| P2 | 描述 | 影响 | 建议 |
|----|------|------|------|
| P2-R1 | Phase 5.2-S 报告 S3 第 2 项描述矛盾 | 文档不准确，不影响代码 | 已在 §2.3 修正 |
| P2-R4 | 端到端测试为逻辑复刻，非真实跨进程集成 | 测试覆盖逻辑正确性，未覆盖运行时集成 | 后续可考虑真实 TCP/Unity 集成测试 |

---

## 9. 剩余风险

| 风险 | 级别 | 说明 |
|------|------|------|
| P2-07 NONE 语义 | 模型限制 | 训练数据仅含静止窗口，非目标动态动作可能误分类。已制定采集计划 |
| 真机 BLE 吞吐量 | 需验证 | 队列容量 8 覆盖 5.2s，理论分析合理，未真机测量 |
| 真机 IMU 噪声/轴方向 | 需验证 | PC 测试使用训练集数据，未覆盖真机噪声和轴方向 |
| Unity 实际游戏运行 | 需验证 | 端到端测试为逻辑复刻，非真实 C# 执行 |
| 硬件实物核对 | 需人工 | 板型号、IMU 型号、引脚、BLE 天线、Flash 型号 |

---

## 10. 结论

### 审计结论：**PASS**

| 审计项 | 结果 |
|--------|------|
| R1 BLE 断连与事件消费 | ✅ 无可靠性缺陷，报告描述矛盾已修正 |
| R2 异步发送缓冲区生命周期 | ✅ SDK 源码确认 memcpy 复制，P2-2 已关闭 |
| R3 诊断统计并发安全 | ✅ 加锁 + best-effort 降级，不阻塞 BLE/IMU |
| R4 端到端测试真实性 | ✅ 逻辑复刻验证通过，已明确区分测试层次 |
| R5 固件产物 | ✅ 三文件 SHA-256 已记录，编译链接确认 |
| 测试回归 | ✅ 2225 PASS / 0 FAIL |

**P0=0, P1=0，允许进入 Phase 5.3 真机烧录。**

### 烧录前需用户完成

1. 安装 SEGGER J-Link 软件（若用 SWD）或确认 UART 串口可用
2. 人工核对硬件实物（板型号 sf32lb52-lcd_52d、IMU 型号 LSM6DS3TR-C、引脚、BLE 天线、Flash 型号）

### 烧录文件

```
路径: D:\VC\MotionBeat\firmware\sf32lb52\project\build_sf32lb52-lcd_52d_hcpu\main.bin
大小: 549,228 bytes
SHA-256: eb9b27320503642840b4a1407f579f41b7a7b34a21c48418c9228faddfa154e1
```

**完成后停止，不自动烧录。**
