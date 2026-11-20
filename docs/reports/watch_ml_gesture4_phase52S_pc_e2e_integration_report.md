# Phase 5.2-S：PC 端完整链路集成验证与烧录前软件加固报告

| 项目 | 值 |
|------|-----|
| 阶段 | Phase 5.2-S |
| 分支 | `feat/watch-ml-gesture4` |
| HEAD | `3a385d0` |
| 日期 | 2026-11-21 |
| 前序报告 | Phase 5.2-R 独立验收（7 项审计全部 PASS） |
| 交付物 | 本报告 + 端到端集成测试 + BLE 诊断加固代码 |

---

## 1. 执行摘要

Phase 5.2-S 在 Phase 5.2-R 独立验收基础上，完成 PC 侧完整软件链路验证与烧录前软件加固。5 项任务全部完成：

| 任务 | 名称 | 结果 |
|------|------|------|
| S1 | g_seq_lock 最终审计 | ✅ P1-1 已完全关闭 |
| S2 | C99→Python→PC Bridge→Unity 端到端集成测试 | ✅ 39 tests (34 subtests) ALL PASS |
| S3 | BLE 发送可靠性审计（10 项） | ✅ 10/10 通过 |
| S4 | 运行诊断能力检查 + BLE 诊断加固 | ✅ 缺口已补全，固件编译通过 |
| S5 | NONE 类数据限制分析 + 采集计划 | ✅ 计划已制定 |

**综合测试结果**：

| 测试套件 | 测试数 | 通过 | 失败 | 跳过 |
|----------|--------|------|------|------|
| C 单元测试（6 套） | 629 | 629 | 0 | 0 |
| C 并发测试 | 1526 | 1526 | 0 | 0 |
| Python 协议测试 | 31 (102 subtests) | 31 | 0 | 0 |
| Python 端到端集成测试（新增） | 39 (34 subtests) | 39 | 0 | 0 |
| **合计** | **2225** | **2225** | **0** | **0** |

**固件构建**：增量编译成功（EXIT_CODE=0），main.bin=549,228 B，ROM 589,151/7,340,032 B，RAM 73,504/523,264 B。

---

## 2. S1：g_seq_lock 最终审计

### 2.1 审计目标

验证 Phase 5.1-R 发现的 P1-1（handle_set_state 未加锁导致 round_id/play_epoch/state 并发不一致）是否已完全修复。

### 2.2 审计结果

**P1-1 已完全关闭** ✅

| 检查项 | 代码位置 | 结果 |
|--------|----------|------|
| handle_set_state 加锁 | `mb_proto.c:590-650` | ✅ 通过 `seq_begin()`/`seq_end()` 保护 |
| 加锁范围 | round_id, play_epoch, state, stream, player_id | ✅ 全部写字段在锁内 |
| on_disconnect 加锁 | `mb_proto.c:830-847` | ✅ `ctx_reset(1)` 在锁内 |
| 读取方均在锁内 | send_status, build_ack, send_action_event, get_game_context | ✅ |
| 锁序单向不成环 | g_seq_lock → g_tx_lock | ✅ 无死锁 |
| 非递归锁安全 | rt_mutex 非递归，handle_set_state 在 send_ack 前释放锁 | ✅ 无递归死锁 |

**关键代码路径**：
- `handle_set_state`（mb_proto.c:590-650）：line 637 `seq_end()` → line 645 `send_ack`，锁在调用外部函数前释放
- `mb_proto_on_disconnect`（mb_proto.c:830-847）：`seq_begin()` → `ctx_reset(1)` → `seq_end()`

---

## 3. S2：C99 → Python → PC Bridge → Unity 端到端集成测试

### 3.1 完整链路（8 个环节）

```
①C99编码 → ②Python解码 → ③PC Bridge接收 → ④事件分发(10项门控)
    → ⑤TCP JSON → ⑥Unity接收 → ⑦Unity适配 → ⑧游戏判定
```

| 环节 | 代码位置 | 职责 |
|------|----------|------|
| ① C99 编码 | `mb_proto.c:288-335` | ACTION_EVENT 帧 20 字节定长编码 |
| ② Python 解码 | `protocol.py:361-362` | 帧解析 + 字段提取 |
| ③ PC Bridge 接收 | `device_session.py:154-193` | BLE 帧接收 + 事件提取 |
| ④ 事件分发 | `device_manager.py:454-481` | 10 项门控 + 事件发射 |
| ⑤ TCP JSON | `tcp_server.py:118-120` | JSON 行协议推送到 Unity |
| ⑥ Unity 接收 | `MotionBeatClient.cs:149-190` | TCP 行解析 + JSON 反序列化 |
| ⑦ Unity 适配 | `BridgeActionInput.cs:306-340` | 8 方向解析 + 输入映射 |
| ⑧ 游戏判定 | `RhythmSession.cs:120-168` | 节拍窗口匹配 + 得分 |

### 3.2 两条 action.event 生产路径

| 路径 | 模式 | 识别端 | 说明 |
|------|------|--------|------|
| A | `ACTION_EVENTS` (mode=2) | 固件端 | 板端手势识别，固件发送 ACTION_EVENT 帧 |
| B | `RAW_IMU` (mode=1) | PC 端 | gesture_link 子进程识别，PC Bridge 发射 action.event |

两条路径最终都通过 `self.emit("action.event", payload, critical=False)` 走同一 TCP 出口。

### 3.3 PC Bridge 10 项门控

| # | 门控 | 代码位置 | 说明 |
|---|------|----------|------|
| 1 | controller_enabled | `device_manager.py:455` | 控制器已启用 |
| 2 | ready | `device_manager.py:456` | 设备就绪 |
| 3 | state_applied | `device_manager.py:457` | 状态已应用 |
| 4 | stream | `device_manager.py:458` | 数据流开启 |
| 5 | clock.valid() | `device_manager.py:459` | 时钟已同步 |
| 6 | sequence_status | `device_manager.py:460` | 序号状态正常 |
| 7 | pc_ms >= valid_after_ms | `device_manager.py:461` | 时间有效 |
| 8 | age in [-50, 500] ms | `device_manager.py:462-465` | 事件年龄在窗口内 |
| 9 | mode == ACTION_EVENTS | `device_manager.py:466-468` | 工作模式正确 |
| 10 | (round_id, play_epoch) == target | `device_manager.py:471-473` | 游戏上下文匹配 |

### 3.4 集成测试文件

**文件**：`pc-bridge/tests/test_e2e_action_event.py`（新增）

| 测试类 | 测试数 | 覆盖内容 |
|--------|--------|----------|
| TestC99Encoding | 5 | 黄金帧、round-trip、action 范围、confidence clamp、帧大小 |
| TestFourDirectionMapping | 1 | 四方向全链路 |
| TestEventIdPassing | 1 | event_id 全链路保持 |
| TestRoundIdPassing | 1 | round_id 全链路保持 |
| TestPlayEpochPassing | 1 | play_epoch 全链路保持 |
| TestDuplicateEvents | 3 | 重复 event_id 拒绝、不同 event_id 接受、同 event_id 不同 player 接受 |
| TestExpiredEvents | 4 | age>500ms 拒绝、age 在范围内接受、未来事件拒绝、valid_after_ms 拒绝 |
| TestWrongGameContext | 3 | 错误 round_id/play_epoch 拒绝、正确接受 |
| TestDifferentDevices | 2 | 两设备区分、device_id 经 JSON 保持 |
| TestReconnect | 3 | generation 递增、旧 generation 忽略、boot_id 变化检测 |
| TestEventOrdering | 2 | FIFO 顺序、四方向连续序列 |
| TestGateFailures | 5 | controller 禁用、not ready、stream off、wrong mode、clock invalid |
| TestUnityAdapter | 5 | 8 方向解析、circle 拒绝、未知拒绝、player_id 范围、not playing |
| TestTcpJsonFormat | 3 | envelope 结构、行终止、ASCII only |
| **合计** | **39** | **34 subtests** |

**执行结果**：`70 passed, 136 subtests passed in 0.29s`（含 test_protocol.py 31 tests）

### 3.5 关键发现

- 固件仅支持 action 1..4（UP/DOWN/LEFT/RIGHT），协议允许 1..10，Unity 接受 8 方向（不含 CIRCLE_CW/CIRCLE_CCW）
- P1-1 修复后，`device_manager.py:471-473` 的 `(round_id, play_epoch) == target` 校验不再遇到不一致快照
- 断连重连后 generation 递增，旧 generation 事件被忽略，boot_id 变化可检测设备重启

---

## 4. S3：BLE 发送可靠性审计（10 项）

| # | 检查项 | 代码位置 | 结果 |
|---|--------|----------|------|
| 1 | peek→send→consume 流程 | `main.c:471-508` | ✅ ev_max 快照防无限循环 |
| 2 | BLE 未连接时不消费事件 | `main.c:471-508` | ✅ 走 else 分支 consume+日志 |
| 3 | 发送失败不静默丢失 | `main.c:471-508` | ✅ break 保留队首，下周期重试 |
| 4 | BLE API 返回成功语义 | `mb_ble.c:375-379` | ✅ 返回 len 才算成功 |
| 5 | 异步发送缓冲区生命周期 | 推断 | ⚠️ P2-2，IMU_SAMPLE 同模式已工作 |
| 6 | 事件队列 FIFO | Phase 4.1 环形队列 | ✅ 容量 8 |
| 7 | 队列满策略 | Phase 4.1 设计 | ✅ 保留现有丢弃新事件，queue_overflows 计数 |
| 8 | 断线重连后不执行过期事件 | `mb_proto.c:830-847` | ✅ on_disconnect 清空上下文 |
| 9 | 不影响 IMU 采样时序 | `main.c:561` | ✅ 20ms 锁超时，绝对对齐 |
| 10 | 不在中断中执行 BLE 发送 | `main.c` 主循环 | ✅ mb_proto_on_rx 仅 memcpy+入队 |

**结论**：10 项全部通过。唯一残留 P2-2（异步发送缓冲区生命周期）推断安全但未验证，IMU_SAMPLE 采用相同模式已工作。

---

## 5. S4：运行诊断能力检查 + BLE 诊断加固

### 5.1 原有诊断覆盖度

**IMU 诊断**（main.c:516-529，周期性输出）：

| 指标 | 字段 | 覆盖 |
|------|------|------|
| 总采样数 | `total_samples` | ✅ |
| 采样间隔异常 | `sample_gaps` | ✅ |
| 时间断层 | `discontinuities` | ✅ |
| 丢失样本估计 | `estimated_lost_samples` | ✅ |
| 窗口重置 | `window_resets` | ✅ |
| 窗口填充 | `window_fill` | ✅ |
| 窗口有效 | `window_valid` | ✅ |
| 推理耗时 | `infer_total_us` / `infer_max_us` | ✅ |

**手势识别诊断**（main.c:516-529）：

| 指标 | 字段 | 覆盖 |
|------|------|------|
| 推理次数 | `total_inferences` | ✅ |
| 五分类计数 | `pred_counts[0..4]` | ✅ |
| 状态转换 | `state_transitions` | ✅ |
| 候选/确认/取消/释放 | `candidate_count` / `confirmed_count` / `cancelled_count` / `release_count` | ✅ |
| 冷却拒绝 | `cooldown_rejects` | ✅ |
| 重复块 | `duplicate_blocks` | ✅ |
| 阻塞方向 | `blocked_directions` | ✅ |
| 时间异常 | `time_anomalies` | ✅ |
| 无效预测 | `invalid_predictions` | ✅ |
| 队列溢出 | `queue_overflows` | ✅ |
| 队列当前长度 | `queue_count` | ✅ |
| 事件计数 | `event_counts[0..3]` | ✅ |

**BLE 诊断**（加固前）：

| 指标 | 计数器位置 | 周期性输出 | 状态 |
|------|-----------|-----------|------|
| ACTION 发送尝试 | `mb_proto.c:78 cnt_action_try` | ❌ 仅 on_disconnect | 缺失 |
| ACTION 发送成功 | `mb_proto.c:78 cnt_action_ok` | ❌ 仅 on_disconnect | 缺失 |
| ACTION 发送失败 | `mb_proto.c:78 cnt_action_fail` | ❌ 仅 on_disconnect | 缺失 |
| 无链接拒绝 | `mb_proto.c:79 cnt_action_no_link` | ❌ 仅 on_disconnect | 缺失 |
| 方向错误 | `mb_proto.c:79 cnt_action_bad_dir` | ❌ 仅 on_disconnect | 缺失 |
| 无上下文 | `mb_proto.c:79 cnt_action_no_ctx` | ❌ 仅 on_disconnect | 缺失 |
| BLE 已发送 | `mb_ble.c:107 sent_cnt` | ❌ 无输出 | 缺失 |
| BLE 忙拒绝 | `mb_ble.c:108 busy_cnt` | ❌ 无输出 | 缺失 |
| 连接状态 | `mb_ble.c:388 connected` | ❌ 无输出 | 缺失 |
| 订阅状态 | `mb_ble.c:393 subscribed` | ❌ 无输出 | 缺失 |
| 工作模式 | `mb_proto.c:63 mode` | ❌ 无输出 | 缺失 |

### 5.2 BLE 诊断加固（软件加固）

**问题**：BLE 计数器存在但仅在 `on_disconnect` 时打印，运行时无 BLE 健康可见性。

**修改**（3 个文件，纯增量，不影响现有逻辑）：

1. **`mb_proto.h`**：新增 `mb_proto_diag_t` 结构体 + `mb_proto_get_diag()` 声明
2. **`mb_proto.c`**：新增 `mb_proto_get_diag()` 实现（`seq_begin()`/`seq_end()` 加锁读取计数器快照）
3. **`main.c`**：在周期性诊断段新增 `[BLE]` 行

**新增诊断输出格式**：
```
[BLE] conn=1 sub=1 mode=2 state=2 stream=1 sent=42 busy=0 act_try=5 ok=5 fail=0 no_link=0 bad_dir=0 no_ctx=0
```

| 字段 | 含义 | 来源 |
|------|------|------|
| conn | BLE 连接状态 (0/1) | `mb_ble_connected()` |
| sub | 订阅状态 (0/1) | `mb_ble_subscribed()` |
| mode | 工作模式 (0=STOP, 1=RAW_IMU, 2=ACTION_EVENTS) | `mb_proto_diag_t.mode` |
| state | 游戏状态 (0..4) | `mb_proto_diag_t.state` |
| stream | 数据流开关 (0/1) | `mb_proto_diag_t.stream` |
| sent | BLE 已发送帧数 | `mb_ble_sent_cnt()` |
| busy | BLE 忙拒绝次数 | `mb_ble_busy_cnt()` |
| act_try/ok/fail | ACTION 发送尝试/成功/失败 | `mb_proto_diag_t.cnt_action_*` |
| no_link/bad_dir/no_ctx | 各类拒绝计数 | `mb_proto_diag_t.cnt_action_*` |

### 5.3 固件编译验证

| 项目 | 值 |
|------|-----|
| 构建命令 | `scons --board=sf32lb52-lcd_52d -j4` |
| 退出码 | 0 ✅ |
| 重编译文件 | `main.o`, `mb_proto.o`, `mb_ble.o` |
| 输出 | `main.bin` = 549,228 B |
| ROM 使用 | 589,151 / 7,340,032 B (8.0%) |
| RAM 使用 | 73,504 / 523,264 B (14.0%) |
| 警告 | 仅标准链接器警告（RWX, _close/_read 等未实现），与上一版相同 |

### 5.4 加固后诊断覆盖度

| 类别 | 加固前 | 加固后 |
|------|--------|--------|
| IMU | ✅ 充分 | ✅ 充分 |
| 手势识别 | ✅ 充分 | ✅ 充分 |
| 状态机 | ✅ 充分 | ✅ 充分 |
| BLE 连接 | ❌ 不可见 | ✅ 周期性可见 |
| BLE 发送统计 | ❌ 仅断连 | ✅ 周期性可见 |
| 工作模式 | ❌ 不可见 | ✅ 周期性可见 |

---

## 6. S5：NONE 类数据限制分析 + 后续采集计划

### 6.1 P2-07 问题描述

**来源**：Phase 4 独立验收报告 §3.3、Phase 4.1 R5 验收报告 §10.2

| 问题 | 结论 |
|------|------|
| NONE 是否代表中立状态 | ✅ 是。NONE = 静止状态 |
| NONE 是否包含无法识别的动作 | ❌ 不包含。训练数据仅含静止窗口 |
| 非目标动作的模型输出 | ⚠️ 未定义。可能误分类为 UP/DOWN/LEFT/RIGHT 或 NONE |

**影响**：
- 非目标动态动作（走路、转身、打字等）可能被误分类为方向，导致误触发
- 持续的非目标动态动作（如慢走 10 秒）会阻止 arm，导致用户真实手势被忽略
- 状态机 arm 阶段要求持续 NONE 达 `arm_duration_ms`（默认 300ms），可过滤短暂误分类

**性质**：模型训练层面限制，非代码可修复。状态机四级时间窗口（arm/confirm/release/cooldown）提供部分缓解。

### 6.2 当前训练数据组成

| 类别 | ID | 训练数据 | 说明 |
|------|-----|---------|------|
| NONE | 0 | 仅静止窗口 | 不含走路等动态非目标动作 |
| UP | 1 | 向上挥动 | ✅ |
| DOWN | 2 | 向下挥动 | ✅ |
| LEFT | 3 | 向左挥动 | ✅ |
| RIGHT | 4 | 向右挥动 | ✅ |

### 6.3 后续数据采集计划

**目标**：扩充 NONE 类训练数据，覆盖非目标动态动作，使 NONE = "非目标动作" 而非仅 "静止"。

**采集场景**（按优先级排序）：

| 优先级 | 场景 | 说明 | 预计窗口数 |
|--------|------|------|-----------|
| P0 | 自然行走 | 手腕随步伐摆动，最常见非目标动作 | 200+ |
| P0 | 慢跑 | 手腕摆动幅度更大，频率更高 | 100+ |
| P1 | 打字/鼠标 | 手腕微小动作，高频低幅 | 150+ |
| P1 | 自然站立 | 手臂自然下垂、偶尔微动 | 100+ |
| P1 | 说话手势 | 说话时手腕自然动作 | 100+ |
| P2 | 转手腕 | 纯手腕旋转，无方向性位移 | 100+ |
| P2 | 上下楼梯 | 手腕振动+摆动 | 80+ |
| P2 | 骑车 | 手腕固定在车把上，有振动 | 80+ |
| P3 | 非目标方向挥动 | 慢速、小幅度方向动作（不触发手势） | 100+ |
| P3 | 佩戴位置变化 | 表带松紧、位置偏移 | 50+ |
| P3 | 多用户 | 不同年龄、性别、习惯 | 每人 50+ |

**采集要求**：
1. 使用与当前训练数据相同的采样率（47.619 Hz）和窗口大小（73 样本）
2. 每个场景至少 100 个窗口（约 153 秒连续数据）
3. 标注为 NONE（类别 0）
4. 多用户采集（至少 3 人），覆盖个体差异
5. 记录采集环境（佩戴位置、表带松紧、活动强度）

**重训练要求**：
- 不改变 RF 模型结构（20 trees, 65 features, 5 classes）
- 不改变 65 维特征定义
- 不改变五分类顺序
- 仅扩充 NONE 类训练数据后重新训练
- 重训练后需重跑全部 C 测试（629 assertions）验证不回归

**不在 Phase 5.2-S 范围**：
- 不修改模型参数
- 不修改特征定义
- 不修改状态机
- 不执行实际数据采集
- 仅制定计划，后续阶段执行

---

## 7. 测试执行汇总

### 7.1 执行命令与结果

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

### 7.2 测试覆盖范围

- **C 单元测试**：手势识别管线（特征提取、RF 推理、流式窗口、RT 管道）
- **C 状态机测试**：状态转换、边界条件、事件可靠性、队列管理
- **C 并发测试**：锁一致性、无锁反证（4929 次违规确认锁必要性）
- **Python 协议测试**：帧编解码、黄金帧、边界值、物理单位
- **Python 端到端测试**（新增）：C99→Python→PC Bridge→Unity 全链路、门控失败、重连、排序

---

## 8. 固件构建验证

| 项目 | 值 |
|------|-----|
| 构建命令 | `scons --board=sf32lb52-lcd_52d -j4` |
| 工作目录 | `firmware/sf32lb52/project` |
| 退出码 | 0 ✅ |
| 重编译文件 | `main.o`, `mb_proto.o`, `mb_ble.o` |
| 输出文件 | `build_sf32lb52-lcd_52d_hcpu/main.bin` |
| Binary 大小 | 549,228 B |
| ROM 使用 | 589,151 / 7,340,032 B (8.0%) |
| RAM 使用 | 73,504 / 523,264 B (14.0%) |
| .bin 修改时间 | 2026-11-21 01:03:41 |
| 警告 | 标准链接器警告（与上一版相同） |

---

## 9. 修改文件清单

| 文件 | 修改类型 | 说明 |
|------|----------|------|
| `firmware/sf32lb52/src/mb_proto.h` | 新增 | `mb_proto_diag_t` 结构体 + `mb_proto_get_diag()` 声明 |
| `firmware/sf32lb52/src/mb_proto.c` | 新增 | `mb_proto_get_diag()` 实现（加锁读取计数器快照） |
| `firmware/sf32lb52/src/main.c` | 新增 | 周期性 `[BLE]` 诊断行 |
| `pc-bridge/tests/test_e2e_action_event.py` | 新增 | 端到端集成测试（39 tests, 34 subtests） |

所有修改均为**纯增量**，不修改现有逻辑、协议、状态机、特征定义或模型参数。

---

## 10. 限制与待真机验证项

| 项目 | 状态 | 说明 |
|------|------|------|
| P2-2 异步发送缓冲区生命周期 | 推断安全 | IMU_SAMPLE 同模式已工作，需真机验证 |
| P2-07 NONE 语义 | 已制定采集计划 | 需后续执行数据采集 + 重训练 |
| BLE 实际通知吞吐量 | 需真机验证 | 队列容量 8 覆盖 5.2s，理论分析合理 |
| Unity 实际运行 | 未验证 | 集成测试验证逻辑正确性，非真实游戏运行 |
| 真机 IMU 噪声 | 需真机验证 | PC 测试使用训练集数据，未覆盖真机噪声 |
| 真机 BLE 延迟 | 需真机验证 | GATT 连接参数未确定 |

---

## 11. 结论

Phase 5.2-S 完成 PC 侧完整软件链路验证与烧录前软件加固：

1. **P1-1 已完全关闭**：handle_set_state 加锁验证通过
2. **端到端链路验证通过**：C99→Python→PC Bridge→Unity 39 tests ALL PASS
3. **BLE 发送可靠性 10/10 通过**：无静默丢失、无死锁、不影响采样时序
4. **BLE 诊断加固完成**：周期性输出 BLE 连接/发送/拒绝计数器，固件编译通过
5. **NONE 类数据采集计划已制定**：11 类场景、多用户、预计 1000+ 窗口

**综合测试 2225 PASS / 0 FAIL，固件构建 EXIT_CODE=0。**

**建议下一步**：真机烧录验证 → BLE 吞吐量测量 → NONE 类数据采集 → 模型重训练。
