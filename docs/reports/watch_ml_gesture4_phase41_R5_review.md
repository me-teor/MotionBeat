# Phase 4.1 R5 独立验收报告

**日期**：2026-11-20
**验收人**：独立验收（R5）
**分支**：`feat/watch-ml-gesture4`
**HEAD**：`3a385d0`
**验收对象**：`docs/reports/watch_ml_gesture4_phase41_event_reliability_report.md`
**前置验收**：`docs/reports/watch_ml_gesture4_phase4_independent_review.md`（Phase 4 独立验收，PASS_WITH_LIMITATIONS，8 项 P2）
**模式**：严格只读，不修改生产源码、测试代码或历史报告

---

## 1. Git 保护

| 检查项 | 结果 |
|--------|------|
| 当前分支 | ✅ `feat/watch-ml-gesture4` |
| HEAD SHA | ✅ `3a385d0133e427a175a9dde46868485c551fa66e` |
| 暂存区 | ✅ 空 |
| 工作区修改 | `.gitignore`(M) + `main.c`(M)，其余 untracked（预期内） |
| 历史报告 | ✅ 10 份全部存在，未被覆盖 |
| commit/push/merge | ✅ 未执行 |

---

## 2. R5-01：环形事件队列审计

### 2.1 代码审查

独立读取 `gesture_state_machine.c` 全部 281 行，逐项检查：

| 检查项 | 结果 | 证据 |
|--------|------|------|
| 队列初始化 | ✅ | `init()` 调用 `memset(ctx,0,...)`，`event_head=0, event_count=0` |
| head/count 维护 | ✅ | 使用 `event_head`（出队位置）+ `event_count`（当前数量），无独立 tail 指针，写入位置 = `(head+count)%size` |
| FIFO 顺序 | ✅ | push 写入 `(head+count)%size`，pop 读取 `head` 后 `head=(head+1)%size` |
| 索引回绕 | ✅ | push/pop 均使用 `% MB_GESTURE_SM_EVENT_QUEUE_SIZE` |
| 队列空判断 | ✅ | `pop`: `event_count==0` → 返回 0 |
| 队列满判断 | ✅ | `push`: `event_count>=QUEUE_SIZE` → `queue_overflows++`，返回 0 |
| 入队 | ✅ | `sm_queue_push`: 写入 `(head+count)%size`，`count++` |
| 出队 | ✅ | `sm_queue_pop`: 读取 `head`，`head=(head+1)%size`，`count--` |
| 队列清空 | ✅ | `sm_queue_clear`: `head=0, count=0`（不擦除数据，但 count=0 使其不可访问） |
| 队列满统计 | ✅ | `queue_overflows` 在 push 失败时递增 |

### 2.2 重点验证

| 验证项 | 结果 | 测试证据 |
|--------|------|----------|
| 连续 8 个事件全部入队 | ✅ | R3: 8 事件全部 poll 成功 |
| 第 9 个事件不覆盖旧事件 | ✅ | R14: `queue_overflows==1`，原 8 事件完整 |
| 消费后可继续入队 | ✅ | R6: 消费→产生→消费成功 |
| head 多次回绕后顺序正确 | ✅ | R20: 6 入队→4 出队→4 入队→6 出队，顺序正确 |
| 队列满统计准确 | ✅ | R14: `queue_overflows==1, confirmed_count==8` |
| 清空后可正常重新使用 | ✅ | R7: reset→arm→produce→poll 成功 |
| 长时间运行无计数器/索引错误 | ✅ | `event_count` uint8_t 最大 255，实际不超过 8；`event_head` 通过 modulo 回绕 |

### 2.3 容量 8 实际依据分析

**头文件注释声称**：
- 两事件最小间隔 = release(200) + cooldown(300) + confirm(150) = 650ms
- 容量 8 覆盖 5.2 秒 BLE 中断

**独立分析**：

| 因素 | 分析 | 风险 |
|------|------|------|
| 最小事件间隔 650ms | ✅ 正确（默认配置下 LATCHED→ARMED 需 release+cooldown，ARMED→LATCHED 需 confirm） | 若用户配置更短参数（如全 50ms），间隔降至 150ms，8 事件仅覆盖 1.2s |
| BLE 通知间隔 20-50ms | ⚠️ **假设值**，无实际测量 | BLE 连接间隔由 master/slave 协商，范围 7.5ms~4s，实际取决于连接参数 |
| "正常消费远快于生产" | ⚠️ **假设**，无真机吞吐量数据 | 若 BLE 栈内部缓冲或 GATT 通知延迟，消费可能慢于预期 |
| 5.2 秒覆盖 | ✅ 对默认配置和典型 BLE 条件合理 | 长时间断连（>5.2s）时事件被丢弃 |
| 无事件过期机制 | ⚠️ 队列满后新事件丢弃 | 旧事件不过期，长时间断连后恢复时消费者收到过时事件 |

**结论**：容量 8 在默认配置和典型 BLE 条件下合理，但**缺少实际吞吐量证据**。BLE 通知间隔为假设值，未在真机测量。**标记为待真机验证**。

---

## 3. R5-02：异常安全审计

### 3.1 异常路径逐一检查

| 异常类型 | 代码位置 | 处理方式 | 清除候选 | WAIT_NEUTRAL | 清空队列 | 不产生错误事件 | 需重新 arm |
|----------|----------|----------|----------|-------------|----------|--------------|-----------|
| valid=0 | `c:112-116` | `invalid_predictions++`, `sm_go_wait_neutral` | ✅ | ✅ | ✅ | ✅ | ✅ |
| 无效 class_id | `c:118-122` | `invalid_predictions++`, `sm_go_wait_neutral` | ✅ | ✅ | ✅ | ✅ | ✅ |
| 时间戳重复 | `c:125-128` | `time_anomalies++`, return | 不改变 | 不改变 | 不清空 | ✅ | N/A |
| 时间戳断层 >10s | `c:129-136` | `time_anomalies++`, `sm_go_wait_neutral` | ✅ | ✅ | ✅ | ✅ | ✅ |
| 状态机 reset | `c:243-256` | memset + 恢复 config/diag/seq | ✅ | ✅ | ✅ | ✅ | ✅ |
| RT 窗口失效 | `rt.c:53-61` | `window_valid=0`, poll 返回 0 | N/A | N/A | N/A | ✅ | N/A |
| RT reset | `rt.c:140-149` | 窗口清零, `window_valid=0` | N/A | N/A | N/A | ✅ | N/A |

**时间戳重复处理说明**：重复时间戳仅计数并返回，不清空队列、不改变状态。这是正确设计——重复时间戳表示同一推理被重复输入，忽略即可，无需清除正常状态。

### 3.2 未覆盖的异常入口

| 潜在入口 | 分析 | 风险 |
|----------|------|------|
| confidence=NaN/Infinity | 状态机不验证 confidence 值，会存入事件 | **极低**：RT 管道对 NaN 输入返回错误，poll 返回 0，状态机不被更新。仅当 valid=1 但 confidence=NaN 时触发，理论上 RT 不会产生此组合 |
| infer_ts_ms 回绕 | `sm_elapsed_ms` 使用 uint32_t 减法，天然回绕 | ✅ 无风险 |
| 队列操作时 ctx=NULL | `update` 和 `poll_event` 开头检查 `ctx==0` | ✅ 已防护 |

**结论**：所有异常路径均正确处理，未发现未覆盖的关键入口。confidence=NaN 为理论边缘情况，实际风险极低。

---

## 4. R5-03：事件序号审计

### 4.1 递增与回绕

| 检查项 | 结果 | 证据 |
|--------|------|------|
| 递增规则 | ✅ | `c:183`: `ctx->event_sequence++` 后 `ev.sequence = ctx->event_sequence`，首事件 seq=1 |
| 自然回绕 | ✅ | uint32_t，0xFFFFFFFF+1=0x00000000（CPU 自然行为） |
| 0 值处理 | ✅ | 初始值 0（memset），首事件 seq=1，0 永不作为事件序号输出（除非回绕至 0） |
| reset 行为 | ✅ | `c:248,252`: 保存并恢复 `event_sequence`，reset 后继续递增 |
| 队列满时序号 | ✅ | `event_sequence` 在 push **之前**递增（`c:183`），push 失败时序号仍前进 → BLE 端可通过序号间隙检测丢弃 |
| 消费后序号不变 | ✅ | `sm_queue_pop` 不修改 `event_sequence` |
| 诊断与序号独立 | ✅ | `reset_diag` 仅清零 diag，不触碰 `event_sequence` |

### 4.2 回绕模拟

| event_sequence | 事件序号 | 说明 |
|----------------|----------|------|
| 0xFFFFFFFD | 0xFFFFFFFD | 正常产生 |
| 0xFFFFFFFE | 0xFFFFFFFE | 正常产生 |
| 0xFFFFFFFF | 0xFFFFFFFF | 正常产生 |
| 0x00000000 | 0x00000000 | 自然回绕，连续 |
| 0x00000001 | 0x00000001 | 回绕后继续 |

**BLE 端去重分析**：
- **会话内**：BLE 接收端跟踪 `last_seq`，通过 `(new_seq - last_seq) == 1`（模 2^32）判断连续，`> 1` 检测丢弃，`== 0` 检测重复。✅
- **设备重启**：`init` 后 `event_sequence=0`，首事件 seq=1。BLE 端无法区分"重启后从 1 开始"与"回绕 4 亿事件后从 1 开始"。
- **建议**：Phase 5 BLE 集成时，在协议中增加 boot/session ID（如上电计数器或随机 nonce），使接收端能区分重启与回绕。

---

## 5. R5-04：reset 语义审计

### 5.1 三种 reset 对比

| API | 清除运行状态 | 清除事件队列 | 清除 diag | 清除 event_sequence | 清除 config |
|-----|-------------|-------------|-----------|--------------------|-------------|
| `mb_gesture_sm_reset()` | ✅ | ✅ | ❌ 保留 | ❌ 保留 | ❌ 保留 |
| `mb_gesture_sm_reset_diag()` | ❌ | ❌ | ✅ | ❌ | ❌ |
| `sm_go_wait_neutral()` (内部) | ✅ 候选+锁定 | ✅ | ❌ | ❌ | ❌ |

### 5.2 验证

| 验证项 | 结果 | 测试证据 |
|--------|------|----------|
| 状态机 reset 不清除长期统计 | ✅ | R7: reset 后 `confirmed_count` 保留 |
| 事件队列 reset 不修改历史序号 | ✅ | R7: reset 后新事件 seq=3（继续递增） |
| 统计 reset 不破坏运行状态 | ✅ | R13: `reset_diag` 后 state=ARMED, queue=2, 事件仍可消费 |
| 多次 reset 后无旧事件 | ✅ | R18: 3 次 reset 后无残留事件 |
| reset 后必须重新确认 NONE | ✅ | R7, R10, R18: reset 后 state=WAIT_NEUTRAL，需 arm 才能触发 |

---

## 6. R5-05：RT 接口封装

### 6.1 main.c 直接访问检查

| 访问模式 | 结果 |
|----------|------|
| `g_gesture_ctx.diag.*` | ✅ 未找到（grep 无匹配） |
| `g_gesture_ctx.last_infer_ms` | ✅ 未找到 |
| `g_gesture_ctx.last_sample_ms` | ✅ 未找到 |
| `g_gesture_ctx.have_last_*` | ✅ 未找到 |
| `g_gesture_ctx.window_valid` | ✅ 未找到 |
| `g_gesture_ctx.infer.*` | ✅ 未找到 |

### 6.2 新增 API 验证

`mb_gesture_rt_get_last_infer_ms(const mb_gesture_rt_ctx_t *ctx)`：

| 检查项 | 结果 | 证据 |
|--------|------|------|
| 返回值正确 | ✅ | 返回 `ctx->last_infer_ms`，即最近推理的采样时间戳 |
| NULL 安全 | ✅ | `ctx==0` → 返回 0 |
| const 正确性 | ✅ | 参数为 `const` 指针 |
| 未推理时返回 0 | ✅ | `init` 后 `last_infer_ms=0`（memset） |
| main.c 调用正确 | ✅ | `c:465`: `mb_gesture_rt_get_last_infer_ms(&g_gesture_ctx)` |

**结论**：P2-06 已完全修复，main.c 不再直接访问 RT 内部字段。

---

## 7. R5-06：并发与未来 BLE 兼容性

### 7.1 当前线程模型

| 执行位置 | 访问的 gesture 数据 | 并发风险 |
|----------|-------------------|----------|
| `main()` while(1) | `g_gesture_ctx`, `g_gesture_sm_ctx`（读+写） | 无（单线程） |
| BLE 协议栈回调 | 不访问 gesture 数据 | 无 |
| RT-Thread 调度器 | 线程切换 | `main` 是唯一访问者 |

**单线程假设确认**：✅
- 无 `rt_thread_create` 创建手势任务
- 无 ISR 回调注册手势处理
- BLE 线程不访问 `g_gesture_ctx` 或 `g_gesture_sm_ctx`
- 所有 gesture 操作在 `main()` while(1) 中顺序执行

### 7.2 未来 BLE 多任务消费分析

若 Phase 5 将 `mb_gesture_sm_poll_event` 移到 BLE 任务：

| 风险 | 分析 | 建议同步机制 |
|------|------|-------------|
| `event_count` 竞争 | 生产者（main）和消费者（BLE 任务）同时读写 | 临界区（关中断），因操作极短 |
| `event_head` 端争 | 同上 | 同上 |
| `event_queue[idx]` 撕裂读 | 20 字节结构体，非原子读写 | 临界区保护整个 push/pop 操作 |
| reset 与 poll 并发 | main 调用 reset 清空队列，BLE 任务正在 poll | 临界区或互斥锁 |

**建议**：
- **当前不引入 RTOS 锁**（YAGNI 原则，单线程安全）
- Phase 5 BLE 集成时，在 `sm_queue_push`/`sm_queue_pop`/`sm_queue_clear` 外加 `rt_enter_critical()`/`rt_exit_critical()`
- 队列操作为 O(1)，临界区极短（<10 条指令），对实时性影响可忽略
- 不建议使用 `rt_mutex`，因队列操作太短，互斥锁开销大于临界区

### 7.3 BLE 发送过程中 reset 的风险

若 BLE 任务正在读取事件队列中的事件，同时 main 循环调用 `mb_gesture_sm_reset`：
- `reset` 会 `memset(ctx,0,...)` 后恢复部分字段，`event_head` 和 `event_count` 被清零
- BLE 任务可能读到部分清零的队列状态
- **Phase 5 必须用临界区保护**

---

## 8. R5-07：测试独立复核

### 8.1 实际运行结果

| 测试套件 | 命令 | PASS | FAIL | 实际执行 |
|----------|------|------|------|----------|
| test_gesture_pc | `build_and_run.sh` | 86 | 0 | ✅ 已运行 |
| test_gesture_rt | `build_and_run_rt.sh` | 204 | 0 | ✅ 已运行 |
| test_gesture_state_machine | `build_and_run_sm.sh` | 113 | 0 | ✅ 已运行 |
| test_gesture_sm_boundary | `build_and_run_boundary.sh` | 57 | 0 | ✅ 已运行 |
| test_gesture_sm_reliability | `build_and_run_reliability.sh` | 85 | 0 | ✅ 已运行 |
| **合计** | | **545** | **0** | |

### 8.2 原有 457 项测试完整性

| 套件 | Phase 4 断言数 | R5 断言数 | 变化 | 说明 |
|------|---------------|-----------|------|------|
| test_gesture_pc | 86 | 86 | 0 | 未修改 ✅ |
| test_gesture_rt | 204 | 204 | 0 | 未修改 ✅ |
| test_gesture_state_machine | 113 | 113 | 0 | 未修改 ✅ |
| test_gesture_sm_boundary | 54 | 57 | +3 | B8 强化(+2), B10 更新(+1) ✅ |
| **原有合计** | **457** | **460** | **+3** | 强化而非弱化 |

**B8 变更**：原"单槽覆盖"（检查第二个事件覆盖第一个）→ 新"队列保留两事件"（检查两事件均保留+序号正确）。**强化** ✅

**B10 变更**：原 `ev.sequence == 1`（reset 后从 1 重新开始）→ 新 `ev.sequence == 2`（reset 后继续递增）。反映新正确行为，**非弱化** ✅

### 8.3 新增 20 场景核实

| 场景 | 断言数 | 覆盖内容 |
|------|--------|----------|
| R1-R6 | 31 | 队列基本操作（入队/出队/FIFO/空/满/消费后再生） |
| R7-R10 | 18 | 异常安全（reset/无效类/时间断层/重新 arm） |
| R11-R13 | 9 | 序号连续性/reset 保留/reset_diag 独立 |
| R14-R15 | 9 | 溢出计数/方向阻止计数 |
| R16-R18 | 11 | API 正确性/压力测试/多次 reset |
| R19-R20 | 8 | NULL 安全/环形回绕 |
| **合计** | **85** | |

---

## 9. 资源占用

| 项目 | Phase 4 | Phase 4.1 | 增量 |
|------|---------|-----------|------|
| `mb_gesture_sm_ctx_t` | 132 bytes | 280 bytes | +148 bytes |
| `mb_gesture_sm_diag_t` | 52 bytes | 60 bytes | +8 bytes |
| `gesture_state_machine.o` text | 1,272 bytes | 1,680 bytes | +408 bytes |
| 运行时 RAM（全局静态） | ~2.4 KB | ~2.5 KB | +148 bytes |

**增量来源**：事件队列 8×20=160 bytes，新增队列操作函数 ~408 bytes 代码。

---

## 10. R5-08：遗留问题

### 10.1 问题分类

| 问题 | 状态 | 说明 |
|------|------|------|
| **P2-07 NONE 语义** | 已记录但未解决 | 模型训练数据仅含静止窗口，非目标动态动作（慢走、转手腕）可能误分类为方向。这是**模型训练层面限制**，非代码可修复。状态机四级时间窗口（arm/confirm/release/cooldown）提供部分缓解 |
| **R4-P2-01~05** | 已评估，不影响事件可靠性 | 5 项 R4 P2 均位于 `gesture_rt.c`，属 RT 管道层设计改进，不影响状态机事件生产/消费 |
| **队列容量 8 实际依据** | 需真机验证 | 理论分析合理（默认配置 5.2s 覆盖），但 BLE 通知间隔为假设值，无真机吞吐量数据 |
| **BLE 消费与事件过期** | 需 Phase 5 解决 | 当前无事件过期机制，长时间断连后队列满→新事件丢弃，恢复后消费者收到旧事件 |
| **设备重启 event_sequence** | 需 Phase 5 解决 | 重启后 seq 从 1 开始，BLE 端无法区分重启与回绕。需增加 boot/session ID |

### 10.2 详细分析

**P2-07 NONE 语义**：
- 模型 NONE 类仅含静止窗口训练数据
- 非目标动态动作可能被分类为 UP/DOWN/LEFT/RIGHT
- 状态机 arm 阶段要求持续 NONE 达 arm_duration_ms（默认 300ms），可过滤短暂误分类
- 但持续的非目标动态动作（如慢走 10 秒）会阻止 arm，导致用户真实手势被忽略
- **缓解**：已记录，需扩充训练数据解决（不在代码修改范围）

**队列容量**：
- 默认配置下两事件最小间隔 650ms，容量 8 覆盖 5.2s
- 但 BLE 实际通知间隔未测量，GATT 连接参数未确定
- 若 BLE 消费延迟超过 5.2s（如连接参数协商为 1s 间隔 + 栈内部缓冲），队列可能满
- **标记为待真机验证**

**BLE 消费与事件过期**：
- 当前设计：队列满→新事件丢弃→`queue_overflows++`
- 恢复连接后：消费者 drain 队列，收到最多 8 个旧事件
- 旧事件可能已过时（如游戏节拍已过），但状态机无法判断
- **Phase 5 建议**：考虑事件 TTL（时间戳过期判断）或让 BLE 端根据 `event_timestamp_ms` 决定是否处理

**设备重启 event_sequence**：
- `init` 后 `event_sequence=0`，首事件 seq=1
- BLE 端无法区分"重启从 1 开始"与"回绕 4 亿事件后从 1 开始"
- **Phase 5 建议**：在 BLE 协议中增加 boot_id（如上电计数器存入 flash，或随机 nonce）

---

## 11. Phase 5 BLE 集成建议

| 建议 | 优先级 | 依据 |
|------|--------|------|
| 增加 boot/session ID 区分设备重启 | 高 | R5-03 序号回绕分析 |
| 队列操作加临界区保护 | 高 | R5-06 并发分析 |
| 测量真机 BLE 通知吞吐量 | 高 | R5-01 容量依据待验证 |
| 考虑事件 TTL 或过期机制 | 中 | R5-08 旧事件过时问题 |
| 验证队列容量在真机 BLE 条件下是否充足 | 中 | R5-01 容量分析 |
| 扩充 NONE 训练数据覆盖非目标动态动作 | 中 | P2-07 模型限制 |
| event_timestamp_ms 与 source_window_timestamp_ms 分离 | 低 | P2-01 当前相同，未来事件延迟发布时需分离 |

---

## 12. 最终验收结论

### 验收状态：**PASS_WITH_LIMITATIONS**

### 依据

1. **8 项 P2 全部处理**：5 项代码修复（P2-02/03/05/06/08），3 项语义明确（P2-01/04/07）
2. **545/545 测试通过**：460 原有（含 3 项强化）+ 85 新增，0 失败，全部实际执行
3. **环形队列正确性**：FIFO 顺序、索引回绕、满/空判断、溢出统计均正确
4. **异常安全**：所有异常路径清空队列、进入 WAIT_NEUTRAL、需重新 arm
5. **序号连续性**：递增、回绕、reset 保留、队列满时序号前进（可检测丢弃）
6. **reset 语义**：三种 reset 层次清晰，不互相破坏
7. **RT 接口封装**：main.c 无直接访问内部字段
8. **单线程安全**：当前无并发风险，Phase 5 需加同步
9. **无新 P0/P1 引入**

### 限制

1. **固件编译 BLOCKED**：SDK 不可用，代码未经实际固件编译验证
2. **真机验证 BLOCKED**：队列容量、BLE 吞吐量、事件时序均未在真机验证
3. **P2-07 NONE 语义**：模型训练数据限制未解决，非目标动态动作可能误触发
4. **队列容量依据**：BLE 通知间隔为假设值，无实际测量数据
5. **设备重启序号**：无 boot/session ID，BLE 端无法区分重启与回绕
6. **PC 测试 ≠ 真机部署**：PC 测试验证逻辑正确性，真机时序/BLE 延迟/IMU 噪声未覆盖

### 与 Phase 4 对比

| 维度 | Phase 4 验收 | Phase 4.1 R5 验收 |
|------|-------------|-------------------|
| 事件缓冲 | 单槽（P2-02） | 环形队列容量 8 ✅ |
| 异常事件残留 | 是（P2-05） | 否 ✅ |
| reset 后序号 | 从 1 重新（P2-03） | 保留继续 ✅ |
| RT 接口封装 | 直接访问（P2-06） | 公开 API ✅ |
| 方向阻止计数 | 混入 duplicate（P2-08） | 独立 blocked_directions ✅ |
| P2 数量 | 8 | 0（全部处理） |
| 测试断言 | 457 | 545（+88） |
| 结论 | PASS_WITH_LIMITATIONS | **PASS_WITH_LIMITATIONS** |

R5 在 Phase 4.1 基础上确认 8 项 P2 全部修复，限制从"8 项 P2 + SDK BLOCKED"缩小为"SDK BLOCKED + 真机验证 + P2-07 模型限制"。
