# Phase 4.1 动作事件可靠性加固报告

**日期**：2026-11-20
**分支**：`feat/watch-ml-gesture4`
**HEAD**：`3a385d0`
**前置**：`docs/reports/watch_ml_gesture4_phase4_independent_review.md`（Phase 4 独立验收，PASS_WITH_LIMITATIONS，8 项 P2）
**目标**：修复 Phase 4 独立验收发现的 8 项 P2 问题，提升动作事件可靠性

---

## 1. P2 问题修复总览

| P2 编号 | 描述 | 修复方式 | 状态 |
|---------|------|----------|------|
| P2-01 | event_timestamp_ms 与 source_window_timestamp_ms 始终相同 | 头文件注释明确语义 | ✅ 已明确 |
| P2-02 | 单槽事件缓冲区，未消费事件被覆盖 | 环形队列容量 8 | ✅ 已修复 |
| P2-03 | reset 清除 event_sequence | reset 保留 event_sequence | ✅ 已修复 |
| P2-04 | event_sequence 无溢出处理 | uint32_t 自然回绕，文档明确 | ✅ 已明确 |
| P2-05 | 异常处理不清除待处理事件 | sm_go_wait_neutral 清空队列 | ✅ 已修复 |
| P2-06 | main.c 直接访问 RT 内部字段 | 新增 mb_gesture_rt_get_last_infer_ms() API | ✅ 已修复 |
| P2-07 | NONE 语义假设（模型限制） | 报告说明，不修改代码/模型 | ✅ 已明确 |
| P2-08 | LATCHED 下不同方向计为 duplicate_blocks | 拆分为 blocked_directions | ✅ 已修复 |

---

## 2. 修改详情

### 2.1 任务 4.1-01：环形事件队列（P2-02）

**问题**：原实现使用单槽缓冲区（`pending_event` + `event_ready`），第二个事件产生时覆盖未消费的第一个事件。

**修复**：固定容量环形队列，FIFO 顺序，不覆盖未消费事件。

**容量分析**：
- 两个确认事件最小间隔 = release(200) + cooldown(300) + confirm(150) = 650ms
- 推理周期约 21ms，BLE 通知间隔 20-50ms，正常消费远快于生产
- 容量 8 覆盖约 5.2 秒 BLE 中断（8 × 650ms）
- RAM 开销 8 × 20 = 160 bytes

**队列满策略**：丢弃新事件，`queue_overflows++`，状态仍转为 LATCHED

**代码变更**：
- `gesture_state_machine.h`：新增 `MB_GESTURE_SM_EVENT_QUEUE_SIZE=8`，`event_queue[8]` + `event_head` + `event_count` 替换 `pending_event` + `event_ready`
- `gesture_state_machine.c`：新增 `sm_queue_push()` / `sm_queue_pop()` / `sm_queue_clear()` 三个静态辅助函数

### 2.2 任务 4.1-02：异常清空待处理事件（P2-05）

**问题**：`sm_go_wait_neutral()` 不清除事件队列，异常后旧事件残留，可能被消费导致错误动作。

**修复**：`sm_go_wait_neutral()` 现在调用 `sm_queue_clear()` 清空事件队列。

**影响路径**：无效 class_id、valid=0、时间断层 > 10000ms 三种异常均通过 `sm_go_wait_neutral()` 处理，现在都会清空队列。

### 2.3 任务 4.1-03：event_sequence 回绕 + reset 语义（P2-03, P2-04）

**问题 P2-03**：`mb_gesture_sm_reset()` 清除 `event_sequence`，reset 后序号从 1 重新开始，BLE 端无法区分 reset 前后的事件。

**问题 P2-04**：`event_sequence` 为 uint32_t，无显式溢出处理。

**修复**：
- `mb_gesture_sm_reset()`：保留 `event_sequence`，仅清除运行状态和事件队列
- `event_sequence` 为 uint32_t 自然回绕（4,294,967,295 → 0），BLE 端可用序号差值去重
- 新增 `mb_gesture_sm_reset_diag()` API：仅清零 diag 计数器，不影响运行状态、事件队列和 event_sequence

**reset 语义层次**：
| API | 清除内容 | 保留内容 |
|-----|----------|----------|
| `mb_gesture_sm_reset()` | 运行状态 + 事件队列 | config + diag + event_sequence |
| `mb_gesture_sm_reset_diag()` | diag 计数器 | 运行状态 + 事件队列 + config + event_sequence |
| `sm_go_wait_neutral()` (内部) | 候选 + 锁定 + 事件队列 | config + diag + event_sequence |

### 2.4 任务 4.1-04：封装 RT 内部接口（P2-06）

**问题**：`main.c` 直接访问 `g_gesture_ctx.diag.last_infer_ms`，违反封装边界。

**修复**：
- `gesture_rt.h`：新增 `mb_gesture_rt_get_last_infer_ms()` 公开 API 声明
- `gesture_rt.c`：实现该函数，返回 `ctx->last_infer_ms`
- `main.c`：用 `mb_gesture_rt_get_last_infer_ms(&g_gesture_ctx)` 替换直接字段访问

### 2.5 任务 4.1-05：明确 P2-01/P2-07/P2-08 语义

**P2-01（event_timestamp_ms = source_window_timestamp_ms）**：
- 在 `gesture_state_machine.h` 注释中明确：两者当前实现中相同，均取自触发推理的最后一个样本的设备采样时间戳
- 未来若引入事件延迟发布机制，`event_timestamp_ms` 可取事件确认时刻，`source_window_timestamp_ms` 保持窗口末尾时间戳

**P2-07（NONE 语义假设）**：
- 模型训练数据中 NONE 类别仅包含静态窗口，未覆盖所有非目标动作
- 这是模型训练层面的限制，不在 Phase 4.1 代码修改范围内
- 影响：非静态非目标动作（如慢走、转手腕）可能被误分类为方向，导致误触发
- 缓解：状态机的 arm/confirm/release/cooldown 四级时间窗口提供了一定的抗误分类能力

**P2-08（LATCHED 下不同方向计为 duplicate_blocks）**：
- 拆分为两个独立计数器：
  - `duplicate_blocks`：LATCHED 下**同方向**重复预测计数
  - `blocked_directions`：LATCHED 下**不同方向**被阻止计数
- `gesture_state_machine.c` LATCHED 状态处理：同方向 → `duplicate_blocks++`，不同方向 → `blocked_directions++`
- `main.c` 诊断日志新增 `blocked=%u` 和 `q_ovf=%u q_cnt=%u` 输出

---

## 3. 测试结果

### 3.1 现有测试回归

| 测试套件 | PASS | FAIL | 断言变化 |
|----------|------|------|----------|
| `test_gesture_state_machine.c` | 113 | 0 | 无变化 |
| `test_gesture_sm_boundary.c` | 57 | 0 | +3（B8 +2, B10 +1） |
| `test_gesture_pc.c` | 86 | 0 | 无变化 |
| `test_gesture_rt.c` | 204 | 0 | 无变化 |
| **现有合计** | **460** | **0** | +3 |

**B8 断言更新**：原"单槽覆盖"测试改为"队列保留两个事件"，新增 sequence 检查（UP/seq=1, DOWN/seq=2）

**B10 断言更新**：原"sequence restarts from 1 after reset"改为"sequence continues after reset (preserved)"，`ev.sequence == 2`

### 3.2 Phase 4.1 专项测试

**文件**：`tests/pc_gesture/test_gesture_sm_reliability.c`
**场景数**：20
**断言数**：85
**结果**：**85 PASS, 0 FAIL**

| 场景 | 描述 | 断言数 |
|------|------|--------|
| R1 | 单个事件入队和出队 | 4 |
| R2 | 多事件 FIFO 顺序 | 9 |
| R3 | 队列满 8 事件全部保留 | 3 |
| R4 | 队列空 poll 返回 0 | 2 |
| R5 | 未消费事件保留 | 6 |
| R6 | 消费后再产生 | 5 |
| R7 | reset 清空队列但保留 sequence | 5 |
| R8 | 异常（无效类）清空队列 | 4 |
| R9 | 异常（时间断层）清空队列 | 4 |
| R10 | 异常后需重新 arm | 5 |
| R11 | sequence 连续递增 | 1 |
| R12 | sequence 跨 reset 保留 | 2 |
| R13 | reset_diag 仅清 diag | 6 |
| R14 | 队列溢出计数 | 5 |
| R15 | blocked_directions 计数 | 4 |
| R16 | get_queue_count API | 6 |
| R17 | 四方向连续压力测试（20 事件） | 3 |
| R18 | 多次 reset 后事件生产 | 2 |
| R19 | 新 API NULL 安全 | 3 |
| R20 | 环形缓冲区回绕 | 5 |

### 3.3 全套测试汇总

| 测试套件 | PASS | FAIL |
|----------|------|------|
| test_gesture_state_machine | 113 | 0 |
| test_gesture_sm_boundary | 57 | 0 |
| test_gesture_pc | 86 | 0 |
| test_gesture_rt | 204 | 0 |
| test_gesture_sm_reliability | 85 | 0 |
| **总计** | **545** | **0** |

---

## 4. 资源测量

### 4.1 结构体大小

| 结构体 | Phase 4 | Phase 4.1 | 变化 |
|--------|---------|-----------|------|
| `mb_gesture_sm_ctx_t` | 132 bytes | 280 bytes | +148 bytes |
| `mb_gesture_sm_diag_t` | 52 bytes | 60 bytes | +8 bytes |
| `mb_gesture_event_t` | 20 bytes | 20 bytes | 无变化 |
| `mb_gesture_sm_config_t` | 16 bytes | 16 bytes | 无变化 |

**ctx 增量分解**：
- 移除：`pending_event`（20 bytes）+ `event_ready`（1 byte，含填充）≈ 20 bytes
- 新增：`event_queue[8]`（160 bytes）+ `event_head`（1 byte）+ `event_count`（1 byte）≈ 162 bytes
- 净增：+148 bytes

**diag 增量分解**：
- 新增：`queue_overflows`（4 bytes）+ `blocked_directions`（4 bytes）= +8 bytes

### 4.2 代码大小

| 模块 | Phase 4 | Phase 4.1 | 变化 |
|------|---------|-----------|------|
| `gesture_state_machine.o` text | 1,272 bytes | 1,680 bytes | +408 bytes |

代码增量来源：新增 `sm_queue_push` / `sm_queue_pop` / `sm_queue_clear` / `mb_gesture_sm_reset_diag` / `mb_gesture_sm_get_queue_count`，以及修改 `sm_go_wait_neutral` / `mb_gesture_sm_reset` / LATCHED 状态处理。

### 4.3 运行时 RAM 估算

| 项目 | 大小 |
|------|------|
| `g_gesture_sm_ctx`（全局静态） | 280 bytes |
| `g_gesture_ctx`（全局静态） | 2,184 bytes |
| `g_gesture_result`（全局静态） | 24 bytes |
| 合计 | ~2.5 KB |

---

## 5. 历史 R4 P2 评估

Phase 3.1 R4 验收发现 5 项 P2（位于 `gesture_rt.c`），逐项评估对动作事件可靠性的影响：

| R4-P2 | 描述 | 影响动作事件可靠性？ | 理由 |
|-------|------|---------------------|------|
| R4-P2-01 | `sample_timeout_ms` 检查路径在默认配置下为死代码 | **否** | 位于 RT 管道层，不影响状态机事件生产。默认 max_gap=50 < timeout=500，条件不可满足。状态机有独立的时间断层检测（MAX_GAP_MS=10000） |
| R4-P2-02 | `infer_total_us` 字段名在返回诊断中语义误导 | **否** | 诊断显示问题，`get_diag()` 将内部总和覆盖为平均值。不影响事件生产或消费 |
| R4-P2-03 | `max_gap_ms=0` 被静默替换为默认值 50 | **否** | RT 管道配置问题，无法通过设 0 禁用断层检测。不影响状态机事件可靠性 |
| R4-P2-04 | `sample_timeout_ms` reset 路径不更新 `discontinuities` | **否** | 诊断计数问题，且该路径在默认配置下为死代码（同 R4-P2-01）。不影响事件生产或消费 |
| R4-P2-05 | 测试运行产生构建产物 | **否** | 卫生问题，`.gitignore` 已排除 *.o/*.exe |

**结论**：5 项 R4 P2 均不影响动作事件可靠性，不在 Phase 4.1 修改范围内。

---

## 6. 修改文件清单

### 生产代码（5 个文件）

| 文件 | 修改内容 |
|------|----------|
| `firmware/sf32lb52/src/gesture_state_machine.h` | 环形队列定义、新诊断字段、新 API 声明、注释明确语义 |
| `firmware/sf32lb52/src/gesture_state_machine.c` | 队列实现、异常清空、reset 保留 sequence、blocked_directions 拆分、reset_diag 实现 |
| `firmware/sf32lb52/src/gesture_rt.h` | 新增 `mb_gesture_rt_get_last_infer_ms()` 声明 |
| `firmware/sf32lb52/src/gesture_rt.c` | 新增 `mb_gesture_rt_get_last_infer_ms()` 实现 |
| `firmware/sf32lb52/src/main.c` | 用新 API 替换直接字段访问、诊断日志新增 blocked/q_ovf/q_cnt |

### 测试代码（3 个文件）

| 文件 | 修改/创建 |
|------|-----------|
| `tests/pc_gesture/test_gesture_sm_boundary.c` | 修改：B8 + B10 断言更新 |
| `tests/pc_gesture/test_gesture_sm_reliability.c` | 新增：20 场景 85 断言 |
| `tests/pc_gesture/build_and_run_reliability.sh` | 新增：构建脚本 |

### 辅助文件（2 个文件）

| 文件 | 用途 |
|------|------|
| `tests/pc_gesture/measure_phase41.c` | 资源测量程序 |
| `tests/pc_gesture/build_and_run_measure.sh` | 测量构建脚本 |

---

## 7. 限制

1. **固件编译 BLOCKED**：SDK 不可用，main.c 修改未经实际编译验证
2. **真机验证 BLOCKED**：事件队列、异常清空、reset 语义等均未在真机验证
3. **P2-07 NONE 语义**：模型训练数据限制未解决，非静态非目标动作可能误触发
4. **PC 测试 ≠ 真机部署**：PC 测试验证逻辑正确性，真机时序、BLE 延迟、IMU 噪声未覆盖
5. **队列容量 8 为静态分析**：未在真机 BLE 延迟条件下验证是否充足

---

## 8. 结论

### 状态：**PASS_WITH_LIMITATIONS**

### 依据

1. **8 项 P2 全部处理**：5 项代码修复（P2-02/03/05/06/08），3 项语义明确（P2-01/04/07）
2. **545/545 测试通过**：460 原有 + 85 新增，0 失败
3. **资源增量可控**：ctx +148 bytes，代码 +408 bytes，运行时 RAM ~2.5 KB
4. **R4 P2 不影响事件可靠性**：5 项 R4 P2 经评估均不影响动作事件可靠性
5. **无新 P0/P1 引入**

### 与 Phase 4 对比

| 维度 | Phase 4 | Phase 4.1 |
|------|---------|-----------|
| 事件缓冲 | 单槽（覆盖） | 环形队列容量 8（不覆盖） |
| 异常事件残留 | 是（P2-05） | 否（sm_go_wait_neutral 清空） |
| reset 后 sequence | 从 1 重新开始 | 保留继续递增 |
| RT 接口封装 | main.c 直接访问内部字段 | 通过公开 API 访问 |
| LATCHED 方向阻止 | 计入 duplicate_blocks | 计入 blocked_directions |
| 诊断字段 | 无 queue_overflows/blocked_directions | 新增两个计数器 |
| 测试断言 | 457 | 545（+88） |
| ctx 大小 | 132 bytes | 280 bytes（+148） |
| 代码大小 | 1,272 bytes | 1,680 bytes（+408） |
| P2 数量 | 8 | 0（全部处理） |
